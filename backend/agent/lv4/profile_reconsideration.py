"""기존 전용 표현의 whole-set 실패를 한 번짜리 재판단 요청으로 결속합니다."""
from dataclasses import dataclass
import json

# 기존 compiler/render가 내는 의미 오류만 허용합니다. 권한/형식/Identity 모호성은 재시도하지 않습니다.
REPAIRABLE = {
    'joint-judgment-v1': {'joint_constraint_omitted', 'joint_current_fault_unconfirmed',
        'joint_working_unconfirmed', 'joint_ownership_unconfirmed', 'joint_immediate_visit_unproven',
        'joint_place_experience_omitted', 'joint_duplicate_meaning', 'joint_current_use_unavailable',
        'activity_time_unproven','activity_memory_omitted'},
    'place-suggestion-v1': {'place_suggestion_experience_omitted', 'place_suggestion_purpose_unconfirmed',
        'place_suggestion_preference_unconfirmed', 'place_suggestion_report_unconfirmed'},
    'place_question': {'place_question_purpose_unconfirmed', 'place_question_report_unconfirmed'},
    'object_question': {'object_question_purpose_unconfirmed'},
}


def candidate(decision):
    for field, profile in (('joint', 'joint-judgment-v1'), ('place_suggestion', 'place-suggestion-v1'),
            ('place_question', 'place_question'), ('object_question', 'object_question'),
            ('future_work', 'future-work-v1')):
        value = getattr(decision, field)
        if value is not None:
            return profile, value.model_dump_json()
    if decision.semantic_profile is not None and decision.semantic_candidates:
        return decision.semantic_profile, json.dumps(dict(choices=[c.model_dump(mode='json')
            for c in decision.semantic_candidates], rationale=decision.recommendation.rationale),
            ensure_ascii=False, sort_keys=True)
    return None


def repairable(profile, errors):
    return bool(errors) and all(code in REPAIRABLE.get(profile, ()) for _, code in errors)


@dataclass(frozen=True)
class ProfileAttempt:
    profile: str
    candidate_json: str
    errors: tuple
    review_sha256: str


def review_stamp(result, question, profile, candidate_json, errors):
    from .reconsideration import digest, source_signature
    return digest(dict(question=question, profile=profile, candidate=candidate_json, errors=errors,
        review=result.model_dump(mode='json'), sources=source_signature(result.evidence_read_links)))


def attach(result, context, selected, errors):
    if selected is not None:
        profile, raw = selected
        result._profile_attempt = ProfileAttempt(profile, raw, tuple(errors),
            review_stamp(result, context.current_utterance, profile, raw, tuple(errors)))


def prepare(result, context):
    from .reconsideration import ReconsiderationRequest, source_signature, digest
    attempt = result._profile_attempt
    if (attempt is None or result.pipeline_status != 'COMPLETED' or not result._evidence_inputs_complete
            or result.arbitrator_opinion is None or result.arbitrator_opinion.suggested_actions
            or result.critic_opinion is None or result.recommendation_opinion is None):
        return None
    if (result.arbitrator_opinion.result_status != 'NEEDS_INPUT' or not result.arbitrator_opinion.needs_user_input
            or any(r.code != 'upstream_needs_input' for r in result.critic_opinion.risks)):
        return None
    if attempt.review_sha256 != review_stamp(result, context.current_utterance,
            attempt.profile, attempt.candidate_json, attempt.errors):
        return None
    # 알 수 없는 검토/정상 확인 질문/자유문을 재시도 권한으로 사용하지 않습니다.
    if not repairable(attempt.profile, attempt.errors):
        return None
    repairs = tuple(dict(candidate_index=index, code=code,
        direction='Recheck the whole typed candidate against supplied source facts and current purpose only.')
        for index, code in attempt.errors)
    from .schemas import AgentOpinion
    state = AgentOpinion.model_validate(result.state_opinion.model_dump())
    return ReconsiderationRequest(context.current_utterance, attempt.review_sha256,
        source_signature(result.evidence_read_links), repairs, (), profile=attempt.profile,
        profile_candidate_json=attempt.candidate_json,
        state_input_sha256=digest(context.state_context.model_dump(mode='json')), state_opinion=state)
