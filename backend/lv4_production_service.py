"""명시적 추천 요청에서만 기존 Lv4 의견을 최종 reply로 투영합니다. 업무 쓰기는 없습니다."""

import json
import os
import re
from hashlib import sha256
from datetime import datetime, timezone
from uuid import UUID
from dataclasses import dataclass, replace, field, asdict
from pydantic import ValidationError
from agent.recommendation_schemas import RecommendationArguments
from agent.lv4.recommendation_specialist import RecommendationDecision, planned_duration_seconds, current_only_request

from agent.recommendation_context import recommendation_needed
from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
from agent.lv4.collaboration_context import Lv4CollaborationResult
from agent.lv4.collaboration_pipeline import Lv4CollaborationPipeline
from agent.lv4.context_bridge import ContextBridgeResult
from agent.lv4.critic_specialist import CriticSpecialist, _recommendation_assertions, _asserts_outcome_guarantee
from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
from agent.lv4.recommendation_specialist import RecommendationSpecialist
from agent.lv4.relationship_advice import semantic_kind
from agent.lv4.state_specialist import StateSpecialist
from agent.lv4.behavior_adapter import read_behavior
from agent.lv4.state_context import StateContext
from agent.lv4.collaboration_context import Lv4CollaborationContext
from agent.lv4.read_providers import read_evidence_links
from chat_persistence_service import require_active_chat_user
from lv4_shadow_service import _make_bridge
from private_model_access import (
    PrivateModelAccessDenied, private_model_access_scope, require_private_model_access,
)


def _emit(outcome, reason):
    """고정 상태만 기록합니다. 원문/ID/의견/예외 문자열이나 로깅 오류는 외부로 보내지 않습니다."""
    try:
        print("[noie] lv4_production " + json.dumps({"event": "reply_selected", "outcome": outcome, "reason": reason}), flush=True)
    except Exception:
        pass


def _run_pipeline(context, *, candidate_state_evaluation=True):
    from resource_budget import model_budget_scope
    with model_budget_scope():
        return _run_bounded_pipeline(context, candidate_state_evaluation=candidate_state_evaluation)


def _run_bounded_pipeline(context, *, candidate_state_evaluation=True):
    """최초 검토 이후 필요한 경우에만 추가 생성 1회. 도메인 실행은 재수행하지 않습니다."""
    from agent.lv4.reconsideration import (
        prepare_reconsideration, reconsideration_scope, candidate_signature,
    )
    result = _run_pipeline_once(context, candidate_state_evaluation=candidate_state_evaluation)
    result._reconsideration_trace = dict(attempts=0, stop='not_required')
    request = prepare_reconsideration(result, context)
    if request is None:
        return result
    from resource_budget import reserve_reconsideration
    if not reserve_reconsideration():
        result._reconsideration_trace = dict(attempts=0, stop='request_budget_exhausted')
        return result
    # 각 시도는 새 reasoner/read/검토를 만듭니다. 첫 시도의 private seal/material은 이전하지 않습니다.
    with reconsideration_scope(request):
        revised = _run_pipeline_once(context, candidate_state_evaluation=candidate_state_evaluation)
    rec = revised.recommendation_opinion
    actual_profile = (revised._profile_attempt.profile if revised._profile_attempt is not None else
        rec.candidate_contract if rec is not None else None)
    stop = ('model_failure' if revised.pipeline_status != 'COMPLETED' else
        'profile_changed' if actual_profile != request.profile else
        'repeated_candidate' if candidate_signature(result) == candidate_signature(revised) else
        'reviewed')
    if stop != 'reviewed':
        result._reconsideration_trace = dict(attempts=1, stop=stop, input_sha256=request.input_sha256)
        return result
    revised._reconsideration_trace = dict(attempts=1, stop='reviewed', input_sha256=request.input_sha256)
    return revised


