"""Explicit Schedule chat continuation; approval never inferred from a generic yes."""
from typing import Literal
from uuid import UUID
from pydantic import AwareDatetime,BaseModel,ConfigDict,Field,model_validator
from agent.schedule_preview_schemas import ClarificationAnswers,ClarificationState,ScheduleCandidate


class ScheduleChatApproval(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action_id:UUID
    confirmation_id:UUID
    preview_digest:str=Field(pattern=r'^[0-9a-f]{64}$')


class ScheduleChatInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    phase:Literal['ROUTE','SUBMIT','APPROVE']='ROUTE'
    flow_id:UUID|None=None
    origin_message_id:UUID|None=None
    reference_at:AwareDatetime|None=None
    timezone_name:str|None=None
    review_from:AwareDatetime|None=None
    review_to:AwareDatetime|None=None
    state:ClarificationState|None=None
    answers:ClarificationAnswers=Field(default_factory=ClarificationAnswers)
    candidate:ScheduleCandidate|None=None
    preview_digest:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')
    approval:ScheduleChatApproval|None=None
    context_profile:Literal['CURRENT_REQUEST_ONLY','STATE','RELATIONSHIP','STATE_RELATIONSHIP']='CURRENT_REQUEST_ONLY'

    @model_validator(mode='after')
    def phase_fields(self):
        if self.phase!='ROUTE' or self.state is not None or self.origin_message_id is not None:
            if self.flow_id is None or self.origin_message_id is None:raise ValueError('Original Schedule flow and Message are required')
        if self.phase=='SUBMIT' and (self.candidate is None or self.preview_digest is None):raise ValueError('Reviewed preview required')
        if self.phase=='APPROVE' and self.approval is None:raise ValueError('Explicit bound approval required')
        if self.phase=='ROUTE' and any(value is not None for value in (self.candidate,self.preview_digest,self.approval)):
            raise ValueError('ROUTE cannot approve or submit a mutation')
        return self


class ScheduleChatResult(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version:Literal['schedule-chat-v1']='schedule-chat-v1'
    status:Literal['NEEDS_CLARIFICATION','PREVIEW_READY','BLOCKED','READ_ONLY','MENTION','PENDING_APPROVAL','EXECUTED','FAILED','REJECTED','NOT_SUPPORTED','UNAVAILABLE']
    intent:str
    flow_id:UUID|None=None
    origin_message_id:UUID|None=None
    origin_reference_at:AwareDatetime|None=None
    origin_timezone_name:str|None=None
    turn_fingerprint:str=Field(pattern=r'^[0-9a-f]{64}$')
    interpretation:dict|None=None
    semantic:dict|None=None
    action:dict|None=None
    schedules:list[dict]=Field(default_factory=list,max_length=20)
    read_window:dict|None=None
    capabilities:dict
    questions:list[str]=Field(default_factory=list,max_length=3)
