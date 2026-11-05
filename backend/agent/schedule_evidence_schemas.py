"""Schedule 운영 기록의 읽기 전용 근거 계약. 모델 출력이나 H1 봉인이 아닙니다."""
from datetime import timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from pydantic import AwareDatetime,BaseModel,ConfigDict,Field,model_validator

SHA=r'^[a-f0-9]{64}$'

class Contract(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)

class EvidenceWindow(Contract):
    from_at:AwareDatetime
    to_at:AwareDatetime
    timezone_name:str='Asia/Seoul'

    @model_validator(mode='after')
    def bounded(self):
        try:ZoneInfo(self.timezone_name)
        except ZoneInfoNotFoundError:raise ValueError('Unknown IANA timezone') from None
        if not timedelta(0)<self.to_at-self.from_at<=timedelta(days=31):
            raise ValueError('A positive window of at most 31 days is required')
        return self

class ScheduleOrigin(Contract):
    action_record_id:UUID
    action_id:UUID
    operation:str
    scope:Literal['CREATE','SINGLE','THIS_OCCURRENCE','THIS_AND_FOLLOWING','ENTIRE_SERIES']
    occurrence_index:int|None=None
    message_id:UUID
    conversation_id:UUID
    source_sha256:str=Field(pattern=SHA)
    policy_sha256:str=Field(pattern=SHA)
    action_sha256:str=Field(pattern=SHA)
    reported_at:AwareDatetime
    recorded_at:AwareDatetime

class ScheduleSourceBinding(Contract):
    version:Literal['schedule-source-v1']='schedule-source-v1'
    domain:Literal['schedule']='schedule'
    owner_id:UUID
    source_ref:str=Field(min_length=1,max_length=64)
    kind:Literal['single','occurrence']
    schedule_id:UUID|None=None
    series_id:UUID|None=None
    occurrence_id:UUID|None=None
    occurrence_index:int|None=Field(default=None,ge=1)
    revision:int=Field(ge=1)
    record_created_at:AwareDatetime
    record_updated_at:AwareDatetime
    segment_id:UUID|None=None
    segment_revision:int|None=None
    exception_id:UUID|None=None
    exception_revision:int=Field(default=0,ge=0)
    original_start_at:AwareDatetime|None=None
    original_start_basis:Literal['EXCEPTION_ANCHOR','CURRENT_SEGMENT_GRID','NOT_APPLICABLE']='NOT_APPLICABLE'
    record_sha256:str=Field(pattern=SHA)
    origins:tuple[ScheduleOrigin,...]=Field(min_length=1,max_length=64)
    trust:Literal['VERIFIED_OPERATIONAL_RECORD_NOT_REAL_WORLD_FACT']='VERIFIED_OPERATIONAL_RECORD_NOT_REAL_WORLD_FACT'
    usage:Literal['NOT_SUPPLIED']='NOT_SUPPLIED'

class ScheduleEvidence(Contract):
    source:ScheduleSourceBinding
    title:str=Field(min_length=1,max_length=120)
    start_at:AwareDatetime
    end_at:AwareDatetime|None
    location:str|None=Field(default=None,max_length=240)
    status:Literal['active','cancelled']
    source_timezone_name:str|None=None
    window:EvidenceWindow
    captured_at:AwareDatetime

class ScheduleSnapshot(Contract):
    version:Literal['schedule-snapshot-v1']='schedule-snapshot-v1'
    owner_id:UUID
    window:EvidenceWindow
    captured_at:AwareDatetime
    complete:Literal[True]=True
    items:tuple[ScheduleEvidence,...]=Field(max_length=64)
    sha256:str=Field(pattern=SHA)

class SnapshotCheck(Contract):
    status:Literal['FRESH','STALE','EXPIRED','INVALID','FORBIDDEN','UNAVAILABLE']
    reason:str
    changed_refs:tuple[str,...]=()

class ScheduleEvidenceRead(Contract):
    status:Literal['READ_ONLY','NEEDS_CLARIFICATION','FORBIDDEN','UNAVAILABLE']
    question_kind:Literal['LIST','EXISTS','AVAILABILITY','CANCELLATION','UNKNOWN']
    reply:str
    snapshot:ScheduleSnapshot|None=None
    conclusion:Literal['LISTED','FOUND','NOT_FOUND_IN_WINDOW','NO_RECORDED_OVERLAP','RECORDED_OVERLAP','UNKNOWN_DURATION','CANCELLED_ONLY','ACTIVE_AND_CANCELLED','UNKNOWN']='UNKNOWN'
    h1_status:Literal['UNSUPPORTED_SCHEDULE_DOMAIN','SCHEDULE_H1_BOUND']='UNSUPPORTED_SCHEDULE_DOMAIN'
    model_supplied:Literal[False]=False
    delivery_consistency:Literal['READ_TIME_ONLY_NOT_ATOMIC_CHAT_COMPLETION','H1_SOURCE_RECEIPT_BOUND']='READ_TIME_ONLY_NOT_ATOMIC_CHAT_COMPLETION'
