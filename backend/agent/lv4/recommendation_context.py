"""Lv4의 최소 typed 입력입니다. 원시 DB row/ID/metadata는 받지 않습니다."""

import re
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, PrivateAttr, model_validator

from .schemas import AgentOpinion, ContractModel, OpinionEvidence, Score, ShortText, SpecialistInput
from .place_context import PlaceContext
from .object_context import ObjectContext
from .goal_context import GoalContext
from .behavior_adapter import behavior_provenance_allowed
from agent.relationship_temporal import implicit_subject


class MemoryContext(ContractModel):
    """기존 SelectedMemory의 content/relevance만 최소화하고 식별자는 공유하지 않습니다."""

    content: ShortText
    relevance: Score
    confidence: Score | None = None
    observed_at: AwareDatetime | None = None
    object_report_ref: Literal['object_0'] | None = None
    relationship_report_ref: Literal['relationship_0','relationship_1','relationship_2'] | None = None


def selected_memories(memories,question):
    """Match supported activity purposes; source grants remain separately required."""
    from agent.recommendation_context import related_memories
    from agent.activity_comparison import categories,mentioned_categories
    topical=related_memories(memories,question)
    extended=categories(question)&{'writing','planning','departure'}
    return [m for m in memories if m in topical or m.object_report_ref=='object_0'
        or extended.intersection(mentioned_categories(m.content))][:4]


class ScheduleContext(ContractModel):
    """호출자가 선택한 명확한 일정 제약입니다. 이동시간을 추측하지 않습니다."""

    title: ShortText
    start_at: AwareDatetime
    end_at: AwareDatetime | None = None
    relevance: Score
    _origin: object = PrivateAttr(default=None)

    @model_validator(mode="after")
    def validate_time(self) -> "ScheduleContext":
        """기존 일정의 시작/종료 관계를 유지합니다."""
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("end_at은 start_at 이후여야 합니다.")
        return self


class RelationshipMeaning(ContractModel):
    """A source-relative user report, not an independently verified current relationship fact."""
    facet: Literal["importance", "gratitude", "distance_preference", "reported_distance", "disclosure_limit", "longstanding", "topic_conflict"]
    quote: ShortText
    basis_excerpt: ShortText | None = None
    time_scope: Literal["past", "current", "UNKNOWN"]
    value: Literal["affirmed", "denied"]
    status: Literal["reported", "corrected", "historical", "conflict", "UNKNOWN"]
    kind: Literal["USER_REPORTED"] = "USER_REPORTED"


class RelationshipContext(ContractModel):
    """현재 관계 정답이 아니라 관련된 사용자 진술 근거입니다."""

    person_label: Annotated[str, Field(strict=True, min_length=1, max_length=120, pattern=r"\S")]
    identity_kind: Literal["named", "temporary"] | None = None
    summary: ShortText
    record_kind: Literal["social_relation", "relationship_state", "meaning_relation", "observation"]
    temporal_scope: Literal["past", "current"]
    confidence: Score | None = None
    relevance: Score
    observed_at: AwareDatetime | None = None
    reported_at: AwareDatetime | None = None
    recorded_at: AwareDatetime | None = None
    identity_anchor_label: Annotated[str, Field(strict=True, min_length=1, max_length=120, pattern=r"\S")] | None = None
    identity_link_basis: Literal["conversation_reference", "explicit_reference"] | None = None
    superseded_by_correction: bool = False
    historical_report: bool = False
    temporal_kind: Literal["correction", "change", "state_report", "user_inference", "conflict_event", "reconciliation_event", "experience"] | None = None
    temporal_resolution: Literal["UNKNOWN", "CONFLICT", "CORRECTED", "EXPLICIT_CHANGE", "HISTORY_ONLY", "REPORTED_CURRENT"] | None = None
    time_markers: list[str] = Field(default_factory=list, max_length=6)
    chronology_known: bool = False
    current_claim: Literal["positive", "negative", "unknown"] = "unknown"
    personal_meanings: list[RelationshipMeaning] = Field(default_factory=list, max_length=8)
    relationship_type: Literal["family", "friend", "colleague", "acquaintance", "partner", "other"] | None = None
    meaning_relation_type: Literal["fan_of", "role_model", "inspired_by", "follows", "likes"] | None = None
    _source_guard: Callable[[], None] | None = PrivateAttr(default=None)
    _source_projection_sha256: str | None = PrivateAttr(default=None)
    _source_owner: UUID | None = PrivateAttr(default=None)
    _source_origin: object = PrivateAttr(default=None)

    @model_validator(mode="after")
    def validate_label(self) -> "RelationshipContext":
        """적어도 명시된 대상 근거만 받으며 identity resolution은 하지 않습니다."""
        if (self.person_label not in self.summary and not (self.identity_link_basis and implicit_subject(self))) or self.person_label.strip() in {"걔", "그 사람", "누군가"}:
            raise ValueError("식별 가능한 person_label이 근거에 있어야 합니다.")
        if (self.identity_anchor_label is None) != (self.identity_link_basis is None):
            raise ValueError("identity_link_requires_anchor_and_basis")
        return self


