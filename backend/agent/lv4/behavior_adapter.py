"""현재 소유자 Message의 Behavior 결과만 State에 투영하는 선택적 read adapter입니다."""

import json
import re
from uuid import UUID

from pydantic import TypeAdapter

from auth_context import AuthPrincipal
from database import SessionLocal
from memory_privacy import automatic_memory_allowed
from agent.behavior_schemas import BehaviorAnalysis, BehaviorObservation, BehaviorStatus
from agent.behavior_service import analyze_owned_behavior
from agent.behavior_specialist import scoped_report
from agent.recommendation_context import recommendation_needed
from .schemas import OpinionEvidence, Score, ShortText


MAX_BEHAVIOR_CONTEXT = 4
_UUID_TEXT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_REPORT_FOLLOWUP_QUESTION = re.compile(
    r"(?:(?:그럼|그|이제)\s*)?(?:(?:(?:다음|이후|뒤)(?:에는|엔|은|는|에)?|"
    r"남은\s*시간(?:에는|엔|은|는|에)?|지금(?:은|는|에)?)\s*)?"
    r"(?:뭘|무엇을|어떻게|뭐부터|무엇부터)\s*할까(?:요)?\?"
)


class BehaviorRead(list[BehaviorObservation]):
    """기존 list 계약을 유지하며 서버 보고 근거만 직렬화 밖에 보관합니다."""

    def __init__(self, related=(), performed_reports=()):
        super().__init__(related)
        self.performed_reports = tuple(performed_reports)


def _report_observations(owned, text):
    from agent.behavior_specialist import _SEPARATOR
    reports = tuple(item for item in owned if item.status == 'performed')
    targets = [scope.target if (scope := scoped_report(item.evidence.summary)) is not None
        and scope.action == item.action else item.action for item in owned]
    if not reports or any(targets[i] == targets[j]
            and (other.status != 'performed' or other.action != item.action)
            for i, item in enumerate(owned) if item.status == 'performed'
            for j, other in enumerate(owned)):
        return ()
    remaining = text
    for item in owned:
        if item.evidence.summary not in remaining:
            return ()
        remaining = remaining.replace(item.evidence.summary, '', 1)
    # 해석하지 못한 정정/철회 진술을 질문의 일부라는 이유로 버리지 않습니다.
    for fragment in remaining.translate(str.maketrans({mark: '\n' for mark in '.!'})).splitlines():
        value = fragment.strip()
        if not value.strip('?') or _SEPARATOR.fullmatch(fragment) is not None:
            continue
        if _REPORT_FOLLOWUP_QUESTION.fullmatch(value) is None:
            return ()
    return reports


def related_behavior(action: str, question: str) -> bool:
    """명시적 선택 질문의 행동만 참고합니다. 일반 다음 행동 질문은 현재 발화 관찰을 허용합니다."""
    clauses = [part for part in re.split(r"[.!?\n]", question) if recommendation_needed(part)]
    scope = " ".join(clauses) if clauses else question
    compact = re.sub(r"\s+", "", scope).casefold()
    return (re.sub(r"\s+", "", action).casefold() in compact
            or any(word in compact for word in ("뭐부터", "뭐할까", "뭘할까", "뭘해야")))


def project_behavior(
    analysis: BehaviorAnalysis | None, *, message_id: UUID, current_utterance: str,
    related_only: bool = True,
) -> list[BehaviorObservation]:
    """결과를 재검증하며 status/confidence/원문 provenance를 재해석하지 않습니다."""
    if analysis is None or not isinstance(message_id, UUID) or not automatic_memory_allowed(current_utterance):
        return []
    checked = BehaviorAnalysis.model_validate(analysis.model_dump())
    if checked.reason != "recognized" or checked.source_message_id != message_id:
        return []
    for item in checked.behaviors:
        evidence = item.evidence
        if (evidence.source_type != "utterance" or evidence.evidence_ref != str(message_id)
                or not evidence.interpretation or evidence.summary not in current_utterance):
            return []
    # 현재 질문과 관련된 최대 4개입니다. Memory Top-K 설정과는 별개이며 history는 읽지 않습니다.
    owned = [item for item in checked.behaviors if not _UUID_TEXT.search(item.action)]
    return ([item for item in owned if scoped_report(item.evidence.summary) is None
            and related_behavior(item.action, current_utterance)][:MAX_BEHAVIOR_CONTEXT]
        if related_only else owned)


