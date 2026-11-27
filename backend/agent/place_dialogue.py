"""서버에 보존된 질문과 명시적 채팅 답변만 연결하는 Place 대화 경계."""
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from models import AgentAction, ChatRequestRecord, Message, PlaceEvent
from agent.place_review import report_view, action_review, prepare_chat, PlaceReviewInput, require_owner
from agent.thing_transition_schemas import digest
from memory_use_policy_service import MemoryUseDenied
from agent.place_read_scope import readonly,memo,prime_histories

KEY = 'place_dialogue_v1'
APPROVAL = 'place_dialogue_approval_v1'
LIST = {'장소 기록을 보여줘', '장소 기억을 보여줘'}
PENDING = {'장소 변경 요청을 보여줘'}
APPROVE = {'이 장소 변경을 승인할게', '이 장소 변경을 승인해줘', '이 내용으로 변경해줘'}
DECLINE = {'이 장소 변경을 거절할게', '이 장소 변경을 취소해줘', '이 변경은 안 할게'}
RETRY = {'이 장소 변경을 다시 실행해줘'}
CHECK = {'이 장소 변경 결과를 확인해줘'}
CORRECT = {'이 장소 기록을 정정할게','이 기록을 정정할게'}
WITHDRAW = {'이 장소 기억을 철회해줘','이 기록은 잊어줘'}


def normalized(text):
    return text.strip().rstrip('.!。').strip()


def command(text):
    value=normalized(text)
    if value in LIST|PENDING|APPROVE|DECLINE|RETRY|CHECK:return True
    return bool(re.fullmatch(r'\d+번 장소 (?:기록을 선택할게|변경을 확인할게)',value)
        or re.fullmatch(r'\d+번 장소로 연결해줘',value)
        or value.startswith(('장소 후보를 ', '장소 이름을 ', '장소 별칭을 ', '장소 대표명을 ', '정정할 장소는 '))
        or value in CORRECT|WITHDRAW|{'연결할 장소를 찾을게'})


def _action(db,owner,conversation,ident):
    row=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(ident),AgentAction.user_id==owner,
        AgentAction.conversation_id==conversation,AgentAction.tool_name=='manage_place_memory'))
    if row is None:raise ValueError('place_dialogue_action_missing')
    return row


def _stamp_report(db,owner,conversation,ident):
    view=report_view(db,owner,conversation,UUID(str(ident)))
    return _view_stamp(view)


def _view_stamp(view):
    return dict(id=view['id'],stamp=view['record_digest'],origin=view['original_message_id'])


@readonly
def _validate_state(db,owner,conversation,state):
    from agent.place_identity_read import _identity
    at=datetime.fromisoformat(state['at'])
    if not timedelta(0)<=datetime.now(timezone.utc)-at<=timedelta(minutes=15):raise ValueError('place_dialogue_expired')
    for item in state.get('reports',[]):
        if _stamp_report(db,owner,conversation,item['id'])!=item:raise ValueError('place_dialogue_report_changed')
    for candidate in state.get('candidates',[]):
        _,stamp,_=_identity(db,owner,UUID(candidate['identity_id']))
        if stamp!=candidate['target_digest']:raise ValueError('place_dialogue_identity_changed')
    if state.get('action'):
        row=_action(db,owner,conversation,state['action'])
        fresh=action_review(db,row)
        if fresh['state'] in {'unavailable','expired'}:raise ValueError('place_dialogue_review_unavailable')
        if state.get('review_digest')!=fresh.get('preview_digest'):raise ValueError('place_dialogue_review_changed')
    return state


@readonly
def verify_dialogue(db,context,assistant,response):
    """캐시와 복원에서도 원문·공개 본문·현재 근거를 함께 재검증합니다."""
    from agent.place_memory_service import request_source
    source=db.get(Message,context.user_message_id,populate_existing=True)
    material=(source.metadata_ or {}).get(KEY) if source is not None else None
    if material is None:
        if response.get('place_dialogue'):raise ValueError('place_dialogue_receipt_missing')
        return
    request_source(db,context.user_id,context.conversation_id,source.id)
    if (not response.get('place_dialogue') or material['input']!=digest(source.content)
            or material['reply']!=digest(assistant.content) or assistant.content!=response['reply']
            or response.get('place_dialogue_digest')!=digest(dict(state=material['state'],parent=material['parent']))
            or response.get('request_id')!=str(context.request_id)
            or response.get('user_message_id')!=str(source.id)
            or response.get('conversation_id')!=str(context.conversation_id)):
        raise ValueError('place_dialogue_receipt_changed')
    _validate_state(db,context.user_id,context.conversation_id,material['state'])


