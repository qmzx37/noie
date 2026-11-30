"""서버 대기 요청에 결속된 사물 채팅. 모델 해석은 승인 권한이 아닙니다."""
import re
from datetime import datetime,timedelta,timezone
from uuid import UUID
from sqlalchemy import select
from fastapi import HTTPException
from auth_context import AuthPrincipal
from models import AgentAction,Message,ChatRequestRecord,ObjectAlias
from models.thing_identity_transition import ThingIdentityTransition as Plan
from agent.thing_transition_schemas import PREPARE_TOOL,TransitionReceipt,digest
from agent.thing_apply_schemas import APPLY_TOOL,ApplyTransitionArguments
from agent.thing_management_schemas import ARGUMENTS,ADD_ALIAS_TOOL,PRIMARY_TOOL
from agent.thing_report_schemas import RECORD as REPORT_RECORD,REVISE as REPORT_REVISE
from agent.place_read_scope import readonly

KEY='object_dialogue_v1'
APPROVAL='object_dialogue_approval_v1'
APPROVE={'이 사물 변경을 승인할게','이 사물 변경을 승인해줘'}
REJECT={'이 사물 변경은 안 할게'}
RETRY={'이 사물 변경을 다시 실행해줘'}
ROOT={'사물 목록을 보여줘','사물 변경 요청을 보여줘'}


def norm(text):return text.strip().rstrip('.!。').strip()


def command(text):
    return text in ROOT|APPROVE|REJECT|RETRY|{'이 사물의 연결을 정정할게','이 사물에 대해 알려줘','이 정정 계획을 적용할게'} or bool(
        re.fullmatch(r'\d+번 (?:사물을 선택할게|연결을 정정할게|대상으로 옮겨줘|사물 변경을 확인할게)',text)
        or re.fullmatch(r'사물 (?:별칭을|대표명을) "[^"\n]{1,100}"(?:로|으로) (?:추가해줘|바꿔줘)',text))


def thing(db,principal,ident):
    from agent.thing_app_service import read_thing
    value=read_thing(db,principal,UUID(str(ident))).model_dump(mode='json')
    from models import ObjectIdentity
    from agent.thing_correction_service import request_message
    identity=db.get(ObjectIdentity,UUID(str(ident)))
    origin=db.get(AgentAction,identity.agent_action_id)
    request_message(db,principal.user_id,origin.conversation_id,origin.message_id)
    return value,digest(value)


def action(db,owner,conversation,ident):
    value=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(str(ident)),AgentAction.user_id==owner,
        AgentAction.conversation_id==conversation,AgentAction.tool_name.in_((PREPARE_TOOL,APPLY_TOOL,REPORT_RECORD,REPORT_REVISE,*ARGUMENTS))))
    if value is None:raise ValueError('object_action_unavailable')
    return value


def stamp(row):
    from agent.thing_correction_service import review_digest
    return review_digest(row)


def validate_approval(db,row):
    value=(row.metadata_ or {}).get(APPROVAL)
    if value is None:
        if (row.metadata_ or {}).get('object_chat_required_v1'):raise ValueError('object_chat_approval_required')
        return
    from agent.thing_correction_service import request_message
    source=request_message(db,row.user_id,row.conversation_id,UUID(value['message']))
    prior=db.get(ChatRequestRecord,UUID(value['parent']))
    if prior is None or prior.status!='completed' or prior.conversation_id!=row.conversation_id:raise ValueError('object_question_unavailable')
    original=request_message(db,row.user_id,row.conversation_id,prior.user_message_id)
    material=(original.metadata_ or {}).get(KEY,{})
    if (digest(source.content)!=value['input'] or norm(source.content) not in (REJECT if value['rejected'] else APPROVE)
            or digest(original.content)!=material.get('input') or prior.response.get('object_dialogue_digest')!=digest(dict(state=material.get('state'),parent=material.get('parent')))
            or material.get('state',{}).get('action')!=str(row.action_id) or material['state'].get('stamp')!=value['stamp']):
        raise ValueError('object_chat_approval_changed')
    assistant=db.get(Message,prior.assistant_message_id)
    if assistant is None or assistant.content!=prior.response.get('reply') or digest(assistant.content)!=material.get('reply'):
        raise ValueError('object_question_changed')


