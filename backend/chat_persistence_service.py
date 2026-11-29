"""기존 NOIE 채팅 흐름에 원본 PostgreSQL 저장을 연결합니다."""

from __future__ import annotations

import hashlib
import os
import time
from datetime import datetime,timezone
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy import DateTime, func, select, update
from sqlalchemy.exc import IntegrityError
from account_write_guard import AccountWriteRejected, lock_account_for_write, require_active_account_for_write

from chat_storage_schemas import ConversationCreate, MessageCreate, UserCreate
from chat_storage_service import (
    create_conversation,
    create_message,
    create_user,
)
from database import SessionLocal
from chat_request_lifecycle import (
    ChatLeaseLost, ChatLeaseConfigurationError, guard_context, issue_lease,
    keep_chat_lease, leases_enabled, managed,
)
from models.chat_request import ChatRequestRecord
from models.conversation import Conversation
from models.message import Message
from models.user import User


@dataclass(frozen=True)
class ChatPersistenceContext:
    """한 채팅 요청에서 사용자/assistant 저장이 공유하는 식별자입니다."""

    user_id: UUID | None
    conversation_id: UUID
    request_id: UUID | None = None
    user_message_id: UUID | None = None
    chat_lease: object | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class ChatPersistenceStart:
    """새 요청의 저장 문맥 또는 중복 요청의 기존 응답을 전달합니다."""

    context: ChatPersistenceContext | None
    cached_response: dict[str, Any] | None = None


class RequestIdConflictError(Exception):
    """같은 request_id가 서로 다른 요청에 재사용됐을 때 발생합니다."""


class RequestStillProcessingError(Exception):
    """동일 요청이 다른 서버 작업에서 아직 처리 중일 때 발생합니다."""


class AuthenticatedOwnershipError(Exception):
    """검증된 사용자 문맥을 안전하게 확정하지 못했습니다. 개발 사용자로 대체하지 않습니다."""


def require_active_chat_user(user_id: UUID) -> None:
    """후속 모델 호출 직전에 원래 사용자의 활성 상태만 조회하고 세션을 닫습니다."""
    if SessionLocal is None or not isinstance(user_id, UUID):
        raise AuthenticatedOwnershipError
    try:
        with SessionLocal() as db:
            active = db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None)))
            if active is None:
                raise AuthenticatedOwnershipError
    except Exception:
        # 오류도 fail-closed로 처리하며 다른 dev-user를 찾거나 생성하지 않습니다.
        raise AuthenticatedOwnershipError from None


_DUPLICATE_WAIT_SECONDS = 60.0
_DUPLICATE_POLL_SECONDS = 0.2


def _configured_uuid(name: str) -> UUID | None:
    """선택적 UUID 환경변수를 읽고 잘못된 값은 저장 실패로 처리합니다."""

    value = os.getenv(name, "").strip()
    return UUID(value) if value else None


