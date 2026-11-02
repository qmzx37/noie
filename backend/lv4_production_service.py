"""명시적 추천 요청에서만 기존 Lv4 의견을 최종 reply로 투영합니다. 업무 쓰기는 없습니다."""

import json
import os
from datetime import datetime, timezone
from uuid import UUID
from dataclasses import dataclass, replace, field
from pydantic import ValidationError
from agent.recommendation_schemas import RecommendationArguments
from agent.lv4.recommendation_specialist import RecommendationDecision

from agent.recommendation_context import recommendation_needed
from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
from agent.lv4.collaboration_context import Lv4CollaborationResult
from agent.lv4.collaboration_pipeline import Lv4CollaborationPipeline
from agent.lv4.context_bridge import ContextBridgeResult
from agent.lv4.critic_specialist import CriticSpecialist, _recommendation_assertions, _asserts_outcome_guarantee
from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
from agent.lv4.recommendation_specialist import RecommendationSpecialist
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


def _run_pipeline(context):
    """새 판단 규칙 없이 기존 네 Specialist를 연결하고 SDK 전송 직전 소유권을 재검사합니다."""
    adapter = OpenAIRecommendationAdapter()
    candidates, diagnostics = [], []
    links = ()
    final_check = None
    access_denied = False
    inputs_complete = False
    state_supplied = False
    prepared_state = set()

    def reasoner(request, evidence):
        """조회 세션이 닫힌 뒤 검사합니다. 계정 거부를 모델 장애 fallback으로 우회하지 않습니다."""
        nonlocal links, final_check, access_denied, inputs_complete, state_supplied, prepared_state
        from database import SessionLocal
        def read():
            from agent.lv4.state_specialist import AXES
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
                cognitive_origin=context._cognitive_origin)
        try:
            prepared = read()
        except Exception:
            access_denied = True
            raise PrivateModelAccessDenied from None
        links = prepared
        state_refs = {"body_source": "body", "emotion_source": "emotion", "cognitive_source": "cognitive"}
        verified = {(link.domain, link.evidence_ref) for link in prepared if link.validity == "VERIFIED_SOURCE"}
        inputs_complete = all(
            (item.source_type == "utterance" and item.evidence_ref == "current")
            or (item.source_type in {"memory", "place"} and (item.source_type, item.evidence_ref) in verified)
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
        with private_model_access_scope(unchanged):
            require_private_model_access()
            links = tuple(replace(link, usage="SUPPLIED_TO_ADAPTER") for link in prepared)
            result = adapter(request, evidence)
            unchanged()
        links = tuple(replace(link, usage="MODEL_REPORTED_USED" if link.evidence_ref in result.used_evidence_refs
            else "SUPPLIED_TO_ADAPTER") for link in prepared)
        candidates.append(result.recommendation)
        return result

    result = Lv4CollaborationPipeline(
        state_agent=StateSpecialist(), recommendation_agent=RecommendationSpecialist(reasoner),
        critic_agent=CriticSpecialist(), arbitrator_agent=ArbitratorSpecialist(),
    ).run(context, failure_observer=diagnostics.append)
    if access_denied:
        raise PrivateModelAccessDenied
    if final_check is not None:
        final_check()
    if state_supplied:
        inputs_complete = inputs_complete and result.state_opinion is not None and all(
            item.source_type == "state" and (item.evidence_ref, item.summary, item.observed_at) in prepared_state
            for item in result.state_opinion.evidence)
    result._evidence_read_links = links
    result._evidence_inputs_complete = inputs_complete
    result._recommendation_candidate = candidates[-1] if candidates else None
    result._failure_diagnostic = diagnostics[-1] if diagnostics else None
    return result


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

    def audit(self):
        return dict(status=self.status, source="lv4", confidence=self.confidence,
            risk_codes=list(self.risk_codes), confidence_basis="arbitrator")


def deferred_lv4_decision(status="VALIDATION_REJECTED"):
    return Lv4ProductionDecision(status, "추천의 근거와 형식을 확인하지 못해 이번 제안은 보류할게.")


def _safe_lv3_fallback(context, candidate):
    if context is None or not isinstance(candidate, RecommendationArguments):
        return False
    try:
        candidate = RecommendationArguments.model_validate(candidate.model_dump())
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
    if opinion.result_status in {"NEEDS_INPUT", "NO_RECOMMENDATION"}:
        if opinion.suggested_actions or (opinion.result_status == "NO_RECOMMENDATION" and opinion.needs_user_input):
            return deferred_lv4_decision()
        return Lv4ProductionDecision(opinion.result_status, opinion.conclusion, confidence=opinion.confidence,
            risk_codes=tuple(item.code for item in opinion.risks))
    if opinion.result_status != "OK" or opinion.needs_user_input or not 1 <= len(opinion.suggested_actions) <= 2:
        return deferred_lv4_decision()
    if any((item.type, item.intent, item.mode) != ("recommendation", "suggest_recommendation", "suggest")
           for item in opinion.suggested_actions):
        return deferred_lv4_decision()
    summaries = [item.summary.removeprefix("선택 후보: ") for item in opinion.suggested_actions]
    candidate = getattr(result, "_recommendation_candidate", None)
    same = candidate is not None and summaries == [item.summary for item in checked.recommendation_opinion.suggested_actions]
    try:
        arguments = RecommendationArguments(primary_action=summaries[0], alternative_action=summaries[1] if len(summaries) == 2 else None,
            rationale=opinion.conclusion, confidence=checked.recommendation_opinion.confidence,
            recommendation_kind=candidate.recommendation_kind if same else ("tradeoff" if len(summaries) == 2 else "direct"),
            reassess_after_minutes=candidate.reassess_after_minutes if same else None)
    except (ValidationError, AttributeError):
        return deferred_lv4_decision()
    reply = "\n".join([opinion.conclusion, *("- " + item.summary for item in opinion.suggested_actions)])
    links = tuple(getattr(result, "evidence_read_links", ()))
    evidence = checked.recommendation_opinion.evidence
    state_refs = {link.evidence_ref for link in links if link.domain in {"body", "emotion", "cognitive"} and link.validity == "VERIFIED_SOURCE"}
    complete = getattr(result, "_evidence_inputs_complete", False) and all(item.source_type in {"utterance", "memory", "place"}
        or (item.source_type == "state" and item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"} and item.evidence_ref in state_refs)
        for item in evidence)
    complete = complete and all(link.validity == "VERIFIED_SOURCE" for link in links)
    complete = complete and len(links) == sum(item.source_type in {"memory", "place"}
        or (item.source_type == "state" and item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"}) for item in evidence)
    return Lv4ProductionDecision("ADOPTED", reply, arguments, confidence=opinion.confidence,
        risk_codes=tuple(item.code for item in opinion.risks), evidence_links=links, evidence_complete=complete)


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
        # 기존 Shadow의 읽기 전용 Bridge factory만 재사용합니다. Shadow 예약/allowlist는 호출하지 않습니다.
        # 최초 소유자를 고정하며 dev-user로 재선택하거나 DB transaction을 모델 통신 중 유지하지 않습니다.
        with private_model_access_scope(lambda: require_active_chat_user(context.user_id)):
            require_private_model_access()
            selected = tuple({"content": item.content, "relevance": item.relevance,
                              "confidence": getattr(item, "confidence", None)} for item in memories[:4])
            bridge = _make_bridge(context.user_id, selected).build(
                user_id=context.user_id, current_utterance=text, reference_time=datetime.now(timezone.utc),
            )
            body_origin = bridge.context._body_origin
            emotion_origin = bridge.context._emotion_origin
            cognitive_origin = bridge.context._cognitive_origin
            bridge = ContextBridgeResult.model_validate(bridge.model_dump())
            pipeline_context = bridge.context
            try:
                # 기존 feature flag/추천 gate 안에서만 현재 소유자의 메시지 하나를 읽습니다.
                behaviors = read_behavior(user_id=context.user_id, message_id=context.user_message_id, current_utterance=text)
                state = StateContext.model_validate({**pipeline_context.state_context.model_dump(), "behaviors": behaviors})
                pipeline_context = Lv4CollaborationContext.model_validate({**pipeline_context.model_dump(), "state_context": state})
            except Exception:
                # None/invalid/exception은 기존 Lv4 판단과 /chat을 중단하지 않습니다.
                pass
            pipeline_context._evidence_owner = context.user_id
            pipeline_context._evidence_memories = tuple(memories[:4])
            pipeline_context._body_origin = body_origin
            pipeline_context._emotion_origin = emotion_origin
            pipeline_context._cognitive_origin = cognitive_origin
            result = _run_pipeline(pipeline_context)
            # pipeline의 partial 실패가 내부 권한 거부를 숨겨도 이 경계에서 다시 fail-closed합니다.
            require_private_model_access()
            decision = project_lv4_decision(result, text)
            if decision.status == "TECHNICAL_FAILURE" and _safe_lv3_fallback(pipeline_context, fallback_candidate):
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