@readonly
def validate_state(db,principal,conversation,state):
    if not timedelta(0)<=datetime.now(timezone.utc)-datetime.fromisoformat(state['at'])<=timedelta(minutes=15):raise ValueError('object_question_expired')
    for entry in [*state.get('things',[]),*state.get('targets',[])]:
        _,current=thing(db,principal,entry['id'])
        if current!=entry['stamp']:raise ValueError('object_revision_changed')
    for entry in state.get('reports',[]):
        from agent.thing_report_service import current
        if current(db,principal.user_id,UUID(entry['id']))['digest']!=entry['stamp']:raise ValueError('thing_report_changed')
    for entry in state.get('requests',[]):
        row=action(db,principal.user_id,conversation,entry['id'])
        if stamp(row)!=entry['stamp']:raise ValueError('object_review_changed')
        review(db,principal,conversation,row)
    if state.get('action'):
        row=action(db,principal.user_id,conversation,state['action'])
        if stamp(row)!=state['stamp']:raise ValueError('object_review_changed')
        from agent.object_action_admission import confirm_source,validate_execution
        if row.status=='pending_confirmation':confirm_source(db,row)
        elif row.status in {'ready','failed','completed'}:validate_execution(db,row)
        else:raise ValueError('object_action_not_reviewable')


@readonly
def verify(db,context,assistant,response):
    source=db.get(Message,context.user_message_id,populate_existing=True)
    material=(source.metadata_ or {}).get(KEY) if source else None
    if material is None:
        if response.get('object_dialogue'):raise ValueError('object_receipt_missing')
        return
    from agent.thing_correction_service import request_message
    request_message(db,context.user_id,context.conversation_id,source.id)
    if (not response.get('object_dialogue') or material['input']!=digest(source.content)
            or material['reply']!=digest(assistant.content) or response.get('reply')!=assistant.content
            or response.get('object_dialogue_digest')!=digest(dict(state=material['state'],parent=material['parent']))
            or response.get('request_id')!=str(context.request_id) or response.get('user_message_id')!=str(source.id)
            or response.get('conversation_id')!=str(context.conversation_id)):
        raise ValueError('object_receipt_changed')
    validate_state(db,AuthPrincipal(context.user_id),context.conversation_id,material['state'])
    if material['state'].get('object_suggestion'):
        from agent.thing_suggestion import build
        raw=material['state']['object_suggestion']
        if build(db,context.user_id,UUID(raw['identity_id']),source.content)!=raw:raise ValueError('thing_suggestion_memory_changed')


def previous(db,principal,context,ref):
    row=db.get(ChatRequestRecord,ref)
    if row is None or row.conversation_id!=context.conversation_id or row.status!='completed':raise ValueError('object_question_missing')
    source=db.get(Message,row.user_message_id);assistant=db.get(Message,row.assistant_message_id)
    if source is None or source.user_id!=principal.user_id or assistant is None:raise ValueError('object_question_owner')
    from types import SimpleNamespace
    from agent.recommendation_service import verify_completed_sealed_chat
    verify_completed_sealed_chat(db,SimpleNamespace(user_id=principal.user_id,conversation_id=row.conversation_id,
        user_message_id=row.user_message_id,request_id=row.request_id),assistant,row.response)
    return source.metadata_[KEY]['state']


def cached(request,response,principal,factory):
    if not response.get('object_dialogue'):return
    if not isinstance(principal,AuthPrincipal) or (request.conversation_id is not None and str(request.conversation_id)!=response.get('conversation_id')):raise ValueError('object_cached_owner')
    with factory() as db:
        source=db.get(Message,UUID(response['user_message_id']))
        if source is None or source.user_id!=principal.user_id or str(source.conversation_id)!=response.get('conversation_id') or source.metadata_.get(KEY,{}).get('parent')!=(str(request.object_dialogue_ref) if request.object_dialogue_ref else None):
            raise ValueError('object_cached_parent_changed')