def _resolve_context(db, authenticated_user_id: UUID | None = None) -> ChatPersistenceContext:
    """인증 계층의 UUID를 우선하고, 없을 때만 기존 개발용 선택/bootstrap을 사용합니다."""

    from agent.daily_revision_input import visible_conversation
    if authenticated_user_id is not None:
        # 이 인자는 request body가 아니라 미래 인증 계층이 검증한 UUID만 받는 내부 경계입니다.
        if not isinstance(authenticated_user_id, UUID):
            raise AuthenticatedOwnershipError
        user = db.scalar(select(User).where(
            User.id == authenticated_user_id, User.deleted_at.is_(None),
        ))
        if user is None:
            raise AuthenticatedOwnershipError
        conversation = db.scalar(
            select(Conversation).where(
                Conversation.user_id == authenticated_user_id,
                Conversation.deleted_at.is_(None),
                visible_conversation(),
            ).order_by(Conversation.created_at.desc(), Conversation.id.desc()).limit(1)
        )
        if conversation is None:
            conversation = create_conversation(db, ConversationCreate(
                user_id=authenticated_user_id,
                title=os.getenv("NOIE_DEV_CONVERSATION_TITLE", "NOIE 개발 대화"),
            ))
        return ChatPersistenceContext(authenticated_user_id, conversation.id)

    configured_user_id = _configured_uuid("NOIE_DEV_USER_ID")
    configured_conversation_id = _configured_uuid("NOIE_DEV_CONVERSATION_ID")

    if configured_conversation_id is not None:
        conversation = db.scalar(
            select(Conversation).where(
                Conversation.id == configured_conversation_id,
                Conversation.deleted_at.is_(None),
                visible_conversation(),
            )
        )
        if conversation is None:
            raise LookupError("Configured conversation is missing or soft deleted.")
        if configured_user_id is not None and conversation.user_id != configured_user_id:
            raise LookupError("Configured user and conversation do not match.")

        user = db.scalar(
            select(User.id).where(
                User.id == conversation.user_id,
                User.deleted_at.is_(None),
            )
        )
        if user is None:
            raise LookupError("Conversation owner is missing or soft deleted.")
        return ChatPersistenceContext(conversation.user_id, conversation.id)

    user = None
    if configured_user_id is not None:
        user = db.scalar(
            select(User).where(
                User.id == configured_user_id,
                User.deleted_at.is_(None),
            )
        )
        if user is None:
            raise LookupError("Configured user is missing or soft deleted.")
    else:
        development_user_name = os.getenv("NOIE_DEV_USER_NAME", "dev-user").strip()
        if not development_user_name:
            raise ValueError("NOIE_DEV_USER_NAME must not be blank.")
        user = db.scalar(
            select(User)
            .where(
                User.name == development_user_name,
                User.deleted_at.is_(None),
            )
            .order_by(User.created_at.asc(), User.id.asc())
            .limit(1)
        )
        if user is None:
            user = create_user(db, UserCreate(name=development_user_name))

    # ID가 지정되지 않은 개발 단계에서는 해당 사용자의 최신 활성 대화를 재사용합니다.
    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.user_id == user.id,
            Conversation.deleted_at.is_(None),
            visible_conversation(),
        )
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
        .limit(1)
    )
    if conversation is None:
        title = os.getenv("NOIE_DEV_CONVERSATION_TITLE", "NOIE 개발 대화")
        conversation = create_conversation(
            db,
            ConversationCreate(user_id=user.id, title=title),
        )

    return ChatPersistenceContext(user.id, conversation.id)


def _request_hash(content: str) -> str:
    """텍스트 중복 판정이 아니라 request_id 오사용 감지용 해시를 만듭니다."""

    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _wait_for_existing_request(
    request_id: UUID,
    request_hash: str,
    *,
    authenticated_user_id: UUID | None = None,
) -> ChatPersistenceStart:
    """동시에 들어온 동일 요청이 끝날 때까지 짧게 기다린 뒤 결과를 재사용합니다."""

    deadline = time.monotonic() + _DUPLICATE_WAIT_SECONDS
    while time.monotonic() < deadline:
        with SessionLocal() as db:
            record = db.get(ChatRequestRecord, request_id)
            if record is None:
                time.sleep(_DUPLICATE_POLL_SECONDS)
                continue
            if authenticated_user_id is not None:
                # 전역 request UUID가 같아도 다른 사용자의 cached 결과는 절대 반환하지 않습니다.
                owner = db.scalar(select(Conversation.user_id).join(User, User.id == Conversation.user_id).where(
                    Conversation.id == record.conversation_id,
                    Conversation.user_id == authenticated_user_id,
                    Conversation.deleted_at.is_(None),
                    User.deleted_at.is_(None),
                ))
                if owner != authenticated_user_id:
                    raise AuthenticatedOwnershipError
            if record.request_hash != request_hash:
                raise RequestIdConflictError
            if record.status == "completed" and record.response is not None:
                _verify_daily_cached_response(db,record,_verify_receipt=True)
                return ChatPersistenceStart(
                    context=ChatPersistenceContext(
                        user_id=authenticated_user_id,
                        conversation_id=record.conversation_id,
                        request_id=record.request_id,
                        user_message_id=record.user_message_id,
                    ),
                    cached_response=record.response,
                )
            if record.status == "failed":
                raise RequestIdConflictError
        time.sleep(_DUPLICATE_POLL_SECONDS)

    raise RequestStillProcessingError


