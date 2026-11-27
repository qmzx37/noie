"""Action persistence 및 confirmation API 계약입니다."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator, model_serializer

from agent.schemas import ActionMode, AgentType
from agent.object_mention_schemas import GatewayActionType
from agent.tool_schemas import ConfirmationStatus, PlanStatus, ToolExecutionPlan


class PersistActionPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    conversation_id: UUID | None = None
    message_id: UUID | None = None
    plans: list[ToolExecutionPlan] = Field(min_length=1, max_length=12)
    daily_revision_input: str | None = Field(default=None,min_length=1,max_length=200)


class ConfirmationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    confirmation_id: UUID
    preview_digest: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')


class ExecuteActionRequest(BaseModel):
    """개발용 execute API가 action 소유자를 검증하기 위한 요청입니다."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID


class AgentActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode='before')
    @classmethod
    def daily_review(cls,value):
        if getattr(value,'tool_name',None)=='manage_place_memory':
            fields={key:getattr(value,key) for key in cls.model_fields
                if key not in ('daily_confirmation','daily_revision_review','place_review')}
            fields['arguments']=None
            fields['place_review']=getattr(value,'_place_review',None)
            return fields
        if getattr(value,'tool_name',None)=='revise_daily_life_event':
            fields={key:getattr(value,key) for key in cls.model_fields if key not in ('daily_confirmation','daily_revision_review','place_review')}
            fields['arguments']=None
            fields['daily_revision_review']=getattr(value,'_daily_revision_review',None)
            return fields
        if getattr(value,'tool_name',None)=='record_daily_trace' and getattr(value,'requires_confirmation',False):
            from agent.daily_write_admission import confirmation_preview
            fields={key:getattr(value,key) for key in cls.model_fields if key not in ('daily_confirmation','daily_revision_review','place_review')}
            try:
                fields['daily_confirmation']=confirmation_preview(value)
                if hasattr(value,'_daily_review_source'):
                    fields['daily_confirmation']['source_text']=value._daily_review_source
            except (ValueError,TypeError,KeyError):fields['daily_confirmation']=None
            return fields
        return value

    daily_confirmation: dict[str, Any] | None = None
    daily_revision_review: dict[str, Any] | None = None
    place_review: dict[str, Any] | None = None

    @model_serializer(mode='wrap')
    def preserve_non_place_shape(self,handler):
        result=handler(self)
        if self.place_review is None:result.pop('place_review',None)
        return result

    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    message_id: UUID | None
    action_id: UUID
    tool_name: str | None
    action_type: GatewayActionType
    intent: str
    mode: ActionMode
    status: PlanStatus
    confidence: float
    requires_confirmation: bool
    execution_order: int
    idempotency_key: str
    confirmation_status: ConfirmationStatus
    confirmation_id: UUID | None
    confirmed_at: datetime | None
    rejected_at: datetime | None
    processing_started_at: datetime | None
    lease_expires_at: datetime | None
    attempt_count: int
    result: dict[str, Any] | None
    arguments: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    cancelled_at: datetime | None


class ExecuteActionResponse(BaseModel):
    """실행 결과와 재시도 가능 여부를 함께 반환합니다."""

    action: AgentActionResponse
    executor_called: bool
    fenced: bool
    can_retry: bool
