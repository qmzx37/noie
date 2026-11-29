"""수동 Memory 생성과 조회 API의 입력·출력 타입입니다."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# 요청 횟수와 별개로 한 번의 저장/모델 전송량을 제한합니다. 원문을 잘라 저장하지 않습니다.
MAX_MEMORY_CONTENT_CHARS = 8192
MAX_MEMORY_QUERY_CHARS = 16384
MAX_SELECTION_INPUT_BYTES = 131072


MemoryKind = Literal[
    "goal",
    "preference",
    "project",
    "experience",
    "person",
    "place",
    "routine",
    "decision",
    "other",
    "value",
    "constraint",
]


class MemoryCreate(BaseModel):
    """Swagger에서 원문 evidence를 지정해 기억을 생성하는 요청입니다."""

    user_id: UUID
    content: str = Field(max_length=MAX_MEMORY_CONTENT_CHARS)
    kind: str = Field(max_length=50)
    importance: int | None = Field(default=None, ge=0, le=100)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence_message_ids: list[UUID] = Field(min_length=1, max_length=100)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        # 공백 여부만 검사하고 해석된 기억 문장은 입력 그대로 저장합니다.
        if not value.strip():
            raise ValueError("content는 공백일 수 없습니다.")
        return value

    @field_validator("kind")
    @classmethod
    def validate_kind(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("kind는 공백일 수 없습니다.")
        return normalized

    @field_validator("evidence_message_ids")
    @classmethod
    def validate_unique_evidence(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("같은 evidence_message_id를 중복 입력할 수 없습니다.")
        return value


class EvidenceMessageResponse(BaseModel):
    """기억에서 원문까지 추적할 때 필요한 최소 메시지 정보입니다."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    user_id: UUID | None
    role: Literal["user", "assistant", "system"]
    content: str
    created_at: datetime


class MemoryEvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    message_id: UUID
    created_at: datetime
    message: EvidenceMessageResponse


class MemoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    supersedes_memory_id: UUID | None
    content: str
    kind: str
    importance: int | None
    confidence: float | None
    status: Literal["active", "superseded", "invalid"]
    created_at: datetime
    updated_at: datetime
    evidence: list[MemoryEvidenceResponse]


class MemoryExtractionDecision(BaseModel):
    """OpenAI structured output을 저장 전에 다시 검증하는 타입입니다."""

    should_remember: bool
    reason: str = Field(min_length=1)
    content: str
    kind: MemoryKind
    importance: int = Field(ge=0, le=100)
    confidence: float = Field(ge=0.0, le=1.0)


class MemoryCorrectionTargetView(BaseModel):
    """The version detects a changed target; it is not semantic verification or authorization."""
    memory_id: UUID
    content: str
    kind: str
    version: str


