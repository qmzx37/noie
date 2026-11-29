"""서버 소유의 한 번짜리 재판단 입력. 승인/실행/영속 변경 권한이 아닙니다."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from hashlib import sha256
import json

from .arbitration import resolve
from .arbitrator_context import ArbitratorContext


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), default=str).encode()).hexdigest()


def candidate_signature(result):
    rec = result.recommendation_opinion
    if rec is None:
        return None
    return digest(dict(actions=[a.model_dump(mode='json') for a in rec.suggested_actions],
        checks=[c.model_dump(mode='json') for c in rec.reasoning_checks], rationale=rec.rationale_for_review))


def source_signature(links):
    # 사용 여부 표시는 시도마다 달라져도 원천/소유자/revision snapshot은 정확히 같아야 합니다.
    sources = []
    for link in links:
        value = asdict(link)
        value.pop('usage', None)
        sources.append(value)
    return digest(sources)


@dataclass(frozen=True)
class ReconsiderationRequest:
    question: str
    input_sha256: str
    source_snapshot_sha256: str
    repairs: tuple
    candidates: tuple

    def payload(self):
        return dict(attempt=1, input_sha256=self.input_sha256,
            source_snapshot_sha256=self.source_snapshot_sha256,
            previous_candidates=[c.model_dump(mode='json') for c in self.candidates],
            repairs=[r.model_dump(mode='json') for r in self.repairs], execution_authority='none')


_request = ContextVar('noie_reconsideration_request', default=None)


@contextmanager
def reconsideration_scope(request):
    if not isinstance(request, ReconsiderationRequest) or _request.get() is not None:
        raise ValueError('reconsideration_scope_invalid')
    token = _request.set(request)
    try:
        yield
    finally:
        _request.reset(token)


def current_reconsideration(question):
    value = _request.get()
    if value is not None and value.question != question:
        raise ValueError('reconsideration_question_changed')
    return value


def prepare_reconsideration(result, context):
    """독립적인 유효 대안/질문/전용 profile에는 재호출 권한을 만들지 않습니다."""
    rec, final = result.recommendation_opinion, result.arbitrator_opinion
    if (result.pipeline_status != 'COMPLETED' or not result._evidence_inputs_complete
            or rec is None or rec.candidate_contract != 'bounded_behavior' or final is None
            or final.resolution is None or final.suggested_actions):
        return None
    actual = resolve(ArbitratorContext(current_utterance=context.current_utterance,
        reference_time=context.reference_time, state_opinion=result.state_opinion,
        recommendation_opinion=rec, critic_opinion=result.critic_opinion))
    if (actual != final.resolution or actual.selected_candidate_ids
            or actual.outcome not in {'hold', 'revise', 'reconsider'} or not actual.repairs
            or any(d.status == 'unverified' for d in actual.candidates)
            or any(r.scope == 'review' or r.issue.disposition == 'ask_user' for r in actual.repairs)):
        return None
    # claim_checks는 실패한 모델 주장입니다. 유효한 사실이나 실제 source로 승격하지 않습니다.
    return ReconsiderationRequest(context.current_utterance, actual.input_sha256,
        source_signature(result.evidence_read_links), actual.repairs, tuple(rec.suggested_actions))
