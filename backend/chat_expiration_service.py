"""Explicit, owner-scoped logical expiry only. No deletion, replay, or scheduler."""
import os
from uuid import UUID
from sqlalchemy import DateTime, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from account_write_guard import bound_lifecycle_lock_wait
from auth_context import AuthPrincipal
from chat_request_lifecycle import ChatLeaseLost, database_now, managed
from chat_recovery_service import RecoveryRejected, bound_policy_deadline
from models.agent_action import AgentAction
from models.chat_request import ChatRequestRecord
from models.conversation import Conversation
from models.message import Message
from models.recommendation import Recommendation
from models.user import User

MAX_BATCH = 25

def expiration_enabled():
    return os.getenv("NOIE_CHAT_EXPIRATION_ENABLED", "").strip().lower() in {"true", "1", "yes", "on"}

def cleanup_enabled():
    return expiration_enabled() and os.getenv("NOIE_CHAT_CLEANUP_ENABLED", "").strip().lower() in {"true", "1", "yes", "on"}

def _transition_expired(db, context, record, deadline):
    """Successful conditional UPDATE is the linearization point; hold locks to commit."""
    table = ChatRequestRecord.__table__
    owner = select(Conversation.id).join(User).where(
        Conversation.id == table.c.conversation_id, Conversation.user_id == context.user_id,
        Conversation.deleted_at.is_(None), User.deleted_at.is_(None)).correlate(table).exists()
    clock = func.clock_timestamp(type_=DateTime(timezone=True))
    changed = db.execute(update(table).where(table.c.request_id == context.request_id,
        table.c.conversation_id == context.conversation_id, table.c.user_message_id == context.user_message_id,
        table.c.request_hash == record.request_hash, table.c.status == "failed", table.c.expired_at.is_(None),
        table.c.assistant_message_id.is_(None), table.c.response.is_(None),
        table.c.lease_owner == record.lease_owner, table.c.fence_epoch == record.fence_epoch,
        table.c.lease_expires_at <= clock, clock >= deadline, owner,
    ).values(expired_at=clock).returning(table.c.request_id)).scalars().all()
    if changed != [context.request_id]:
        raise RecoveryRejected("UNKNOWN")
    db.expire(record)