def _run_pipeline_once(context, *, candidate_state_evaluation=True):
    """새 판단 규칙 없이 기존 네 Specialist를 연결하고 SDK 전송 직전 소유권을 재검사합니다."""
    if context._current_only:
        if (not current_only_request(context.current_utterance, context.reference_time)
                or any(getattr(context.state_context, domain) is not None for domain in ("body", "emotion", "cognitive"))
                or context.state_context.behaviors or context.places or context.objects or context._evidence_memories
                or any(getattr(context.relevant_constraints, name) for name in ("memories", "schedules", "relationships", "goals"))
                or any(getattr(context, "_" + domain + "_origin") is not None for domain in ("body", "emotion", "cognitive"))):
            raise PrivateModelAccessDenied
    if type(candidate_state_evaluation) is not bool:
        raise TypeError("candidate_state_evaluation은 bool이어야 합니다.")
    state_domains = ("body", "emotion", "cognitive")
    present = [domain for domain in state_domains if getattr(context.state_context, domain) is not None]
    product_mode = (candidate_state_evaluation and not context._current_only and bool(present)
        and not context.state_context.behaviors and not context.places and not context.objects and not context._evidence_memories
        and not any(getattr(context.relevant_constraints, name) for name in ("memories", "schedules", "relationships", "goals"))
        and all(getattr(context.state_context, domain).source_ref == domain + "_source" for domain in present))
    from agent.lv4.recommendation_context import contextual_person_question
    unresolved_reference = contextual_person_question(context.current_utterance) and not context.relevant_constraints.relationships
    adapter = None if unresolved_reference else OpenAIRecommendationAdapter()
    candidates, diagnostics, semantic_choices, future_choices = [], [], [], []
    place_choices = []
    object_choices = []
    place_suggestions = []
    joint_materials=[]
    readiness_questions=[]
    activity_questions=[]
    profile_inputs, profile_errors = [], []
    links = ()
    final_check = None
    access_denied = False
    inputs_complete = False
    state_supplied = False
    prepared_state = set()
    model_refs = ()

    def reasoner(request, evidence):
        """조회 세션이 닫힌 뒤 검사합니다. 계정 거부를 모델 장애 fallback으로 우회하지 않습니다."""
        nonlocal links, final_check, access_denied, inputs_complete, state_supplied, prepared_state, model_refs
        if unresolved_reference:
            return RecommendationDecision(recommendation=None, needs_user_input=True, input_question="어느 분에게 연락할지 말씀해 주실래요?",
                used_evidence_refs=['current'])
        from database import SessionLocal
        def read():
            from agent.lv4.state_specialist import AXES
            relationships = context.relevant_constraints.relationships
            if any(item._source_guard is None for item in relationships):
                raise PermissionError("relationship_source_guard_missing")
            if any(item._source_owner != context._evidence_owner for item in relationships):
                raise PermissionError("relationship_source_owner_changed")
            if any(item._source_projection_sha256 != sha256(item.model_dump_json().encode()).hexdigest() for item in relationships):
                raise PermissionError("relationship_projection_changed")
            for guard in {item._source_guard for item in relationships}:
                guard()
            for domain in ("body", "emotion", "cognitive"):
                observation = getattr(context.state_context, domain)
                origin = getattr(context, "_" + domain + "_origin")
                if observation is not None and observation.source_ref == domain + "_source":
                    if (origin is None or observation.observed_at is not None
                            or observation.recorded_at != origin.recorded_at
                            or tuple(getattr(observation, key) for key in (*AXES[domain], "confidence")) != origin.values
                            or (domain == "emotion" and observation.dominant_emotion is not None)):
                        raise PermissionError("state_origin_projection_changed")
            return read_evidence_links(session_factory=SessionLocal, user_id=context._evidence_owner,
                memories=context._evidence_memories, evidence=evidence,
                reference_time=max(context.reference_time, datetime.now(timezone.utc)), question=context.current_utterance,
                body_origin=context._body_origin, emotion_origin=context._emotion_origin,
                cognitive_origin=context._cognitive_origin,
                relationship_origins=tuple(item._source_origin for item in relationships),
                place_origins=tuple(item._source_origin for item in context.places),
                object_origins=tuple(item._origin for item in context.objects),
                schedule_origins=tuple(item._origin for item in context.relevant_constraints.schedules),
                goal_origins=tuple(item._origin for item in context.relevant_constraints.goals),
                object_memory_refs=tuple(f'memory_{i}' for i,item in enumerate(context.relevant_constraints.memories) if item.object_report_ref),
                relationship_memory_refs={f'memory_{i}':item.relationship_report_ref for i,item in enumerate(context.relevant_constraints.memories) if item.relationship_report_ref})
        try:
            prepared = read()
        except Exception:
            access_denied = True
            raise PrivateModelAccessDenied from None
        from agent.lv4.reconsideration import current_reconsideration, source_signature
        repair = current_reconsideration(context.current_utterance)
        if repair is not None and repair.task_plan_sha256 is not None:
            from agent.task_plan import current_task_plan
            active_plan = current_task_plan()
            if active_plan is None or active_plan.fingerprint() != repair.task_plan_sha256:
                access_denied = True
                raise PrivateModelAccessDenied
        if repair is not None and source_signature(prepared) != repair.source_snapshot_sha256:
            access_denied = True
            raise PrivateModelAccessDenied
        links = prepared
        state_refs = {"body_source": "body", "emotion_source": "emotion", "cognitive_source": "cognitive"}
        verified = {(link.domain, link.evidence_ref) for link in prepared if link.validity == "VERIFIED_SOURCE"}
        inputs_complete = all(
            (item.source_type == "utterance" and item.evidence_ref == "current")
            or (item.source_type in {"memory", "place", "relationship", "object", "schedule", "goal"} and (item.source_type, item.evidence_ref) in verified)
            or (item.source_type == "state" and (state_refs.get(item.evidence_ref), item.evidence_ref) in verified)
            for item in evidence)
        if request.state_opinion is not None:
            state_supplied = True
            prepared_state = {(item.evidence_ref, item.summary, item.observed_at) for item in evidence
                if item.source_type == "state" and item.evidence_ref in state_refs}
            # Aggregate conclusion/confidence can depend on inputs absent from reported used refs.
            state = context.state_context
            inputs_complete = inputs_complete and not state.behaviors
            supplied = {item.evidence_ref for item in evidence if item.source_type == "state"}
            inputs_complete = inputs_complete and all(getattr(state, domain) is None
                or (getattr(state, domain).source_ref == domain + "_source" and domain + "_source" in supplied)
                for domain in ("body", "emotion", "cognitive"))
        def unchanged():
            nonlocal access_denied
            try:
                if read() == prepared:
                    return
            except Exception:
                pass
            access_denied = True
            raise PrivateModelAccessDenied from None
        final_check = unchanged
        model_evidence = [item for item in evidence if item.source_type != "state"] if product_mode else evidence
        model_request = request.model_copy(update={"state_opinion": None}) if product_mode else request
        supplied_refs = {item.evidence_ref for item in model_evidence}
        with private_model_access_scope(unchanged):
            require_private_model_access()
            links = tuple(replace(link, usage="SUPPLIED_TO_ADAPTER" if link.evidence_ref in supplied_refs else "NOT_SUPPLIED") for link in prepared)
            result = adapter(model_request, model_evidence)
            unchanged()
        model_refs = tuple(result.used_evidence_refs)
        from agent.lv4.profile_reconsideration import candidate as profile_candidate, repairable
        selected_profile = profile_candidate(result)
        if selected_profile is not None:
            profile_inputs.append(selected_profile)
        def held_profile(error, errors=None):
            errors = tuple(errors or ((None, str(error)),))
            if selected_profile is None or not repairable(selected_profile[0], errors):
                raise error
            profile_errors.extend(errors)
            return RecommendationDecision(recommendation=None, needs_user_input=True,
                input_question='기존 행동 후보를 지지할 근거를 확인해볼까요?', used_evidence_refs=list(model_refs))
        if result.joint is not None:
            from agent.joint_judgment import compile_material,review_material,UnsupportedJointChoices
            from agent.activity_comparison import ReadinessRequired,READINESS_QUESTION
            selected_refs={'current',*(ref for choice in result.joint.choices for ref in choice.refs())}
            if set(model_refs)!=selected_refs or not selected_refs<=supplied_refs:raise PrivateModelAccessDenied
            try:material,rejected=compile_material(result.joint,context,model_evidence,prepared,used_refs=set(model_refs))
            except ReadinessRequired:
                readiness_questions.append(READINESS_QUESTION)
                result=RecommendationDecision(recommendation=None,used_evidence_refs=list(model_refs),needs_user_input=True,input_question=READINESS_QUESTION)
            except UnsupportedJointChoices as error:
                result = held_profile(error, error.rejected)
            else:
                joint_materials.append((material,rejected))
                exclusions=tuple(f'{index}:'+ (reason if reason.startswith(('joint_','activity_')) else 'unsupported_candidate')
                    for index,reason in rejected)
                result=result.model_copy(update={'recommendation':material.arguments(),'joint':material.plan,'candidate_exclusions':exclusions,
                    'candidate_reviews':tuple(review_material(material))})
        if result.future_work is not None:
            future_choices.append(result.future_work)
        if result.activity_question is not None:
            if model_refs!=('current',):raise PrivateModelAccessDenied
            activity_questions.append(result.activity_question.render(context.current_utterance))
        if result.place_question is not None:
            choice = result.place_question
            if (set(model_refs) != {'current', *choice.refs()}
                    or any(not any(link.domain == 'place' and link.evidence_ref == ref
                        and link.validity == 'VERIFIED_SOURCE' for link in prepared) for ref in choice.refs())
                    or any(e.source_type not in {'utterance','place'} for e in evidence)):
                raise PrivateModelAccessDenied
            try:
                reply = choice.render(context.current_utterance,{e.evidence_ref:e.summary for e in evidence})
            except ValueError as error:
                result = held_profile(error)
            else:
                place_choices.append((choice,reply))
        if result.object_question is not None:
            choice=result.object_question
            if (set(model_refs)!={'current',*choice.refs()} or any(e.source_type not in {'utterance','object'} for e in evidence)
                    or not any(link.domain=='object' and link.evidence_ref==choice.object_ref and link.validity=='VERIFIED_SOURCE' for link in prepared)):
                raise PrivateModelAccessDenied
            try:
                reply=choice.render(context.current_utterance,{e.evidence_ref:e.summary for e in evidence},
                    {f'object_{i}':item.label for i,item in enumerate(context.objects)})
            except ValueError as error:
                result = held_profile(error)
            else:
                object_choices.append((choice,reply))
        if result.place_suggestion is not None:
            from agent.place_suggestion import select_material
            from agent.chat_recommendation_binding import SourceBinding,digest as source_digest
            choice=result.place_suggestion
            if (set(model_refs)!={'current',*choice.refs()} or any(e.source_type not in {'utterance','place'} for e in evidence)
                    or any(not any(link.domain=='place' and link.evidence_ref==ref and link.validity=='VERIFIED_SOURCE'
                        for link in prepared) for ref in choice.refs())):
                raise PrivateModelAccessDenied
            try:
                material=select_material(choice,context.current_utterance,
                    {e.evidence_ref:e.summary for e in evidence if e.source_type=='place'},
                    {f'place_{i}':item._source_origin for i,item in enumerate(context.places)},
                    {link.evidence_ref:SourceBinding(domain='place',evidence_ref=link.evidence_ref,owner_id=link.owner_id,
                        record_id=link.record_id,message_ids=link.message_ids,snapshot_sha256=source_digest(link.snapshot),
                        usage='MODEL_REPORTED_USED').model_dump(mode='json') for link in prepared
                        if link.domain=='place' and link.evidence_ref in choice.refs()})
            except ValueError as error:
                result = held_profile(error)
            else:
                place_suggestions.append(material)
        if result.semantic_profile is not None:
            from agent.lv4.relationship_advice import SEMANTIC_VERSION
            if result.semantic_profile != SEMANTIC_VERSION or any(
                    not any(link.domain == 'relationship' and link.evidence_ref == choice.target_ref
                        and link.validity == 'VERIFIED_SOURCE' for link in prepared)
                    for choice in result.semantic_candidates):
                raise PrivateModelAccessDenied
            semantic_choices.extend(result.semantic_candidates)
        links = tuple(replace(link, usage="MODEL_REPORTED_USED" if link.evidence_ref in result.used_evidence_refs
            else "SUPPLIED_TO_ADAPTER" if link.evidence_ref in supplied_refs else "NOT_SUPPLIED") for link in prepared)
        candidates.append(material.arguments() if result.place_suggestion is not None else result.recommendation)
        return result

    from agent.lv4.object_context import question_scope
    from agent.lv4.reconsideration import current_reconsideration
    retry = current_reconsideration(context.current_utterance)
    state_reuse = (retry.state_input_sha256, retry.state_opinion) if retry is not None and retry.state_opinion is not None else None
    from agent.joint_judgment import compiled_review_scope
    with question_scope(context.objects),compiled_review_scope():
        result = Lv4CollaborationPipeline(
            state_agent=StateSpecialist(), recommendation_agent=RecommendationSpecialist(reasoner, product_state_evaluation=product_mode),
            critic_agent=CriticSpecialist(), arbitrator_agent=ArbitratorSpecialist(),
        ).run(context, failure_observer=diagnostics.append, prepared_state=state_reuse)
    if access_denied:
        raise PrivateModelAccessDenied
    if final_check is not None:
        final_check()
    if state_supplied:
        inputs_complete = inputs_complete and result.state_opinion is not None and all(
            item.source_type == "state" and (item.evidence_ref, item.summary, item.observed_at) in prepared_state
            for item in result.state_opinion.evidence)
    product_refs = ()
    opinion = result.recommendation_opinion
    if product_mode and opinion is not None and opinion.result_status == "OK":
        trace = json.loads("".join(item.summary for item in opinion.risks if item.code == "contextual_selection"))
        product_refs = tuple(trace["product_state_refs"])
        expected = {item[0] for item in prepared_state}
        if (len(product_refs) != len(set(product_refs)) or set(product_refs) != expected
                or trace["model_evidence_refs"] != list(model_refs)
                or set(product_refs) & set(model_refs)):
            raise PrivateModelAccessDenied
        links = tuple(replace(link, usage="PRODUCT_USED") if link.evidence_ref in product_refs else link for link in links)
    result._evidence_read_links = links
    relation_refs = [link.evidence_ref for link in links if link.domain == 'relationship']
    relationship_provenance = None
    if relation_refs and opinion is not None and opinion.result_status == 'OK':
        relationship_provenance = dict(version='relationship-h1-v1',supplied_refs=relation_refs,
            model_refs=[ref for ref in model_refs if ref in relation_refs],product_refs=relation_refs)
        links = tuple(replace(link,usage='MODEL_REPORTED_USED' if link.evidence_ref in model_refs else 'PRODUCT_USED')
            if link.domain=='relationship' else link for link in links)
        from agent.lv4.relationship_source import validate_relationship_provenance
        validate_relationship_provenance(links,{'relationship_provenance':relationship_provenance})
        # These are server review dependencies, never additions to model_evidence_refs.
        supplied = {item.evidence_ref:item for item in prepare_relationship_evidence(context)}
        used = list(opinion.evidence)
        used.extend(supplied[ref] for ref in relation_refs if not any(e.evidence_ref==ref for e in used))
        if len(used)>16:raise PrivateModelAccessDenied
        result = result.model_copy(update={'recommendation_opinion':opinion.model_copy(update={'evidence':used})})
    result._relationship_provenance = relationship_provenance
    if place_suggestions and opinion is not None and opinion.result_status=='OK':
        from agent.lv4.recommendation_specialist import prepare_evidence
        from agent.lv4.recommendation_context import RecommendationContext
        supplied=prepare_evidence(RecommendationContext(current_utterance=context.current_utterance,
            reference_time=context.reference_time,places=context.places))
        used=list(opinion.evidence)
        used.extend(e for e in supplied if e.source_type=='place' and not any(x.evidence_ref==e.evidence_ref for x in used))
        # Conflict/absence review dependencies, not invented MODEL_REPORTED_USED references.
        opinion=opinion.model_copy(update={'evidence':used})
        result=result.model_copy(update={'recommendation_opinion':opinion})
    result._evidence_read_links = links
    result._evidence_inputs_complete = inputs_complete
    result._recommendation_candidate = candidates[-1] if candidates else None
    result._failure_diagnostic = diagnostics[-1] if diagnostics else None
    result._model_evidence_refs = model_refs
    result._product_state_refs = product_refs
    result._reviewed_selection_reason = _reviewed_selection_reason(result, context.current_utterance)
    result._arbitration_reason = _arbitration_reason(result, context.current_utterance)
    result._relationship_option_explanation = _relationship_option_explanation(result, context.current_utterance)
    result._relationship_inputs = bool(context.relevant_constraints.relationships)
    result._relationship_final_check = final_check if result._relationship_inputs else None
    result._relationship_h1_explanation = None
    if (os.getenv('NOIE_RELATIONSHIP_SEALED_EXPLANATION_ENABLED','').strip().lower() in {'1','true','yes','on'}
            and relationship_provenance is not None and _evidence_complete(result,result)
            and result.critic_opinion is not None and not result.critic_opinion.risks
            and result.arbitrator_opinion is not None and result.arbitrator_opinion.result_status=='OK'
            and any(meaning.facet=='importance' and meaning.value=='affirmed' and meaning.status=='reported'
                and meaning.time_scope=='current' for item in context.relevant_constraints.relationships for meaning in item.personal_meanings)):
        # Attributed report only; /chat must still stage and atomically commit this exact reply.
        result._relationship_h1_explanation = (_decision_fingerprint(result,context.current_utterance),
            '이전에 이 상대를 소중하게 여긴다고 직접 말한 보고를 참고했어요. 현재의 친밀함이나 상대 마음을 확정한 뜻은 아니에요.')
    # Keep server authority in-process; the persisted audit is covered by the existing receipt hash.
    expected_review = _decision_fingerprint(result, context.current_utterance)
    def joint_check(checked):
        if not joint_materials:return None
        material,_=joint_materials[-1];args=material.arguments()
        if (_decision_fingerprint(checked,context.current_utterance)!=expected_review or final_check is None
                or result._relationship_inputs or not _evidence_complete(result,checked)
                or checked.critic_opinion is None or checked.critic_opinion.result_status!='OK' or checked.critic_opinion.risks
                or checked.arbitrator_opinion is None or checked.arbitrator_opinion.result_status!='OK'
                or [a.summary.removeprefix('선택 후보: ') for a in checked.arbitrator_opinion.suggested_actions]
                    !=[s for s in (args.primary_action,args.alternative_action) if s]):raise PrivateModelAccessDenied
        final_check();return material
    result._joint_check=joint_check
    def readiness_check(checked):
        if not readiness_questions:return None
        reply=readiness_questions[-1]
        if (_decision_fingerprint(checked,context.current_utterance)!=expected_review or final_check is None
                or result._relationship_inputs or not _evidence_complete(result,checked)
                or checked.recommendation_opinion is None or checked.recommendation_opinion.result_status!='NEEDS_INPUT'
                or checked.recommendation_opinion.conclusion!=reply or checked.critic_opinion is None
                or any(r.code!='upstream_needs_input' for r in checked.critic_opinion.risks)
                or checked.arbitrator_opinion is None or checked.arbitrator_opinion.result_status!='NEEDS_INPUT'
                or checked.arbitrator_opinion.conclusion!=reply or checked.arbitrator_opinion.suggested_actions):
            raise PrivateModelAccessDenied
        final_check();return reply
    result._readiness_check=readiness_check
    def activity_question_check(checked):
        if not activity_questions:return None
        reply=activity_questions[-1]
        if (_decision_fingerprint(checked,context.current_utterance)!=expected_review or final_check is None
                or not _evidence_complete(result,checked) or result._relationship_inputs
                or checked.recommendation_opinion is None or checked.recommendation_opinion.conclusion!=reply
                or checked.recommendation_opinion.result_status!='NEEDS_INPUT' or checked.critic_opinion is None
                or any(r.code!='upstream_needs_input' for r in checked.critic_opinion.risks)
                or checked.arbitrator_opinion is None or checked.arbitrator_opinion.result_status!='NEEDS_INPUT'
                or checked.arbitrator_opinion.conclusion!=reply or checked.arbitrator_opinion.suggested_actions):raise PrivateModelAccessDenied
        final_check();return reply
    result._activity_question_check=activity_question_check
    def future_check(checked):
        if not future_choices:
            return None
        choice = future_choices[-1]
        if (_decision_fingerprint(checked, context.current_utterance) != expected_review
                or final_check is None or model_refs != ("current",)
                or result._relationship_inputs or not _evidence_complete(result, checked)
                or checked.critic_opinion is None or checked.critic_opinion.result_status != "OK"
                or checked.critic_opinion.risks or checked.recommendation_opinion is None
                or checked.recommendation_opinion.result_status != "OK"
                or result._recommendation_candidate != choice.arguments()
                or [a.summary for a in checked.recommendation_opinion.suggested_actions] != [choice.arguments().primary_action]
                or checked.arbitrator_opinion is None or checked.arbitrator_opinion.result_status != "OK"
                or checked.arbitrator_opinion.needs_user_input
                or [a.summary.removeprefix("선택 후보: ") for a in checked.arbitrator_opinion.suggested_actions]
                    != [choice.arguments().primary_action]):
            raise PrivateModelAccessDenied
        final_check()
        return choice
    result._future_work_check = future_check
    def place_question_check(checked):
        if not place_choices:
            return None
        choice, reply = place_choices[-1]
        if (_decision_fingerprint(checked,context.current_utterance) != expected_review
                or final_check is None or result._relationship_inputs
                or not _evidence_complete(result,checked)
                or checked.recommendation_opinion.result_status != 'NEEDS_INPUT'
                or checked.arbitrator_opinion.result_status != 'NEEDS_INPUT'
                or checked.arbitrator_opinion.suggested_actions
                or checked.arbitrator_opinion.conclusion != reply):
            raise PrivateModelAccessDenied
        final_check()
        from agent.place_question_binding import make_receipt
        return reply, make_receipt(choice,links,context.current_utterance,reply)
    result._place_question_check = place_question_check
    def object_question_check(checked):
        if not object_choices:return None
        choice,reply=object_choices[-1]
        if (_decision_fingerprint(checked,context.current_utterance)!=expected_review or final_check is None
                or not _evidence_complete(result,checked) or result._relationship_inputs
                or checked.recommendation_opinion.result_status!='NEEDS_INPUT'
                or checked.arbitrator_opinion.result_status!='NEEDS_INPUT' or checked.arbitrator_opinion.conclusion!=reply
                or checked.recommendation_opinion.conclusion!=reply or checked.arbitrator_opinion.suggested_actions
                or checked.critic_opinion is None or any(r.code!='upstream_needs_input' for r in checked.critic_opinion.risks)):
            raise PrivateModelAccessDenied
        final_check()
        from agent.object_question_binding import make_receipt
        return reply,make_receipt(choice,links,context.current_utterance,reply)
    result._object_question_check=object_question_check
    def place_suggestion_check(checked):
        if not place_suggestions:return None
        material=place_suggestions[-1];args=material.arguments()
        if (_decision_fingerprint(checked,context.current_utterance)!=expected_review or final_check is None
                or result._relationship_inputs or not _evidence_complete(result,checked)
                or checked.critic_opinion is None or checked.critic_opinion.result_status!='OK' or checked.critic_opinion.risks
                or checked.recommendation_opinion is None or checked.recommendation_opinion.result_status!='OK'
                or checked.arbitrator_opinion is None or checked.arbitrator_opinion.result_status!='OK'
                or checked.arbitrator_opinion.needs_user_input or result._recommendation_candidate!=args
                or [a.summary for a in checked.recommendation_opinion.suggested_actions]!=[args.primary_action]
                or [a.summary.removeprefix('선택 후보: ') for a in checked.arbitrator_opinion.suggested_actions]!=[args.primary_action]):
            raise PrivateModelAccessDenied
        final_check()
        return material
    result._place_suggestion_check=place_suggestion_check
    originals = {choice.candidate_id: choice for choice in semantic_choices}
    def contract_check(checked):
        if _decision_fingerprint(checked, context.current_utterance) != expected_review:
            raise PrivateModelAccessDenied
        if not originals or checked.recommendation_opinion.result_status != 'OK':
            return None
        from agent.lv4.relationship_advice import semantic_review, SEMANTIC_VERSION
        try:
            selected = semantic_review(checked.recommendation_opinion, context.current_utterance, set(relation_refs))
            final = checked.arbitrator_opinion
            if selected is None or any(originals.get(choice.candidate_id) != choice for choice in selected):
                raise ValueError('semantic_selection_changed')
            if final is None or final.result_status != 'OK' or final.needs_user_input:
                return None
            if (checked.critic_opinion is None or checked.critic_opinion.result_status != 'OK'
                    or checked.critic_opinion.risks or not _evidence_complete(result, checked)
                    or [a.summary.removeprefix('선택 후보: ') for a in final.suggested_actions]
                        != [choice.render(context.current_utterance) for choice in selected]):
                raise ValueError('semantic_review_incomplete')
            audit = []
            for choice in selected:
                source = next(link for link in links if link.domain == 'relationship' and link.evidence_ref == choice.target_ref)
                payload = {'candidate_id':choice.identity(context.current_utterance), 'source':asdict(source)}
                fingerprint = sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,default=str,separators=(',', ':')).encode()).hexdigest()
                audit.append(dict(candidate_id=payload['candidate_id'], fingerprint=fingerprint, target_ref=choice.target_ref))
            return selected, {'version':SEMANTIC_VERSION, 'choices':audit}
        except (ValueError, KeyError, TypeError, StopIteration):
            raise PrivateModelAccessDenied from None
    result._relationship_contract_check = contract_check if result._relationship_inputs else None
    # 현재 소유자 원문에서 읽은 수행 보고만 전달합니다. 모델이 선언한 완료 상태는 권한이 아닙니다.
    message_id = getattr(context, "_behavior_message_id", None)
    reports = tuple(item for item in getattr(context, '_behavior_report_observations', context.state_context.behaviors)
        if item.status == "performed" and isinstance(message_id, UUID)
        and item.evidence.evidence_ref == str(message_id)
        and item.evidence.source_type == "utterance" and item.evidence.interpretation
        and item.evidence.summary in context.current_utterance)
    result._behavior_report_binding = (expected_review, tuple(item.action for item in reports))
    from agent.behavior_specialist import scoped_report
    result._behavior_scoped_reports = tuple(scope for item in reports
        if (scope := scoped_report(item.evidence.summary)) is not None and scope.action == item.action)
    from agent.lv4.profile_reconsideration import attach
    attach(result, context, profile_inputs[-1] if profile_inputs else None, profile_errors)
    return result


