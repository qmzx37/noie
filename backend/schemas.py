"""API 요청/응답 타입을 모아둔 파일입니다.

처음 백엔드를 볼 때는 이 파일부터 보면 좋습니다.
여기에는 "클라이언트가 무엇을 보내고", "서버가 무엇을 돌려주는지"가
한눈에 보이도록 타입을 정의해 둡니다.
"""

from __future__ import annotations

from typing import Dict, Literal, Optional, TypedDict
from uuid import UUID

from pydantic import BaseModel, Field, model_validator, model_serializer
from agent.recommendation_schemas import ProposalView


# 감정축은 프로젝트 전체에서 항상 같은 8개를 사용합니다.
EmotionKey = Literal["F", "A", "D", "J", "C", "G", "T", "R"]

# 사용자가 보는 화면에는 숫자 대신 High/Mid/Low만 보여줍니다.
Level = Literal["High", "Mid", "Low"]

# 8축 순서를 한곳에서 관리합니다.
EMOTION_KEYS: list[EmotionKey] = ["F", "A", "D", "J", "C", "G", "T", "R"]


class PrimaryAxisScore(TypedDict):
    """관리자용 1차 관계축 원점수입니다."""

    like: float
    dislike: float


EmotionAxisScore = Dict[EmotionKey, float]


class EmotionAnalysis(TypedDict):
    """OpenAI 분석기와 규칙 기반 분석기가 공통으로 반환하는 내부 형식입니다."""

    primary_axis: PrimaryAxisScore
    emotion_axis: EmotionAxisScore
    state_summary: str


class AnalyzeEmotionRequest(BaseModel):
    """POST /analyze-emotion 요청 본문입니다."""

    text: str = Field(
        min_length=1,
        examples=["나 개발은 하고 싶은데 너무 부담되고 지쳐"],
    )


class PrimaryAxisLevel(BaseModel):
    """사용자용 1차 관계축 레벨입니다."""

    like: Level
    dislike: Level


class EmotionAxisLevel(BaseModel):
    """사용자용 8축 감정 레벨입니다."""

    F: Level
    A: Level
    D: Level
    J: Level
    C: Level
    G: Level
    T: Level
    R: Level


class UserView(BaseModel):
    """실제 채팅 UI에 보여주기 좋은 응답입니다."""

    primary_axis: PrimaryAxisLevel
    emotion_axis: EmotionAxisLevel
    state_summary: str
    emotionOwner: Optional["EmotionOwner"] = None
    analysisPerspective: Optional["AnalysisPerspective"] = None
    subjectScope: Optional["SubjectScope"] = None
    selfRelevance: Optional["SelfRelevance"] = None


class PrimaryAxisRaw(BaseModel):
    """관리자/디버깅용 1차 관계축 숫자 점수입니다."""

    like: float
    dislike: float


class EmotionAxisRaw(BaseModel):
    """관리자/디버깅용 8축 감정 숫자 점수입니다."""

    F: float
    A: float
    D: float
    J: float
    C: float
    G: float
    T: float
    R: float


class AdminView(BaseModel):
    """튜닝할 때 확인할 수 있는 숫자 응답입니다."""

    primary_axis: PrimaryAxisRaw
    emotion_axis: EmotionAxisRaw


MemoryType = Literal[
    "sensitive_event",
    "achievement",
    "goal",
    "dream",
    "project",
    "idea",
    "relationship",
    "schedule",
    "todo",
    "task",
    "note",
    "daily_plan",
    "daily_context",
    "important_note",
    "none",
]

SavePolicy = Literal["ask", "auto", "none"]

SaveTarget = Literal[
    "daily_piece",
    "daily_trace",
    "dream_piece",
    "dream_torch",
    "dream_fragment",
]

IntentCategory = Literal[
    "identity_goal",
    "future_dream",
    "action_todo",
    "scheduled_event",
    "completed_achievement",
    "sensitive_negative_event",
    "relationship_positive",
    "daily_note",
    "casual_none",
    "other_person_info",
]

EventTense = Literal["future", "present", "past", "unknown"]

UiType = Literal[
    "dream_confirm",
    "trace_confirm",
    "sensitive_confirm",
    "auto_saved",
    "none",
]

SubjectScope = Literal["self", "other_person", "shared", "unknown"]

SelfRelevance = Literal[
    "direct",
    "indirect",
    "none",
    "explicit_store_request",
    "unknown",
]

EmotionOwner = Literal["user", "other_person", "unknown"]

AnalysisPerspective = Literal[
    "self_emotion",
    "observed_other_info",
    "shared_event",
    "neutral_info",
]


class SaveDecision(BaseModel):
    """noie가 사용자 문장을 저장할지 결정한 결과입니다."""

    memoryType: MemoryType
    savePolicy: SavePolicy
    saveTargets: list[SaveTarget] = Field(default_factory=list)
    importance: int = 0
    displayCategory: str = ""
    reason: str = ""
    askText: Optional[str] = None
    confidence: float = 0.0
    intentCategory: IntentCategory = "casual_none"
    eventTense: EventTense = "unknown"
    userActionRequired: bool = False
    uiType: UiType = "none"
    subjectScope: SubjectScope = "unknown"
    selfRelevance: SelfRelevance = "unknown"
    shouldStore: bool = True


class AnalyzeEmotionResponse(BaseModel):
    """POST /analyze-emotion 최종 응답 형식입니다."""

    input: str
    user_view: UserView
    admin_view: AdminView
    source: Literal["openai", "rule_based"]
    save_decision: Optional[SaveDecision] = None
    emotionOwner: Optional[EmotionOwner] = None
    analysisPerspective: Optional[AnalysisPerspective] = None
    subjectScope: Optional[SubjectScope] = None
    selfRelevance: Optional[SelfRelevance] = None


