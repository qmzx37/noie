"""Request-scoped write authority only. No recovery, takeover, or cleanup."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
import os
from threading import Event, Thread
from uuid import UUID, uuid4

from sqlalchemy import DateTime, func, select

from account_write_guard import require_active_account_for_write
from models.chat_request import ChatRequestRecord
from models.conversation import Conversation
from models.message import Message
from private_model_access import private_model_access_scope


class ChatLeaseLost(RuntimeError):
    """Fixed public-safe failure: never fall back to an unfenced write."""


class ChatLeaseConfigurationError(RuntimeError):
    pass


def leases_enabled():
    return os.getenv("NOIE_CHAT_LEASE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def lease_settings():
    # Activation requires an explicit policy. These are bounds, not production defaults.
    try:
        seconds = float(os.environ["NOIE_CHAT_LEASE_SECONDS"])
        heartbeat = float(os.environ["NOIE_CHAT_HEARTBEAT_SECONDS"])
        if not (math.isfinite(seconds) and math.isfinite(heartbeat)
                and 1 <= seconds <= 86400 and 0 < heartbeat <= seconds / 3):
            raise ValueError
        return seconds, heartbeat
    except (KeyError, ValueError, TypeError):
        raise ChatLeaseConfigurationError("chat_lease_policy_required") from None


def database_now(db):
    # Unlike now(), clock_timestamp() is evaluated after a lock wait, not at BEGIN.
    with db.no_autoflush:
        value = db.scalar(select(func.clock_timestamp(type_=DateTime(timezone=True))))
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ChatLeaseLost("chat_lease_clock_unknown")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class ChatLease:
    user_id: UUID
    conversation_id: UUID
    user_message_id: UUID
    request_id: UUID
    owner: UUID = field(repr=False)
    epoch: int
    lost: Event = field(default_factory=Event, repr=False, compare=False)

    def __post_init__(self):
        if (not all(isinstance(value, UUID) for value in (self.user_id, self.conversation_id,
                self.user_message_id, self.request_id, self.owner))
                or type(self.epoch) is not int or self.epoch < 1):
            raise ChatLeaseLost("chat_lease_identity_invalid")

    def stamp(self):
        return {"request_id": str(self.request_id), "lease_owner": str(self.owner), "fence_epoch": self.epoch}


def issue_lease(db, row, user_id):
    if not leases_enabled():
        return None
    seconds, _ = lease_settings()
    if row.request_id is None or row.user_message_id is None or row.fence_epoch not in (None, 0):
        raise ChatLeaseLost("chat_lease_new_request_required")
    now = database_now(db)
    row.lease_owner = uuid4()
    row.fence_epoch = 1
    row.lease_expires_at = now + timedelta(seconds=seconds)
    return ChatLease(user_id, row.conversation_id, row.user_message_id, row.request_id,
                     row.lease_owner, row.fence_epoch)


def managed(row):
    return row is not None and (getattr(row, "fence_epoch", 0) not in (None, 0)
        or getattr(row, "lease_owner", None) is not None or getattr(row, "lease_expires_at", None) is not None)


def guard_request(db, user_id, conversation_id, message_id, request_id, lease=None, *, row=None):
    """User -> Request. Keep the request lock until the caller's write transaction ends."""
    with db.no_autoflush:
        return _guard_request(db, user_id, conversation_id, message_id, request_id, lease, row=row)