def relationship_evidence_summary(item: RelationshipContext) -> str:
    """식별 상태는 보존하되 별칭/실명 대응이나 추가 개인정보는 만들지 않습니다."""
    linked = f"; linked_to={item.identity_anchor_label}; basis={item.identity_link_basis}" if item.identity_link_basis else ""
    report = f"; report_recorded_at={item.reported_at.isoformat()}" if item.reported_at is not None else ""
    superseded = "; original_scope=current; superseded_by_explicit_correction" if item.superseded_by_correction else ""
    scope = "past" if item.superseded_by_correction or item.historical_report else item.temporal_scope
    prefix = f"{scope}/{item.record_kind}: "
    temporal = f"; kind={item.temporal_kind}; resolution={item.temporal_resolution}; current_claim={item.current_claim}; event_time=unknown" if item.temporal_kind else ""
    if item.personal_meanings:
        tags = ",".join(f"{m.facet}:{m.value}/report_scope={m.time_scope}/{m.status}" for m in item.personal_meanings)
        # The exact source quote remains in Context/metadata; this bounded evidence is an attributed report.
        suffix = f"; identity_kind={item.identity_kind or 'unknown'}; USER_REPORTED meanings={tags}{report}; closeness/trust/other_feelings=UNKNOWN"
        prefix = f"{scope}/{item.record_kind}: "
        available = 500-len(prefix)-len(suffix)
        if available < 20:
            raise ValueError("relationship_meaning_evidence_budget")
        return prefix + item.summary[:available] + suffix
    suffix = f"; identity_kind={item.identity_kind or 'unknown'}{linked}{report}{superseded}{temporal}"
    if len(prefix) + len(suffix) >= 480:
        # Preserve the report itself before verbose linkage labels in a bounded Evidence DTO.
        suffix = f"; identity_kind={item.identity_kind or 'unknown'}; resolution={item.temporal_resolution}; kind={item.temporal_kind}; current_claim={item.current_claim}; event_time=unknown{report}{superseded}"
    return prefix + item.summary[:min(350, 500-len(prefix)-len(suffix))] + suffix


def contextual_person_question(question: str) -> bool:
    return bool(re.fullmatch(r"그 사람(?:에게|한테) 연락해 볼까[?？]", question.strip()))


def relationship_labels(item: RelationshipContext, question: str) -> list[str]:
    """기존 명시 label과 승인된 문맥 anchor만 재사용합니다."""
    names = [item.person_label, item.identity_anchor_label]
    # Relevance alone is not identity proof: Provider and H1 both require the same unique conversation anchor.
    if contextual_person_question(question):
        names.append("그 사람")
    role = re.search(r"(형|누나|언니|친구|선배|동료)$", item.identity_anchor_label or item.person_label)
    if role:
        names.append("그 " + role.group())
    return list(dict.fromkeys(label for label in names if label))


def related_relationship(item: RelationshipContext, question: str) -> bool:
    """이름 등장만으로 전달하지 않습니다. 현재 선택과 연결된 진술만 제한적으로 참고합니다."""
    # 이름의 부분 문자열(민수/민수진, 김민수)을 같은 사람으로 취급하지 않습니다.
    labels = "|".join(re.escape(label) for label in relationship_labels(item, question))
    label = rf"(?<![\w])(?:{labels})(?=\s|이랑|랑|와|과|하고|만나|처럼|같이|를|을|는|은|의|에게|한테|[.!?;,]|$)"
    clauses = re.split(r"[.!?;\n]", question)
    # 함께 할 행동/관계 선택과 의미적 참조를 구분합니다. 단순 이름 언급은 근거가 아닙니다.
    companion = rf"{label}\s*(?:랑|와|과|하고|만나)"
    topic = rf"{label}.{{0,30}}(?:관계|사이|의미|소중|중요|특별|고맙|무슨\s*일|친구|연락|대화|이야기|화해|만날|만나)"
    meaning = rf"{label}\s*(?:처럼|같이|를\s*본받|을\s*본받)"
    relevant = any(
        re.search(r"할까|갈까|쉴까|만날까|볼까|나눌까|추천|어떻게|뭐부터|어느|어떤\s*사이|어떤\s*의미|왜.*(?:소중|중요|특별|고맙)|무슨\s*일|있었지", clause)
        and (re.search(companion, clause) or re.search(topic, clause)
             or (item.record_kind == "meaning_relation" and re.search(meaning, clause)))
        for clause in clauses
    )
    if not relevant:
        return False
    # 과거 상태를 덮는 명백한 현재 진술만 제외합니다. 추측/질문/다른 사람의 상태는 제외 사유가 아닙니다.
    if item.temporal_scope == "past":
        # 명시적 현재 긍정 사건을 과거 싸움 하나로 부정하지 않습니다. 새 관계 상태는 생성하지 않습니다.
        if item.record_kind == "observation" and re.search(r"싸웠|다퉜|갈등", item.summary):
            positive = any(re.search(label, clause) and re.search(r"오늘|지금|현재", clause)
                           and re.search(r"재미있게|즐겁게", clause) and re.search(r"보고\s*왔|만나고\s*왔", clause)
                           and not re.search(r"않|안\s|아니|모르|[?？]", clause)
                           for clause in re.split(r"[.!;\n]", question))
            if positive:
                return False
        update = r"(?:지금|현재|이제)(?:은|는)?\s*(?:잘\s*지내(?:고\s*있어|요)?|화해했어|친구가\s*아니야)"
        named_update = re.search(rf"{label}\s*(?:랑|와|과|하고|는|은)?\s*{update}\s*[.!;]|{label}\s*(?:랑|와|과|하고|는|은)?\s*{update}\s*$", question)
        # 직전 같은 대상 질문 뒤의 독립적인 '지금은 잘 지내'만 지시 대상이 명확한 보완으로 받습니다.
        followup = re.search(rf"{label}[^.!?;]*\?\s*{update}\s*(?:[.!;]|$)", question)
        if named_update or followup:
            return False
    return True