def prepare(request,context,principal,factory,tool,args):
    from agent.tool_gateway import create_tool_plan
    from agent.tool_schemas import ToolPlanRequest
    from agent.action_schemas import PersistActionPlanRequest
    from agent.action_service import persist_action_plan
    from uuid import uuid5
    plans=create_tool_plan(ToolPlanRequest(actions=[dict(action_id=uuid5(context.request_id,tool),type='object',intent=tool,mode='record' if tool==REPORT_RECORD else 'execute',reason='Explicit source-bound object chat',
        confidence=1,requires_confirmation=tool!=REPORT_RECORD,execution_order=1,arguments=args)])).plans
    with factory() as db:
        plan=plans[0]
        saved=persist_action_plan(db,PersistActionPlanRequest(user_id=principal.user_id,conversation_id=context.conversation_id,
            message_id=context.user_message_id,plans=[plan]))[0]
        if tool!=REPORT_RECORD:saved.metadata_={**saved.metadata_,'object_chat_required_v1':True}
        db.commit()
        return str(saved.action_id)


@readonly
def review(db,principal,conversation,row):
    from agent.object_action_admission import confirm_source,validate_execution
    if row.status=='pending_confirmation':confirm_source(db,row)
    else:validate_execution(db,row)
    if row.tool_name==REPORT_RECORD and row.status in {'ready','failed'}:
        return '사물 보고 저장의 완료를 확인하지 못했어요. 자동 재시도하지 않아요. “이 사물 변경을 다시 실행해줘”로 같은 보고 저장을 수동 복구할 수 있어요.',dict(phase='review',action=str(row.action_id),stamp=stamp(row),things=[])
    args=row.arguments
    if row.tool_name==PREPARE_TOOL:ids=[args['source_identity_id'],args['target_identity_id']]
    elif row.tool_name==APPLY_TOOL:
        plan=db.get(Plan,UUID(args['transition_id']));ids=[str(plan.source_identity_id),str(plan.target_identity_id)]
    else:ids=[args['target_identity_id'] if row.tool_name==REPORT_REVISE and row.status=='completed' and args['operation']=='rebind' else args['identity_id']]
    views=[thing(db,principal,i) for i in ids]
    state=dict(phase='review',action=str(row.action_id),stamp=stamp(row),things=[dict(id=i,stamp=s) for i,(_,s) in zip(ids,views)])
    if row.status=='completed':
        if row.tool_name==PREPARE_TOOL:
            return '정정 계획은 저장됐어요. 적용 여부는 별도 승인 대상이에요. “이 정정 계획을 적용할게”로 적용 검토를 요청할 수 있어요.',state
        return '이 사물 변경은 이미 처리됐어요. 같은 실행을 반복하지 않았어요.',state
    if row.status in {'ready','failed'}:return '완료 결과를 확인하지 못했어요. 자동 재시도하지 않아요. “이 사물 변경을 다시 실행해줘”로 수동 복구할 수 있어요.',state
    labels=[v['reference']['primary_alias'] for v,_ in views]
    if row.tool_name==PREPARE_TOOL:detail=f'{labels[0]}에서 {labels[1]}로 선택한 연결 한 건을 정정할 계획이에요. 이 승인은 계획 저장만 하며 아직 연결을 옮기지 않아요.'
    elif row.tool_name==APPLY_TOOL:detail=f'{labels[0]}에서 {labels[1]}로 선택한 Mention 연결 한 건만 실제로 옮겨요. 별칭·다른 경험을 합치거나 이동하지 않고 원본과 정정 이력을 보존해요.'
    elif row.tool_name==REPORT_REVISE:
        from agent.thing_report_service import current
        old=current(db,principal.user_id,UUID(args['report_id']))
        detail=f'{labels[0]}의 선택한 보고 한 건을 '+{'correct':'내용 정정','withdraw':'철회','rebind':'다른 사물로 재귀속'}[args['operation']]+'해요. 다른 과거 보고는 보존해요.\n기존 보고: '+' / '.join(f['quote'] for f in old['facts'])
        if args['operation']=='correct':detail+='\n변경 원문: '+db.get(Message,row.message_id).content
        if args['operation']=='rebind':
            target,_=thing(db,principal,args['target_identity_id']);detail+='\n새 대상: '+target['reference']['primary_alias']
    else:detail=f'{labels[0]}의 '+('별칭 추가: '+args['alias'] if row.tool_name==ADD_ALIAS_TOOL else '선택한 기존 별칭으로 대표명 변경')
    if row.tool_name in (PREPARE_TOOL,APPLY_TOOL):
        from models import ObjectMentionIdentityLink,ObjectMention
        plan_args=args if row.tool_name==PREPARE_TOOL else db.get(AgentAction,plan.agent_action_id).arguments
        link=db.get(ObjectMentionIdentityLink,UUID(plan_args['items'][0]['record_id']))
        mention=db.get(ObjectMention,link.mention_id)
        source=db.get(Message,mention.message_id)
        detail+='\n정정할 최초 사용자 보고: '+source.content
    return detail+'\n“이 사물 변경을 승인할게” 또는 “이 사물 변경은 안 할게”로 답해 주세요.',state


