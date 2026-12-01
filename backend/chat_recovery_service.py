"""Failed-only, opt-in adoption of immutable H1 material under a new fenced authority."""

from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from auth_context import AuthPrincipal
from private_model_access import PrivateModelAccessDenied
from account_write_guard import bound_lifecycle_lock_wait
from chat_request_lifecycle import ChatLease, ChatLeaseLost, database_now, lease_settings, managed
from models.chat_request import ChatRequestRecord
from models.user import User
from models.conversation import Conversation
from models.message import Message
from models.recommendation import Recommendation
from models.agent_action import AgentAction

POLICY_VERSION = "explicit-chat-recovery-v1"


class RecoveryRejected(Exception):
    def __init__(self, reason="UNKNOWN", status=409):
        self.reason, self.status = reason, status


def recovery_enabled():
    return os.getenv("NOIE_CHAT_RECOVERY_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def recovery_policy():
    # No default operational deadline. Changed policies invalidate older material.
    raw = os.getenv("NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS", "")
    if (os.getenv("NOIE_CHAT_RECOVERY_POLICY_VERSION") != POLICY_VERSION or not raw.isascii()
            or not raw.isdecimal() or not 1 <= int(raw) <= 86400):
        raise RecoveryRejected("recovery_policy_unavailable", 503)
    return int(raw)


def capture_recovery_policy(db, context):
    # Message timestamps and seal validation use the database clock as well.
    now = database_now(db)
    if not recovery_enabled():
        return now, None
    seconds = recovery_policy()
    if getattr(context, "chat_lease", None) is None:
        return now, None
    return now, dict(version=POLICY_VERSION, max_age_seconds=seconds,
        eligible_until=(now + timedelta(seconds=seconds)).isoformat())


def _lock_sources(db, envelope, user_id,extra_sources=()):
    from models.memory import Memory, MemoryEvidence
    from models.place_event import PlaceEvent
    from models.body_state_event import BodyStateEvent
    from models.emotion_event import EmotionEvent
    from models.cognitive_state_event import CognitiveStateEvent
    from models.relationship_event import RelationshipEvent
    from models import ObjectIdentity,Schedule,DreamGoal
    sources=(*envelope.evidence,*extra_sources)
    if envelope.user_id != user_id or any(s.owner_id != user_id for s in sources):
        raise RecoveryRejected("UNKNOWN")
    relation_ids = set()
    for source in sources:
        if source.domain == 'relationship':
            from agent.lv4.relationship_source import read_relationship_source
            from chat_request_lifecycle import database_now
            from resource_budget import ResourceBudgetExceeded
            original = db.get(Message,envelope.message_id,populate_existing=True)
            if original is None:raise RecoveryRejected('source_invalid')
            try:
                origin = read_relationship_source(db,user_id,source.record_id,database_now(db),original.content)
            except (PermissionError,ResourceBudgetExceeded):
                raise RecoveryRejected('source_invalid') from None
            relation_ids.update(origin.record_ids)
    relationships_locked = False
    # User FOR UPDATE also fences append-only Place changes through existing writer guards.
    for source in sorted(sources, key=lambda x: (x.domain, str(x.record_id))):
        if source.domain == 'relationship':
            if not relationships_locked:
                rows = list(db.scalars(select(RelationshipEvent).where(RelationshipEvent.id.in_(relation_ids),
                    RelationshipEvent.user_id==user_id).order_by(RelationshipEvent.id).with_for_update(read=True)))
                if len(rows)!=len(relation_ids):raise RecoveryRejected('source_invalid')
                relationships_locked = True
            continue
        model = {"memory": Memory, "place": PlaceEvent, "body": BodyStateEvent, "emotion": EmotionEvent,
            "cognitive": CognitiveStateEvent,'relationship':RelationshipEvent,
            'object':ObjectIdentity,'schedule':Schedule,'goal':DreamGoal}[source.domain]
        if db.scalar(select(model).where(model.id == source.record_id, model.user_id == user_id)
                .with_for_update(read=True)) is None:
            raise RecoveryRejected("source_invalid")
        if source.domain == "memory":
            list(db.scalars(select(MemoryEvidence).where(MemoryEvidence.memory_id == source.record_id)
                .order_by(MemoryEvidence.message_id).with_for_update(read=True)))
    ids = sorted({envelope.message_id, *(m for s in sources for m in s.message_ids)}, key=str)
    list(db.scalars(select(Message).where(Message.id.in_(ids), Message.user_id == user_id)
        .order_by(Message.id).with_for_update(read=True)))


def bound_policy_deadline(envelope):
    """The originally sealed policy, never a retry-generated extension."""
    policy = envelope.recovery_policy
    seconds = recovery_policy()
    if (not envelope.evidence_complete or not envelope.grounding_complete or policy is None
            or set(policy) != {"version", "max_age_seconds", "eligible_until"}
            or policy["version"] != POLICY_VERSION or type(policy["max_age_seconds"]) is not int
            or policy["max_age_seconds"] != seconds):
        raise RecoveryRejected("UNKNOWN")
    deadline = datetime.fromisoformat(policy["eligible_until"])
    if deadline.utcoffset() is None or deadline != envelope.captured_at + timedelta(seconds=seconds):
        raise RecoveryRejected("UNKNOWN")
    return deadline


def _verify_material(db, context, record, row, action, now):
    from agent.chat_recommendation_binding import validate_recovery_binding, encoded
    from agent.recommendation_service import ChatRecommendationReceipt, verify_chat_receipt
    from schemas import ChatResponse
    envelope = validate_recovery_binding(db, context, row, action, now=now)
    from memory_use_policy_service import SIDECAR_KEY, validate_sidecar
    authority=action.metadata_.get(SIDECAR_KEY)
    if authority is None:
        raise RecoveryRejected("UNKNOWN")
    if authority is not None:
        from agent.chat_recommendation_binding import digest
        from agent.daily_derived_binding import require_metadata
        require_metadata(db,context.user_id,action.metadata_,request_id=context.request_id,response_hash=digest(envelope.response))
    deadline = bound_policy_deadline(envelope)
    from agent.task_response_binding import adoption_deadline as task_deadline
    task_limit=task_deadline(db,row.metadata_['chat_delivery']['decision'],now,for_recovery=True)
    if task_limit is not None:deadline=min(deadline,task_limit)
    from agent.chat_recommendation_binding import body_adoption_deadline
    body_deadline = body_adoption_deadline(db, envelope, now)
    if body_deadline is not None:
        deadline = min(deadline, body_deadline)
    from agent.chat_recommendation_binding import emotion_adoption_deadline
    emotion_deadline = emotion_adoption_deadline(db, envelope, now)
    if emotion_deadline is not None:
        deadline = min(deadline, emotion_deadline)
    from agent.chat_recommendation_binding import cognitive_adoption_deadline
    cognitive_deadline = cognitive_adoption_deadline(db, envelope, now)
    if cognitive_deadline is not None:
        deadline = min(deadline, cognitive_deadline)
    if now >= deadline:
        raise RecoveryRejected("recovery_unavailable")
    # Source rows are locked and their versions were verified above. Bind Place's
    # existing source-report freshness window into the final SQL lease predicate.
    # This is not a TTL for Memory or other Evidence domains.
    for source in envelope.evidence:
        if source.domain != "place":
            continue
        if len(source.message_ids) != 1:
            raise RecoveryRejected("source_invalid")
        message = db.get(Message, source.message_ids[0], populate_existing=True)
        if (message is None or message.user_id != context.user_id or message.role != "user"
                or message.created_at is None or message.created_at.utcoffset() is None):
            raise RecoveryRejected("source_invalid")
        deadline = min(deadline, message.created_at + timedelta(minutes=120))
    if now >= deadline:
        raise RecoveryRejected("source_invalid")
    # Never reconstruct missing public DTO fields or trust a historical response shape blindly.
    if encoded(ChatResponse.model_validate(envelope.response).model_dump(mode="json")) != encoded(envelope.response):
        raise RecoveryRejected("UNKNOWN")
    binding = row.metadata_.get("chat_delivery", {})
    old_stamp = dict(request_id=str(record.request_id), lease_owner=str(record.lease_owner), fence_epoch=record.fence_epoch)
    if binding.get("request_lease") != old_stamp or record.request_hash != envelope.source_sha256:
        raise RecoveryRejected("UNKNOWN")
    receipt = ChatRecommendationReceipt(row.id, action.action_id, binding)
    verify_chat_receipt(db, context, envelope.response["reply"], envelope.reply_source, receipt, lock=False)
    # Grounding is not reconstructed from prose. Unsupported grounding material stays UNKNOWN.
    if envelope.assistant_grounding is not None:
        from memory_service import _correction_target, _correction_version
        items = envelope.assistant_grounding.get("contexts")
        if set(envelope.assistant_grounding) != {"contexts"} or not isinstance(items, list) or not 1 <= len(items) <= 4:
            raise RecoveryRejected("UNKNOWN")
        for item in items:
            if (item.get("user_id") != str(context.user_id) or item.get("origin_request_id") != str(context.request_id)
                    or item.get("origin_user_message_id") != str(context.user_message_id)
                    or item.get("conversation_id") != str(context.conversation_id)
                    or item.get("origin_source_sha256") != record.request_hash):
                raise RecoveryRejected("UNKNOWN")
            memory = _correction_target(db, context.user_id, UUID(item["memory_id"]), lock=True)
            if memory.status != "active" or _correction_version(db, memory) != item["memory_version"]:
                raise RecoveryRejected("source_invalid")
    return envelope, deadline


def recover_chat_request(principal, request_id):
    import chat_persistence_service as persistence
    from agent.recommendation_service import _publish_verified_chat_recommendation
    if not isinstance(principal, AuthPrincipal) or not isinstance(request_id, UUID):
        raise RecoveryRejected("Authentication required", 401)
    if not recovery_enabled():
        raise RecoveryRejected("Not found", 404)
    factory = persistence.SessionLocal
    if factory is None:
        raise RecoveryRejected("recovery_unavailable", 503)
    try:
        with factory() as db:
            with db.no_autoflush:
                bound_lifecycle_lock_wait(db)
                # Stronger than ordinary writers: excludes Evidence corrections and Place appends
                # for this owner until adoption commits, including phantom current-place changes.
                owner = db.scalar(select(User.id).where(User.id == principal.user_id,
                    User.deleted_at.is_(None)).with_for_update())
                if owner is None:
                    raise RecoveryRejected("Not found", 404)
                record = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == request_id)
                    .with_for_update().execution_options(populate_existing=True))
                if record is None or db.scalar(select(Conversation.id).where(
                        Conversation.id == record.conversation_id, Conversation.user_id == principal.user_id,
                        Conversation.deleted_at.is_(None)).with_for_update(read=True)) is None:
                    raise RecoveryRejected("Not found", 404)
                original=db.get(Message,record.user_message_id,populate_existing=True)
                from agent.chat_schedule_binding import KEY as SCHEDULE_KEY,recover_schedule_locked
                if original is not None and SCHEDULE_KEY in original.metadata_:
                    return recover_schedule_locked(db,owner,record,original)
                if record.status == "completed":
                    try:persistence._verify_daily_cached_response(db,record)
                    except persistence.RequestIdConflictError:raise RecoveryRejected('UNKNOWN') from None
                    assistant = db.get(Message, record.assistant_message_id, populate_existing=True)
                    if (assistant is None or assistant.role != "assistant" or assistant.user_id not in (None, owner)
                            or assistant.conversation_id != record.conversation_id or not record.response
                            or assistant.content != record.response.get("reply")):
                        raise RecoveryRejected("UNKNOWN")
                    from agent.lv4.relationship_source import validate_semantic_audit
                    validate_semantic_audit(assistant.metadata_.get("recommendation_decision"))
                    from agent.recommendation_service import verify_completed_sealed_chat
                    verify_completed_sealed_chat(db,persistence.ChatPersistenceContext(owner,record.conversation_id,
                        request_id,record.user_message_id),assistant,record.response)
                    return record.response
                if (record.status != "failed" or record.expired_at is not None or not managed(record) or record.fence_epoch < 1
                        or record.fence_epoch >= 9223372036854775807 or record.assistant_message_id is not None
                        or record.response is not None):
                    raise RecoveryRejected("UNKNOWN")
                context = persistence.ChatPersistenceContext(owner, record.conversation_id, request_id, record.user_message_id)
                rows = list(db.scalars(select(Recommendation).where(Recommendation.user_id == owner,
                    Recommendation.message_id == record.user_message_id).limit(2)))
                if len(rows) != 1:
                    raise RecoveryRejected("UNKNOWN")
                action = db.scalar(select(AgentAction).where(AgentAction.id == rows[0].agent_action_id,
                    AgentAction.user_id == owner).with_for_update().execution_options(populate_existing=True))
                row = db.scalar(select(Recommendation).where(Recommendation.id == rows[0].id,
                    Recommendation.user_id == owner).with_for_update().execution_options(populate_existing=True))
                if action is None or row is None:
                    raise RecoveryRejected("UNKNOWN")
                from agent.chat_recommendation_binding import _read_binding
                from agent.task_response import bound_sources
                _lock_sources(db, _read_binding(action), owner,bound_sources(action.metadata_['chat_delivery']['decision']))
                now = database_now(db)
                envelope, deadline = _verify_material(db, context, record, row, action, now)
                # Existing orphan assistant material is never guessed to be the matching result.
                if db.scalar(select(Message.id).where(Message.conversation_id == record.conversation_id,
                        Message.role == "assistant", Message.metadata_["request_id"].as_string() == str(request_id)).limit(1)):
                    raise RecoveryRejected("UNKNOWN")
                seconds, _ = lease_settings()
                new_owner, new_epoch = uuid4(), record.fence_epoch + 1
                expires = min(now + timedelta(seconds=seconds), deadline)
                table = ChatRequestRecord.__table__
                claimed = db.execute(update(table).where(table.c.request_id == request_id,
                    table.c.expired_at.is_(None),
                    table.c.status == "failed", table.c.fence_epoch == record.fence_epoch,
                    table.c.lease_owner == record.lease_owner).values(status="processing", lease_owner=new_owner,
                    fence_epoch=new_epoch, lease_expires_at=expires).returning(table.c.request_id)).scalars().all()
                if claimed != [request_id]:
                    raise RecoveryRejected("UNKNOWN")
                db.expire(record)
                context = persistence.ChatPersistenceContext(owner, context.conversation_id, request_id,
                    context.user_message_id, ChatLease(owner, context.conversation_id, context.user_message_id,
                        request_id, new_owner, new_epoch))
                response = envelope.response
                assistant = persistence._insert_chat_assistant(db, context, response["reply"], envelope.reply_source,
                    row.metadata_["chat_delivery"]["decision"])
                from memory_use_policy_service import SIDECAR_KEY, validate_sidecar
                from copy import deepcopy
                authority = action.metadata_.get(SIDECAR_KEY)
                if authority is not None:
                    validate_sidecar(db, owner, authority, request_id=request_id,
                        response_hash=envelope.response_sha256)
                    assistant.metadata_ = {**assistant.metadata_, SIDECAR_KEY: deepcopy(authority)}
                _publish_verified_chat_recommendation(assistant, row)
                from agent.task_response_binding import bind as bind_tasks
                bind_tasks(db,context,assistant,response,row.metadata_['chat_delivery']['decision'])
                from agent.task_response import marked as task_marked
                if task_marked(row.metadata_['chat_delivery']['decision']):
                    db.flush()  # Sidecar revalidation refreshes the source; keep its stamp in this transaction.
                if envelope.assistant_grounding is not None:
                    from memory_service import bind_assistant_memory_grounding
                    bind_assistant_memory_grounding(db, context, assistant, response, envelope.assistant_grounding)
                    if envelope.reply_source == "openai" and len(assistant.metadata_.get("memory_contexts", [])) != len(
                            envelope.assistant_grounding["contexts"]):
                        raise RecoveryRejected("UNKNOWN")
                assistant.metadata_ = {**assistant.metadata_, "explicit_recovery": dict(policy_version=POLICY_VERSION,
                    source_epoch=new_epoch - 1, completion_epoch=new_epoch)}
                if authority is not None:
                    validate_sidecar(db, owner, authority, request_id=request_id,
                        response_hash=envelope.response_sha256)
                persistence._transition_managed_request(db, context, record, status="completed",
                    assistant_id=assistant.id, response=response)
                if any(source.domain=='relationship' for source in envelope.evidence):
                    from agent.chat_recommendation_binding import validate_recovery_binding
                    validate_recovery_binding(db,context,row,action,response=response,now=database_now(db))
                db.commit()
                return response
    except RecoveryRejected:
        raise
    except PrivateModelAccessDenied:
        raise RecoveryRejected("source_use_restricted",403) from None
    except (ValueError, KeyError, TypeError, AttributeError, ChatLeaseLost):
        raise RecoveryRejected("UNKNOWN") from None
    except SQLAlchemyError:
        raise RecoveryRejected("recovery_unavailable", 503) from None