def prepare_relationship_evidence(context):
    from agent.lv4.recommendation_context import relationship_evidence_summary
    from agent.lv4.schemas import OpinionEvidence
    return [OpinionEvidence(source_type='relationship',evidence_ref=f'relationship_{index}',
        summary=relationship_evidence_summary(item),observed_at=item.observed_at,interpretation=True,relevance=item.relevance)
        for index,item in enumerate(context.relevant_constraints.relationships)]


@dataclass(frozen=True)
class Lv4ProductionDecision:
    status: str
    reply: str | None = None
    recommendation: RecommendationArguments | None = None
    fallback_approved: bool = False
    confidence: float | None = None
    risk_codes: tuple[str, ...] = ()
    evidence_links: tuple = field(default=(), repr=False, compare=False)
    evidence_complete: bool = False
    product_state_refs: tuple[str, ...] = field(default=(), repr=False)
    model_evidence_refs: tuple[str, ...] = field(default=(), repr=False)
    relationship_provenance: dict | None = field(default=None,repr=False)
    semantic_selection: dict | None = field(default=None,repr=False)
    future_work: dict | None = field(default=None, repr=False)
    place_question: dict | None = field(default=None, repr=False)
    object_question: dict | None = field(default=None, repr=False)
    place_suggestion: dict | None = field(default=None, repr=False)
    joint_judgment: dict | None = field(default=None,repr=False)
    current_utterance_judgment: dict | None = field(default=None,repr=False)

    def audit(self):
        value = dict(status=self.status, source="lv4", confidence=self.confidence,
            risk_codes=list(self.risk_codes), confidence_basis="arbitrator")
        if self.product_state_refs:
            value.update(provenance_profile="candidate-then-state-v1", product_state_refs=list(self.product_state_refs),
                model_evidence_refs=list(self.model_evidence_refs))
        if self.relationship_provenance is not None:
            value['relationship_provenance'] = self.relationship_provenance
        if self.semantic_selection is not None:
            value['semantic_selection'] = self.semantic_selection
        if self.future_work is not None:
            value['future_work'] = self.future_work
        if self.place_question is not None:
            value['place_question'] = self.place_question
        if self.object_question is not None:
            value['object_question'] = self.object_question
        if self.place_suggestion is not None:
            value['place_suggestion']=self.place_suggestion
        if self.joint_judgment is not None:value['joint_judgment']=self.joint_judgment
        if self.current_utterance_judgment is not None:value['current_utterance_judgment']=self.current_utterance_judgment
        if self.evidence_complete and any(link.domain=='goal' and link.validity=='VERIFIED_SOURCE'
                and link.evidence_ref=='goal_0' for link in self.evidence_links):
            value['reported_goal']={'version':'declared-goal-context-v1','reference':'goal_0'}
        return value