def read_behavior(*, user_id: UUID, message_id: UUID, current_utterance: str) -> list[BehaviorObservation]:
    """세션을 닫은 뒤 반환합니다. optional 조회 실패는 로그/쓰기 없이 context 없음으로 처리합니다."""
    if SessionLocal is None or not isinstance(user_id, UUID) or not isinstance(message_id, UUID):
        return BehaviorRead()
    try:
        with SessionLocal() as db:
            analysis = analyze_owned_behavior(
                db, message_id, AuthPrincipal(user_id), expected_text=current_utterance,
                purpose="RECOMMENDATION",
            )
        owned = project_behavior(analysis, message_id=message_id, current_utterance=current_utterance, related_only=False)
        return BehaviorRead(
            # 부분 범위를 잃은 performed 상태가 추천 선택용 전체 활동으로 쓰이지 않게 합니다.
            related=tuple(item for item in owned if scoped_report(item.evidence.summary) is None
                and related_behavior(item.action, current_utterance))[:MAX_BEHAVIOR_CONTEXT],
            performed_reports=_report_observations(owned, current_utterance))
    except Exception:
        # 인증을 대신하지 않습니다. production의 기존 활성 계정/모델 권한 재검사는 유지됩니다.
        return BehaviorRead()


def behavior_fields(item: OpinionEvidence) -> dict | None:
    """State의 최소 의미 투영만 해독합니다. 원문/ID/임의 metadata는 외부 payload에 넣지 않습니다."""
    if (item.source_type != "state" or not re.fullmatch(r"behavior_[0-3]", item.evidence_ref or "")
            or not item.summary.startswith("behavior: ")):
        return None
    try:
        data = json.loads(item.summary.removeprefix("behavior: "))
        if not isinstance(data, dict) or set(data) - {"action", "status", "confidence"}:
            return None
        action = TypeAdapter(ShortText).validate_python(data["action"])
        status = TypeAdapter(BehaviorStatus).validate_python(data["status"])
        if _UUID_TEXT.search(action) or not automatic_memory_allowed(action):
            return None
        result = {"action": action, "status": status}
        if data.get("confidence") is not None:
            result["confidence"] = TypeAdapter(Score).validate_python(data["confidence"])
        if item.observed_at is not None:
            result["observed_at"] = item.observed_at.isoformat()
        return result
    except (ValueError, TypeError, KeyError):
        return None


def behavior_provenance_allowed(item: OpinionEvidence, evidence: list[OpinionEvidence]) -> bool:
    """State 경계에서만 paired Behavior 원문 근거를 허용합니다. 다른 domain 근거는 허용하지 않습니다."""
    if item.source_type != "utterance" or not item.interpretation:
        return False
    try:
        if str(UUID(item.evidence_ref or "")) != item.evidence_ref:
            return False
    except ValueError:
        return False
    index = evidence.index(item)
    if index + 1 >= len(evidence):
        return False
    paired = evidence[index + 1]
    # stale/future도 provenance는 남지만 추천 선택에서는 제외합니다.
    checked = paired.model_copy(update={"summary": paired.summary.removesuffix("; 현재 상태 종합에서 제외")})
    fields = behavior_fields(checked)
    return (fields is not None and paired.observed_at == item.observed_at
            and re.sub(r"\s+", "", fields["action"]) in re.sub(r"\s+", "", item.summary))
