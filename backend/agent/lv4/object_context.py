"""Purpose-filtered Object read projection; private origins never enter model input."""
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID
from pydantic import PrivateAttr
from sqlalchemy import select
from .schemas import ContractModel, ShortText
from agent.thing_transition_schemas import digest
from agent.place_read_scope import readonly


class ObjectContext(ContractModel):
    label: ShortText
    summary: ShortText
    _origin: object = PrivateAttr(default=None)


_question_sources=ContextVar('object_question_sources',default={})


@contextmanager
def question_scope(objects):
    """DTO 재검사가 지우는 비공개 원천은 한 번의 판단 실행에서만 보존합니다."""
    sources={}
    for item in objects:
        origin=item._origin
        if isinstance(origin,dict):sources[(origin.get('question'),digest(item.model_dump()))]=origin
    token=_question_sources.set(sources)
    try:yield
    finally:_question_sources.reset(token)


def named(label, question):
    return bool(re.search(r'(?<![\w])'+re.escape(label)+r'(?=$|\s|[?.!,;]|은|는|이|가|을|를|의|으로|로|에서|와|과)', question))


def question_reference(item, question):
    """표시명 대신 서버의 단일 Identity 선택을 참조합니다. 실행 권한은 아닙니다."""
    origin=item._origin or _question_sources.get().get((question,digest(item.model_dump())))
    if (not isinstance(origin,dict) or origin.get('question')!=question
            or origin.get('projection')!=item.model_dump() or origin.get('purpose')!='RECOMMENDATION'):
        return None
    try:
        identity_id=str(UUID(origin['identity']));UUID(origin['owner'])
    except (KeyError,TypeError,ValueError):return None
    return dict(identity_id=identity_id,question_sha256=digest(question))


def unresolved_reference(question):
    return bool(requested_facets(question) and re.search(r'(?<![\w])(?:그|이|저)\s*(?:사물|기기|물건|제품)(?=$|\s|은|는|이|가|을|를|의|[?.!])',question))


def selection(db, owner, question):
    from models import ObjectAlias, ObjectIdentity
    rows=list(db.execute(select(ObjectAlias.identity_id,ObjectAlias.label).join(ObjectIdentity,ObjectIdentity.id==ObjectAlias.identity_id).where(
        ObjectAlias.user_id==owner,ObjectIdentity.user_id==owner,ObjectIdentity.kind=='thing',ObjectIdentity.status=='active',
        ObjectIdentity.deleted_at.is_(None),ObjectAlias.status=='active',ObjectAlias.deleted_at.is_(None)).limit(101)))
    if len(rows)>100:raise ValueError('object_context_alias_budget')
    matches={ident for ident,label in rows if label and named(label,question)}
    return matches


def requested_facets(question):
    """Bounded read topics, not a report/ownership classifier."""
    facets=set()
    for words, kinds in ((('소유','내 것','가지고'),('ownership',)),(('구매','사고','살','계획','희망'),('purchase_intent','purchase')),
            (('사용','쓰','용도','목적'),('usage','evaluation')), (('고장','수리','상태','작동'),('condition','repair')),
            (('처분','팔','판매'),('disposition',)), (('평가','불편','만족','이유','경험','어땠'),('evaluation',))):
        if any(w in question for w in words):facets.update(kinds)
    if any(w in question for w in ('교체','비교','추천')):facets.update(('ownership','usage','condition','repair','disposition','evaluation'))
    if any(w in question for w in ('기억','대해 알려')):
        from agent.thing_report_schemas import VALUES
        facets.update(VALUES)
    return facets


@readonly
def read(db, owner, question, *, purpose='GENERAL_PERSONALIZATION', _matches=None):
    """Only one exact named Identity; no last-mentioned/pronoun/label-equality inference."""
    from agent.thing_report_service import reports, temporal_state, current_use_unavailable
    facets=requested_facets(question)
    if not facets:return []
    matches=selection(db,owner,question) if _matches is None else _matches
    if len(matches)!=1:return []
    ident=next(iter(matches));proofs={}
    values=[r for r in reports(db,owner,identity_id=ident,purpose=purpose,_identity_proofs=proofs) if not r['withdrawn']]
    if not values:return []
    target=proofs[ident]
    state=temporal_state(values)
    facts=[(r,f) for r in values for f in r['facts'] if f['facet'] in facets and f['subject']=='self' and f['basis']=='direct']
    # Current state is a projection, not an old quote restated as current fact.
    current={k:v for k,v in state.items() if k in facets}
    history=[]
    ordered=sorted(facts,key=lambda pair:pair[0]['reported_at'],reverse=True)
    if any(word in question for word in ('평가','불편','만족','이유','경험')):
        # A bounded projection must retain the requested reason, not only newer state updates.
        ordered.sort(key=lambda pair:not (pair[1]['facet']=='evaluation' and pair[1]['reason_text']))
    for r,f in ordered:
        if len(history)==3:break
        if f['temporal']=='current' and current.get(f['facet'])!=f['value']:continue
        history.append(dict(kind=f['facet'],value=f['value'],scope=f['temporal'],quote=f['quote'],
            reason=f['reason_text'],purpose=f['purpose_text'],reported_at=r['reported_at']))
    if not history and not current:return []
    data=dict(user_reported=True,current=current,history=history,unknown_is_not_false=True)
    summary=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    # Do not truncate quotes into a different proposition.
    while len(summary)>500 and history:
        history.pop();summary=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    if len(summary)>500:return []
    item=ObjectContext(label=target['alias'],summary=summary)
    item._origin=dict(owner=str(owner),identity=str(ident),purpose=purpose,question=question,
        snapshot=digest(dict(identity=target,reports=[(r['id'],r['digest']) for r in values])),
        use_unavailable=current_use_unavailable(values,state),
        projection=item.model_dump(),messages=sorted({r['message_id'] for r in values}))
    return [item]


def revalidate(db, owner, origin):
    if not isinstance(origin,dict) or origin.get('owner')!=str(owner):raise ValueError('object_context_owner_changed')
    rows=read(db,owner,origin['question'],purpose=origin['purpose'])
    if len(rows)!=1 or rows[0]._origin!=origin:raise ValueError('object_context_changed')
    return rows[0]


def provider(factory):
    def load(owner,question,reference_time):
        with factory() as db,db.no_autoflush:
            return [dict(**r.model_dump(),_object_origin=r._origin) for r in read(db,owner,question,purpose='RECOMMENDATION')]
    return load


KEY='object_context_v1'


def bind(db,context,reply,origins):
    from models import Message
    from chat_request_lifecycle import guard_context
    for origin in origins:revalidate(db,context.user_id,origin)
    guard_context(db,context)
    message=db.get(Message,context.user_message_id,populate_existing=True)
    if message.user_id!=context.user_id or message.conversation_id!=context.conversation_id:raise ValueError('object_context_source_changed')
    message.metadata_={**message.metadata_,KEY:dict(origins=origins,input=digest(message.content),reply=digest(reply))}


def verify_response(db,context,assistant,response):
    from models import Message
    source=db.get(Message,context.user_message_id,populate_existing=True)
    material=(source.metadata_ or {}).get(KEY) if source else None
    if material is None:return
    if (source.user_id!=context.user_id or source.conversation_id!=context.conversation_id or material['input']!=digest(source.content)
            or material['reply']!=digest(assistant.content) or assistant.content!=response.get('reply')):raise ValueError('object_context_response_changed')
    for origin in material['origins']:revalidate(db,context.user_id,origin)