@readonly
def _previous(db,principal,context,ref):
    from agent.recommendation_service import verify_completed_sealed_chat
    row=db.get(ChatRequestRecord,ref)
    if row is None or row.conversation_id!=context.conversation_id or row.status!='completed':
        raise ValueError('place_dialogue_reference_unavailable')
    source=db.get(Message,row.user_message_id);assistant=db.get(Message,row.assistant_message_id)
    if source is None or source.user_id!=principal.user_id or assistant is None:raise ValueError('place_dialogue_owner_changed')
    previous=SimpleNamespace(user_id=principal.user_id,conversation_id=row.conversation_id,
        user_message_id=row.user_message_id,request_id=row.request_id)
    verify_completed_sealed_chat(db,previous,assistant,row.response)
    material=(source.metadata_ or {}).get(KEY)
    if material is None:raise ValueError('place_dialogue_reference_missing')
    return material['state']


def _remember(db,context,request,reply,state):
    from chat_request_lifecycle import guard_context
    from account_write_guard import require_active_account_for_write
    require_active_account_for_write(db,context.user_id)
    guard_context(db,context)
    source=db.get(Message,context.user_message_id,populate_existing=True)
    state={**state,'at':datetime.now(timezone.utc).isoformat()}
    source.metadata_={**(source.metadata_ or {}),KEY:dict(input=digest(source.content),reply=digest(reply),state=state,
        parent=str(request.place_dialogue_ref) if request.place_dialogue_ref else None)}
    db.commit()
    return digest(dict(state=state,parent=str(request.place_dialogue_ref) if request.place_dialogue_ref else None))


def _review_text(review):
    before=review.get('before') or review.get('record')
    if before is None or not review.get('after'):raise ValueError('place_dialogue_no_review')
    label=(before.get('identity') or {}).get('label') or before['place_name']
    after=review['after'];proposed=after.get('label') or (after.get('report') or {}).get('place_name') or '이 기록 철회'
    replacement=after.get('report')
    detail=('\n정정 보고: '+review['request_text']) if replacement else ''
    return (f'사용자 보고: {before["current_text"]}\n기존 장소: {label}\n변경할 내용: {proposed}{detail}\n'
        f'{review["scope"]}\n아직 적용하지 않았어요. 이 내용이 맞으면 “이 내용으로 변경해줘”, '
        '원하지 않으면 “이 변경은 안 할게”라고 답해 주세요.')


def _replacement(view,target,text):
    from agent.place_schemas import RecordPlaceEventArguments,explicit_context_statement
    from agent.place_experience_service import report_metadata
    from agent.semantic_grounding import _source_propositions
    if view['kind']=='context':
        statement=explicit_context_statement(text)
        if statement is None or statement['place']!=target:raise ValueError('place_dialogue_context_unconfirmed')
        return RecordPlaceEventArguments(place_name=target,kind='context',preference=None,occurred_at=None)
    if text.count(target)!=1:raise ValueError('place_dialogue_target_ambiguous')
    claims=tuple(_source_propositions(text))
    if len(claims)!=1:raise ValueError('place_dialogue_report_ambiguous')
    direction={'좋아':'like','선호':'like','싫어':'dislike'}.get(claims[0][3]) if claims[0][0]=='preference' else None
    # 검증할 새 자기 보고의 앞부분에 직접 적은 목적만 결속합니다. 과거 목적은 복사하지 않습니다.
    purpose=re.match(r'(?:나는\s+)?(?P<purpose>[^\n"?.]{1,40}?)할\s*때\s+'+re.escape(target)+r'(?:에서|[을를])',text)
    purpose_span=dict(start=purpose.start('purpose'),end=purpose.end('purpose')) if purpose else None
    value=RecordPlaceEventArguments(place_name=target,kind=view['kind'],preference=direction,occurred_at=None,
        report_spans=dict(statement=dict(start=0,end=len(text)),target=dict(start=text.index(target),end=text.index(target)+len(target)),purpose=purpose_span))
    report_metadata(value,SimpleNamespace(content=text))
    return value