class MemoryCorrectionRequest(BaseModel):
    """Explicit replacement of the whole selected interpretation, never a model output or Action approval."""
    model_config = ConfigDict(extra="forbid")
    source_message_id: UUID
    source_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_version: str = Field(pattern=r"^[0-9a-f]{64}$")
    replacement_content: str = Field(min_length=1, max_length=MAX_MEMORY_CONTENT_CHARS)
    scope: Literal["long_term"]
    chat_request_id: UUID | None = None

    @field_validator("replacement_content")
    @classmethod
    def validate_replacement(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A correction must not be empty.")
        return value


class AssistantGroundedCorrectionRequest(MemoryCorrectionRequest):
    """Internal only: retract a displayed interpretation, not a new enduring preference."""
    scope: Literal["interpretation_retraction"]
    assistant_message_id: UUID
    assistant_binding: str = Field(pattern=r"^[0-9a-f]{64}$")
    acknowledged_reply_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    acknowledged_request_id: UUID
    source_chat_request_id: UUID


class TemporalMemoryCorrectionRequest(MemoryCorrectionRequest):
    """선택한 해석의 기간을 명시적으로 한정합니다. 새 장기 선호를 자동 생성하지 않습니다."""
    scope: Literal["contextual"]


class PendingMemoryCorrectionRequest(MemoryCorrectionRequest):
    """Internal follow-up, bound to an unresolved source rather than a model-selected ID."""
    pending_message_id: UUID
    pending_binding: str = Field(pattern=r"^[0-9a-f]{64}$")
    resolution_request_id: UUID


class ValuePendingMemoryCorrectionRequest(PendingMemoryCorrectionRequest):
    """Internal Value replacement; never broadens the public Preference contract."""
    scope: Literal["contextual", "unspecified"]


class MemoryCorrectionChoice(BaseModel):
    memory_id: UUID
    content: str
    kind: str


class ChatMemoryCorrectionState(BaseModel):
    chat_request_id: UUID
    state: Literal["pending", "not_required", "deferred"]
    source_message_id: UUID | None = None
    source_text_sha256: str | None = None
    choices: list[MemoryCorrectionChoice] = Field(default_factory=list)
    next_offset: int | None = None


class MemoryExtractionRequest(BaseModel):
    """인증 전 개발 단계에서 message 소유자를 명시하는 요청입니다."""

    user_id: UUID


class MemoryExtractionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    message_id: UUID
    memory_id: UUID | None
    extractor_version: str
    status: Literal["processing", "completed", "failed"]
    should_remember: bool | None
    reason: str | None
    reconciliation_action: Literal["new", "reinforce", "supersede"] | None
    matched_memory_id: UUID | None
    reconciliation_reason: str | None
    reconciler_version: str | None
    error_message: str | None
    attempt_count: int
    processing_started_at: datetime | None
    lease_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class MemoryReconciliationDecision(BaseModel):
    """OpenAI의 조정 판단을 service 계층에서 다시 검증하기 위한 타입입니다."""

    action: Literal["new", "reinforce", "supersede"]
    matched_memory_id: UUID | None
    reason: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


class MemoryRetrievalPreviewRequest(BaseModel):
    """인증 전 개발 단계에서 특정 사용자의 retrieval을 확인하는 요청입니다."""

    user_id: UUID
    query: str = Field(max_length=MAX_MEMORY_QUERY_CHARS)

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query는 공백일 수 없습니다.")
        return value


class MemorySourceAssociation(BaseModel):
    """요청 중 확인한 동일 원문 관계입니다. 대상의 속성이나 외부 사실 인증이 아닙니다."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    domain: Literal['object','place']
    label: str = Field(min_length=1,max_length=500)
    basis: Literal['SAME_LITERAL_USER_REPORT'] = 'SAME_LITERAL_USER_REPORT'


class MemoryRetrievalCandidate(BaseModel):
    memory_id: UUID
    content: str
    kind: str
    importance: int | None
    confidence: float | None
    # Record timestamps are not event or observation timestamps.
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # Internal source references are not truth labels or response payloads.
    evidence_message_ids: frozenset[UUID] | None = Field(default=None, exclude=True, repr=False)
    temporal_context: dict | None = Field(default=None, exclude=True, repr=False)
    use_grant: dict | None = Field(default=None, exclude=True, repr=False)
    source_associations: tuple[MemorySourceAssociation,...] = Field(default=(),max_length=2,exclude=True,repr=False)
    association_fingerprint: str | None = Field(default=None,exclude=True,repr=False)


class SelectedMemory(BaseModel):
    memory_id: UUID
    content: str
    relevance: float = Field(ge=0.0, le=1.0)
    reason: str
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    evidence_message_ids: frozenset[UUID] | None = Field(default=None, exclude=True, repr=False)
    temporal_context: dict | None = Field(default=None, exclude=True, repr=False)
    use_grant: dict | None = Field(default=None, exclude=True, repr=False)


class MemoryUseScope(BaseModel):
    model_config = {"extra": "forbid"}
    message_id: UUID
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    start: int = Field(ge=0, strict=True)
    end: int = Field(gt=0, strict=True)


class MemoryUsePolicyRequest(BaseModel):
    model_config = {"extra": "forbid"}
    operation_id: UUID
    expected_use_policy_revision: int = Field(ge=1, strict=True)
    content_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["RESTRICT", "RELEASE"]
    policy: Literal["RECOMMENDATION_RESTRICTED", "PERSONALIZATION_RESTRICTED"] | None = None
    scope: MemoryUseScope | None = None
    scope_key: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_change(self):
        if self.action == "RESTRICT" and (self.policy is None or self.scope_key is not None):
            raise ValueError("Explicit restriction and source scope required")
        if self.action == "RELEASE" and (self.policy is not None or self.scope is not None):
            raise ValueError("Release must name an existing scope only")
        return self


class MemoryRetrievalPreviewResponse(BaseModel):
    candidates: list[MemoryRetrievalCandidate]
    selected_memories: list[SelectedMemory]
    fallback_used: bool = False