def handle(request,context,principal,factory,*,candidate=None):
    from agent.thing_report_dialogue import requested as report_requested
    text=norm(request.text);ref=request.object_dialogue_ref
    if candidate is None and not command(text):
        if ref and text in {'응','네','좋아','승인해'}:text='ambiguous'
        elif not report_requested(text):return None
        elif not ref:
            from agent.thing_report_dialogue import COMMANDS
            if text not in COMMANDS and not text.startswith('기억을 정정할게'):
                from models import ObjectAlias,ObjectIdentity
                with factory() as db:
                    labels=list(db.scalars(select(ObjectAlias.label).join(ObjectIdentity,ObjectIdentity.id==ObjectAlias.identity_id).where(
                        ObjectAlias.user_id==principal.user_id,ObjectIdentity.user_id==principal.user_id,ObjectIdentity.kind=='thing',ObjectAlias.status=='active').limit(101))) if isinstance(principal,AuthPrincipal) else []
                if len(labels)>100 or not any(label in text for label in labels):return None
    if not isinstance(principal,AuthPrincipal) or context is None or context.user_id!=principal.user_id or (request.conversation_id is not None and request.conversation_id!=context.conversation_id):
        raise ValueError('object_chat_authenticated_context_required')
    with factory() as db:
        try:
            state=previous(db,principal,context,ref) if ref and text not in ROOT else {}
            if candidate is None:
                reply,next_state=turn(db,request,context,principal,factory,state,text)
            else:
                from agent.thing_candidate_adapter import adapt
                tool,args=adapt(db,request,principal,state,candidate)
                aid=prepare(request,context,principal,factory,tool,args);db.expire_all()
                if tool==REPORT_RECORD:
                    from agent.executor_service import execute_action
                    execute_action(UUID(aid),principal.user_id,_daily_principal=principal);db.expire_all()
                    row=action(db,principal.user_id,context.conversation_id,aid)
                    if row.status=='completed':
                        _,stamp_value=thing(db,principal,args['identity_id'])
                        reply='사용자 원문에서 확인한 사물 보고를 기억했어요. 독립적인 수행 인증은 아니에요.'
                        next_state=dict(phase='thing',things=[dict(id=args['identity_id'],stamp=stamp_value)])
                    else:reply,next_state=review(db,principal,context.conversation_id,row)
                else:reply,next_state=review(db,principal,context.conversation_id,action(db,principal.user_id,context.conversation_id,aid))
        except (ValueError,KeyError,TypeError,HTTPException):
            db.rollback()
            reply='사물 변경의 대상·원문·승인 상태를 확인할 수 없어 실행하지 않았어요. “사물 목록을 보여줘” 또는 “사물 변경 요청을 보여줘”로 다시 확인해 주세요.';next_state={}
        from account_write_guard import require_active_account_for_write
        from chat_request_lifecycle import guard_context
        require_active_account_for_write(db,principal.user_id);guard_context(db,context)
        source=db.get(Message,context.user_message_id,populate_existing=True)
        next_state={**next_state,'at':datetime.now(timezone.utc).isoformat()}
        source.metadata_={**source.metadata_,KEY:dict(input=digest(source.content),reply=digest(reply),state=next_state,
            parent=str(ref) if ref else None)};db.commit()
        return dict(reply=reply,object_dialogue=True,object_dialogue_digest=digest(dict(state=next_state,parent=str(ref) if ref else None)),
            **({'_object_suggestion':next_state['object_suggestion']} if next_state.get('object_suggestion') else {}))