def expire_chat_request(principal, request_id):
    from chat_persistence_service import ChatPersistenceContext, SessionLocal
    from agent.chat_recommendation_binding import _validate_sealed_delivery
    from agent.recommendation_service import ChatRecommendationReceipt, verify_chat_receipt
    if not isinstance(principal, AuthPrincipal) or not isinstance(request_id, UUID):
        raise RecoveryRejected("Authentication required", 401)
    if not expiration_enabled():
        raise RecoveryRejected("Not found", 404)
    if SessionLocal is None:
        raise RecoveryRejected("expiration_unavailable", 503)
    try:
        with SessionLocal() as db, db.no_autoflush:
            bound_lifecycle_lock_wait(db)
            if db.scalar(select(User.id).where(User.id == principal.user_id,
                    User.deleted_at.is_(None)).with_for_update()) is None:
                raise RecoveryRejected("Not found", 404)
            record = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == request_id)
                .with_for_update().execution_options(populate_existing=True))
            if record is None or db.scalar(select(Conversation.id).where(
                    Conversation.id == record.conversation_id, Conversation.user_id == principal.user_id,
                    Conversation.deleted_at.is_(None)).with_for_update(read=True)) is None:
                raise RecoveryRejected("Not found", 404)
            if record.expired_at is not None:
                return dict(status="EXPIRED", request_id=str(request_id))
            if record.status == "completed":
                return dict(status="COMPLETED", request_id=str(request_id))
            if (record.status != "failed" or not managed(record) or record.fence_epoch < 1
                    or record.assistant_message_id is not None or record.response is not None):
                raise RecoveryRejected("UNKNOWN")
            rows = list(db.scalars(select(Recommendation).where(Recommendation.user_id == principal.user_id,
                Recommendation.message_id == record.user_message_id).limit(2)))
            if len(rows) != 1:
                raise RecoveryRejected("UNKNOWN")
            action = db.scalar(select(AgentAction).where(AgentAction.id == rows[0].agent_action_id,
                AgentAction.user_id == principal.user_id).with_for_update().execution_options(populate_existing=True))
            row = db.scalar(select(Recommendation).where(Recommendation.id == rows[0].id,
                Recommendation.user_id == principal.user_id).with_for_update().execution_options(populate_existing=True))
            if action is None or row is None:
                raise RecoveryRejected("UNKNOWN")
            context = ChatPersistenceContext(principal.user_id, record.conversation_id, request_id, record.user_message_id)
            now = database_now(db)
            # Expiration preserves historical Evidence; it does NOT assert that expired
            # Place or superseded Memory is usable for adoption. Recovery retains that check.
            envelope = _validate_sealed_delivery(db, context, row, action, now=now)
            # Logical retention is not personalization; require the original authority identity,
            # while current use grants remain mandatory in adoption/Recovery.
            from memory_use_policy_service import SIDECAR_KEY, BINDING_SCHEMA
            authority = action.metadata_.get(SIDECAR_KEY)
            if (not isinstance(authority, dict) or authority.get("schema") != BINDING_SCHEMA
                    or authority.get("user_id") != str(principal.user_id)
                    or authority.get("request_id") != str(request_id)
                    or authority.get("response_sha256") != envelope.response_sha256
                    or not isinstance(authority.get("grants"), list)
                    or not isinstance(authority.get("sources"), list)):
                raise RecoveryRejected("UNKNOWN")
            deadline = bound_policy_deadline(envelope)
            stamp = dict(request_id=str(request_id), lease_owner=str(record.lease_owner), fence_epoch=record.fence_epoch)
            binding = row.metadata_.get("chat_delivery", {})
            if binding.get("request_lease") != stamp or record.request_hash != envelope.source_sha256:
                raise RecoveryRejected("UNKNOWN")
            verify_chat_receipt(db, context, envelope.response["reply"], envelope.reply_source,
                ChatRecommendationReceipt(row.id, action.action_id, binding), lock=False, check_use=False)
            if db.scalar(select(Message.id).where(Message.conversation_id == context.conversation_id,
                    Message.role == "assistant", Message.metadata_["request_id"].as_string() == str(request_id)).limit(1)):
                raise RecoveryRejected("UNKNOWN")
            if now < deadline or record.lease_expires_at is None or record.lease_expires_at > now:
                return dict(status="NOT_DUE", request_id=str(request_id))
            _transition_expired(db, context, record, deadline)
            db.commit()
            return dict(status="EXPIRED", request_id=str(request_id))
    except RecoveryRejected:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, ChatLeaseLost):
        raise RecoveryRejected("UNKNOWN") from None
    except SQLAlchemyError:
        raise RecoveryRejected("expiration_unavailable", 503) from None

def cleanup_chat_requests(principal, *, limit=10, after=None):
    from chat_persistence_service import SessionLocal
    if not isinstance(principal, AuthPrincipal):
        raise RecoveryRejected("Authentication required", 401)
    if not cleanup_enabled():
        raise RecoveryRejected("Not found", 404)
    if type(limit) is not int or not 1 <= limit <= MAX_BATCH or (after is not None and not isinstance(after, UUID)):
        raise RecoveryRejected("invalid_batch", 422)
    if SessionLocal is None:
        raise RecoveryRejected("cleanup_unavailable", 503)
    try:
        # Discovery has no write authority. Recheck every candidate in a fresh bounded
        # owner-first transaction, so a stale scan cannot expire a completed request.
        with SessionLocal() as db:
            query = select(ChatRequestRecord.request_id).join(Conversation).join(User).where(
                Conversation.user_id == principal.user_id, Conversation.deleted_at.is_(None), User.deleted_at.is_(None),
                ChatRequestRecord.status == "failed", ChatRequestRecord.expired_at.is_(None))
            if after is not None:
                query = query.where(ChatRequestRecord.request_id > after)
            ids = list(db.scalars(query.order_by(ChatRequestRecord.request_id).limit(limit)))
        result = dict(scanned=len(ids), expired=0, unchanged=0, unknown=0,
            next_after=str(ids[-1]) if ids else None)
        for request_id in ids:
            try:
                outcome = expire_chat_request(principal, request_id)
                result["expired" if outcome["status"] == "EXPIRED" else "unchanged"] += 1
            except RecoveryRejected:
                result["unknown"] += 1
        return result
    except SQLAlchemyError:
        raise RecoveryRejected("cleanup_unavailable", 503) from None