def handle_dialogue(request,context,principal,factory):
    """구조화 모델 제안과 별개인, 제한된 명시적 채팅 명령입니다. 추정 승인은 없습니다."""
    text=normalized(request.text);ref=request.place_dialogue_ref
    if request.place_review is not None or request.schedule is not None:return None
    if not command(text) and ref is None:return None
    owner=require_owner(principal)
    if context is None or context.user_id!=owner or context.request_id is None:raise ValueError('place_dialogue_context_required')
    if request.conversation_id!=context.conversation_id:raise ValueError('place_dialogue_conversation_required')
    with factory() as db:
        state={}
        if not command(text):
            if text in {'응','네','좋아','승인해','취소해'}:
                return _finish(db,context,request,
                    '어떤 장소 변경인지 확정할 수 없어 적용하지 않았어요. 장소 변경 요청을 다시 확인해 주세요.',{})
            # 무관한 새 발화는 만료된 Place 대화 때문에 차단하지 않습니다.
            prior=db.get(ChatRequestRecord,ref) if ref else None
            source=db.get(Message,prior.user_message_id) if prior and prior.conversation_id==context.conversation_id else None
            expects_report=source is not None and source.user_id==owner and (source.metadata_ or {}).get(KEY,{}).get('state',{}).get('phase') in {'correction','search'}
            if not expects_report:return None
        try:
            if ref and text not in LIST|PENDING:state=_previous(db,principal,context,ref)
            reply,next_state=_turn(db,request,context,principal,factory,state,text)
        except (ValueError,KeyError,TypeError,HTTPException,MemoryUseDenied):
            reply='장소 변경의 원문·대상·승인 기한을 확인할 수 없어 실행하지 않았어요. “장소 기록을 보여줘” 또는 “장소 변경 요청을 보여줘”로 다시 확인해 주세요.'
            next_state={}
        return _finish(db,context,request,reply,next_state)


def _finish(db,context,request,reply,state):
    stamp=_remember(db,context,request,reply,state)
    return dict(reply=reply,place_dialogue=True,place_dialogue_digest=stamp)


def validate_cached_input(request,response,principal,factory):
    if not response.get('place_dialogue'):return
    owner=require_owner(principal)
    if str(request.conversation_id)!=response.get('conversation_id'):
        raise ValueError('place_dialogue_cached_conversation_changed')
    with factory() as db:
        source=db.get(Message,UUID(response['user_message_id']))
        if source is None or source.user_id!=owner:raise ValueError('place_dialogue_cached_owner')
        material=source.metadata_.get(KEY,{})
        if material.get('parent')!=(str(request.place_dialogue_ref) if request.place_dialogue_ref else None):
            raise ValueError('place_dialogue_cached_reference_changed')


