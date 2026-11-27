"""Typed source spans, independent facets and immutable revision intents."""
from typing import Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,model_validator
from agent.object_reference_schemas import SourceSpan

RECORD='record_thing_report'
REVISE='revise_thing_report'
TOOLS=(RECORD,REVISE)
VALUES={'ownership':{'owns','not_owns'},'purchase_intent':{'wish','plan'},'purchase':{'bought'},
    'usage':{'using','not_using'},'condition':{'broken','working'},'repair':{'repaired'},
    'disposition':{'sold','disposed'},'evaluation':{'positive','negative'}}


class Fact(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    facet:Literal['ownership','purchase_intent','purchase','usage','condition','repair','disposition','evaluation']
    value:Literal['owns','not_owns','wish','plan','bought','using','not_using','broken','working','repaired','sold','disposed','positive','negative']
    subject:Literal['self','other']
    basis:Literal['direct','hearsay']
    temporal:Literal['past','current','future','unspecified']
    span:SourceSpan
    reason:SourceSpan|None=None
    purpose:SourceSpan|None=None

    @model_validator(mode='after')
    def valid_pair(self):
        if self.value not in VALUES[self.facet] or (self.facet=='purchase_intent' and self.temporal!='future'):
            raise ValueError('thing_fact_pair_invalid')
        return self


class ReportPayload(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    facts:tuple[Fact,...]=Field(min_length=1,max_length=8)


class RecordReport(BaseModel):
    model_config=ConfigDict(extra='forbid')
    identity_id:UUID
    identity_revision:int=Field(strict=True,ge=1)
    target_span:SourceSpan
    selection_ref:UUID|None=None
    payload:ReportPayload


class ReviseReport(BaseModel):
    model_config=ConfigDict(extra='forbid')
    report_id:UUID
    identity_id:UUID
    expected_revision:int=Field(strict=True,ge=1)
    expected_digest:str=Field(pattern='^[a-f0-9]{64}$')
    operation:Literal['correct','withdraw','rebind']
    target_identity_id:UUID|None=None
    target_identity_revision:int|None=Field(default=None,strict=True,ge=1)
    replacement:RecordReport|None=None

    @model_validator(mode='after')
    def shape(self):
        if (self.operation=='correct')!=(self.replacement is not None) or (self.operation=='rebind')!=(self.target_identity_id is not None and self.target_identity_revision is not None):
            raise ValueError('thing_report_revision_shape')
        if self.operation!='rebind' and (self.target_identity_id is not None or self.target_identity_revision is not None):raise ValueError('unexpected_target')
        if self.operation=='correct' and self.replacement.identity_id!=self.identity_id:raise ValueError('correction_cannot_move_identity')
        return self
