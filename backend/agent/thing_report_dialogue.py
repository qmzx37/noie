"""No new UI: existing chat resolves a named Thing or asks for explicit selection."""
import re
from uuid import UUID
from sqlalchemy import select
from models import ObjectAlias,ObjectIdentity,Message
from agent.thing_report_schemas import RECORD,REVISE
from agent.thing_report_parser import parse
from agent import thing_report_service as service

COMMANDS={'사물 기억을 보여줘','이 기억을 철회할게','이 기억을 다른 사물로 옮길게','이 사물을 교체할지 추천해줘'}


def requested(text):
    return text in COMMANDS or bool(re.fullmatch(r'\d+번 사물 (?:기억을 선택할게|기억 대상으로 정정할게)',text)) or text.startswith('기억을 정정할게') or parse(text) is not None


def available(db,owner,text):
    return list(dict.fromkeys(db.scalars(select(ObjectAlias.identity_id).join(ObjectIdentity,ObjectAlias.identity_id==ObjectIdentity.id)
        .where(ObjectAlias.user_id==owner,ObjectIdentity.user_id==owner,ObjectIdentity.kind=='thing',ObjectAlias.status=='active',
            ObjectAlias.deleted_at.is_(None),ObjectIdentity.deleted_at.is_(None),ObjectIdentity.status=='active',
            ObjectAlias.label!='').order_by(ObjectAlias.created_at,ObjectAlias.id).limit(101))))


def turn(db,request,context,principal,factory,state,text):
    from agent.object_dialogue import thing,prepare,review,action
    owner=principal.user_id;conversation=context.conversation_id
    def entry(ident):
        v,s=thing(db,principal,ident);return v,dict(id=str(ident),stamp=s)
    def selected():
        if len(state.get('things',[]))!=1:raise ValueError('thing_report_select_first')
        return UUID(state['things'][0]['id'])
    if text=='사물 기억을 보여줘':
        ident=selected();rows=service.reports(db,owner,identity_id=ident)
        rows=[v for v in rows if not v['withdrawn']]
        lines=[f'{i}번: '+ ' / '.join(f['quote'] for f in v['facts']) for i,v in enumerate(rows,1)]
        return '\n'.join(lines)+'\n“1번 사물 기억을 선택할게”로 대상을 지정해 주세요.',dict(phase='reports',things=[entry(ident)[1]],reports=[dict(id=v['id'],stamp=v['digest']) for v in rows])
    match=re.fullmatch(r'(\d+)번 사물 기억을 선택할게',text)
    if match:
        if state.get('phase')!='reports' or not 0<int(match[1])<=len(state['reports']):raise ValueError('thing_report_selection_invalid')
        ref=state['reports'][int(match[1])-1];value=service.current(db,owner,UUID(ref['id']))
        return '선택한 사용자 보고: '+' / '.join(f['quote'] for f in value['facts'])+'\n정정 내용이나 철회 의사를 알려 주세요. 아직 변경하지 않았어요.',dict(phase='report',things=state['things'],reports=[ref])
    if text=='이 기억을 다른 사물로 옮길게':
        if state.get('phase')!='report':raise ValueError('thing_report_selection_required')
        targets=[];lines=[]
        for ident in available(db,owner,text):
            if ident==selected():continue
            v,ref=entry(ident);targets.append(ref);lines.append(f'{len(targets)}번: '+v['reference']['primary_alias'])
        return '\n'.join(lines)+'\n“1번 사물 기억 대상으로 정정할게”로 선택해 주세요. 다른 경험은 이동하지 않아요.',{**state,'targets':targets,'phase':'report_targets'}
    relocation=re.fullmatch(r'(\d+)번 사물 기억 대상으로 정정할게',text)
    changing=text=='이 기억을 철회할게' or text.startswith('기억을 정정할게') or relocation
    if changing:
        if len(state.get('reports',[]))!=1:raise ValueError('thing_report_selection_required')
        value=service.current(db,owner,UUID(state['reports'][0]['id']))
        args=dict(report_id=value['id'],identity_id=value['identity_id'],expected_revision=value['revision'],expected_digest=value['digest'],operation='withdraw')
        if relocation:
            if state.get('phase')!='report_targets' or not 0<int(relocation[1])<=len(state.get('targets',[])):raise ValueError('thing_report_target_required')
            target=state['targets'][int(relocation[1])-1];v,_=entry(target['id'])
            args.update(operation='rebind',target_identity_id=target['id'],target_identity_revision=v['revision'])
        elif text.startswith('기억을 정정할게'):
            args.update(operation='correct',replacement=record_args(db,request,principal,selected(),request.text))
        aid=prepare(request,context,principal,factory,REVISE,args);db.expire_all()
        return review(db,principal,conversation,action(db,owner,conversation,aid))
    if text=='이 사물을 교체할지 추천해줘':
        from agent.thing_suggestion import build
        material=build(db,owner,selected(),request.text)
        state={'phase':'thing','things':[entry(selected())[1]],'object_suggestion':material}
        return material['reply'],state
    payload=parse(request.text)
    if payload is None:raise ValueError('thing_report_unresolved')
    if len(state.get('things',[]))==1:ident=selected()
    else:
        matches=[]
        for ident in available(db,owner,text):
            labels=list(db.scalars(select(ObjectAlias.label).where(ObjectAlias.identity_id==ident,ObjectAlias.status=='active')))
            if any(label in text for label in labels):matches.append(ident)
        if len(matches)!=1 or any(f.subject!='self' for f in payload.facts):
            return '어느 사물에 대한 보고인지 먼저 확인할게요. “사물 목록을 보여줘”로 정확한 대상을 선택해 주세요.',{}
        ident=matches[0]
    args=record_args(db,request,principal,ident,request.text)
    aid=prepare(request,context,principal,factory,RECORD,args)
    from agent.executor_service import execute_action
    outcome=execute_action(UUID(aid),owner,_daily_principal=principal)
    db.expire_all()
    if outcome.action.status!='completed':return review(db,principal,conversation,action(db,owner,conversation,aid))
    view,ref=entry(ident)
    return '선택한 사물의 사용자 보고로 기억했어요. 실제 구매·소유를 외부에서 인증한 뜻은 아니에요.',dict(phase='thing',things=[ref])


def record_args(db,request,principal,ident,text):
    from agent.object_dialogue import thing
    v,_=thing(db,principal,ident)
    aliases=list(db.scalars(select(ObjectAlias.label).where(ObjectAlias.user_id==principal.user_id,ObjectAlias.identity_id==ident,ObjectAlias.status=='active').order_by(ObjectAlias.id)))
    matches=[(text.find(label),label) for label in aliases if label in text]
    if not matches:raise ValueError('thing_report_named_target_required')
    start,label=min(matches,key=lambda x:(x[0],-len(x[1])))
    payload=parse(text)
    if payload is None:raise ValueError('thing_report_unresolved')
    return dict(identity_id=str(ident),identity_revision=v['revision'],target_span=dict(start=start,end=start+len(label)),
        payload=payload.model_dump(mode='json'),selection_ref=str(request.object_dialogue_ref) if request.object_dialogue_ref else None)