def _verify_daily_cached_response(db,record,*,_verify_receipt=False):
    from agent.daily_revision_service import epoch_count
    from agent.daily_derived_binding import require_metadata
    from agent.recommendation_service import chat_response_digest
    from memory_use_policy_service import MemoryUseDenied,SIDECAR_KEY
    from sqlalchemy.orm import aliased
    from agent.daily_derived_binding import SCHEMA
    original=aliased(Message)
    snapshot=db.execute(select(Conversation.user_id,epoch_count(Conversation.user_id),Message,
            original.metadata_,original.content).join(User,User.id==Conversation.user_id).outerjoin(Message,
            (Message.id==record.assistant_message_id)&(Message.conversation_id==Conversation.id)&(Message.role=='assistant'))
        .outerjoin(original,(original.id==record.user_message_id)&(original.conversation_id==Conversation.id)&
            (original.user_id==Conversation.user_id)&(original.role=='user'))
        .where(Conversation.id==record.conversation_id,Conversation.deleted_at.is_(None),User.deleted_at.is_(None))).first()
    if snapshot is None:raise RequestIdConflictError
    owner,count,assistant,source_metadata,source_content=snapshot
    from agent.place_memory_service import reject_superseded_response
    try:reject_superseded_response(db,owner,record.user_message_id)
    except ValueError:raise RequestIdConflictError from None
    if assistant is None or assistant.user_id not in (None,owner) or assistant.content!=record.response.get('reply'):
        raise RequestIdConflictError
    metadata,content,author=assistant.metadata_,assistant.content,assistant.user_id
    from agent.place_question_binding import require_marker
    try:
        require_marker(source_metadata,metadata)
        from agent.object_question_binding import require_marker as require_object_question
        require_object_question(source_metadata,metadata)
        from agent.task_response_binding import require_marker as require_tasks,verify as verify_tasks
        require_tasks(source_metadata,metadata)
        verify_tasks(db,ChatPersistenceContext(owner,record.conversation_id,record.request_id,record.user_message_id),assistant,record.response)
    except (ValueError,MemoryUseDenied,PermissionError):
        raise RequestIdConflictError from None
    authority=metadata.get(SIDECAR_KEY) if isinstance(metadata,dict) else None
    marker=source_metadata.get('daily_provenance_schema') if isinstance(source_metadata,dict) else None
    if marker is not None and (marker!=SCHEMA or not isinstance(authority,dict) or 'daily' not in authority):
        raise RequestIdConflictError
    if isinstance(authority,dict) and 'daily' in authority:
        if (content!=record.response.get('reply') or author not in (None,owner) or source_content is None
                or hashlib.sha256(source_content.encode()).hexdigest()!=record.request_hash):raise RequestIdConflictError
    try:
        if _verify_receipt:
            from agent.recommendation_service import verify_completed_sealed_chat
            verify_completed_sealed_chat(db,ChatPersistenceContext(owner,record.conversation_id,
                record.request_id,record.user_message_id),assistant,record.response,_daily_epoch=count)
        else:
            require_metadata(db,owner,metadata,known_epoch=count,request_id=record.request_id,response_hash=chat_response_digest(record.response))
    except (MemoryUseDenied,ValueError,TypeError,KeyError):raise RequestIdConflictError from None