def _turn(db,request,context,principal,factory,state,text):
    owner=principal.user_id;conversation=context.conversation_id
    if text in LIST:
        return _list_reports(db,owner,conversation)
    if text in PENDING:
        return _list_actions(db,owner,conversation)
    match=re.fullmatch(r'(\d+)번 장소 변경을 확인할게',text)
    if match:
        if state.get('phase')!='actions':raise ValueError('place_dialogue_no_action_list')
        index=int(match[1])-1
        if not 0<=index<len(state['options']):raise ValueError('place_dialogue_invalid_choice')
        action=_action(db,owner,conversation,state['options'][index]);review=action_review(db,action)
        return _action_state(db,owner,conversation,action,review,explicit=True)
    if text in APPROVE|DECLINE|RETRY|CHECK:
        return _decide(db,request,context,principal,state,text)
    match=re.fullmatch(r'(\d+)번 장소 기록을 선택할게',text)
    if match:
        if state.get('phase')!='records':raise ValueError('place_dialogue_no_record_list')
        index=int(match[1])-1
        if not 0<=index<len(state['reports']):raise ValueError('place_dialogue_invalid_choice')
        item=state['reports'][index];view=report_view(db,owner,conversation,UUID(item['id']))
        return (f'선택한 사용자 보고: {view["current_text"]}\n장소 후보 검색, 새 이름 연결, 별칭·대표명 변경, '
            '이 기록 정정 또는 철회 중 원하는 변경을 말해 주세요. '
            '“연결할 장소를 찾을게”, “이 기록을 정정할게”, “이 기록은 잊어줘” 중 원하는 뜻으로 답해 주세요. '
            '아직 변경하지 않았어요.'),dict(phase='record',reports=[item])
    if len(state.get('reports',[]))!=1:raise ValueError('place_dialogue_record_required')
    item=state['reports'][0];view=report_view(db,owner,conversation,UUID(item['id']))
    if text in CORRECT:
        return ('정정할 장소가 같다면 새 보고를 본인의 말로 한 문장으로 알려 주세요. 대상이 바뀌면 '
            '먼저 “정정할 장소는 "장소명"이야”라고 알려 주세요. 새 보고를 검토한 뒤 따로 승인을 받을게요.'),dict(phase='correction',reports=[item],target=view['place_name'])
    target_match=re.fullmatch(r'정정할 장소는 "([^"\n]{1,100})"(?:이야|야)',text)
    if target_match:
        if state.get('phase')!='correction':raise ValueError('place_dialogue_correction_required')
        return '그 장소에 대한 정정 보고를 본인의 말로 한 문장으로 알려 주세요. 아직 변경하지 않았어요.',{**state,'target':target_match[1]}
    if text=='연결할 장소를 찾을게':
        return '어떤 이름으로 장소를 찾을까요? 장소 이름만 알려 주세요. 아직 연결하지 않았어요.',dict(phase='search',reports=[item])
    match=re.fullmatch(r'장소 후보를 "([^"\n]{1,100})"(?:로|으로) 찾아줘',text)
    if match or state.get('phase')=='search':
        return _candidate_list(db,principal,item,context.user_message_id,match[1] if match else request.text.strip())
    value=dict(version='place-review-v1',origin_message_id=item['origin'],place_event_id=item['id'],expected_event_digest=item['stamp'])
    match=re.fullmatch(r'(\d+)번 장소로 연결해줘',text)
    if match:
        if state.get('phase')!='candidates':raise ValueError('place_dialogue_no_candidate_list')
        index=int(match[1])-1
        if not 0<=index<len(state['candidates']):raise ValueError('place_dialogue_invalid_choice')
        choice=state['candidates'][index]
        value.update(operation='link',identity_id=choice['identity_id'],expected_target_digest=choice['target_digest'])
    elif text in WITHDRAW:value['operation']='withdraw'
    elif state.get('phase')=='correction':
        value.update(operation='correct_report',replacement=_replacement(view,state['target'],request.text).model_dump(mode='json'))
    else:
        match=re.fullmatch(r'장소 (이름|별칭|대표명)을 "([^"\n]{1,100})"(?:로|으로) (새로 연결해줘|추가해줘|바꿔줘)',text)
        if not match:raise ValueError('place_dialogue_explicit_operation_required')
        field,label,verb=match.groups()
        if (field,verb)==('이름','새로 연결해줘'):value.update(operation='create_identity',alias=label)
        else:
            identity=view.get('identity')
            if not identity:raise ValueError('place_dialogue_link_required')
            value.update(identity_id=identity['id'],expected_target_digest=identity['target_digest'])
            if (field,verb)==('별칭','추가해줘'):value.update(operation='add_alias',alias=label)
            elif (field,verb)==('대표명','바꿔줘'):
                aliases=[a for a in identity['aliases'] if a['label']==label]
                if len(aliases)!=1:raise ValueError('place_dialogue_alias_ambiguous')
                value.update(operation='set_primary',alias_id=aliases[0]['id'])
            else:raise ValueError('place_dialogue_operation_mismatch')
    result=prepare_chat(SimpleNamespace(place_review=PlaceReviewInput.model_validate(value)),context,principal,factory)
    db.expire_all();action=_action(db,owner,conversation,str(result.action_id));review=action_review(db,action)
    action.metadata_={**action.metadata_,'place_chat_required_v1':True};db.commit()
    return _action_state(db,owner,conversation,action,review,explicit=False)