class GenerateTitleRequest(BaseModel):
    """POST /generate-title 요청 본문입니다."""

    text: str = Field(min_length=1, examples=["나 오늘 친구랑 싸웠는데 기분이 이상해"])


class GenerateTitleResponse(BaseModel):
    """POST /generate-title 응답 형식입니다."""

    title: str


class ChatHistoryMessage(BaseModel):
    id: Optional[str] = None
    role: Literal["user", "assistant"]
    content: str


class ProjectCheckpointDraft(BaseModel):
    intent: Literal["checkpoint", "none"]
    confidence: float = Field(ge=0, le=1)
    completed: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    nextAction: Optional[str] = None
    sourceMessageIds: list[str] = Field(default_factory=list)


class ProjectCheckpointContext(BaseModel):
    id: str
    projectId: str
    completed: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    nextAction: Optional[str] = None
    createdAt: str


class ChatRequest(BaseModel):
    text: str = Field(min_length=1, examples=["나 오늘 친구랑 싸워서 힘들어"])
    # 구버전 클라이언트 호환을 위해 선택값이며, mobile은 항상 UUID를 보냅니다.
    request_id: Optional[UUID] = None
    messages: list[ChatHistoryMessage] = Field(default_factory=list)
    is_project: bool = False
    project_id: Optional[str] = None
    project_name: Optional[str] = None
    project_goal: Optional[str] = None
    project_next_action: Optional[str] = None
    project_status: Optional[str] = None
    latest_checkpoint: Optional[ProjectCheckpointContext] = None
    schedule: Optional["ScheduleChatInput"] = None
    place_review: Optional["PlaceReviewInput"] = None
    place_dialogue_ref: Optional[UUID] = None
    object_dialogue_ref: Optional[UUID] = None
    conversation_id: Optional[UUID] = None

    @model_validator(mode='after')
    def single_domain_turn(self):
        if sum(value is not None for value in (self.schedule,self.place_review,self.place_dialogue_ref,self.object_dialogue_ref))>1:
            raise ValueError('Only one domain review may be submitted at a time')
        return self


class ChatResponse(BaseModel):
    reply: str
    state_summary: str
    analysis: Optional[AnalyzeEmotionResponse]
    source: Literal["openai", "rule_based"]
    checkpoint_draft: Optional[ProjectCheckpointDraft] = None
    conversation_id: Optional[UUID] = None
    user_message_id: Optional[UUID] = None
    request_id: Optional[UUID] = None
    schedule: Optional["ScheduleChatResult"] = None
    analysis_status: Literal['COMPLETE','NOT_RUN'] = 'COMPLETE'
    task_response: Literal['task-response-v1'] | None = None
    proposal_view: Optional[ProposalView] = None
    place_review: Optional["PlaceReviewResult"] = None
    place_context_available: bool = False
    place_dialogue: bool = False
    place_dialogue_digest: Optional[str] = None
    object_dialogue: bool = False
    object_dialogue_digest: Optional[str] = None

    @model_validator(mode='after')
    def validate_schedule_analysis(self):
        if self.analysis is None and ((self.schedule is None and self.place_review is None and not self.place_dialogue and not self.object_dialogue and self.task_response is None) or self.analysis_status!='NOT_RUN'):
            raise ValueError('Missing analysis requires an explicit Schedule NOT_RUN result')
        if self.analysis is not None and self.analysis_status!='COMPLETE':
            raise ValueError('Analysis status contradicts the supplied analysis')
        return self

    @model_serializer(mode='wrap')
    def preserve_legacy_envelope(self,handler):
        result=handler(self)
        if self.task_response is None:
            result.pop('task_response',None)
        if self.proposal_view is None:
            result.pop('proposal_view', None)
        if self.user_message_id is None:
            result.pop('user_message_id',None)
        if self.schedule is None:
            result.pop('schedule',None)
            if self.place_review is None and not self.place_dialogue and not self.object_dialogue and self.task_response is None:result.pop('analysis_status',None)
        if self.place_review is None:result.pop('place_review',None)
        if not self.place_context_available:result.pop('place_context_available',None)
        if not self.place_dialogue:
            result.pop('place_dialogue',None)
            result.pop('place_dialogue_digest',None)
        if not self.object_dialogue:
            result.pop('object_dialogue',None)
            result.pop('object_dialogue_digest',None)
        return result


DailyTraceItemType = Literal[
    "schedule",
    "record",
    "todo",
    "quote",
    "goal",
    "dream",
    "project",
    "achievement",
    "important_note",
    "note",
    "daily_plan",
    "task",
    "relationship",
]


class ExtractDailyTraceRequest(BaseModel):
    text: str = Field(min_length=1, examples=["7월 12일 친구 만나기로 했어"])
    current_date: str = Field(examples=["2026-07-08"])


class ExtractDailyTraceResponse(BaseModel):
    has_trace: bool
    type: Optional[DailyTraceItemType] = None
    date: Optional[str] = None
    time: Optional[str] = None
    title: Optional[str] = None
    memo: Optional[str] = None
    targetDate: Optional[str] = None
    targetYear: Optional[str] = None
    targetText: Optional[str] = None


# Load Agent-linked types only after legacy analysis names are available.
from agent.schedule_chat_schemas import ScheduleChatInput,ScheduleChatResult
from agent.place_review import PlaceReviewInput,PlaceReviewResult
ChatRequest.model_rebuild()
ChatResponse.model_rebuild()