def begin_chat_request(
    content: str,
    request_id: UUID | None,
    *,
    authenticated_user_id: UUID | None = None,
) -> ChatPersistenceStart:
    """요청을 선점하고 사용자 원문을 OpenAI 호출 전에 한 번만 저장합니다."""

    if SessionLocal is None:
        if leases_enabled():
            raise ChatLeaseConfigurationError("chat_lease_database_required")
        # 실제 인증 경로는 DB 검증 없이 저장을 건너뛰어 성공한 것처럼 진행하지 않습니다.
        if authenticated_user_id is not None:
            raise AuthenticatedOwnershipError
        print("[noie] chat persistence skipped: DATABASE_URL is not configured")
        return ChatPersistenceStart(context=None)

    request_hash = _request_hash(content)
    if leases_enabled() and request_id is None:
        raise ChatLeaseLost("chat_request_id_required")
    try:
        with SessionLocal() as db:
            context = _resolve_context(db, authenticated_user_id=authenticated_user_id)
            # bootstrap의 commit 이후 새 쓰기 transaction에서 원래 소유자를 다시 보호합니다.
            try:
                require_active_account_for_write(db, context.user_id)
            except Exception as error:
                # 검사 장애도 삭제 거부와 동일하게 종료합니다. dev 응답 fallback으로 우회하지 않습니다.
                raise AuthenticatedOwnershipError from error

            # request_id가 없는 구버전 클라이언트는 기존 저장 동작을 그대로 유지합니다.
            if request_id is None:
                user_message = create_message(
                    db,
                    context.conversation_id,
                    MessageCreate(role="user", content=content),
                )
                return ChatPersistenceStart(
                    context=ChatPersistenceContext(
                        user_id=context.user_id,
                        conversation_id=context.conversation_id,
                        user_message_id=user_message.id,
                    )
                )

            record = ChatRequestRecord(
                request_id=request_id,
                conversation_id=context.conversation_id,
                request_hash=request_hash,
                status="processing",
            )
            db.add(record)
            try:
                # PK unique constraint가 동시에 들어온 요청 중 하나만 선점하게 합니다.
                db.flush()
            except IntegrityError:
                db.rollback()
                return _wait_for_existing_request(
                    # 개발 모드 duplicate도 최초 선택한 local 계정 밖으로 결과를 돌려주지 않습니다.
                    request_id, request_hash, authenticated_user_id=context.user_id,
                )

            user_message = Message(
                conversation_id=context.conversation_id,
                user_id=context.user_id,
                role="user",
                content=content,
                metadata_={"request_id": str(request_id)},
            )
            db.add(user_message)
            db.flush()
            record.user_message_id = user_message.id
            lease = issue_lease(db, record, context.user_id)
            db.commit()

            return ChatPersistenceStart(
                context=ChatPersistenceContext(
                    user_id=context.user_id,
                    conversation_id=context.conversation_id,
                    request_id=request_id,
                    user_message_id=user_message.id,
                    chat_lease=lease,
                )
            )
    except AccountWriteRejected as error:
        # 개발 경로도 이미 확인한 계정이 삭제됐다면 다른 사용자로 fallback하지 않습니다.
        raise AuthenticatedOwnershipError from error
    except (RequestIdConflictError, RequestStillProcessingError, AuthenticatedOwnershipError,
            ChatLeaseLost, ChatLeaseConfigurationError):
        raise
    except Exception as error:
        if authenticated_user_id is not None or leases_enabled():
            # 인증된 사용자 검증/저장 오류는 fail closed합니다. 외부에 DB 오류 원문을 전달하지 않습니다.
            raise AuthenticatedOwnershipError from error
        # 저장 장애가 기존 채팅 기능까지 막지 않도록 request_id 저장만 건너뜁니다.
        print(f"[noie] user message persistence failed: {type(error).__name__}")
        return ChatPersistenceStart(context=None)


def chat_lease_scope(context):
    return keep_chat_lease(context, SessionLocal)