@readonly
def _list_reports(db,owner,conversation):
    rows=list(db.scalars(select(PlaceEvent).where(PlaceEvent.user_id==owner,PlaceEvent.conversation_id==conversation)
        .order_by(PlaceEvent.created_at.desc(),PlaceEvent.id).limit(21)))
    prime_histories(db,rows[:20])
    reports=[];lines=[]
    for row in rows[:20]:
        try:
            view=report_view(db,owner,conversation,row.id)
            if view['state']!='active':continue
            reports.append(_view_stamp(view))
            lines.append(f'{len(reports)}번: {view["place_name"]} / 사용자 보고: {view["current_text"]}')
        except (ValueError,HTTPException,MemoryUseDenied):continue
    return ('\n'.join(lines)+'\n변경할 기록을 “1번 장소 기록을 선택할게”처럼 알려 주세요. 아직 변경하지 않았어요.'
        if reports else '이 대화에서 확인 가능한 장소 기록이 없어요.'),dict(phase='records',reports=reports)


@readonly
def _list_actions(db,owner,conversation):
    rows=list(db.scalars(select(AgentAction).where(AgentAction.user_id==owner,AgentAction.conversation_id==conversation,
        AgentAction.tool_name=='manage_place_memory',AgentAction.status.in_(('pending_confirmation','ready','failed','completed')))
        .order_by(AgentAction.created_at.desc(),AgentAction.id).limit(21)))
    options=[];lines=[]
    for row in rows[:20]:
        review=action_review(db,row)
        if not review.get('record') or review['state'] in {'expired','unavailable'}:continue
        options.append(str(row.action_id));lines.append(f'{len(options)}번: {review["request_text"] if review.get("request_text") else "기존 요청"} / {review["state"]}')
    return ('\n'.join(lines)+'\n“1번 장소 변경을 확인할게”처럼 특정 요청을 골라 주세요. 이 목록만으로 승인하지 않아요.'
        if options else '확인 가능한 장소 변경 요청이 없어요.'),dict(phase='actions',options=options)


@readonly
def _candidate_list(db,principal,item,message,query):
    from agent.place_identity_read import identity_candidates,CandidateRequest
    found=identity_candidates(db,principal,UUID(item['id']),CandidateRequest(request_message_id=message,query=query))
    candidates=found['candidates']
    lines=[f'{i}번: {c["label"]} / 사용자 지정 원래 이름: {c["source_label"]}' for i,c in enumerate(candidates,1)]
    return ('\n'.join(lines)+'\n같은 이름도 서로 다른 장소예요. “1번 장소로 연결해줘”처럼 선택해 주세요. 아직 연결하지 않았어요.'
        if candidates else '검증된 장소 후보가 없어요. 새 장소 이름을 명시하거나 검색어를 다시 알려 주세요.'),dict(phase='candidates',reports=[item],candidates=candidates)


@readonly
def _action_state(db,owner,conversation,action,review,explicit):
    if review['state'] in {'expired','unavailable','rejected'}:raise ValueError('place_dialogue_no_current_review')
    stamp=_stamp_report(db,owner,conversation,review['record']['id'])
    state=dict(phase='review',action=str(action.action_id),review_digest=review.get('preview_digest'),reports=[stamp],explicit=explicit)
    if action.status=='completed':
        return '이 장소 기억 변경은 이미 처리됐어요. 기존 처리 결과를 확인했으며 다시 실행하지 않았어요.',state
    if action.status in {'ready','failed'}:
        return ('승인한 장소 변경의 완료를 확인하지 못했어요. 자동 재실행하지 않아요. '
            '같은 요청을 수동 복구하려면 “이 장소 변경을 다시 실행해줘”라고 답해 주세요.'),state
    return _review_text(review),state