def _guard_request(db, user_id, conversation_id, message_id, request_id, lease, *, row):
    require_active_account_for_write(db, user_id)
    def reject_managed_source_downgrade():
        if message_id is not None:
            source_request = db.scalar(select(ChatRequestRecord).where(
                ChatRequestRecord.user_message_id == message_id).execution_options(populate_existing=True))
            if managed(source_request):
                raise ChatLeaseLost("chat_lease_context_downgraded")
    if request_id is None:
        if lease is not None or leases_enabled():
            raise ChatLeaseLost("chat_request_id_required")
        reject_managed_source_downgrade()
        return None
    if row is None:
        row = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == request_id)
            .with_for_update().execution_options(populate_existing=True))
    if not managed(row) and lease is None and not leases_enabled():
        reject_managed_source_downgrade()
        return row
    if (not isinstance(row, ChatRequestRecord) or not isinstance(lease, ChatLease) or lease.lost.is_set()
            or (lease.user_id, lease.conversation_id, lease.user_message_id, lease.request_id)
               != (user_id, conversation_id, message_id, request_id)
            or (row.conversation_id, row.user_message_id) != (conversation_id, message_id)
            or row.status != "processing" or row.expired_at is not None or type(row.fence_epoch) is not int or row.fence_epoch < 1
            or row.fence_epoch != lease.epoch or row.lease_owner != lease.owner
            or row.lease_expires_at is None or row.lease_expires_at.utcoffset() is None
            or row.lease_expires_at <= database_now(db)):
        raise ChatLeaseLost("chat_lease_unavailable")
    source = db.scalar(select(Message.id).join(Conversation).where(Message.id == message_id,
        Message.role == "user", Message.user_id == user_id, Message.conversation_id == conversation_id,
        Conversation.user_id == user_id, Conversation.deleted_at.is_(None)))
    if source != message_id:
        raise ChatLeaseLost("chat_lease_source_unavailable")
    return row


def guard_context(db, context, *, row=None):
    return guard_request(db, context.user_id, context.conversation_id, context.user_message_id,
        context.request_id, getattr(context, "chat_lease", None), row=row)


def guard_action(db, action_id, user_id, lease=None, *, write=True):
    """Discover without an Action lock; lock Request before Action in every writer."""
    with db.no_autoflush:
        return _guard_action(db, action_id, user_id, lease, write=write)


def _guard_action(db, action_id, user_id, lease, *, write):
    from models.agent_action import AgentAction
    action = db.execute(select(AgentAction.tool_name, AgentAction.metadata_, AgentAction.conversation_id,
        AgentAction.message_id).where(AgentAction.action_id == action_id, AgentAction.user_id == user_id)).one_or_none()
    if action is None or action.tool_name != "suggest_recommendation":
        if lease is not None:
            raise ChatLeaseLost("chat_lease_action_unavailable")
        return None
    if not write and lease is None:
        return None  # Existing completed/public execution is a read, not a new attempt.
    binding = action.metadata_.get("chat_delivery")
    # Even a stripped metadata marker cannot turn a managed request into legacy.
    request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.user_message_id == action.message_id))
    if request is None and not binding and lease is None:
        return None  # Non-chat Suggest retains its own Action contract.
    request_id = request.request_id if request is not None else UUID(binding["request_id"]) if isinstance(binding, dict) and binding.get("request_id") else None
    row = guard_request(db, user_id, action.conversation_id, action.message_id, request_id, lease)
    if managed(row) and (not isinstance(binding, dict) or binding.get("request_lease") != lease.stamp()
            or binding.get("request_id") != str(request_id)):
        raise ChatLeaseLost("chat_lease_binding_changed")
    return row


def renew_lease(factory, lease):
    try:
        seconds, _ = lease_settings()
        with factory() as db:
            row = guard_request(db, lease.user_id, lease.conversation_id, lease.user_message_id,
                lease.request_id, lease)
            now = database_now(db)
            if row.lease_expires_at <= now:
                raise ChatLeaseLost("chat_lease_expired")
            row.lease_expires_at = now + timedelta(seconds=seconds)
            db.commit()
        return True
    except Exception:
        lease.lost.set()
        return False


@contextmanager
def keep_chat_lease(context, factory):
    lease = getattr(context, "chat_lease", None)
    if lease is None:
        yield
        return
    _, interval = lease_settings()
    stop = Event()

    def heartbeat():
        while not stop.wait(interval):
            if not renew_lease(factory, lease):
                return

    def model_access():
        with factory() as db:
            guard_context(db, context)

    worker = Thread(target=heartbeat, name="noie-chat-lease", daemon=True)
    worker.start()
    try:
        with private_model_access_scope(model_access):
            yield
    except BaseException:
        lease.lost.set()
        raise
    finally:
        stop.set()
        worker.join(timeout=4)
        if worker.is_alive():
            lease.lost.set()