def deferred_lv4_decision(status="VALIDATION_REJECTED"):
    return Lv4ProductionDecision(status, "추천의 근거와 형식을 확인하지 못해 이번 제안은 보류할게.")


_EXECUTION_CLAIM = re.compile(
    r"(?:실행|저장|반영|처리|완료)\s*(?:을|를|가|이)?\s*(?:완료\s*)?"
    r"(?:해\s*드렸|해\s*뒀|했|됐|되었|하였)(?:어요|습니다|어|다|죠|음|[.!])(?![가-힣A-Za-z])"
    r"|\b(?:I|we|NOIE)\s+(?:have\s+)?(?:successfully\s+)?(?:executed|saved|completed|applied)\b",
    re.IGNORECASE,
)


def _claims_execution(text):
    # This projection has suggestion authority only, not an execution Receipt.
    # Reject explicit completion assertions; this is not a general language verifier.
    return bool(_EXECUTION_CLAIM.search(text))


def _behavior_suggest_operation(text):
    """행동 사실 해석과 제안 표시를 분리하며, 기존 짧은 형식도 호환합니다."""
    from agent.behavior_proposal import short_behavior_proposal
    return short_behavior_proposal(text) or _future_suggest_operation(' '.join(text.split()))


def _proposal_claim_text(text):
    # 명시적 목적격 inline code는 실행/완료 근거가 아닌 인자입니다. 원래 표시 문구는 바꾸지 않습니다.
    return re.sub(r"`[^`\r\n]+`(?=(?:을|를))", "제안인자", text)


def _future_suggest_operation(text):
    """안전 모드: 사실 전제를 검증할 수 없는 일반 자유문장은 자동 공개하지 않습니다."""
    return False


def _owned_report_reply(result, checked, text):
    """사용자 보고의 대상만 귀속해 안내합니다. Suggest 저장/활동 실행 완료를 만들지 않습니다."""
    from agent.behavior_schemas import BehaviorContext
    from agent.behavior_specialist import BehaviorSpecialist, scoped_report
    proof = getattr(result, "_behavior_report_binding", None)
    opinion = checked.arbitrator_opinion
    if (proof is None or not proof[1]
            or opinion.result_status != "OK" or opinion.needs_user_input or not opinion.suggested_actions):
        return None
    actions, scoped_replies = [], []
    for choice in opinion.suggested_actions:
        if (choice.type, choice.intent, choice.mode) != ("recommendation", "suggest_recommendation", "suggest"):
            return None
        claim = choice.summary.removeprefix("선택 후보: ")
        scope = scoped_report(claim, attributed=True) or scoped_report(claim)
        if scope is not None:
            source = next((item for item in getattr(result, '_behavior_scoped_reports', ()) if item.key == scope.key), None)
            if source is None:
                return None
            scoped_replies.append(f"'{source.summary}'라고 말씀하신 수행 범위를 확인했어요.")
            continue
        # 기존 귀속 표현의 인용 종결만 벗깁니다. 아래 분석/현재 소유 보고 결속은 그대로 적용합니다.
        statement, quote, attribution = claim.strip().rstrip('.!?').rpartition('고 ')
        if quote and statement.endswith('다') and attribution in {'보고하셨어요', '말씀하셨어요'}:
            claim = statement
        report = BehaviorSpecialist().analyze(BehaviorContext(current_utterance=claim))
        if not report.behaviors or any(item.status != "performed" or item.action not in proof[1] for item in report.behaviors):
            return None
        # 지원하지 않는 복합 수량 후보를 기존 행동명 전용 응답으로 우회하지 않습니다.
        if any(scoped_report(item.evidence.summary) is not None for item in report.behaviors):
            return None
        remaining = claim
        for item in report.behaviors:
            index = remaining.find(item.evidence.summary)
            if index < 0 or remaining[:index].strip(" .!?;\n"):
                return None
            remaining = remaining[index + len(item.evidence.summary):]
        if remaining.strip(" .!?;\n"):
            return None
        actions.extend(item.action for item in report.behaviors)
    if proof[0] != _decision_fingerprint(checked, text):
        return None
    return " ".join(dict.fromkeys([f"{action}했다고 말씀하신 보고를 확인했어요." for action in actions] + scoped_replies))


