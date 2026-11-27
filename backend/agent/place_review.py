"""채팅의 Place 검토 DTO. 미리보기와 승인·실행 권한은 분리합니다."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from auth_context import AuthPrincipal
from agent.place_memory_schemas import TOOL, KEY, PlaceMemoryArguments
from agent.place_schemas import RecordPlaceEventArguments
from agent.thing_transition_schemas import digest
from memory_use_policy_service import MemoryUseDenied
from models import AgentAction, PlaceEvent
from agent.place_read_scope import readonly,memo

VERSION = 'place-review-v1'
UI_REQUIRED = 'place_ui_review_required_v1'


class PlaceReviewInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal['place-review-v1']
    origin_message_id: UUID
    place_event_id: UUID
    expected_event_digest: str = Field(pattern='^[0-9a-f]{64}$')
    operation: Literal['link','create_identity','add_alias','set_primary','correct_report','change_preference','withdraw']
    identity_id: UUID | None = None
    expected_target_digest: str | None = Field(default=None,pattern='^[0-9a-f]{64}$')
    alias: str | None = Field(default=None,min_length=1,max_length=120)
    alias_id: UUID | None = None
    replacement: RecordPlaceEventArguments | None = None


class PlaceReviewResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal['place-review-v1'] = VERSION
    input_digest: str
    action_id: UUID


def require_owner(principal):
    if not isinstance(principal,AuthPrincipal):raise HTTPException(401,'로그인이 필요합니다.')
    return principal.user_id


@readonly
@memo('report_view',lambda db,owner,conversation,event_id:(owner,conversation,event_id))
def report_view(db,owner,conversation,event_id):
    from agent.place_memory_service import project,identity_view,request_source
    from agent.place_event_service import get_place_event
    row=get_place_event(db,event_id,owner)
    if row.conversation_id!=conversation:raise ValueError('place_review_conversation_changed')
    original=request_source(db,owner,conversation,row.message_id)
    view=project(db,row,include_withdrawn=True)
    identity=None
    if view.identity_id:
        target,aliases,stamp=identity_view(db,owner,view.identity_id)
        identity=dict(id=str(target.id),revision=target.revision,target_digest=stamp,
            label=view.identity_label,aliases=[dict(id=str(a.id),label=a.label,primary=a.is_primary) for a in aliases])
    return dict(id=str(row.id),place_name=view.place_name,kind=view.kind,preference=view.preference,
        original_message_id=str(row.message_id),original_text=original.content,
        current_text=view._effective_source.content,report_revision=view.report_revision,
        link_revision=view.identity_link_revision,state=view.revision_state,identity=identity,
        record_digest=view._place_epoch)


@readonly
def action_review(db,action):
    """검토 불가능한 Action의 예전 본문/대상을 공개하지 않습니다."""
    from agent.place_memory_service import sources_unchanged,validate_action,identity_view
    base=dict(version=VERSION,action_id=str(action.action_id),user_id=str(action.user_id),
        conversation_id=str(action.conversation_id),message_id=str(action.message_id),
        confirmation_id=str(action.confirmation_id),status=action.status,state='unavailable')
    try:
        args,bound,source=sources_unchanged(db,action)
        if action.status=='rejected':return {**base,'state':'rejected',
            'record':report_view(db,action.user_id,action.conversation_id,args.place_event_id)}
        validate_action(db,action,confirm=action.status=='pending_confirmation')
        before=report_view(db,action.user_id,action.conversation_id,args.place_event_id)
        after=dict(operation=args.operation)
        if args.identity_id:
            identity,aliases,_=identity_view(db,action.user_id,args.identity_id)
            after.update(identity_id=str(identity.id),label=next(a.label for a in aliases if a.is_primary))
            if args.alias_id:after['label']=next(a.label for a in aliases if a.id==args.alias_id)
        if args.alias:after['label']=args.alias
        if args.replacement:after['report']=args.replacement.model_dump(mode='json')
        created=action.created_at.replace(tzinfo=timezone.utc) if action.created_at.tzinfo is None else action.created_at
        return {**base,'state':action.status,'record':before,
            'before':None if action.status=='completed' else before,'after':after,'request_text':source.content,
            'scope':('선택한 장소를 찾을 별칭을 추가해요. 대표명과 경험 원문은 바꾸지 않아요.'
                if args.operation=='add_alias' else
                '선택한 장소의 대표명을 변경해요. 이 장소에 연결된 기록의 표시명에도 적용되며 경험 원문은 바꾸지 않아요.'
                if args.operation=='set_primary' else
                '이 장소 기록만 정정해요. 원문은 보존하고 정정한 보고의 장소 연결은 다시 선택해야 해요.'
                if args.operation in {'correct_report','change_preference'} else
                '이 장소 기록만 이후 장소 판단에서 제외해요. 원문과 이력은 보존해요.'
                if args.operation=='withdraw' else
                '이 장소 기록 한 건의 연결만 변경해요. 다른 장소 경험은 옮기지 않아요.'),
            'preview_digest':digest(dict(profile=VERSION,owner=str(action.user_id),action=str(action.action_id),
                confirmation=str(action.confirmation_id),binding=bound)),
            'expires_at':(created+timedelta(minutes=15)).isoformat()}
    except (ValueError,TypeError,KeyError,StopIteration,HTTPException,MemoryUseDenied) as error:
        if str(error)=='place_approval_expired':
            try:
                current=report_view(db,action.user_id,action.conversation_id,args.place_event_id)
                return {**base,'state':'expired','record':current}
            except (ValueError,HTTPException,MemoryUseDenied):return base
        return base


def chat_context(db,principal,conversation,message):
    from agent.place_memory_service import request_source
    owner=require_owner(principal)
    request_source(db,owner,conversation,message)
    actions=list(db.scalars(select(AgentAction).where(AgentAction.user_id==owner,
        AgentAction.conversation_id==conversation,AgentAction.message_id==message,
        AgentAction.tool_name==TOOL).order_by(AgentAction.created_at).limit(12)))
    rows=list(db.scalars(select(PlaceEvent).where(PlaceEvent.user_id==owner,
        PlaceEvent.conversation_id==conversation,PlaceEvent.message_id==message).order_by(PlaceEvent.created_at).limit(10)))
    reports=[]
    for row in rows:
        try:reports.append(report_view(db,owner,conversation,row.id))
        except (ValueError,HTTPException,MemoryUseDenied):continue
    reviews=[action_review(db,a) for a in actions]
    for review in reviews:
        before=review.get('record')
        if before and not any(r['id']==before['id'] for r in reports):reports.append(before)
    return dict(version=VERSION,user_id=str(owner),conversation_id=str(conversation),message_id=str(message),
        reports=reports,actions=reviews)


def prepare_chat(request,context,principal,factory):
    """새 사용자 Message와 서버 snapshot으로 기존 Gateway/Action을 준비만 합니다."""
    from agent.tool_gateway import create_tool_plan
    from agent.tool_schemas import ToolPlanRequest
    from agent.action_schemas import PersistActionPlanRequest
    from agent.action_service import persist_action_plan
    from agent.place_identity_read import _identity
    from agent.place_memory_service import snapshot
    owner=require_owner(principal)
    value=request.place_review
    if context is None or context.user_id!=owner or context.request_id is None:
        raise ValueError('place_review_context_required')
    with factory() as db:
        origin=chat_context(db,principal,context.conversation_id,value.origin_message_id)
        ids={r['id'] for r in origin['reports']} | {
            a['before']['id'] for a in origin['actions'] if a.get('before')}
        if str(value.place_event_id) not in ids:raise ValueError('place_review_origin_changed')
        current=report_view(db,owner,context.conversation_id,value.place_event_id)
        if current['record_digest']!=value.expected_event_digest:raise ValueError('place_review_changed')
        if current['state']!='active':raise ValueError('place_review_withdrawn')
        target_revision=None
        if value.identity_id:
            target,stamp,_=_identity(db,owner,value.identity_id)
            if stamp!=value.expected_target_digest:raise ValueError('place_review_target_changed')
            target_revision=target['revision']
        args=PlaceMemoryArguments(place_event_id=value.place_event_id,operation=value.operation,
            expected_link_revision=current['link_revision'],expected_report_revision=current['report_revision'],
            identity_id=value.identity_id,expected_identity_revision=target_revision,
            alias=value.alias,alias_id=value.alias_id,replacement=value.replacement)
        # 준비는 실행이 아닙니다. 실제 원문과 현재 snapshot은 기존 승인 경계가 재검증합니다.
        snapshot(db,owner,context.conversation_id,context.user_message_id,args)
        plans=create_tool_plan(ToolPlanRequest(actions=[dict(type='place',intent=TOOL,mode='execute',
            reason='사용자가 채팅에서 선택한 장소 기억 변경',confidence=1,requires_confirmation=True,
            execution_order=1,arguments=args)])).plans
        plan=plans[0].model_copy(update=dict(action_id=uuid5(context.request_id,'place-review'),
            idempotency_key='place-review:'+str(context.request_id)))
        saved=persist_action_plan(db,PersistActionPlanRequest(user_id=owner,conversation_id=context.conversation_id,
            message_id=context.user_message_id,plans=[plan]),_place_ui=True)
        return PlaceReviewResult(input_digest=digest(value.model_dump(mode='json')),action_id=saved[0].action_id)
