"""Tool Gateway v0.1의 입력과 실행 계획 계약입니다."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.schemas import ActionMode, AgentType
from agent.object_mention_schemas import GatewayActionType
from agent.object_reference_schemas import ActivityObjectReferenceRequest
from agent.object_identity_schemas import CreateObjectIdentityArguments
from agent.thing_transition_schemas import TransitionPlan,PREPARE_TOOL
from agent.thing_apply_schemas import ApplyTransitionArguments,APPLY_TOOL
from agent.thing_report_schemas import RecordReport,ReviseReport,RECORD as REPORT_RECORD,REVISE as REPORT_REVISE
from agent.thing_management_schemas import (ARGUMENTS as THING_ARGUMENTS, ThingOperationArguments,
    LinkThingMentionArguments, AddThingAliasArguments, SetThingPrimaryAliasArguments,
    RecordThingDetailArguments, LinkThingUsageArguments)
from agent.emotion_schemas import EmotionRecordArguments
from agent.daily_life_schemas import DailyTraceArguments
from agent.daily_revision_schemas import DailyRevisionArguments
from agent.dream_goal_schemas import DreamGoalArguments
from agent.schedule_schemas import CreateScheduleArguments, UpdateScheduleArguments, CancelScheduleArguments, validate_schedule_action
from agent.schedule_recurrence_schemas import CreateSeriesArguments, UpdateSeriesArguments, CancelSeriesArguments
from agent.schedule_contract import SCHEDULE_ARGUMENTS
from agent.place_schemas import RecordPlaceEventArguments
from agent.place_memory_schemas import PlaceMemoryArguments
from agent.body_state_schemas import RecordBodyStateArguments
# 인지 인자는 다른 도메인과 분리해 검증합니다.
from agent.cognitive_state_schemas import RecordCognitiveStateArguments
from agent.recommendation_schemas import RecommendationArguments
from agent.relationship_schemas import RecordRelationshipArguments
from agent.goal_daily_link_schemas import LinkGoalDailyArguments, UnlinkGoalDailyArguments, LINK_ARGUMENTS
from agent.goal_progress_schemas import ProgressArguments


PlanStatus = Literal[
    "planned",
    "pending_confirmation",
    "ready",
    "needs_review",
    "rejected",
    "not_implemented",
    "processing",
    "completed",
    "failed",
    "cancelled",
]
ConfirmationStatus = Literal["not_required", "pending", "confirmed", "rejected"]


class GatewayAction(BaseModel):
    """Orchestrator 출력과 호환되지만 Gateway가 독립적으로 다시 검증합니다."""

    model_config = ConfigDict(extra="forbid")

    action_id: UUID | None = None
    type: GatewayActionType
    intent: str = Field(min_length=1, max_length=100)
    mode: ActionMode
    reason: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    requires_confirmation: bool
    execution_order: int = Field(ge=1)
    arguments: RecordReport | ReviseReport | TransitionPlan | ApplyTransitionArguments | PlaceMemoryArguments | LinkThingMentionArguments | AddThingAliasArguments | SetThingPrimaryAliasArguments | RecordThingDetailArguments | LinkThingUsageArguments | ActivityObjectReferenceRequest | CreateObjectIdentityArguments | DailyRevisionArguments | ProgressArguments | EmotionRecordArguments | DailyTraceArguments | DreamGoalArguments | CreateScheduleArguments | UpdateScheduleArguments | CancelScheduleArguments | CreateSeriesArguments | UpdateSeriesArguments | CancelSeriesArguments | RecordPlaceEventArguments | RecordBodyStateArguments | RecordCognitiveStateArguments | RecommendationArguments | RecordRelationshipArguments | LinkGoalDailyArguments | UnlinkGoalDailyArguments | None = None

    @model_validator(mode='after')
    def validate_object_arguments(self):
        if self.intent in (REPORT_RECORD,REPORT_REVISE) or isinstance(self.arguments,(RecordReport,ReviseReport)):
            kind=RecordReport if self.intent==REPORT_RECORD else ReviseReport
            if self.intent not in (REPORT_RECORD,REPORT_REVISE) or self.type!='object' or self.mode!=('record' if self.intent==REPORT_RECORD else 'execute') or not isinstance(self.arguments,kind):
                raise ValueError('Exact Thing report Tool required')
            return self
        if self.intent in (PREPARE_TOOL,APPLY_TOOL):
            schema=TransitionPlan if self.intent==PREPARE_TOOL else ApplyTransitionArguments
            if self.type!='object' or self.mode!='execute' or not isinstance(self.arguments,schema):raise ValueError('Exact correction arguments required')
            if self.intent==PREPARE_TOOL:
                from agent.thing_correction_service import exact_plan
                exact_plan(self.arguments)
            return self
        if isinstance(self.arguments,(TransitionPlan,ApplyTransitionArguments)):raise ValueError('Explicit correction Tool required')
        if self.intent in THING_ARGUMENTS:
            if self.type != 'object' or self.mode != 'execute' or not isinstance(self.arguments, THING_ARGUMENTS[self.intent]):
                raise ValueError('Thing operation requires its exact arguments and Execute mode')
            return self
        if isinstance(self.arguments, ThingOperationArguments):
            raise ValueError('Thing arguments require an explicit Thing operation')
        if self.intent == 'create_object_identity_from_mention':
            if self.type != 'object' or self.mode != 'execute' or not isinstance(self.arguments, CreateObjectIdentityArguments):
                raise ValueError('Object identity requires explicit naming and Execute mode')
        elif isinstance(self.arguments, CreateObjectIdentityArguments):
            raise ValueError('Object identity arguments require the explicit creation tool')
        elif self.type == 'object' or self.intent == 'save_object_mention':
            if self.type != 'object' or self.intent != 'save_object_mention' or self.mode != 'execute' or not isinstance(self.arguments, ActivityObjectReferenceRequest):
                raise ValueError('Object mention requires an explicit source and Execute mode')
        elif isinstance(self.arguments, ActivityObjectReferenceRequest):
            raise ValueError('Object source is restricted to save_object_mention')
        return self

    @model_validator(mode='after')
    def validate_progress_arguments(self):
        if self.intent == 'revise_daily_life_event' or isinstance(self.arguments,DailyRevisionArguments):
            if (self.type,self.intent,self.mode,self.requires_confirmation)!=('daily_life','revise_daily_life_event','execute',True) or not isinstance(self.arguments,DailyRevisionArguments):
                raise ValueError('Explicit confirmed Daily revision required')
        if self.intent == 'update_dream_progress' or isinstance(self.arguments,ProgressArguments):
            if (self.type,self.intent,self.mode,self.requires_confirmation)!=('dream_goal','update_dream_progress','execute',True) or not isinstance(self.arguments,ProgressArguments):
                raise ValueError('Explicit progress operation required')
        return self

    @model_validator(mode='after')
    def validate_goal_daily_link_arguments(self):
        schema = LINK_ARGUMENTS.get(self.intent)
        if schema is not None:
            if self.type != 'dream_goal' or self.mode != 'execute' or not self.requires_confirmation or not isinstance(self.arguments, schema):
                raise ValueError('Explicit confirmed Goal/Daily operation required')
        elif isinstance(self.arguments, (LinkGoalDailyArguments, UnlinkGoalDailyArguments)):
            raise ValueError('Goal/Daily operation arguments require their exact Tool')
        return self

    @model_validator(mode="after")
    def validate_schedule_arguments(self):
        validate_schedule_action(self.type, self.intent, self.mode, self.arguments)
        return self

    @model_validator(mode="after")
    def validate_relationship_arguments(self) -> "GatewayAction":
        """직접 Gateway 요청도 Relationship의 종류/모드/최소 근거를 우회하지 못합니다."""
        if self.intent == "record_relationship_event":
            if self.type != "relationship" or self.mode != "record" or self.requires_confirmation or not isinstance(self.arguments, RecordRelationshipArguments):
                raise ValueError("Relationship는 확인 없는 Record와 records가 필요합니다.")
            self.confidence = min(self.confidence, *(record.confidence for record in self.arguments.records))
        elif isinstance(self.arguments, RecordRelationshipArguments):
            raise ValueError("Relationship 인자는 전용 Tool에서만 사용합니다.")
        return self

    @model_validator(mode="after")
    def validate_recommendation_arguments(self) -> "GatewayAction":
        """직접 호출도 추천의 type/mode/인자/확인 정책을 우회할 수 없습니다."""
        if self.intent == "suggest_recommendation":
            if self.type != "recommendation" or self.mode != "suggest" or self.requires_confirmation or not isinstance(self.arguments, RecommendationArguments):
                raise ValueError("추천은 확인 없는 Suggest와 유효한 인자가 필요합니다.")
            self.confidence = min(self.confidence, self.arguments.confidence)
        elif isinstance(self.arguments, RecommendationArguments):
            raise ValueError("추천 인자는 suggest_recommendation에서만 사용합니다.")
        return self

    @model_validator(mode="after")
    def validate_cognitive_arguments(self) -> "GatewayAction":
        """직접 호출도 인지 type/mode/인자/신뢰도 경계를 검증합니다."""
        if self.intent == "record_cognitive_state":
            if self.type != "cognitive_state" or self.mode != "record" or not isinstance(self.arguments, RecordCognitiveStateArguments):
                raise ValueError("record_cognitive_state의 type/mode/arguments가 올바르지 않습니다.")
            self.confidence = min(self.confidence, self.arguments.confidence)
        elif isinstance(self.arguments, RecordCognitiveStateArguments):
            raise ValueError("Cognitive arguments는 record_cognitive_state에서만 사용합니다.")
        return self

    @model_validator(mode="after")
    def validate_body_arguments(self) -> "GatewayAction":
        """직접 Gateway 호출도 Body type/mode/신뢰도 경계를 통과해야 합니다."""
        if self.intent == "record_body_state":
            if self.type != "body_state" or self.mode != "record" or not isinstance(self.arguments, RecordBodyStateArguments):
                raise ValueError("record_body_state의 type/mode/arguments가 올바르지 않습니다.")
            self.confidence = min(self.confidence, self.arguments.confidence)
        elif isinstance(self.arguments, RecordBodyStateArguments):
            raise ValueError("Body arguments는 record_body_state에서만 사용합니다.")
        return self

    @model_validator(mode="after")
    def validate_place_arguments(self) -> "GatewayAction":
        if self.intent == 'manage_place_memory' or isinstance(self.arguments, PlaceMemoryArguments):
            if (self.type,self.intent,self.mode,self.requires_confirmation)!=('place','manage_place_memory','execute',True) or not isinstance(self.arguments,PlaceMemoryArguments):
                raise ValueError('Explicit confirmed Place operation required')
            return self
        """Gateway 직접 호출에서도 Place의 type, mode, 인자를 재검증합니다."""
        if self.intent == "record_place_event":
            if self.type != "place" or self.mode != "record" or not isinstance(self.arguments, RecordPlaceEventArguments):
                raise ValueError("record_place_event의 type/mode/arguments가 올바르지 않습니다.")
        elif isinstance(self.arguments, RecordPlaceEventArguments):
            raise ValueError("Place arguments는 record_place_event에서만 사용합니다.")
        return self


class ToolPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actions: list[GatewayAction] = Field(default_factory=list, max_length=12)


class ToolExecutionPlan(BaseModel):
    """아직 실행되지 않은 정책 검증 결과입니다."""

    action_id: UUID
    action_type: GatewayActionType
    intent: str
    tool_name: str | None
    mode: ActionMode
    status: PlanStatus
    confidence: float
    requires_confirmation: bool
    confirmation_status: ConfirmationStatus
    confirmation_id: UUID | None
    confirmed_at: datetime | None = None
    execution_order: int
    idempotency_key: str
    implemented: bool
    can_execute: bool = False
    policy_messages: list[str] = Field(default_factory=list)
    arguments: RecordReport | ReviseReport | TransitionPlan | ApplyTransitionArguments | PlaceMemoryArguments | LinkThingMentionArguments | AddThingAliasArguments | SetThingPrimaryAliasArguments | RecordThingDetailArguments | LinkThingUsageArguments | ActivityObjectReferenceRequest | CreateObjectIdentityArguments | DailyRevisionArguments | ProgressArguments | EmotionRecordArguments | DailyTraceArguments | DreamGoalArguments | CreateScheduleArguments | UpdateScheduleArguments | CancelScheduleArguments | CreateSeriesArguments | UpdateSeriesArguments | CancelSeriesArguments | RecordPlaceEventArguments | RecordBodyStateArguments | RecordCognitiveStateArguments | RecommendationArguments | RecordRelationshipArguments | LinkGoalDailyArguments | UnlinkGoalDailyArguments | None = None

    @model_validator(mode="after")
    def validate_schedule_arguments(self):
        validate_schedule_action(self.action_type, self.intent, self.mode, self.arguments)
        if self.intent in SCHEDULE_ARGUMENTS and not self.requires_confirmation:
            raise ValueError("Schedule plans require user confirmation")
        return self


class ToolPlanResponse(BaseModel):
    """부분 실패를 허용하는 순차 실행 계획 묶음입니다."""

    plans: list[ToolExecutionPlan]
    all_valid: bool
    execution_enabled: bool = False
