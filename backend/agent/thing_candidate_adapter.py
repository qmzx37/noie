"""Model proposals carry spans, never Identity/revision/approval authority."""
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, model_validator
from agent.object_reference_schemas import SourceSpan
from agent.thing_report_schemas import ReportPayload, RECORD, REVISE


class ObjectCandidate(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    operation:Literal['record','correct','withdraw']
    target_span:SourceSpan
    payload:ReportPayload|None

    @model_validator(mode='after')
    def shape(self):
        if (self.operation=='withdraw')!=(self.payload is None):raise ValueError('object_candidate_shape')
        return self


def for_current_report(request,owner,factory):
    """Reuse source-only Orchestrator output before opening the dialogue transaction."""
    from agent.thing_report_parser import parse
    from agent.lv4.object_context import selection
    if parse(request.text) is None:return None
    with factory() as db:
        if not selection(db,owner,request.text):return None
    from chat_agent_integration_service import orchestrate_with_openai
    try:
        routing=orchestrate_with_openai(request.text,[])
    except ValueError:
        # Malformed/contradictory structured output is not an offline fallback.
        raise
    except Exception:
        # Existing source-verified deterministic Record remains available offline.
        return None
    return routing.object_candidate


def adapt(db,request,principal,state,candidate):
    from agent.lv4.object_context import selection
    from agent.thing_report_parser import verify
    from agent.thing_report_dialogue import record_args
    from agent.thing_report_service import current
    text=request.text;candidate=ObjectCandidate.model_validate(candidate)
    start,end=candidate.target_span.start,candidate.target_span.end
    if end>len(text):raise ValueError('object_candidate_span')
    matches=selection(db,principal.user_id,text[start:end])
    selected=state.get('things',[])
    if len(selected)==1:
        ident=UUID(selected[0]['id'])
        if ident not in matches:raise ValueError('object_candidate_target_changed')
    elif len(matches)==1:ident=next(iter(matches))
    else:raise ValueError('object_candidate_target_ambiguous')
    if candidate.operation=='withdraw':
        if text.strip().rstrip('.')!='이 기억을 철회할게':raise ValueError('object_candidate_withdraw_intent_unconfirmed')
    else:
        verify(text,candidate.payload)
        args=record_args(db,request,principal,ident,text)
        if args['target_span']!=candidate.target_span.model_dump():raise ValueError('object_candidate_target_span_changed')
    if candidate.operation=='record':return RECORD,args
    if len(state.get('reports',[]))!=1:raise ValueError('object_candidate_report_selection_required')
    report=current(db,principal.user_id,UUID(state['reports'][0]['id']))
    if report['identity_id']!=str(ident) or report['digest']!=state['reports'][0]['stamp']:raise ValueError('object_candidate_revision_changed')
    if candidate.operation=='correct' and not text.startswith('기억을 정정할게'):raise ValueError('object_candidate_correction_intent_unconfirmed')
    return REVISE,dict(report_id=report['id'],identity_id=str(ident),expected_revision=report['revision'],expected_digest=report['digest'],
        operation=candidate.operation,**({'replacement':args} if candidate.operation=='correct' else {}))