def turn(db,request,context,principal,factory,state,text):
    from agent.thing_app_service import catalog
    owner=principal.user_id;conversation=context.conversation_id
    if text=='ambiguous':raise ValueError('object_explicit_approval_required')
    from agent.thing_report_dialogue import requested as report_requested,turn as report_turn
    if report_requested(text):return report_turn(db,request,context,principal,factory,state,text)
    if text=='이 정정 계획을 적용할게':
        if state.get('phase')!='review':raise ValueError('object_review_required')
        row=action(db,owner,conversation,state['action']);validate_state(db,principal,conversation,state)
        if row.tool_name!=PREPARE_TOOL or row.status!='completed':raise ValueError('object_prepared_plan_required')
        return prepare_apply(db,request,context,principal,factory,row)
    if text=='사물 목록을 보여줘':
        values=catalog(db,principal,None).identities
        entries=[];lines=[]
        for i,v in enumerate(values,1):
            value,s=thing(db,principal,v.identity_id);entries.append(dict(id=str(v.identity_id),stamp=s))
            lines.append(f'{i}번: {v.primary_alias} / 명시적으로 명명한 대상(실제 소유 여부는 별도 확인 필요)')
        return '\n'.join(lines)+'\n어느 대상을 볼까요? “1번 사물을 선택할게”처럼 답해 주세요.',dict(phase='things',things=entries)
    if text=='사물 변경 요청을 보여줘':
        rows=list(db.scalars(select(AgentAction).where(AgentAction.user_id==owner,AgentAction.conversation_id==conversation,
            AgentAction.tool_name.in_((PREPARE_TOOL,APPLY_TOOL,REPORT_RECORD,REPORT_REVISE,*ARGUMENTS)),AgentAction.status.in_(('pending_confirmation','ready','failed','completed')))
            .order_by(AgentAction.created_at.desc(),AgentAction.id).limit(20)))
        options=[];lines=[];proof=[]
        for row in rows:
            try:
                _,_=review(db,principal,conversation,row)
                original=db.get(Message,row.message_id)
                options.append(str(row.action_id));proof.append(dict(id=str(row.action_id),stamp=stamp(row)))
                lines.append(f'{len(options)}번: {original.content} / {row.status}')
            except (ValueError,KeyError,TypeError,HTTPException):continue
        return '\n'.join(lines)+'\n“1번 사물 변경을 확인할게”로 특정 요청을 골라 주세요. 아직 실행하지 않았어요.',dict(phase='actions',options=options,requests=proof)
    choice=re.fullmatch(r'(\d+)번 사물 변경을 확인할게',text)
    if choice:
        if state.get('phase')!='actions' or not 0<int(choice[1])<=len(state['options']):raise ValueError('object_no_action_choice')
        reply,result=review(db,principal,conversation,action(db,owner,conversation,state['options'][int(choice[1])-1]));result['explicit']=True
        return reply,result
    if text in APPROVE|REJECT|RETRY:
        if state.get('phase')!='review':raise ValueError('object_review_required')
        row=action(db,owner,conversation,state['action']);validate_state(db,principal,conversation,state)
        if row.status=='completed':return review(db,principal,conversation,row)
        from account_write_guard import require_active_account_for_write
        require_active_account_for_write(db,owner)
        row=db.scalar(select(AgentAction).where(AgentAction.id==row.id).with_for_update().execution_options(populate_existing=True))
        validate_state(db,principal,conversation,state)
        if not state.get('explicit'):
            pending=list(db.scalars(select(AgentAction.action_id).where(AgentAction.user_id==owner,AgentAction.conversation_id==conversation,
                AgentAction.action_type=='object',AgentAction.status.in_(('pending_confirmation','ready','failed','processing'))).limit(2)))
            if pending!=[row.action_id]:raise ValueError('object_multiple_pending')
        from agent.action_service import confirm_action,reject_action
        from agent.action_schemas import ConfirmationRequest
        if row.status=='pending_confirmation':
            if text in RETRY:raise ValueError('object_not_approved')
            row.metadata_={**row.metadata_,APPROVAL:dict(message=str(context.user_message_id),parent=str(request.object_dialogue_ref),
                input=digest(request.text),stamp=state['stamp'],rejected=text in REJECT)};db.flush()
            data=ConfirmationRequest(user_id=owner,confirmation_id=row.confirmation_id,preview_digest=stamp(row))
            if text in REJECT:
                reject_action(db,row.action_id,data,principal=principal);return '이 사물 변경 요청을 거절했어요. 연결은 변경하지 않았어요.',{}
            confirm_action(db,row.action_id,data,principal=principal)
        elif text not in RETRY or row.status not in {'ready','failed'}:raise ValueError('object_manual_retry_required')
        from agent.executor_service import execute_action
        outcome=execute_action(row.action_id,owner,_daily_principal=principal)
        db.expire_all();row=action(db,owner,conversation,state['action'])
        if row.status=='completed' and row.tool_name==PREPARE_TOOL:
            reply,next_state=prepare_apply(db,request,context,principal,factory,row)
            return '정정 계획을 저장했어요. 연결은 아직 바뀌지 않았어요.\n'+reply,next_state
        if row.status=='completed':
            _,next_state=review(db,principal,conversation,row)
            if row.tool_name==REPORT_RECORD:return '같은 사물 보고의 저장을 복구했어요. 실제 구매·소유를 외부에서 인증한 뜻은 아니에요.',next_state
            return '승인한 사물 기억 변경을 적용했어요. 실제 구매·수리·처분을 실행한 뜻은 아니에요.',next_state
        return review(db,principal,conversation,row)
    choice=re.fullmatch(r'(\d+)번 사물을 선택할게',text)
    if choice:
        if state.get('phase')!='things' or not 0<int(choice[1])<=len(state['things']):raise ValueError('object_no_thing_choice')
        selected=state['things'][int(choice[1])-1];v,_=thing(db,principal,selected['id'])
        return v['reference']['primary_alias']+'을 선택했어요. “이 사물의 연결을 정정할게” 또는 “이 사물에 대해 알려줘”로 이어갈 수 있어요.',dict(phase='thing',things=[selected])
    if len(state.get('things',[]))!=1:raise ValueError('object_thing_required')
    selected=state['things'][0];v,_=thing(db,principal,selected['id'])
    if text=='이 사물에 대해 알려줘':
        names=dict(product_name='제품명',model='모델',purchase_time='구매 시점',feature='특징')
        lines=['사용자가 명명한 대상: '+v['reference']['primary_alias']]
        for item in v['information']['details']:
            if item['is_current']:
                lines.append(names[item['field']]+': '+(item['value'] if item['knowledge_status']=='user_reported' else '미확인')+' (사용자 보고)')
        for item in v['information']['experiences']:
            lines.append('근거가 유효한 과거 사용 보고: '+item['action'])
        lines.append('이전 정정 값은 현재 값으로 표시하지 않아요. 실제 소유·현재 고장·처분 상태를 이 정보만으로 확정하지 않아요.')
        return '\n'.join(lines),state
    if text=='이 사물의 연결을 정정할게':
        from agent.thing_effective_service import read_effective_thing_links
        from agent.object_identity_service import read_identity_mention_source
        links=read_effective_thing_links(db,principal,identity_id=UUID(selected['id']))
        lines=[];options=[]
        for link in links[:25]:
            preview,source,_=read_identity_mention_source(db,owner,link.mention_id)
            raw=db.get(Message,source['message_id']);options.append(str(link.link_id));lines.append(f'{len(options)}번: {preview.label} / 원문: {raw.content}')
        return '\n'.join(lines)+'\n어느 연결이 잘못됐나요? “1번 연결을 정정할게”로 알려 주세요.',dict(phase='links',things=[selected],options=options)
    choice=re.fullmatch(r'(\d+)번 연결을 정정할게',text)
    if choice:
        if state.get('phase')!='links' or not 0<int(choice[1])<=len(state['options']):raise ValueError('object_no_link_choice')
        values=catalog(db,principal,None).identities;entries=[];lines=[]
        for candidate in values:
            if str(candidate.identity_id)==selected['id']:continue
            _,s=thing(db,principal,candidate.identity_id);entries.append(dict(id=str(candidate.identity_id),stamp=s))
            lines.append(f'{len(entries)}번: {candidate.primary_alias} / 별개의 대상')
        return '\n'.join(lines)+'\n“1번 대상으로 옮겨줘”로 정확한 대상을 선택해 주세요. 아직 변경하지 않았어요.',dict(phase='targets',things=[selected],targets=entries,link=state['options'][int(choice[1])-1])
    choice=re.fullmatch(r'(\d+)번 대상으로 옮겨줘',text)
    if choice:
        if state.get('phase')!='targets' or not 0<int(choice[1])<=len(state['targets']):raise ValueError('object_no_target_choice')
        target=state['targets'][int(choice[1])-1];target_view,current=thing(db,principal,target['id'])
        if current!=target['stamp']:raise ValueError('object_target_changed')
        from models import ObjectMentionIdentityLink
        link=db.get(ObjectMentionIdentityLink,UUID(state['link']))
        args=dict(transition_type='correct_link',source_identity_id=selected['id'],source_revision=v['revision'],target_identity_id=target['id'],target_revision=target_view['revision'],
            items=[dict(record_type='link',record_id=str(link.id),before_identity_id=selected['id'],proposed_identity_id=target['id'],evidence_action_id=str(link.agent_action_id),reason_code='user_correction')])
        aid=prepare(request,context,principal,factory,PREPARE_TOOL,args);db.expire_all();return review(db,principal,conversation,action(db,owner,conversation,aid))
    label=re.fullmatch(r'사물 (별칭을|대표명을) "([^"\n]{1,100})"(?:로|으로) (추가해줘|바꿔줘)',text)
    if label:
        field,name,verb=label.groups();args=dict(identity_id=selected['id'],expected_revision=v['revision'])
        if (field,verb)==('별칭을','추가해줘'):tool=ADD_ALIAS_TOOL;args.update(alias=name,naming_basis='user_label')
        elif (field,verb)==('대표명을','바꿔줘'):
            aliases=list(db.scalars(select(ObjectAlias.id).where(ObjectAlias.user_id==owner,ObjectAlias.identity_id==UUID(selected['id']),ObjectAlias.label==name,ObjectAlias.status=='active')))
            if len(aliases)!=1:raise ValueError('object_alias_ambiguous')
            tool=PRIMARY_TOOL;args['alias_id']=str(aliases[0])
        else:raise ValueError('object_alias_operation')
        aid=prepare(request,context,principal,factory,tool,args);db.expire_all();return review(db,principal,conversation,action(db,owner,conversation,aid))
    raise ValueError('object_explicit_intent_required')


def prepare_apply(db,request,context,principal,factory,row):
    receipt=TransitionReceipt.model_validate(row.result['data']);header=db.get(Plan,receipt.transition_id)
    from models.thing_transition_application import ThingTransitionApplication
    if db.scalar(select(ThingTransitionApplication.id).where(ThingTransitionApplication.transition_id==header.id)):
        return '이 정정 계획은 이미 적용됐어요. 다시 적용하지 않았어요.',{}
    author=db.get(AgentAction,header.agent_action_id)
    args=dict(transition_id=str(header.id),plan_digest=digest(dict(transition_id=str(header.id),approval_digest=header.approval_digest,
        source_digest=header.source_digest,arguments=author.arguments)),source_revision=header.source_revision,target_revision=header.target_revision)
    aid=prepare(request,context,principal,factory,APPLY_TOOL,args);db.expire_all()
    return review(db,principal,context.conversation_id,action(db,principal.user_id,context.conversation_id,aid))