def _transition_managed_request(db, context, record, *, status, assistant_id=None, response=None, source_deadline=None):
    """The conditional SQL write is the authority linearization point, not the earlier guard."""
    if status not in {"completed", "failed"}:
        raise ValueError("unsupported_chat_transition")
    with db.no_autoflush:
        guard_context(db, context, row=record)
        if db.is_modified(record, include_collections=False):
            raise ChatLeaseLost("chat_request_transition_dirty")
        # Flush assistant/adoption under the existing locks, never a dirty Request.
        # A rejected transition rolls these uncommitted writes back with the session.
        db.flush()
        guard_context(db, context, row=record)
        table = ChatRequestRecord.__table__
        lease = context.chat_lease
        source = select(Message.id).join(Conversation, Conversation.id == Message.conversation_id).join(
            User, User.id == Conversation.user_id).where(
                Message.id == table.c.user_message_id, Message.role == "user",
                Message.user_id == context.user_id, Message.conversation_id == table.c.conversation_id,
                Conversation.user_id == context.user_id, Conversation.deleted_at.is_(None),
                User.deleted_at.is_(None)).correlate(table).exists()
        values = {"status": status}
        if status == "completed":
            values.update(assistant_message_id=assistant_id, response=jsonable_encoder(response))
        statement = update(table).where(
            table.c.request_id == context.request_id,
            table.c.conversation_id == context.conversation_id,
            table.c.user_message_id == context.user_message_id,
            table.c.request_hash == record.request_hash,
            table.c.status == "processing", table.c.expired_at.is_(None), table.c.lease_owner == lease.owner,
            table.c.fence_epoch == lease.epoch,
            table.c.lease_expires_at > func.clock_timestamp(type_=DateTime(timezone=True)), source,
        ).values(**values).returning(table.c.request_id)
        if source_deadline is not None:
            statement = statement.where(func.clock_timestamp(type_=DateTime(timezone=True)) < source_deadline)
        if db.execute(statement).scalars().all() != [context.request_id]:
            raise ChatLeaseLost("chat_request_transition_rejected")
        # Core UPDATE must not be followed by an unconditional ORM Request UPDATE.
        db.expire(record)


def _insert_chat_assistant(db, context, content, source, decision):
    assistant = Message(conversation_id=context.conversation_id, user_id=None, role="assistant",
        content=content, metadata_={"source": source, "request_id": str(context.request_id)})
    db.add(assistant)
    db.flush()
    if decision is not None:
        assistant.metadata_ = {**assistant.metadata_, "recommendation_decision": decision}
    return assistant


