"""Server-owned Object replacement advice. No model fact strings or external product claims."""
from uuid import UUID
from agent.thing_transition_schemas import digest
from agent.thing_report_service import reports,identity,temporal_state
from agent.recommendation_schemas import RecommendationArguments


def marked(decision):return isinstance(decision,dict) and 'object_suggestion' in decision


def build(db,owner,ident,question):
    if not any(word in question for word in ('교체','구매')) or not any(word in question for word in ('추천','판단','비교')):
        raise ValueError('thing_suggestion_purpose_unknown')
    target=identity(db,owner,ident)
    values=[r for r in reports(db,owner,identity_id=ident,purpose='RECOMMENDATION') if not r['withdrawn']]
    self_facts=[(r,f) for r in values for f in r['facts'] if f['subject']=='self' and f['basis']=='direct']
    current=temporal_state(values)
    evaluated=[(r,f) for r,f in self_facts if f['facet']=='evaluation']
    if 'evaluation' in current:evaluated=[(r,f) for r,f in evaluated if f['temporal']=='current' and f['value']==current['evaluation']]
    reasons=[(r,f) for r,f in evaluated if f['reason_text']]
    if not reasons or len(values)>4:raise ValueError('thing_suggestion_evidence_insufficient')
    if len({f['value'] for r,f in evaluated})>1:raise ValueError('thing_suggestion_evaluation_conflict')
    # Different facets remain separate: purchase never proves ownership.
    status='현재 소유·사용 상태를 이 기록만으로 확정하지 않아요. '
    if current.get('condition')=='working':status='현재 정상 작동한다는 사용자 보고가 있어요. '
    if current.get('ownership')=='not_owns':status+='현재 본인 소유가 아니라는 보고를 함께 고려해 주세요. '
    if any(f['facet']=='disposition' for r,f in self_facts):status+='판매·처분 보고는 과거 사용 경험과 구분했어요. '
    quote=' / '.join(dict.fromkeys(f['quote'] for r,f in reasons))
    purpose=' / '.join(dict.fromkeys(f['purpose_text'] for r,f in self_facts if f['purpose_text']))
    rationale=f'사용자가 지정한 {target["alias"]}의 직접 보고 “{quote}”를 참고했어요. '+status
    if any(r['history'] for r in values):rationale+='명시적인 기억 정정 이력을 반영했으며 원래 보고 문구는 그대로 인용했어요. '
    if purpose:rationale+='보고한 사용 목적: '+purpose+'. '
    rationale+='제품 사양·가격·고장 원인을 확인하거나 구매를 실행한 뜻은 아니에요.'
    operation='교체를 결정하기 전에 보고한 불편 이유와 사용 목적을 비교 기준으로 정리하고, 수리 후 계속 사용할지 새 구매 후보와 비교해 보세요.'
    disposed=[r['recorded_at'] for r,f in self_facts if f['facet']=='disposition']
    current_use=[r['recorded_at'] for r,f in self_facts if f['temporal']=='current' and f['facet'] in {'usage','ownership'}]
    if current.get('ownership')=='not_owns' or (disposed and (not current_use or max(disposed)>max(current_use))):
        operation='계속 보유한 기기라고 전제하지 말고, 새 구매 후보의 사용 목적과 보고한 불편 이유를 비교 항목으로 정리해 선택해 보세요.'
    elif current.get('condition')=='working':
        operation='현재 정상 작동한다는 보고를 바탕으로 불편이 계속되는지 먼저 확인하고, 실제 사용 목적과 교체 후보를 비교해 보세요.'
    elif current.get('condition')=='broken':
        operation='사용을 계속하기 전에 상태를 확인하고, 수리 가능 여부와 교체 후보를 보고한 사용 목적과 불편 이유에 맞춰 비교해 보세요.'
    args=RecommendationArguments(primary_action=operation,
        rationale=rationale,confidence=.7,recommendation_kind='direct')
    snapshot=dict(identity=target,reports=[dict(id=r['id'],digest=r['digest']) for r in values])
    return dict(version='object-replacement-v1',identity_id=str(ident),snapshot=snapshot,
        message_ids=sorted({r['message_id'] for r in values}),arguments=args.model_dump(mode='json'),
        reply=args.rationale+'\n- 선택 후보: '+args.primary_action)


def require_arguments(args,decision):
    if not marked(decision) or decision.get('source')!='object' or decision.get('status')!='ADOPTED':raise ValueError('thing_suggestion_contract_invalid')
    raw=decision['object_suggestion']
    # Rendered strings are re-derived from stored source material before persistence and reuse.
    if args!=RecommendationArguments.model_validate(raw['arguments']) or raw.get('version')!='object-replacement-v1':raise ValueError('thing_suggestion_arguments_changed')
    return raw


def validate_saved(db,action):
    decision=(action.metadata_ or {}).get('chat_delivery',{}).get('decision')
    if not marked(decision):return
    from models import Message
    source=db.get(Message,action.message_id,populate_existing=True)
    if source is None or source.user_id!=action.user_id or source.conversation_id!=action.conversation_id or source.role!='user':raise ValueError('thing_suggestion_source_changed')
    raw=decision['object_suggestion']
    if build(db,action.user_id,UUID(raw['identity_id']),source.content)!=raw:raise ValueError('thing_suggestion_memory_changed')


def evidence(material,owner):
    from types import SimpleNamespace
    return SimpleNamespace(domain='object',evidence_ref='object_reports',owner_id=owner,record_id=UUID(material['identity_id']),
        message_ids=tuple(UUID(x) for x in material['message_ids']),snapshot=material['snapshot'],usage='PRODUCT_USED',validity='VERIFIED_SOURCE')
