"""Bounded temporal clarification, read-only preview and approval submission."""
from datetime import date as CalendarDate
from typing import Literal
from uuid import UUID
from pydantic import AwareDatetime,BaseModel,ConfigDict,Field
from agent.schedule_recurrence_schemas import RecurrenceRule,Scope


class ClarificationAnswers(BaseModel):
    model_config=ConfigDict(extra='forbid')
    target_kind:Literal['single','series']|None=None
    target_id:UUID|None=None
    target_revision:int|None=Field(default=None,ge=1)
    occurrence_index:int|None=Field(default=None,ge=1)
    occurrence_id:UUID|None=None
    exception_revision:int|None=Field(default=None,ge=0)
    scope:Scope|None=None
    date:CalendarDate|None=None
    meridiem:Literal['AM','PM']|None=None
    start_at:AwareDatetime|None=None
    end_at:AwareDatetime|None=None
    title:str|None=Field(default=None,min_length=1,max_length=120)
    duration_minutes:int|None=Field(default=None,ge=1,le=10080)
    recurrence:RecurrenceRule|None=None
    conflict_check_until:AwareDatetime|None=None


class ClarificationState(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version:Literal['schedule-clarification-v1']='schedule-clarification-v1'
    user_id:UUID
    request_id:UUID
    text:str=Field(min_length=1,max_length=1000)
    reference_at:AwareDatetime|None=None
    timezone_name:str
    answers:ClarificationAnswers
    review_from:AwareDatetime|None=None
    review_to:AwareDatetime|None=None
    conversation_id:UUID|None=None
    message_id:UUID|None=None


class InterpretScheduleRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    user_id:UUID
    request_id:UUID
    text:str=Field(min_length=1,max_length=1000)
    reference_at:AwareDatetime|None=None
    timezone_name:str|None=None
    review_from:AwareDatetime|None=None
    review_to:AwareDatetime|None=None
    answers:ClarificationAnswers=Field(default_factory=ClarificationAnswers)
    state:ClarificationState|None=None
    conversation_id:UUID|None=None
    message_id:UUID|None=None


class ScheduleCandidate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    user_id:UUID
    request_id:UUID
    tool_name:Literal['create_schedule','update_schedule','delete_schedule','create_schedule_series','update_schedule_series','cancel_schedule_series']
    arguments:dict
    timezone_name:str='Asia/Seoul'
    reference_at:AwareDatetime|None=None
    input_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    review_from:AwareDatetime|None=None
    review_to:AwareDatetime|None=None
    conversation_id:UUID|None=None
    message_id:UUID|None=None


class PrepareSchedulePreviewRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    candidate:ScheduleCandidate
    preview_digest:str=Field(pattern=r'^[0-9a-f]{64}$')