def complete_chat_request(
    context: ChatPersistenceContext | None,
    content: str,
    source: str,
    response: dict[str, Any],
    *,
    reject_unsafe_response: bool = False,
    recommendation_delivery=None,
    recommendation_decision=None,
    assistant_memory_grounding=None,
    schedule_delivery=None,
    object_grounding=(),
) -> bool:
    """최종 assistant 원문과 재사용할 API 응답을 한 transaction으로 완료합니다."""

    if context is None:
        return False
    if SessionLocal is None:
        if reject_unsafe_response:
            raise AuthenticatedOwnershipError
        return False

    transition_started = False
    try:
        with SessionLocal() as db:
            # 외부 응답 생성은 끝났습니다. User -> request 순서로 잠그고 같은 transaction에서 저장합니다.
            from agent.lv4.relationship_source import validate_semantic_audit
            validate_semantic_audit(recommendation_decision)
            if recommendation_delivery is not None:
                bound_decision = recommendation_delivery.binding.get("decision", {})
                validate_semantic_audit(bound_decision)
                public_audit = recommendation_decision.get("semantic_selection") if isinstance(recommendation_decision, dict) else None
                if (bound_decision.get("semantic_selection") != public_audit):
                    raise AccountWriteRejected("semantic_selection_changed")
            if recommendation_decision is not None and response.get("reply") != content:
                raise AccountWriteRejected("chat_response_changed")
            if recommendation_delivery is not None:
                from agent.recommendation_service import chat_response_digest
                if recommendation_delivery.binding.get("response_sha256") != chat_response_digest(response):
                    raise AccountWriteRejected("chat_response_changed")
            body_bound = recommendation_delivery is not None and recommendation_delivery.binding.get("body_source_bound") is True
            emotion_bound = recommendation_delivery is not None and recommendation_delivery.binding.get("emotion_source_bound") is True
            cognitive_bound = recommendation_delivery is not None and recommendation_delivery.binding.get("cognitive_source_bound") is True
            relationship_bound = recommendation_delivery is not None and recommendation_delivery.binding.get('relationship_source_bound') is True
            from agent.chat_schedule_binding import is_schedule_h1_response
            schedule_bound=schedule_delivery is not None or is_schedule_h1_response(response)
            if schedule_bound and (recommendation_delivery is not None or recommendation_decision is not None or assistant_memory_grounding is not None):
                raise AccountWriteRejected('mixed_schedule_delivery_unsupported')
            state_bound = body_bound or emotion_bound or cognitive_bound
            from agent.task_response import marked as task_marked
            task_bound=task_marked(recommendation_decision)
            if response.get('task_response') is not None and not task_bound:
                raise AccountWriteRejected('task_response_material_required')
            if state_bound or relationship_bound or schedule_bound or task_bound:
                if context.request_id is None or getattr(context, "chat_lease", None) is None:
                    raise AccountWriteRejected("state_source_lease_required")
                from account_write_guard import bound_lifecycle_lock_wait
                bound_lifecycle_lock_wait(db)
                if db.scalar(select(User.id).where(User.id == context.user_id,
                        User.deleted_at.is_(None)).with_for_update()) is None:
                    raise AccountWriteRejected("account_write_rejected")
            require_active_account_for_write(db, context.user_id)
            from memory_use_policy_service import verify_usage, authority_sidecar, SIDECAR_KEY
            from agent.recommendation_service import chat_response_digest
            verify_usage(db)
            owner = db.scalar(select(Conversation.user_id).where(
                Conversation.id == context.conversation_id,
                Conversation.deleted_at.is_(None),
            ))
            if owner != context.user_id:
                raise AccountWriteRejected("account_write_rejected")
            from agent.recommendation_service import require_sealed_chat_receipt
            if context.request_id is None:
                if schedule_bound:raise AccountWriteRejected('schedule_request_id_required')
                guard_context(db, context)
                require_sealed_chat_receipt(db, context, recommendation_delivery)
                assistant = Message(conversation_id=context.conversation_id, user_id=None,
                    role="assistant", content=content, metadata_={"source": source,
                        "recommendation_decision": recommendation_decision})
                db.add(assistant)
                db.flush()
                authority = authority_sidecar(context, chat_response_digest(response))
                if authority is not None:
                    assistant.metadata_ = {**assistant.metadata_, SIDECAR_KEY: authority}
                if recommendation_delivery is not None:
                    from agent.recommendation_service import bind_chat_recommendation
                    bind_chat_recommendation(db, context, assistant, content, source, recommendation_delivery, response=response)
                if assistant_memory_grounding is not None:
                    from memory_service import bind_assistant_memory_grounding
                    bind_assistant_memory_grounding(db, context, assistant, response, assistant_memory_grounding)
                from agent.place_question_binding import bind_question
                if isinstance(recommendation_decision,dict) and recommendation_decision.get('place_question') is not None:
                    db.flush()
                bind_question(db,context,assistant,response,recommendation_decision)
                from agent.object_question_binding import bind_question as bind_object_question
                bind_object_question(db,context,assistant,response,recommendation_decision)
                from agent.task_response_binding import bind as bind_tasks
                bind_tasks(db,context,assistant,response,recommendation_decision)
                if object_grounding and isinstance(recommendation_decision,dict) and recommendation_decision.get('object_question') is not None:
                    db.flush()  # Preserve the question stamp before grounding refreshes the source row.
                if object_grounding:
                    from agent.lv4.object_context import bind
                    bind(db,context,content,object_grounding)
                verify_usage(db)
                db.commit()
                return True

            record = db.scalar(
                select(ChatRequestRecord)
                .where(ChatRequestRecord.request_id == context.request_id)
                .with_for_update()
            )
            if record is None or record.status != "processing":
                if reject_unsafe_response:
                    raise AccountWriteRejected("account_write_rejected")
                return False
            if record.conversation_id != context.conversation_id or record.user_message_id != context.user_message_id:
                raise AccountWriteRejected("account_write_rejected")
            if managed(record) or getattr(context, "chat_lease", None) is not None or leases_enabled():
                guard_context(db, context, row=record)
            original = db.get(Message, context.user_message_id, populate_existing=True)
            if (original is None or original.role != "user" or original.user_id != context.user_id
                    or original.conversation_id != context.conversation_id
                    or hashlib.sha256(original.content.encode()).hexdigest() != record.request_hash):
                raise AccountWriteRejected("account_write_rejected")
            # H1 Writer와 같은 request 잠금 안에서 누락을 검사해 일반 완료로의 경쟁 다운그레이드를 막습니다.
            require_sealed_chat_receipt(db, context, recommendation_delivery)

            if relationship_bound:
                from agent.recommendation_service import verify_chat_receipt
                from agent.chat_recommendation_binding import _read_binding, validate_recovery_binding
                from chat_recovery_service import _lock_sources
                row, action = verify_chat_receipt(db,context,content,source,recommendation_delivery,lock=False)
                _lock_sources(db,_read_binding(action),context.user_id)
                validate_recovery_binding(db,context,row,action,response=response)
            from agent.place_suggestion import marked as place_suggestion_marked,PlaceSuggestionMaterial
            place_bound=place_suggestion_marked(recommendation_decision)
            if place_bound:
                from agent.recommendation_service import verify_chat_receipt
                from agent.chat_recommendation_binding import _read_binding,validate_recovery_binding
                from chat_recovery_service import _lock_sources
                from models import ObjectIdentity
                row,action=verify_chat_receipt(db,context,content,source,recommendation_delivery,lock=False)
                _lock_sources(db,_read_binding(action),context.user_id)
                material=PlaceSuggestionMaterial.model_validate(recommendation_decision['place_suggestion'])
                db.scalar(select(ObjectIdentity).where(ObjectIdentity.id==material.identity_id,
                    ObjectIdentity.user_id==context.user_id).with_for_update(read=True))
                validate_recovery_binding(db,context,row,action,response=response)
            from agent.chat_schedule_binding import KEY as SCHEDULE_KEY,verify_schedule_delivery
            schedule_material=None
            if schedule_bound or SCHEDULE_KEY in original.metadata_:
                schedule_original,schedule_material,schedule_deadline=verify_schedule_delivery(db,context,schedule_delivery,content,response)
            assistant_message = _insert_chat_assistant(db, context, content, source, recommendation_decision)
            if recommendation_decision is None:
                assistant_message.metadata_ = {**assistant_message.metadata_, "recommendation_decision": None}
            authority = authority_sidecar(context, chat_response_digest(response))
            if authority is not None:
                assistant_message.metadata_ = {**assistant_message.metadata_, SIDECAR_KEY: authority}
                if 'daily' in authority:
                    from agent.daily_derived_binding import SCHEMA
                    original.metadata_={**original.metadata_,'daily_provenance_schema':SCHEMA}
            source_deadline = None
            if schedule_material is not None:
                from agent.chat_schedule_binding import publish_schedule_receipt
                publish_schedule_receipt(db,context,assistant_message,schedule_original,schedule_material)
                source_deadline=schedule_deadline
            if state_bound:
                from agent.chat_recommendation_binding import validate_recovery_binding, body_adoption_deadline, emotion_adoption_deadline, cognitive_adoption_deadline
                from agent.recommendation_service import verify_chat_receipt
                from agent.joint_judgment import marked as joint_marked
                from chat_request_lifecycle import database_now
                if joint_marked(recommendation_decision):
                    db.flush()  # Keep source validation clean within the completion transaction.
                row, action = verify_chat_receipt(db, context, content, source, recommendation_delivery)
                now = database_now(db)
                envelope = validate_recovery_binding(db, context, row, action, response=response, now=now)
                deadlines = (body_adoption_deadline(db, envelope, now), emotion_adoption_deadline(db, envelope, now),
                    cognitive_adoption_deadline(db, envelope, now))
                source_deadline = min((deadline for deadline in deadlines if deadline is not None), default=None)
                if source_deadline is None:
                    raise AccountWriteRejected("state_source_missing")
            if recommendation_delivery is not None:
                from agent.recommendation_service import bind_chat_recommendation
                from agent.joint_judgment import marked as joint_marked
                if place_bound or joint_marked(recommendation_decision):db.flush()
                bind_chat_recommendation(db, context, assistant_message, content, source, recommendation_delivery, response=response)
            if assistant_memory_grounding is not None:
                from memory_service import bind_assistant_memory_grounding
                bind_assistant_memory_grounding(db, context, assistant_message, response, assistant_memory_grounding)
            from agent.place_question_binding import bind_question
            if isinstance(recommendation_decision,dict) and recommendation_decision.get('place_question') is not None:
                db.flush()
            bind_question(db,context,assistant_message,response,recommendation_decision)
            from agent.object_question_binding import bind_question as bind_object_question
            bind_object_question(db,context,assistant_message,response,recommendation_decision)
            from agent.task_response_binding import bind as bind_tasks
            bind_tasks(db,context,assistant_message,response,recommendation_decision)
            if task_bound:
                from agent.task_response_binding import adoption_deadline
                task_limit=adoption_deadline(db,recommendation_decision,datetime.now(timezone.utc))
                if task_limit is not None:source_deadline=min(source_deadline,task_limit) if source_deadline else task_limit
            if object_grounding and isinstance(recommendation_decision,dict) and recommendation_decision.get('object_question') is not None:
                db.flush()  # Same transaction; no partial completion is published.
            if object_grounding:
                from agent.lv4.object_context import bind
                bind(db,context,content,object_grounding)
            if managed(record):
                transition_started = True
                _transition_managed_request(db, context, record, status="completed",
                    assistant_id=assistant_message.id, response=response, source_deadline=source_deadline)
            else:
                record.assistant_message_id = assistant_message.id
                record.status = "completed"
                record.response = jsonable_encoder(response)
            verify_usage(db)
            if relationship_bound:
                validate_recovery_binding(db,context,row,action,response=response)
            if schedule_material is not None:
                from agent.chat_schedule_binding import revalidate_schedule_before_commit
                revalidate_schedule_before_commit(db,context,schedule_material,response)
            db.commit()
            return True
    except Exception as error:
        # 실패 상태만 기록하며, 검사 실패 후 생성 결과를 성공 응답으로 전달하지 않습니다.
        print(f"[noie] assistant message persistence failed: {type(error).__name__}")
        if not transition_started and not isinstance(error, ChatLeaseLost):
            mark_chat_request_failed(context)
        if reject_unsafe_response:
            raise AuthenticatedOwnershipError from error
        return False


