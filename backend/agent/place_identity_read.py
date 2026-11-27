"""PlaceEvent 직접 기반의 읽기 미리보기. 승인 영수증이나 영속 Link가 아닙니다."""
from uuid import UUID
from typing import Literal
from datetime import datetime, timezone

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, or_

from auth_context import AuthPrincipal
from agent.action_ownership import owned_action_context
from agent.object_identity_service import object_identities_enabled, validate_identity_action
from agent.place_event_service import get_place_event
from agent.place_experience_service import record_report
from agent.thing_transition_schemas import digest
from memory_use_policy_service import source_views, MemoryUseDenied, place_source_predicate
from models import AgentAction, Conversation, Message, PlaceEvent, ObjectAlias, ObjectIdentity, ObjectMention, ObjectMentionIdentityLink
from agent.place_read_scope import memo


class CandidateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_message_id: UUID
    query: str = Field(min_length=1,max_length=100)

    @field_validator('query')
    @classmethod
    def nonblank(cls,value):
        if not value.strip():
            raise ValueError('query_required')
        return value.strip()


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_message_id: UUID
    identity_id: UUID
    expected_identity_revision: int = Field(strict=True,ge=1)
    expected_source_digest: str = Field(pattern='^[0-9a-f]{64}$')
    expected_target_digest: str = Field(pattern='^[0-9a-f]{64}$')


class CandidateView(BaseModel):
    model_config = ConfigDict(extra='forbid')
    identity_id: UUID
    revision: int = Field(strict=True,ge=1)
    alias_id: UUID
    label: str = Field(min_length=1,max_length=500)
    source_label: str = Field(min_length=1,max_length=500)


class SearchCandidate(CandidateView):
    target_digest: str = Field(pattern='^[0-9a-f]{64}$')


class CandidatesView(BaseModel):
    model_config = ConfigDict(extra='forbid')
    place_event_id: UUID
    request_message_id: UUID
    source_digest: str = Field(pattern='^[0-9a-f]{64}$')
    candidates: list[SearchCandidate] = Field(max_length=25)
    search_complete: bool = Field(strict=True)
    state: Literal['selection_required','no_verified_candidates']
    can_execute: Literal[False]
    persisted_link: Literal[False]


class PreviewView(BaseModel):
    model_config = ConfigDict(extra='forbid')
    place_event_id: UUID
    request_message_id: UUID
    candidate: CandidateView
    source_digest: str = Field(pattern='^[0-9a-f]{64}$')
    target_digest: str = Field(pattern='^[0-9a-f]{64}$')
    preview_digest: str = Field(pattern='^[0-9a-f]{64}$')
    state: Literal['preview_only']
    approval_required: Literal[True]
    can_execute: Literal[False]
    persisted_link: Literal[False]


@memo('place_source',lambda db,principal,place_id,request_id:(principal.user_id,place_id,request_id))
def _source(db,principal,place_id,request_id):
    if not isinstance(principal,AuthPrincipal):
        raise HTTPException(401,'인증이 필요합니다.')
    if db.new or db.dirty or db.deleted:
        raise ValueError('place_preview_clean_session_required')
    row=get_place_event(db,place_id,principal.user_id)
    metadata,original=record_report(db,row)
    if metadata is None:
        raise ValueError('place_preview_legacy_source_unverified')
    request=db.scalar(select(Message).join(Conversation,Conversation.id==Message.conversation_id).where(
        Message.id==request_id,Message.user_id==principal.user_id,Message.role=='user',
        Conversation.user_id==principal.user_id,Conversation.deleted_at.is_(None)).execution_options(populate_existing=True))
    action=db.scalar(select(AgentAction).where(AgentAction.id==row.agent_action_id,
        AgentAction.user_id==principal.user_id,owned_action_context()).execution_options(populate_existing=True))
    if request is None or action is None:
        raise HTTPException(404,'장소 원문을 확인할 수 없습니다.')
    _permitted(db,principal.user_id,[original,request])
    if db.scalar(select(PlaceEvent.id).where(PlaceEvent.id==row.id,
            place_source_predicate(principal.user_id,datetime.now(timezone.utc),'RECOMMENDATION'))) is None:
        raise ValueError('place_preview_source_unavailable')
    if (not isinstance(action.result,dict) or action.result.get('outcome')!='place_event_recorded'
            or not isinstance(action.result.get('data'),dict)
            or action.result['data'].get('place_event_id')!=str(row.id)
            or type(action.result['data'].get('recorded')) is not bool):
        raise ValueError('place_preview_receipt_changed')
    snapshot=dict(profile='place-identity-preview-v1',owner=str(principal.user_id),place_event_id=str(row.id),
        source_message_id=str(original.id),source_conversation_id=str(original.conversation_id),
        source_content=original.content,place_name=row.place_name,kind=row.kind,preference=row.preference,
        occurred_at=row.occurred_at.isoformat() if row.occurred_at else None,
        place_updated_at=row.updated_at.isoformat(),metadata=row.metadata_,
        source_action=dict(id=str(action.id),action_id=str(action.action_id),arguments=action.arguments,
            result=action.result,confirmation_status=action.confirmation_status),
        request_message_id=str(request.id),request_conversation_id=str(request.conversation_id),request_content=request.content)
    return row,digest(snapshot)