def explicit_choice_labels(question: str) -> list[str]:
    """현재 발화의 '-할까' 명시 활동 쌍만 읽습니다. 숨은 후보/승자/개인 선호를 추론하지 않습니다."""
    labels = list(dict.fromkeys(re.findall(r"([가-힣A-Za-z0-9]+)할까", question)))
    return labels if len(labels) == 2 else []


def direct_contact_labels(question: str) -> set[str]:
    """직접 수신자 문법만 읽으며 label의 동일성이나 사용 권한은 확정하지 않습니다."""
    return set(re.findall(r"(?<![\w])((?:그\s+)?[^\W_]+)(?:한테|에게)\s*연락", question))


def relationship_choice(question: str) -> bool:
    """관계 선택의 이유를 검토자로 전달할 목적 표지만 검사합니다. 인물 동일성을 해결하지 않습니다."""
    return bool(direct_contact_labels(question) or
        (re.search(r"대화|이야기|연락|만날까", question) and re.search(r"랑|와|과|사람|형|선배|친구", question)))


def relationship_history_question(question: str) -> bool:
    return bool(re.search(r"어떤\s*사이|어떤\s*의미|왜.*(?:소중|중요|특별|고맙)|무슨\s*일|있었지", question)
        and re.search(r"형|누나|언니|친구|선배|동료|사람|관계", question))


def relationship_context_requested(question: str) -> bool:
    """Skip unrelated reads, while retaining plausible named/role/companion references for source validation."""
    return bool(relationship_choice(question) or relationship_history_question(question)
        or re.search(r"관계|친밀|친하|소중|고마|고맙|중요한\s*사람|특별한\s*사람|갈등|다퉜|화해|연락|대화|이야기", question)
        or re.search(r"(?<![\w])[가-힣A-Za-z0-9_]+(?:이랑|랑|와|과|하고|에게|한테|처럼|같이)", question))


class RecommendationContext(SpecialistInput):
    """current_utterance가 현재 user message입니다. 호출자가 필요한 자료만 골라 제공합니다."""

    evidence: list[OpinionEvidence] = Field(default_factory=list, max_length=0)
    reference_time: AwareDatetime
    state_opinion: AgentOpinion | None = None
    memories: list[MemoryContext] = Field(default_factory=list, max_length=4)
    schedules: list[ScheduleContext] = Field(default_factory=list, max_length=3)
    relationships: list[RelationshipContext] = Field(default_factory=list, max_length=3)
    places: list[PlaceContext] = Field(default_factory=list, max_length=3)
    objects: list[ObjectContext] = Field(default_factory=list, max_length=1)
    goals: list[GoalContext] = Field(default_factory=list, max_length=1)
    _relationship_targets: dict[str, tuple[str, ...]] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def validate_state(self) -> "RecommendationContext":
        """다른 Specialist의 의견이나 행동/다른 domain 근거를 State로 위장하지 못하게 합니다."""
        state = self.state_opinion
        # Behavior 원문은 바로 뒤의 유효한 최소 의미 관찰과 연결된 provenance만 허용합니다.
        if state is not None and (state.agent_name != "state" or state.suggested_actions or any(
            item.source_type != "state" and not behavior_provenance_allowed(item, state.evidence)
            for item in state.evidence
        )):
            raise ValueError("state_opinion에는 State의 관찰 opinion만 허용합니다.")
        return self