def mark_chat_request_failed(context: ChatPersistenceContext | None) -> None:
    """응답 생성 실패를 표시해 중복 요청이 무한히 기다리지 않게 합니다."""

    if context is None or context.request_id is None or SessionLocal is None:
        return

    try:
        with SessionLocal() as db:
            # 실패 정리도 User -> request 순서입니다. 비활성 계정에는 상태만 바꾸며 payload는 쓰지 않습니다.
            lock_account_for_write(db, context.user_id)
            # 취소 상태도 원래 소유자가 일치할 때만 변경합니다. 잘못된 context는 타인 요청을 건드리지 않습니다.
            owner = db.scalar(select(Conversation.user_id).where(Conversation.id == context.conversation_id))
            if owner != context.user_id:
                return
            record = db.scalar(select(ChatRequestRecord).where(
                ChatRequestRecord.request_id == context.request_id,
                ChatRequestRecord.conversation_id == context.conversation_id,
            ).with_for_update())
            if (record is not None and record.status == "processing"
                    and record.user_message_id == context.user_message_id):
                if managed(record) or getattr(context, "chat_lease", None) is not None or leases_enabled():
                    guard_context(db, context, row=record)
                if managed(record):
                    _transition_managed_request(db, context, record, status="failed")
                else:
                    record.status = "failed"
                db.commit()
    except Exception as error:
        print(f"[noie] chat request failure marking failed: {type(error).__name__}")


# Expired/legacy requests remain unchanged here. Explicit recovery/takeover is not H2.1.