def _decide(db,request,context,principal,state,text):
    from agent.action_schemas import ConfirmationRequest
    from agent.action_service import confirm_action,reject_action
    from agent.executor_service import execute_action
    from agent.goal_daily_link_service import operation_principal
    owner=principal.user_id
    if state.get('phase')!='review' or not state.get('action'):raise ValueError('place_dialogue_review_required')
    action=_action(db,owner,context.conversation_id,state['action']);review=action_review(db,action)
    _validate_state(db,owner,context.conversation_id,state)
    if text in CHECK or action.status=='completed':
        return _action_state(db,owner,context.conversation_id,action,review,state.get('explicit',False))
    if not state.get('explicit'):
        pending=list(db.scalars(select(AgentAction.action_id).where(AgentAction.user_id==owner,
            AgentAction.conversation_id==context.conversation_id,AgentAction.tool_name=='manage_place_memory',
            AgentAction.status.in_(('pending_confirmation','ready','failed','processing'))).limit(2)))
        if pending!=[action.action_id]:raise ValueError('place_dialogue_multiple_pending')
    if text in DECLINE and action.status!='pending_confirmation':raise ValueError('place_dialogue_cannot_reject')
    if text in APPROVE and action.status!='pending_confirmation':raise ValueError('place_dialogue_not_pending')
    if text in RETRY and (action.status not in {'ready','failed'} or action.confirmation_status!='confirmed'):
        raise ValueError('place_dialogue_not_retryable')
    # 이 사용자의 실제 승인 원문과 서버에 보존된 특정 질문을 승인 잠금 안에서도 확인합니다.
    if action.status=='pending_confirmation':
        from account_write_guard import require_active_account_for_write
        require_active_account_for_write(db,owner)
        action=db.scalar(select(AgentAction).where(AgentAction.id==action.id).with_for_update().execution_options(populate_existing=True))
        if action.status!='pending_confirmation':raise ValueError('place_dialogue_confirmation_race')
        _validate_state(db,owner,context.conversation_id,state)
        if not state.get('explicit'):
            others=list(db.scalars(select(AgentAction.action_id).where(AgentAction.user_id==owner,
                AgentAction.conversation_id==context.conversation_id,AgentAction.tool_name=='manage_place_memory',
                AgentAction.status.in_(('pending_confirmation','ready','failed','processing'))).limit(2)))
            if others!=[action.action_id]:raise ValueError('place_dialogue_multiple_pending')
        marker=dict(message=str(context.user_message_id),request=str(request.place_dialogue_ref),
            input=digest(request.text),review=state['review_digest'],decision='reject' if text in DECLINE else 'approve')
        action.metadata_={**action.metadata_,APPROVAL:marker}
        db.flush()
    data=ConfirmationRequest(user_id=owner,confirmation_id=action.confirmation_id,preview_digest=state['review_digest'])
    if text in DECLINE:
        reject_action(db,action.action_id,data,principal=principal)
        return '이 장소 변경 요청을 거절했어요. 장소 기억은 변경하지 않았어요.',{}
    if action.status=='pending_confirmation':confirm_action(db,action.action_id,data,principal=principal)
    with operation_principal(principal):outcome=execute_action(action.action_id,owner,_daily_principal=principal)
    db.expire_all();action=_action(db,owner,context.conversation_id,state['action']);review=action_review(db,action)
    reply,next_state=_action_state(db,owner,context.conversation_id,action,review,state.get('explicit',False))
    if action.status=='completed' and outcome.executor_called:
        reply='승인한 장소 기억 변경을 적용했어요. 실제 방문이나 예약을 실행한 뜻은 아니에요.'
    return reply,next_state


@memo('place_dialogue_approval',lambda db,action:action.id)
def validate_approval(db,action):
    """모델 metadata나 클라이언트 승인 해석은 이 원문 결속을 대체하지 못합니다."""
    from agent.place_memory_service import request_source
    value=(action.metadata_ or {}).get(APPROVAL)
    if value is None:
        if (action.metadata_ or {}).get('place_chat_required_v1'):raise ValueError('place_dialogue_approval_missing')
        return
    owner=action.user_id;conversation=action.conversation_id
    source=request_source(db,owner,conversation,UUID(value['message']))
    if digest(source.content)!=value['input']:raise ValueError('place_dialogue_approval_changed')
    prior=db.get(ChatRequestRecord,UUID(value['request']))
    if prior is None or prior.status!='completed' or prior.conversation_id!=conversation:raise ValueError('place_dialogue_question_missing')
    original=request_source(db,owner,conversation,prior.user_message_id)
    material=original.metadata_.get(KEY,{})
    assistant=db.get(Message,prior.assistant_message_id)
    if (material.get('input')!=digest(original.content) or assistant is None
            or material.get('reply')!=digest(assistant.content) or prior.response.get('reply')!=assistant.content
            or prior.response.get('place_dialogue_digest')!=digest(dict(state=material.get('state'),parent=material.get('parent')))):
        raise ValueError('place_dialogue_question_changed')
    state=material.get('state',{})
    if state.get('action')!=str(action.action_id) or state.get('review_digest')!=value['review']:
        raise ValueError('place_dialogue_approval_target_changed')
    if normalized(source.content) not in (DECLINE if value['decision']=='reject' else APPROVE|RETRY):
        raise ValueError('place_dialogue_explicit_approval_required')