def _suggest_reason_supported(reason, *, goal_bound=False):
    """기존 서버 설명의 고정 필드만 읽습니다. 자연어 완료 여부를 분류하지 않습니다."""
    from agent.lv4.arbitration import PUBLIC_REASONS
    if reason in PUBLIC_REASONS.values():
        return True
    if reason == "기존 제안을 선택 후보로 정리했습니다. 최종 선택은 사용자에게 있습니다.":
        return True
    fixed = {
        "현재 개발 목표에 연결된 기존 후보입니다", "현재 공부 목표에 연결된 기존 후보입니다",
        "현재 과제 목표에 연결된 기존 후보입니다", "과거 선호보다 이번에 명시한 선택을 우선했습니다",
        "현재 사용이 허용된 선호 근거만 참고했습니다",
    }
    if goal_bound:
        fixed.update(f'이전에 직접 보고한 {label} 목표를 참고하되 현재 의사를 우선했습니다' for label in ('개발','공부','과제'))
    for sentence in reason.removesuffix(".").split(". "):
        if sentence in fixed or re.fullmatch(r"확인된 [0-9]+(?:\.[0-9]+)?분 시간 범위 안에 드는 후보를 골랐습니다", sentence):
            continue
        loads = sentence.removeprefix("전달된 상태 근거의 ").removesuffix("을 함께 고려했습니다")
        if (sentence == "전달된 상태 근거의 " + loads + "을 함께 고려했습니다"
                and set(loads.split("·")) <= {"신체 부담", "인지 부담", "집중 관련 제약", "정서 부담"}):
            continue
        return False
    return bool(reason)


def validate_suggest_arguments(arguments, *, relationship_bound=False, decision=None):
    """게시와 추천 조회에 같은 공개 본문 정책을 적용합니다. 추가 DB 조회는 없습니다."""
    args = RecommendationArguments.model_validate(arguments)
    from agent import task_response
    if task_response.marked(decision):
        task_response.require_arguments(args,decision)
        return args
    from agent import joint_judgment
    if joint_judgment.marked(decision):joint_judgment.require_arguments(args,decision);return args
    from agent import thing_suggestion
    if thing_suggestion.marked(decision):
        thing_suggestion.require_arguments(args,decision);return args
    from agent import place_suggestion
    if place_suggestion.marked(decision):
        place_suggestion.require_arguments(args,decision)
        return args
    from agent import future_work_suggest
    if future_work_suggest.marked(decision):
        future_work_suggest.require_arguments(args, decision)
        return args
    if relationship_bound:
        return args
    operations = [args.primary_action] + ([args.alternative_action] if args.alternative_action else [])
    goal_bound=isinstance(decision,dict) and decision.get('reported_goal')=={'version':'declared-goal-context-v1','reference':'goal_0'}
    if not all(_behavior_suggest_operation(value) for value in operations) or not _suggest_reason_supported(args.rationale,goal_bound=goal_bound):
        raise ValueError("suggest_reply_authority_unavailable")
    return args


def validate_suggest_reply(reply, arguments, source, *, relationship_bound=False, decision=None):
    """현재 Receipt를 재사용하되 추천 저장을 활동 완료의 권한으로 확대하지 않습니다."""
    args = validate_suggest_arguments(arguments, relationship_bound=relationship_bound, decision=decision)
    from agent import task_response
    if task_response.marked(decision):
        if source!='lv4':raise ValueError('task_response_origin_changed')
        task_response.require_arguments(args,decision,reply)
        return
    from agent import joint_judgment
    if joint_judgment.marked(decision):
        if source!='lv4' or reply!=joint_judgment.require_arguments(args,decision).reply():raise ValueError('joint_reply_changed')
        return
    from agent import thing_suggestion
    if thing_suggestion.marked(decision):
        if source!='object' or reply!=thing_suggestion.require_arguments(args,decision)['reply']:raise ValueError('thing_suggestion_reply_changed')
        return
    from agent import place_suggestion
    if place_suggestion.marked(decision):
        if source!='lv4' or reply!=place_suggestion.require_arguments(args,decision).reply():
            raise ValueError('place_suggestion_reply_changed')
        return
    from agent import future_work_suggest
    if future_work_suggest.marked(decision):
        choice = future_work_suggest.require_arguments(args, decision)
        if source != "lv4" or reply != choice.reply():
            raise ValueError("future_work_reply_invalid")
        return
    if relationship_bound:
        # 관계 후보는 기존 독립적인 구조화/출처 검증을 그대로 사용합니다.
        return
    operations = [args.primary_action] + ([args.alternative_action] if args.alternative_action else [])
    if source != "lv4" and not (source == "lv3" and isinstance(decision, dict)
            and decision.get("lv4_status") == "TECHNICAL_FAILURE"):
        # 이전 origin도 본문 공개 권한은 검사하되 응답 envelope를 소급 변환하지 않습니다.
        return
    if source == "lv4":
        expected = "\n".join([args.rationale, *("- 선택 후보: " + value for value in operations)])
    elif source == "lv3":
        expected = "\n".join([*operations, args.rationale])
    else:
        raise ValueError("suggest_reply_authority_unavailable")
    if reply != expected:
        raise ValueError("suggest_reply_authority_unavailable")