def _permitted(db,owner,messages):
    # 향후 추천에 사용할 후보를 위한 보수적 목적 제한입니다. 숨긴 원문으로 이름을 보충하지 않습니다.
    if any(m is None for m in messages):
        raise ValueError('place_identity_source_missing')
    views=source_views(db,owner,messages,'RECOMMENDATION')
    if any(views[m.id][0]!=m.content for m in messages):
        raise MemoryUseDenied('place_identity_source_restricted')


def _identity(db,owner,identity_id):
    from agent.place_memory_service import identity_view
    identity,aliases,stamp=identity_view(db,owner,identity_id)
    primary=next(a for a in aliases if a.is_primary)
    origin=db.get(AgentAction,identity.agent_action_id,populate_existing=True)
    source_label=origin.arguments.get('alias',primary.label)
    if origin.tool_name!='manage_place_memory':
        from agent.object_identity_schemas import bound_object_identity_arguments
        mention=db.get(ObjectMention,bound_object_identity_arguments(origin).mention_id)
        source_label=mention.label
    return dict(identity_id=str(identity.id),revision=identity.revision,alias_id=str(primary.id),
        label=primary.label,source_label=source_label),stamp,{}


def identity_candidates(db,principal,place_id,request):
    from memory_use_policy_service import MemoryUseDenied
    with db.no_autoflush:
        row,source_digest=_selection_source(db,principal,place_id,request.request_message_id)
        if not object_identities_enabled():
            raise HTTPException(503,'장소 Identity 조회가 활성화되지 않았습니다.')
        origin_label=select(ObjectMention.id).join(ObjectMentionIdentityLink,ObjectMentionIdentityLink.mention_id==ObjectMention.id).where(
            ObjectMentionIdentityLink.identity_id==ObjectIdentity.id,ObjectMentionIdentityLink.agent_action_id==ObjectIdentity.agent_action_id,
            ObjectMentionIdentityLink.user_id==principal.user_id,ObjectMentionIdentityLink.status=='active',
            ObjectMentionIdentityLink.deleted_at.is_(None),ObjectMention.user_id==principal.user_id,ObjectMention.kind=='place',
            ObjectMention.status=='active',ObjectMention.deleted_at.is_(None),ObjectMention.label.contains(request.query,autoescape=True)).exists()
        rows=list(db.scalars(select(ObjectIdentity.id).join(ObjectAlias,ObjectAlias.identity_id==ObjectIdentity.id)
            .where(ObjectIdentity.user_id==principal.user_id,ObjectIdentity.kind=='place',ObjectIdentity.status=='active',
                ObjectIdentity.deleted_at.is_(None),ObjectAlias.user_id==principal.user_id,
                ObjectAlias.status=='active',ObjectAlias.deleted_at.is_(None),
                or_(ObjectAlias.label.contains(request.query,autoescape=True),origin_label))
            .distinct().order_by(ObjectIdentity.id).limit(26)))
        candidates=[]
        for identity_id in rows[:25]:
            try:
                value,target_digest,_=_identity(db,principal.user_id,identity_id)
            except (ValueError,HTTPException,MemoryUseDenied):
                continue
            candidates.append({**value,'target_digest':target_digest})
        return dict(place_event_id=str(row.id),request_message_id=str(request.request_message_id),
            source_digest=source_digest,candidates=candidates,search_complete=len(rows)<26,
            state='selection_required' if candidates else 'no_verified_candidates',
            can_execute=False,persisted_link=False)


def identity_preview(db,principal,place_id,request):
    with db.no_autoflush:
        row,source_digest=_selection_source(db,principal,place_id,request.request_message_id)
        if request.expected_source_digest!=source_digest:
            raise ValueError('place_identity_source_changed')
        value,target_digest,_=_identity(db,principal.user_id,request.identity_id)
        if request.expected_target_digest!=target_digest:
            raise ValueError('place_identity_target_changed')
        if request.expected_identity_revision!=value['revision']:
            raise ValueError('place_identity_revision_changed')
        preview_digest=digest(dict(source_digest=source_digest,target_digest=target_digest))
        return dict(place_event_id=str(row.id),request_message_id=str(request.request_message_id),candidate=value,
            source_digest=source_digest,target_digest=target_digest,preview_digest=preview_digest,
            state='preview_only',approval_required=True,can_execute=False,persisted_link=False)


def _selection_source(db,principal,place_id,request_id):
    from agent.place_memory_service import project
    row,original=_source(db,principal,place_id,request_id)
    view=project(db,row)
    return row,digest(dict(original=original,effective=view._place_epoch))
