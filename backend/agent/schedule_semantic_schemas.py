"""Model proposals contain literal source spans, never resolved DB identities."""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field


class Closed(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class SourceSpan(Closed):
    start:int=Field(ge=0,le=1000)
    end:int=Field(ge=1,le=1000)
    text:str=Field(min_length=1,max_length=1000)


class SemanticScope(Closed):
    value:Literal['THIS_OCCURRENCE','THIS_AND_FOLLOWING','ENTIRE_SERIES']
    source:SourceSpan


class TitleSpan(SourceSpan):
    text:str=Field(min_length=1,max_length=120)


class CreateProposal(Closed):
    kind:Literal['CREATE']
    title:TitleSpan
    times:list[SourceSpan]=Field(min_length=1,max_length=8)
    recurrence:SourceSpan|None
    directive:SourceSpan
    conditions:list[SourceSpan]=Field(max_length=8)


class ReadProposal(Closed):
    kind:Literal['READ']
    times:list[SourceSpan]=Field(min_length=1,max_length=8)
    directive:SourceSpan
    conditions:list[SourceSpan]=Field(max_length=8)


class UpdateProposal(Closed):
    kind:Literal['UPDATE']
    target:SourceSpan
    times:list[SourceSpan]=Field(min_length=1,max_length=8)
    scope:SemanticScope|None
    directive:SourceSpan
    conditions:list[SourceSpan]=Field(max_length=8)


class CancelProposal(Closed):
    kind:Literal['CANCEL']
    target:SourceSpan
    times:list[SourceSpan]=Field(max_length=8)
    scope:SemanticScope|None
    directive:SourceSpan
    conditions:list[SourceSpan]=Field(max_length=8)


class MentionProposal(Closed):
    kind:Literal['MENTION']
    reason:Literal['reported_plan','not_an_instruction']


class ClarifyProposal(Closed):
    kind:Literal['CLARIFY']
    operation:Literal['CREATE','READ','UPDATE','CANCEL']|None
    missing:list[Literal['target','date','clock','meridiem','scope','title','condition','unsupported']]=Field(min_length=1,max_length=8)


class ScheduleSemanticEnvelope(Closed):
    profile:Literal['schedule-semantic-v1']
    source:Literal['current']
    proposal:CreateProposal|ReadProposal|UpdateProposal|CancelProposal|MentionProposal|ClarifyProposal