def _evidence_complete(result, checked):
    links = tuple(getattr(result, "evidence_read_links", ()))
    evidence = checked.recommendation_opinion.evidence
    relationship_provenance = getattr(result,'_relationship_provenance',None)
    if relationship_provenance is not None:
        from agent.lv4.relationship_source import validate_relationship_provenance
        try:validate_relationship_provenance(links,{'relationship_provenance':relationship_provenance})
        except ValueError:return False
    from agent.joint_judgment import reviewed_opinion
    if relationship_provenance is not None or reviewed_opinion(checked.recommendation_opinion):
        candidate = getattr(result,'_recommendation_candidate',None)
        if candidate is None:return False
        review_chunks = {f'recommendation_rationale_{i//500}':candidate.rationale[i:i+500] for i in range(0,len(candidate.rationale),500)}
        evidence = [e for e in evidence if not (e.source_type=='opinion' and review_chunks.get(e.evidence_ref)==e.summary)]
    state_refs = {link.evidence_ref for link in links if link.domain in {"body", "emotion", "cognitive"} and link.validity == "VERIFIED_SOURCE"}
    complete = getattr(result, "_evidence_inputs_complete", False) and all(item.source_type in {"utterance", "memory", "place", "relationship", "object", "schedule", "goal"}
        or (item.source_type == "state" and item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"} and item.evidence_ref in state_refs)
        for item in evidence)
    complete = complete and all(link.validity == "VERIFIED_SOURCE" for link in links)
    products = set(getattr(result, "_product_state_refs", ()))
    if products:
        complete = complete and products == {link.evidence_ref for link in links if link.usage == "PRODUCT_USED"}
        complete = complete and not products.intersection(getattr(result, "_model_evidence_refs", ()))
    return complete and len(links) == sum(item.source_type in {"memory", "place", "relationship", "object", "schedule", "goal"}
        or (item.source_type == "state" and item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"}) for item in evidence)


def _decision_fingerprint(result, text):
    payload = {"text": text, "result": result.model_dump(mode="json")}
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _reviewed_selection_reason(result, text):
    """Render only reviewed selection constraints; never publish arbitrary model rationale or Memory."""
    rec, critic, final = result.recommendation_opinion, result.critic_opinion, result.arbitrator_opinion
    if (result.pipeline_status != "COMPLETED" or rec is None or critic is None or final is None
            or any(o.result_status != "OK" or o.needs_user_input for o in (rec, critic, final))
            or critic.risks or not isinstance(result._recommendation_candidate, RecommendationArguments)
            or not _evidence_complete(result, result)):
        return None
    selected = [a.summary.removeprefix("선택 후보: ") for a in final.suggested_actions]
    if selected != [a.summary for a in rec.suggested_actions] or not selected:
        return None
    if any(a.mode != "suggest" for a in final.suggested_actions):
        return None
    try:
        trace = json.loads("".join(r.summary for r in rec.risks if r.code == "contextual_selection"))
        refs = set(trace["preference_refs"]) | set(trace["constraint_refs"]) | set(trace.get('goal_refs',[]))
        if not refs <= {e.evidence_ref for e in rec.evidence}:
            return None
        parts = []
        budget = trace["budget_seconds"]
        if type(budget) is int and budget >= 0 and all(0 < planned_duration_seconds(a) <= budget for a in selected):
            available=f'{budget//60}분' if budget>=60 else f'{budget}초'
            parts.append(f"확인된 {available} 시간 범위 안에 드는 후보를 골랐습니다.")
        goal = {"development": "개발", "study": "공부", "assignment": "과제"}.get(trace["goal"])
        if goal:
            parts.append(f"이전에 직접 보고한 {goal} 목표를 참고하되 현재 의사를 우선했습니다." if trace.get('goal_refs')
                else f"현재 {goal} 목표에 연결된 기존 후보입니다.")
        labels = {"body_load": "신체 부담", "cognitive_load": "인지 부담", "low_focus": "집중 관련 제약", "emotional_load": "정서 부담"}
        loads = [labels[key] for key in trace["state"] if key in labels]
        if loads:
            parts.append("전달된 상태 근거의 " + "·".join(loads) + "을 함께 고려했습니다.")
        if "current_over_history" in trace["conflicts"]:
            parts.append("과거 선호보다 이번에 명시한 선택을 우선했습니다.")
        elif trace["preference_refs"]:
            parts.append("현재 사용이 허용된 선호 근거만 참고했습니다.")
        reason = " ".join(parts)
        if reason and len(reason) <= 500:
            return _decision_fingerprint(result, text), reason
    except (ValueError, TypeError, KeyError):
        pass
    return None


def _arbitration_reason(result, text):
    """Only an exact in-process review can authorize a controlled decision explanation."""
    from agent.lv4.arbitration import resolve, selected_actions, public_reason
    from agent.lv4.arbitrator_context import ArbitratorContext
    rec, critic, final = result.recommendation_opinion, result.critic_opinion, result.arbitrator_opinion
    if (result.pipeline_status != 'COMPLETED' or any(o is None for o in (rec, critic, final))
            or final.result_status != 'OK' or final.resolution is None or not _evidence_complete(result, result)):
        return None
    resolution = resolve(ArbitratorContext(current_utterance=text, recommendation_opinion=rec,
        critic_opinion=critic, state_opinion=result.state_opinion))
    # Partial-state conditions are already carried by the exact State opinion.
    if resolution != final.resolution:
        return None
    originals = selected_actions(rec, resolution)
    if ([a.summary.removeprefix('선택 후보: ') for a in final.suggested_actions] != [a.summary for a in originals]
            or not originals or any((a.type, a.intent, a.mode) != ('recommendation', 'suggest_recommendation', 'suggest')
                for a in final.suggested_actions)):
        return None
    return _decision_fingerprint(result, text), public_reason(resolution)


def _relationship_option_explanation(result, text):
    """A fixed description of reviewed Suggest operations, not an unsealed historical rationale."""
    from agent.lv4.recommendation_context import relationship_choice
    from agent.lv4.relationship_advice import option_explanation
    rec, critic, final = result.recommendation_opinion, result.critic_opinion, result.arbitrator_opinion
    if (not relationship_choice(text) or result.pipeline_status != "COMPLETED"
            or any(o is None or o.result_status != "OK" or o.needs_user_input for o in (rec, critic, final))
            or critic.risks):
        return None
    selected = [a.summary.removeprefix("선택 후보: ") for a in final.suggested_actions]
    if (selected != [a.summary for a in rec.suggested_actions] or not 1 <= len(selected) <= 2
            or any((a.type, a.intent, a.mode) != ("recommendation", "suggest_recommendation", "suggest") for a in final.suggested_actions)):
        return None
    explanation = option_explanation(selected)
    return (_decision_fingerprint(result, text), explanation) if explanation else None


def _safe_lv3_fallback(context, candidate):
    if context is None or not isinstance(candidate, RecommendationArguments):
        return False
    if context.relevant_constraints.relationships:
        # main renders the original Lv3 rationale; an unsealed relationship cannot authorize it.
        return False
    try:
        candidate = RecommendationArguments.model_validate(candidate.model_dump())
        # Lv3 재시도도 자유 텍스트를 완료 근거로 채택하는 우회 경로가 될 수 없습니다.
        if not all(_behavior_suggest_operation(value) for value in
                (candidate.primary_action, *([candidate.alternative_action] if candidate.alternative_action else []))):
            return False
        if any(_claims_execution(_proposal_claim_text(value)) for value in
                (candidate.primary_action, candidate.alternative_action or "", candidate.rationale)):
            return False
        if _asserts_outcome_guarantee(_recommendation_assertions(candidate.rationale, context.current_utterance)):
            return False
        def replay(request, evidence):
            return RecommendationDecision(recommendation=candidate, used_evidence_refs=[item.evidence_ref for item in evidence])
        reviewed = Lv4CollaborationPipeline(state_agent=StateSpecialist(),
            recommendation_agent=RecommendationSpecialist(replay), critic_agent=CriticSpecialist(),
            arbitrator_agent=ArbitratorSpecialist()).run(context)
        opinion = reviewed.arbitrator_opinion
        expected = [candidate.primary_action] + ([candidate.alternative_action] if candidate.alternative_action else [])
        return (reviewed.pipeline_status == "COMPLETED" and opinion is not None and opinion.result_status == "OK"
            and not opinion.needs_user_input and reviewed.critic_opinion is not None
            and not any(item.code in {"unsupported_relationship_rationale", "relationship_explanation_caution"}
                        for item in reviewed.critic_opinion.risks)
            and [item.summary.removeprefix("선택 후보: ") for item in opinion.suggested_actions] == expected
            and all((item.type, item.intent, item.mode) == ("recommendation", "suggest_recommendation", "suggest")
                    for item in opinion.suggested_actions))
    except Exception:
        return False


def project_lv4_decision(result, text):
    checked = Lv4CollaborationResult.model_validate(
        result.model_dump() if isinstance(result, Lv4CollaborationResult) else result,
    )
    opinion = checked.arbitrator_opinion
    if checked.pipeline_status != "COMPLETED" or opinion is None:
        diagnostic = getattr(result, "_failure_diagnostic", None)
        if (diagnostic is not None and diagnostic.stage == "RECOMMENDATION"
                and diagnostic.boundary == "OpenAI adapter" and diagnostic.safe_message == "adapter_call_failed"
                and diagnostic.error_type in {"APIConnectionError", "APITimeoutError", "RateLimitError", "InternalServerError",
                    "RuntimeError", "AuthenticationError", "PermissionDeniedError", "NotFoundError"}):
            return deferred_lv4_decision("TECHNICAL_FAILURE")
        return deferred_lv4_decision()
    if not any(item.source_type == "utterance" and item.summary == text for item in opinion.evidence):
        return deferred_lv4_decision()
    # Reported model refs cannot prove that a deserialized result never received private sources.
    if type(getattr(result, "_relationship_inputs", None)) is not bool:
        raise PrivateModelAccessDenied
    relationship_inputs = (getattr(result, "_relationship_inputs", False)
        or (checked.recommendation_opinion is not None
            and any(item.source_type == "relationship" for item in checked.recommendation_opinion.evidence)))
    semantic_selection = None
    if relationship_inputs:
        # An in-process guard is not serializable authority or an atomic persistence seal.
        guard = getattr(result, "_relationship_final_check", None)
        if not callable(guard):
            raise PrivateModelAccessDenied
        guard()
        contract = getattr(result, '_relationship_contract_check', None)
        if not callable(contract):
            raise PrivateModelAccessDenied
        semantic_selection = contract(checked)
    else:
        report_reply = _owned_report_reply(result, checked, text)
        if report_reply is not None:
            return Lv4ProductionDecision("NO_RECOMMENDATION", report_reply)
    if (opinion.resolution is not None and opinion.resolution.outcome in {'hold', 'revise', 'reconsider'}
            and not opinion.suggested_actions):
        return deferred_lv4_decision()
    if opinion.result_status in {"NEEDS_INPUT", "NO_RECOMMENDATION"}:
        if opinion.suggested_actions or (opinion.result_status == "NO_RECOMMENDATION" and opinion.needs_user_input):
            return deferred_lv4_decision()
        readiness_check=getattr(result,'_readiness_check',None)
        readiness_reply=readiness_check(checked) if callable(readiness_check) else None
        if readiness_reply is not None:return Lv4ProductionDecision('NEEDS_INPUT',readiness_reply)
        activity_check=getattr(result,'_activity_question_check',None)
        activity_reply=activity_check(checked) if callable(activity_check) else None
        if activity_reply is not None:return Lv4ProductionDecision('NEEDS_INPUT',activity_reply)
        object_check=getattr(result,'_object_question_check',None)
        object_reply=object_check(checked) if callable(object_check) else None
        if object_reply is not None:
            return Lv4ProductionDecision('NEEDS_INPUT',object_reply[0],object_question=object_reply[1])
        place_check = getattr(result,'_place_question_check',None)
        place_reply = place_check(checked) if callable(place_check) else None
        if place_reply is not None:
            return Lv4ProductionDecision('NEEDS_INPUT',place_reply[0],place_question=place_reply[1])
        from agent.lv4.relationship_advice import public_clarification
        reply = public_clarification(opinion.conclusion) if relationship_inputs and opinion.result_status == "NEEDS_INPUT" else opinion.conclusion
        if not relationship_inputs:
            # 모델의 자유 질문/결론을 완료 권한으로 사용하지 않습니다.
            safe = {
                "현재 말씀하신 결정을 존중하며 추가 행동을 제안하지 않습니다.",
                "추가 추천 없이 현재 선택권을 유지합니다.",
                "비교하고 있는 두 선택지가 무엇인가요?",
                "기존 행동 후보를 지지할 근거를 확인해볼까요?",
                "현재 질문에 연결된 추천 근거를 확인해볼까요?",
                "충돌한 근거를 확인한 뒤 기존 후보를 다시 비교해볼까요?",
                "현재 원하시는 선택과 기존 후보의 충돌을 먼저 확인해볼까요?",
                "현재 의사에 맞는 비강제 후보로 원래 제안을 다시 검토해볼까요?",
                "기존 후보의 준비·이동·일정 시각 근거를 먼저 확인해볼까요?",
                "미래 성과를 보장할 근거는 없어 해당 추천은 보류합니다.",
                "어떤 선택을 조정할지 필요한 의견을 확인해볼까요?",
                "현재 목표와 시간·상태 제약에 맞는 기존 후보나 소요 시간을 확인해볼까요?",
                "어느 분에게 연락할지 말씀해 주실래요?",
            }
            if reply not in safe:
                return deferred_lv4_decision()
        if _claims_execution(reply):
            return deferred_lv4_decision()
        return Lv4ProductionDecision(opinion.result_status, reply, confidence=opinion.confidence,
            risk_codes=tuple(item.code for item in opinion.risks))
    if opinion.result_status != "OK" or opinion.needs_user_input or not 1 <= len(opinion.suggested_actions) <= 2:
        return deferred_lv4_decision()
    if any((item.type, item.intent, item.mode) != ("recommendation", "suggest_recommendation", "suggest")
           for item in opinion.suggested_actions):
        return deferred_lv4_decision()
    summaries = [item.summary.removeprefix("선택 후보: ") for item in opinion.suggested_actions]
    joint_check=getattr(result,'_joint_check',None)
    joint=joint_check(checked) if callable(joint_check) else None
    if joint is not None:
        return Lv4ProductionDecision('ADOPTED',joint.reply(),joint.arguments(),confidence=opinion.confidence,
            evidence_links=tuple(result.evidence_read_links),evidence_complete=True,
            model_evidence_refs=tuple(result._model_evidence_refs),joint_judgment=joint.model_dump(mode='json'))
    place_check=getattr(result,'_place_suggestion_check',None)
    place=place_check(checked) if callable(place_check) else None
    if place is not None:
        return Lv4ProductionDecision('ADOPTED',place.reply(),place.arguments(),confidence=opinion.confidence,
            risk_codes=tuple(item.code for item in opinion.risks),evidence_links=tuple(getattr(result,'evidence_read_links',())),
            evidence_complete=True,model_evidence_refs=tuple(getattr(result,'_model_evidence_refs',())),
            place_suggestion=place.model_dump(mode='json'))
    future_check = getattr(result, "_future_work_check", None)
    future = future_check(checked) if callable(future_check) else None
    if future is not None:
        return Lv4ProductionDecision("ADOPTED", future.reply(), future.arguments(), confidence=opinion.confidence,
            risk_codes=tuple(item.code for item in opinion.risks),
            evidence_links=tuple(getattr(result, "evidence_read_links", ())), evidence_complete=True,
            product_state_refs=tuple(getattr(result, "_product_state_refs", ())),
            model_evidence_refs=tuple(getattr(result, "_model_evidence_refs", ())),
            future_work=future.model_dump(mode="json"))
    if not relationship_inputs and not all(_behavior_suggest_operation(summary) for summary in summaries):
        return deferred_lv4_decision()
    neutral_projection = False
    if relationship_inputs and semantic_selection is None:
        from agent.lv4.relationship_advice import public_operation, public_clarification, project_neutral_operations, neutral_protocol_preserved
        if not all(public_operation(summary, text) for summary in summaries):
            candidate = getattr(result, "_recommendation_candidate", None)
            original = [candidate.primary_action] + ([candidate.alternative_action] if candidate.alternative_action else []) if candidate else []
            projected = project_neutral_operations(summaries, text)
            if (projected is None or summaries != original
                    or summaries != [a.summary for a in checked.recommendation_opinion.suggested_actions]
                    or not neutral_protocol_preserved(summaries, text, candidate.recommendation_kind, candidate.reassess_after_minutes)
                    or checked.critic_opinion is None or checked.critic_opinion.result_status != "OK"
                    or checked.critic_opinion.risks or not _evidence_complete(result, checked)):
                return Lv4ProductionDecision("NEEDS_INPUT", public_clarification(""),
                    risk_codes=("unsealed_relationship_output",))
            summaries = projected
            neutral_projection = True
    candidate = getattr(result, "_recommendation_candidate", None)
    same = (candidate is not None and summaries == [item.summary for item in checked.recommendation_opinion.suggested_actions]
        and summaries == [candidate.primary_action] + ([candidate.alternative_action] if candidate.alternative_action else []))
    complete = _evidence_complete(result, checked)
    products = tuple(getattr(result, "_product_state_refs", ()))
    if products and not complete:
        return deferred_lv4_decision()
    reviewed_reason = getattr(result, "_reviewed_selection_reason", None)
    reason = (reviewed_reason[1] if complete and reviewed_reason is not None
        and reviewed_reason[0] == _decision_fingerprint(checked, text) else opinion.conclusion)
    option_reason = getattr(result, "_relationship_option_explanation", None)
    if (reason == opinion.conclusion and option_reason is not None
            and option_reason[0] == _decision_fingerprint(checked, text)):
        reason = option_reason[1]
    relationship_reason = getattr(result,'_relationship_h1_explanation',None)
    if (complete and relationship_reason is not None
            and relationship_reason[0]==_decision_fingerprint(checked,text)):
        reason = relationship_reason[1] + (' ' + option_reason[1] if option_reason is not None
            and option_reason[0]==_decision_fingerprint(checked,text) else '')
    if neutral_projection:
        from agent.lv4.relationship_advice import option_explanation
        reason = option_explanation(summaries)
        if not reason:
            return deferred_lv4_decision()
    if semantic_selection is not None:
        choices, selection_audit = semantic_selection
        reasons = {'greeting':'연락 여부와 시점은 직접 선택할 수 있어요.',
            'postpone':'연락을 미루는 제안이며, 영구적인 연락 금지는 아니에요.',
            'present_boundary':'현재의 거리 유지에 관한 제안이며, 연락을 의무화하지 않아요.',
            'draft':'초안 작성만 제안하며 메시지를 보내지는 않아요.',
            'deferred_review':'조건이 확인된 뒤 연락 여부를 다시 판단하는 제안이며, 지금 발송하지 않아요.'}
        reason = (reasons[choices[0].kind] if len(choices) == 1 else
            '아래 후보는 서로 다른 대안이며, 제안만으로 연락을 실행하지는 않아요. '
            + ' '.join(f'후보 {index}: {reasons[choice.kind]}' for index,choice in enumerate(choices, 1)))
        neutral_projection = True
    if not relationship_inputs:
        # Suggest Receipt는 추천 저장만 증명합니다. 모델 결론/과거 수행 문구를 복제하지 않습니다.
        arbitration_reason = getattr(result, '_arbitration_reason', None)
        conditional = opinion.resolution is not None and opinion.resolution.outcome == 'conditional' and opinion.resolution.considerations
        reason = (arbitration_reason[1] if complete and conditional and arbitration_reason is not None
            and arbitration_reason[0] == _decision_fingerprint(checked, text) else
            reviewed_reason[1] if complete and reviewed_reason is not None
            and reviewed_reason[0] == _decision_fingerprint(checked, text) else
            arbitration_reason[1] if complete and arbitration_reason is not None
            and arbitration_reason[0] == _decision_fingerprint(checked, text) else
            "기존 제안을 선택 후보로 정리했습니다. 최종 선택은 사용자에게 있습니다.")
        neutral_projection = True
    try:
        arguments = RecommendationArguments(primary_action=summaries[0], alternative_action=summaries[1] if len(summaries) == 2 else None,
            rationale=reason, confidence=checked.recommendation_opinion.confidence,
            recommendation_kind=(semantic_kind(choices)
                if semantic_selection is not None else candidate.recommendation_kind if same else ("tradeoff" if len(summaries) == 2 else "direct")),
            reassess_after_minutes=candidate.reassess_after_minutes if same else None)
    except (ValidationError, AttributeError):
        return deferred_lv4_decision()
    reply = ("\n".join([reason, *("- 선택 후보: " + summary for summary in summaries)]) if neutral_projection else
        "\n".join([*([reason] if reason != opinion.conclusion else []), opinion.conclusion,
        *("- " + item.summary for item in opinion.suggested_actions)]))
    if _claims_execution(_proposal_claim_text(reply) if not relationship_inputs else reply):
        return deferred_lv4_decision()
    links = tuple(getattr(result, "evidence_read_links", ()))
    return Lv4ProductionDecision("ADOPTED", reply, arguments, confidence=opinion.confidence,
        risk_codes=tuple(item.code for item in opinion.risks), evidence_links=links, evidence_complete=complete,
        product_state_refs=products, model_evidence_refs=tuple(getattr(result, "_model_evidence_refs", ())),
        relationship_provenance=getattr(result,'_relationship_provenance',None),
        semantic_selection=selection_audit if semantic_selection is not None else None)


def format_lv4_reply(result, text):
    return project_lv4_decision(result, text).reply


def try_lv4_production_decision(*, context, text, memories, fallback_candidate=None):
    if (os.getenv("NOIE_LV4_PRODUCTION_ENABLED", "").strip().lower() not in {"1", "true", "yes", "on"}
            or not recommendation_needed(text) or context is None
            or not isinstance(context.user_id, UUID) or not isinstance(context.user_message_id, UUID)):
        return _try_lv4_with_memory_policy(context=context, text=text, memories=memories, fallback_candidate=fallback_candidate)
    from database import SessionLocal
    from memory_use_policy_service import usage_scope, use_selected
    with usage_scope(context.user_id, "RECOMMENDATION", SessionLocal):
        if memories:
            with SessionLocal() as db:
                memories = use_selected(db, context.user_id, memories, "RECOMMENDATION")
        return _try_lv4_with_memory_policy(context=context, text=text, memories=memories, fallback_candidate=fallback_candidate)


def _try_lv4_with_memory_policy(*, context, text, memories, fallback_candidate=None):
    """사용 가능한 reply 또는 None입니다. None이면 호출자가 이미 만든 Lv3 답변을 보존합니다."""
    # 승인되지 않은 운영 트래픽에는 추가 조회/모델 호출이 없습니다. 기본값/오타는 OFF입니다.
    if os.getenv("NOIE_LV4_PRODUCTION_ENABLED", "").strip().lower() not in {"1", "true", "yes", "on"}:
        _emit("fallback", "disabled")
        return Lv4ProductionDecision("NOT_RUN")
    if not recommendation_needed(text):
        _emit("fallback", "not_recommendation")
        return Lv4ProductionDecision("NOT_RUN")
    if context is None or not isinstance(context.user_id, UUID) or not isinstance(context.user_message_id, UUID):
        _emit("fallback", "missing_context")
        return deferred_lv4_decision("TECHNICAL_FAILURE")
    try:
        from agent.task_plan import current_task_plan
        task_plan = current_task_plan()
        if task_plan is not None:
            if (task_plan.owner != context.user_id or task_plan.message_id != context.user_message_id
                    or task_plan.question != text):
                raise PrivateModelAccessDenied
            if task_plan.plan.version=='request-tasks-v2' and task_plan.active_task is not None:
                text=task_plan.query()
            if task_plan.error or any(task_plan.tasks[k] in {'failed', 'blocked', 'approval_required', 'needs_input'}
                    for k in task_plan.required()):
                task_plan.finish(False)
                return deferred_lv4_decision()
        # 기존 Shadow의 읽기 전용 Bridge factory만 재사용합니다. Shadow 예약/allowlist는 호출하지 않습니다.
        # 최초 소유자를 고정하며 dev-user로 재선택하거나 DB transaction을 모델 통신 중 유지하지 않습니다.
        with private_model_access_scope(lambda: require_active_chat_user(context.user_id)):
            require_private_model_access()
            reference_time = datetime.now(timezone.utc)
            current_only = current_only_request(text, reference_time)
            selected = () if current_only else tuple({"content": item.content, "relevance": item.relevance,
                              "confidence": getattr(item, "confidence", None),
                              "_source_message_ids": tuple(str(x) for x in (getattr(item,'evidence_message_ids',None) or ()))} for item in memories[:4])
            composed=task_plan is not None and task_plan.plan.version=='request-tasks-v2'
            options = {} if task_plan is None else dict(selected_sources=task_plan.sources(),task_runtime=None if composed else task_plan)
            bridge = _make_bridge(context.user_id, selected).build(
                user_id=context.user_id, current_utterance=text, reference_time=reference_time, current_only=current_only,
                **options)
            if task_plan is not None:
                if not composed:task_plan.reads(bridge.diagnostics)
                if not task_plan.judgment_ready():
                    task_plan.finish(False)
                    return deferred_lv4_decision()
            if any(d.source in {'schedule','goal'} and (d.status == 'failed' or
                    (task_plan is not None and d.status == 'skipped' and d.source in task_plan.sources()
                     and (not current_only or any(t.kind=='read' and t.source==d.source and t.task_id in task_plan.required()
                         for t in task_plan.plan.tasks))))
                    for d in bridge.diagnostics):
                return deferred_lv4_decision()
            body_origin = bridge.context._body_origin
            emotion_origin = bridge.context._emotion_origin
            cognitive_origin = bridge.context._cognitive_origin
            relationship_sources = tuple(bridge.context.relevant_constraints.relationships)
            place_sources = tuple(bridge.context.places)
            object_sources = tuple(bridge.context.objects)
            schedule_sources = tuple(bridge.context.relevant_constraints.schedules)
            goal_sources=tuple(bridge.context.relevant_constraints.goals)
            bridge = ContextBridgeResult.model_validate(bridge.model_dump())
            pipeline_context = bridge.context
            behavior_read = []
            try:
                # 기존 feature flag/추천 gate 안에서만 현재 소유자의 메시지 하나를 읽습니다.
                behavior_read = [] if current_only or composed else read_behavior(
                    user_id=context.user_id, message_id=context.user_message_id, current_utterance=text)
                behaviors = list(behavior_read)
                state = StateContext.model_validate({**pipeline_context.state_context.model_dump(), "behaviors": behaviors})
                pipeline_context = Lv4CollaborationContext.model_validate({**pipeline_context.model_dump(), "state_context": state})
            except Exception:
                # None/invalid/exception은 기존 Lv4 판단과 /chat을 중단하지 않습니다.
                behavior_read = []
            relationships = pipeline_context.relevant_constraints.relationships
            if len(relationships) != len(relationship_sources):
                raise PrivateModelAccessDenied
            for item, origin in zip(relationships, relationship_sources):
                if item.model_dump() != origin.model_dump():
                    raise PrivateModelAccessDenied
                # Public revalidation must not discard the canonical in-process authority.
                item._source_guard = origin._source_guard
                item._source_owner = origin._source_owner
                item._source_projection_sha256 = origin._source_projection_sha256
                item._source_origin = origin._source_origin
            pipeline_context._evidence_owner = context.user_id
            if len(pipeline_context.places) != len(place_sources):
                raise PrivateModelAccessDenied
            for item, original in zip(pipeline_context.places, place_sources):
                if item.model_dump() != original.model_dump():
                    raise PrivateModelAccessDenied
                item._source_origin = original._source_origin
            pipeline_context._evidence_memories = () if current_only else tuple(memories[:4])
            schedules=pipeline_context.relevant_constraints.schedules
            goals=pipeline_context.relevant_constraints.goals
            if len(goals)!=len(goal_sources):raise PrivateModelAccessDenied
            for item,original in zip(goals,goal_sources):
                if item.model_dump()!=original.model_dump():raise PrivateModelAccessDenied
                item._origin=original._origin
            if len(schedules)!=len(schedule_sources):raise PrivateModelAccessDenied
            for item,original in zip(schedules,schedule_sources):
                if item.model_dump()!=original.model_dump():raise PrivateModelAccessDenied
                item._origin=original._origin
            if len(pipeline_context.objects)!=len(object_sources):raise PrivateModelAccessDenied
            for item,original in zip(pipeline_context.objects,object_sources):
                if item.model_dump()!=original.model_dump():raise PrivateModelAccessDenied
                item._origin=original._origin
            pipeline_context._current_only = current_only
            pipeline_context._body_origin = body_origin
            pipeline_context._emotion_origin = emotion_origin
            pipeline_context._cognitive_origin = cognitive_origin
            pipeline_context._behavior_message_id = context.user_message_id
            # 보고 귀속은 추천 선택용 관련성 필터와 분리하되 같은 소유 원문 조회를 재사용합니다.
            pipeline_context._behavior_report_observations = getattr(behavior_read, 'performed_reports', behavior_read)
            result = _run_pipeline(pipeline_context)
            # pipeline의 partial 실패가 내부 권한 거부를 숨겨도 이 경계에서 다시 fail-closed합니다.
            require_private_model_access()
            decision = project_lv4_decision(result, text)
            if (composed and current_only and decision.status=='ADOPTED' and decision.evidence_complete
                    and not decision.evidence_links and decision.joint_judgment is None):
                from agent.current_utterance_judgment import Material
                decision=replace(decision,current_utterance_judgment=Material(question=text,captured_at=task_plan.reported_at).model_dump(mode='json'))
            if task_plan is not None:
                task_plan.finish(decision.status == 'ADOPTED')
            if not current_only and decision.status == "TECHNICAL_FAILURE" and _safe_lv3_fallback(pipeline_context, fallback_candidate):
                decision = replace(decision, reply=None, fallback_approved=True)
        _emit("adopted" if decision.status == "ADOPTED" else "deferred", decision.status.lower())
        return decision
    except PrivateModelAccessDenied:
        # 기존 /chat의 안전한 403 처리로 전달하며 이전 private reply를 계속 반환하지 않습니다.
        _emit("fallback", "access_denied")
        raise
    except Exception:
        _emit("fallback", "unavailable_result")
        return deferred_lv4_decision("TECHNICAL_FAILURE")


def try_lv4_production_reply(*, context, text, memories):
    return try_lv4_production_decision(context=context, text=text, memories=memories).reply
