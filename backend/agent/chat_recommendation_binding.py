"""Server-only, bounded delivery material. This module never recovers a request."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from typing import Literal
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, StrictBool
from sqlalchemy import select

from account_write_guard import require_active_account_for_write
from models.agent_action import AgentAction
from models.chat_request import ChatRequestRecord
from models.conversation import Conversation
from models.message import Message
from models.recommendation import Recommendation
from models.user import User
from resource_budget import (MAX_RESPONSE_BYTES, MAX_HISTORY_CONTEXT_BYTES, MAX_MODEL_INPUT_BYTES,
    MAX_EVIDENCE_READ_ITEMS, MAX_READ_CONTENT_CHARS)
from agent.place_read_scope import read_scope

KEY = "chat_recovery"
LEGACY_BINDING_VERSION = "chat-recovery-v1"
SEMANTIC_BINDING_VERSION = "chat-recovery-rel-semantic-v1"
SCHEDULE_BINDING_VERSION = "chat-recovery-schedule-v1"
SCHEDULE_CONTEXT_BINDING_VERSION = "chat-recovery-schedule-context-v1"
MAX_BINDING_BYTES = MAX_RESPONSE_BYTES + MAX_HISTORY_CONTEXT_BYTES
MAX_ACTION_METADATA_BYTES = MAX_BINDING_BYTES + MAX_MODEL_INPUT_BYTES


def encoded(value):
    value = jsonable_encoder(value, custom_encoder={datetime: lambda t:
        t.astimezone(timezone.utc).isoformat() if t.utcoffset() is not None else t.isoformat()})
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return sha256(encoded(value)).hexdigest()

def read_h1_material(raw):
    """도메인별 계약을 섞지 않는 명시적 버전 dispatch입니다."""
    if isinstance(raw,dict) and raw.get('version')==SCHEDULE_CONTEXT_BINDING_VERSION:
        from agent.chat_schedule_binding import ScheduleContextDeliverySeal
        return ScheduleContextDeliverySeal.model_validate(raw)
    if isinstance(raw,dict) and raw.get('version')==SCHEDULE_BINDING_VERSION:
        from agent.chat_schedule_binding import ScheduleDeliverySeal
        return ScheduleDeliverySeal.model_validate(raw)
    return DeliveryBinding.model_validate(raw)


class SourceBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    domain: Literal["memory", "place", "body", "emotion", "cognitive", "relationship", "object", "schedule", "goal"]
    evidence_ref: str = Field(min_length=1, max_length=64)
    owner_id: UUID
    record_id: UUID
    message_ids: tuple[UUID, ...] = Field(min_length=1, max_length=MAX_EVIDENCE_READ_ITEMS)
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    validity: Literal["VERIFIED_SOURCE"] = "VERIFIED_SOURCE"
    usage: Literal["SUPPLIED_TO_ADAPTER", "MODEL_REPORTED_USED", "NOT_SUPPLIED", "PRODUCT_USED"]
    semantic_status: Literal["UNVERIFIED"] = "UNVERIFIED"
    claim_subject: Literal["UNKNOWN"] = "UNKNOWN"
    answer_use: Literal["UNVERIFIED"] = "UNVERIFIED"


class DeliveryBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal["chat-recovery-v1", "chat-recovery-rel-semantic-v1"] = LEGACY_BINDING_VERSION
    user_id: UUID
    conversation_id: UUID
    request_id: UUID | None
    message_id: UUID
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reported_at: AwareDatetime
    captured_at: AwareDatetime
    reply_source: str = Field(min_length=1, max_length=32)
    reply_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    response_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    response: dict[str, JsonValue]
    action_id: UUID
    action_record_id: UUID
    recommendation_id: UUID
    receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence: tuple[SourceBinding, ...] = Field(default=(), max_length=7)
    evidence_complete: StrictBool
    recovery_policy: dict[str, JsonValue] | None = None
    assistant_grounding: dict[str, JsonValue] | None = None
    grounding_complete: StrictBool = False


class RecoveryReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["COMPLETED", "PROCESSING", "READY_FOR_EXPLICIT_RECOVERY", "UNKNOWN",
                    "SOURCE_INVALID", "FORBIDDEN", "INCOMPLETE_RECEIPT", "UNBOUND_PENDING"]
    reason: str


def _source_snapshot(db, source, now, *, question=None):
    if source.domain=='goal':
        from agent.lv4.goal_context import read_source
        current=read_source(db,source.owner_id,source.record_id,now,question)
        if current.message_ids!=source.message_ids or source.evidence_ref!='goal_0':raise ValueError('goal_source_changed')
        return current.snapshot
    if source.domain=='schedule':
        from agent.lv4.schedule_source import read_source
        current=read_source(db,source.owner_id,source.record_id,now,question)
        if current.evidence_ref!=source.evidence_ref or current.message_ids!=source.message_ids:
            raise ValueError('schedule_source_changed')
        return current.snapshot
    if source.domain=='object':
        if source.evidence_ref=='object_0':
            from agent.lv4.object_context import read
            rows=read(db,source.owner_id,question,purpose='RECOMMENDATION')
            if len(rows)!=1 or rows[0]._origin['identity']!=str(source.record_id) or source.message_ids!=tuple(UUID(x) for x in rows[0]._origin['messages']):
                raise ValueError('object_context_source_changed')
            return (rows[0]._origin,)
        from agent.thing_suggestion import build
        raw=build(db,source.owner_id,source.record_id,question)
        if source.evidence_ref!='object_reports' or source.message_ids!=tuple(UUID(x) for x in raw['message_ids']):raise ValueError('thing_suggestion_source_changed')
        return raw['snapshot']
    from memory_ownership import owned_memory_evidence, pending_memory_correction_ids
    from models.memory import Memory, MemoryEvidence
    from models.place_event import PlaceEvent
    from agent.place_event_service import resolve_current_situation
    if source.domain == 'relationship':
        from agent.lv4.relationship_source import read_relationship_source
        try:origin = read_relationship_source(db,source.owner_id,source.record_id,now,question)
        except PermissionError:raise ValueError('source_invalid') from None
        if source.message_ids!=origin.message_ids or source.evidence_ref!=origin.evidence_ref:
            raise ValueError('source_invalid')
        return origin.snapshot
    if source.domain == "cognitive":
        from agent.lv4.read_providers import read_cognitive_source
        try:
            origin = read_cognitive_source(db, source.owner_id, source.record_id, now)
        except PermissionError:
            raise ValueError("source_invalid") from None
        if source.evidence_ref != "cognitive_source" or source.message_ids != (origin.message_id,):
            raise ValueError("source_invalid")
        return origin.snapshot
    if source.domain == "emotion":
        from agent.lv4.read_providers import read_emotion_source
        try:
            origin = read_emotion_source(db, source.owner_id, source.record_id, now)
        except PermissionError:
            raise ValueError("source_invalid") from None
        if source.evidence_ref != "emotion_source" or source.message_ids != (origin.message_id,):
            raise ValueError("source_invalid")
        return origin.snapshot
    if source.domain == "body":
        from agent.lv4.read_providers import read_body_source
        try:
            origin = read_body_source(db, source.owner_id, source.record_id, now)
        except PermissionError:
            raise ValueError("source_invalid") from None
        if source.evidence_ref != "body_source" or source.message_ids != (origin.message_id,):
            raise ValueError("source_invalid")
        return origin.snapshot
    if source.domain == "memory":
        row = db.scalar(select(Memory).where(Memory.id == source.record_id, Memory.user_id == source.owner_id,
            Memory.status == "active", Memory.deleted_at.is_(None), owned_memory_evidence(),
            Memory.id.not_in(pending_memory_correction_ids(db, source.owner_id))).execution_options(populate_existing=True))
        if row is None:
            raise ValueError("source_invalid")
        from memory_dependency_current import valid_ids
        if row.id not in valid_ids(db,source.owner_id,[row]):raise ValueError('source_invalid')
        from memory_use_policy_service import check_memory_view, require_source_use
        check_memory_view(row, purpose="RECOMMENDATION")
        messages = list(db.scalars(select(Message).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
            .join(Conversation, Conversation.id == Message.conversation_id).where(MemoryEvidence.memory_id == row.id,
                Conversation.user_id == source.owner_id, Conversation.deleted_at.is_(None))
            .order_by(Message.id).limit(MAX_EVIDENCE_READ_ITEMS + 1).execution_options(populate_existing=True)))
        if (tuple(m.id for m in messages) != source.message_ids
                or sum(len(m.content) for m in messages) > MAX_READ_CONTENT_CHARS
                or any(m.user_id != source.owner_id or m.role != "user" for m in messages)):
            raise ValueError("source_invalid")
        for message in messages:
            require_source_use(db, source.owner_id, message, "RECOMMENDATION")
        return row.content, row.updated_at, tuple((m.id, m.content, m.created_at) for m in messages)
    place = db.get(PlaceEvent, source.record_id, populate_existing=True)
    from models.place_memory import PlaceEventIdentityLink, PlaceReportRevision
    changed=place is not None and place.kind=='context' and (db.scalar(select(PlaceEventIdentityLink.id).where(PlaceEventIdentityLink.place_event_id==place.id,
        PlaceEventIdentityLink.user_id==source.owner_id).limit(1)) is not None or db.scalar(select(PlaceReportRevision.id).where(
            PlaceReportRevision.place_event_id==place.id,PlaceReportRevision.user_id==source.owner_id).limit(1)) is not None)
    if place is not None and (place.kind != 'context' or changed):
        from agent.place_experience_service import read_place_source
        origin = read_place_source(db, source.owner_id, source.record_id, now, question)
        if (origin.source_ids or (origin.message_id,)) != source.message_ids:
            raise ValueError('source_invalid')
        return origin.snapshot
    state = resolve_current_situation(db, source.owner_id, now)
    if (state is None or state.temporal_status != "current" or state.place_event_id != source.record_id):
        raise ValueError("source_invalid")
    row = db.get(PlaceEvent, source.record_id, populate_existing=True)
    message = db.get(Message, row.message_id, populate_existing=True)
    if message is None or message.user_id != source.owner_id or (message.id,) != source.message_ids:
        raise ValueError("source_invalid")
    from memory_use_policy_service import require_source_use
    require_source_use(db, source.owner_id, message, "RECOMMENDATION")
    # Report time, record time, and nullable event time keep their separate meanings.
    return (message.content, message.created_at, row.updated_at,
        json.dumps(row.metadata_, sort_keys=True, ensure_ascii=True), row.created_at, row.occurred_at)


def _read_binding(action):
    raw = action.metadata_.get(KEY)
    if not isinstance(raw, dict) or len(encoded(raw)) > MAX_BINDING_BYTES:
        raise ValueError("binding_missing_or_oversize")
    return DeliveryBinding.model_validate(raw)


def validate_product_provenance(sources, decision):
    """제품 평가 출처를 모델 사용으로 위장하지 않고 기존 Receipt 해시에 결속합니다."""
    from agent.thing_suggestion import marked
    if marked(decision):
        if len(sources)!=1 or sources[0].domain!='object' or sources[0].usage!='PRODUCT_USED' or sources[0].evidence_ref!='object_reports':raise ValueError('thing_suggestion_provenance_invalid')
        return
    from agent.lv4.relationship_source import validate_relationship_provenance
    validate_relationship_provenance(sources,decision)
    product = [source for source in sources if source.usage == "PRODUCT_USED" and source.domain != 'relationship']
    if product and any(source.domain=='relationship' for source in sources):
        raise ValueError('mixed_product_provenance_unsupported')
    decision = decision if isinstance(decision, dict) else {}
    refs = decision.get("product_state_refs", [])
    if not product and not refs:
        return
    model_refs = decision.get("model_evidence_refs")
    domains = {"body_source": "body", "emotion_source": "emotion", "cognitive_source": "cognitive"}
    if (decision.get("provenance_profile") != "candidate-then-state-v1"
            or not isinstance(refs, list) or any(not isinstance(ref, str) or ref not in domains for ref in refs)
            or len(refs) != len(set(refs)) or len(product) != len(refs) or set(refs) != {source.evidence_ref for source in product}
            or not isinstance(model_refs, list) or any(not isinstance(ref, str) for ref in model_refs)
            or model_refs != ["current"]
            or set(refs).intersection(model_refs)
            or any(source.domain != domains.get(source.evidence_ref) or source.validity != "VERIFIED_SOURCE"
                or source.record_id is None or not source.message_ids for source in product)):
        raise ValueError("product_provenance_invalid")


def _validate_sealed_delivery(db, context, row, action, *, response=None, now=None):
    """Validate immutable historical material, not its suitability for adoption."""
    envelope = _read_binding(action)
    if now is None:
        from chat_request_lifecycle import database_now
        now = database_now(db) if envelope.recovery_policy is not None else datetime.now(timezone.utc)
    binding = row.metadata_.get("chat_delivery", {})
    if (row.metadata_.get("chat_recovery_sha256") != digest(action.metadata_[KEY])
            or len(encoded(action.metadata_)) > MAX_ACTION_METADATA_BYTES
            or envelope.user_id != context.user_id or envelope.conversation_id != context.conversation_id
            or envelope.request_id != context.request_id or envelope.message_id != context.user_message_id
            or envelope.action_id != action.action_id or envelope.action_record_id != action.id
            or envelope.recommendation_id != row.id or envelope.receipt_sha256 != digest(binding)
            or action.metadata_.get("chat_delivery") != binding or action.status != "completed"
            or envelope.source_sha256 != binding.get("source_sha256")
            or envelope.reply_source != binding.get("reply_source")
            or envelope.reply_sha256 != binding.get("reply_sha256")
            or envelope.response_sha256 != binding.get("response_sha256")
            or envelope.response_sha256 != digest(envelope.response)
            or envelope.response.get("request_id") != (str(context.request_id) if context.request_id else None)
            or envelope.response.get("conversation_id") != str(context.conversation_id)
            or not isinstance(envelope.response.get("reply"), str)
            or sha256(envelope.response["reply"].encode("utf-8")).hexdigest() != envelope.reply_sha256
            or (response is not None and encoded(jsonable_encoder(response)) != encoded(envelope.response))):
        raise ValueError("binding_changed")
    from lv4_production_service import validate_suggest_reply
    validate_suggest_reply(envelope.response["reply"], binding["arguments"], envelope.reply_source,
        relationship_bound=binding.get("relationship_source_bound") is True, decision=binding.get("decision"))
    from agent.task_response import marked as task_marked
    if task_marked(binding.get('decision')):
        from agent.task_response_binding import check as check_tasks
        check_tasks(db,context,envelope.response,binding['decision']['task_response'])
    # One current read binds source content and active ownership atomically.
    original = db.scalar(select(Message).join(Conversation, Conversation.id == Message.conversation_id)
        .join(User, User.id == Conversation.user_id).where(Message.id == context.user_message_id,
            Conversation.id == context.conversation_id, Conversation.user_id == context.user_id,
            Conversation.deleted_at.is_(None), User.deleted_at.is_(None))
        .execution_options(populate_existing=True))
    if (original is None or original.role != "user" or original.user_id != context.user_id
            or original.conversation_id != context.conversation_id
            or sha256(original.content.encode("utf-8")).hexdigest() != envelope.source_sha256
            or original.created_at.utcoffset() is None or original.created_at != envelope.reported_at
            or envelope.reported_at > now or envelope.captured_at > now):
        raise ValueError("source_invalid")
    from agent.future_work_suggest import require_source
    require_source(original, binding.get("decision"))
    if any(source.owner_id != context.user_id for source in envelope.evidence):
        raise ValueError("source_invalid")
    validate_product_provenance(envelope.evidence, binding.get("decision"))
    if envelope.version == SEMANTIC_BINDING_VERSION and (
            not isinstance(binding.get("decision"), dict)
            or "semantic_selection" not in binding["decision"]
            or not envelope.evidence_complete
            or not any(source.domain == "relationship" for source in envelope.evidence)
            or binding.get("relationship_source_bound") is not True):
        raise ValueError("semantic_binding_invalid")
    if any(source.domain=='relationship' for source in envelope.evidence) and binding.get('relationship_source_bound') is not True:
        raise ValueError('relationship_source_not_bound')
    if any(source.domain=='schedule' for source in envelope.evidence) and binding.get('schedule_source_bound') is not True:
        raise ValueError('schedule_source_not_bound')
    if any(source.domain=='goal' for source in envelope.evidence) and binding.get('goal_source_bound') is not True:
        raise ValueError('goal_source_not_bound')
    if 'reported_goal' in (binding.get('decision') or {}) and not any(source.domain=='goal' for source in envelope.evidence):
        raise ValueError('goal_source_missing')
    return envelope


def validate_recovery_binding(db, context, row, action, *, response=None, now=None):
    """Adoption verifies current authority and sources, not just historical sealing."""
    envelope = _validate_sealed_delivery(db, context, row, action, response=response, now=now)
    if now is None:
        from chat_request_lifecycle import database_now
        now = database_now(db) if envelope.recovery_policy is not None else datetime.now(timezone.utc)
    from memory_use_policy_service import SIDECAR_KEY, validate_sidecar, verify_usage
    authority = action.metadata_.get(SIDECAR_KEY)
    if authority is not None:
        validate_sidecar(db, context.user_id, authority, request_id=context.request_id,
            response_hash=envelope.response_sha256)
    verify_usage(db)
    from agent import joint_judgment
    if joint_judgment.marked(action.metadata_.get('chat_delivery',{}).get('decision')):
        joint_judgment.validate_saved(db,context,row,action,envelope,now=now)
        return envelope
    schedule_snapshots=[]
    from contextlib import nullcontext
    with read_scope(db) if any(s.domain in {'schedule','place'} for s in envelope.evidence) else nullcontext():
        for source in envelope.evidence:
            original = db.get(Message,context.user_message_id,populate_existing=True)
            snapshot=_source_snapshot(db, source, now,question=original.content)
            if digest(snapshot) != source.snapshot_sha256:
                raise ValueError("source_invalid")
            if source.domain=='schedule':schedule_snapshots.append(snapshot)
    if schedule_snapshots:
        from agent.recommendation_schemas import RecommendationArguments
        from agent.lv4.schedule_source import require_time_window
        require_time_window(schedule_snapshots,RecommendationArguments.model_validate(action.arguments),now)
    return envelope


def body_adoption_deadline(db, envelope, now):
    """Record-time TTL only; actual observation time is unknown, never reconstructed."""
    from agent.lv4.read_providers import read_body_source
    deadlines = [read_body_source(db, source.owner_id, source.record_id, now).recorded_at
        + timedelta(minutes=120) for source in envelope.evidence if source.domain == "body"]
    return min(deadlines) if deadlines else None


def emotion_adoption_deadline(db, envelope, now):
    from agent.lv4.read_providers import read_emotion_source
    deadlines = [read_emotion_source(db, source.owner_id, source.record_id, now).recorded_at
        + timedelta(minutes=120) for source in envelope.evidence if source.domain == "emotion"]
    return min(deadlines) if deadlines else None


def cognitive_adoption_deadline(db, envelope, now):
    from agent.lv4.read_providers import read_cognitive_source
    deadlines = [read_cognitive_source(db, source.owner_id, source.record_id, now).recorded_at
        + timedelta(minutes=120) for source in envelope.evidence if source.domain == "cognitive"]
    return min(deadlines) if deadlines else None


def persist_recovery_binding(db, context, receipt, response, *, evidence_links=(), evidence_complete=False,
        assistant_grounding=None, grounding_complete=False):
    from agent.recommendation_service import verify_chat_receipt
    require_active_account_for_write(db, context.user_id)
    from chat_request_lifecycle import guard_context
    from memory_use_policy_service import verify_usage
    guard_context(db, context)
    verify_usage(db)
    if context.request_id is not None:
        request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == context.request_id)
            .with_for_update().execution_options(populate_existing=True))
        if (request is None or request.status != "processing" or request.conversation_id != context.conversation_id
                or request.user_message_id != context.user_message_id
                or request.request_hash != receipt.binding["source_sha256"]):
            raise ValueError("request_not_processing")
    row, action = verify_chat_receipt(db, context, response["reply"], receipt.binding["reply_source"], receipt)
    original = db.get(Message, context.user_message_id, populate_existing=True)
    links = tuple(evidence_links)
    validate_product_provenance(links, receipt.binding.get("decision"))
    if len(links) > 7:
        raise ValueError("too_many_sources")
    if any(link.domain=='relationship' for link in links) and (
            receipt.binding.get('relationship_source_bound') is not True or getattr(context,'chat_lease',None) is None
            or not evidence_complete or any(link.validity!='VERIFIED_SOURCE' for link in links if link.domain=='relationship')):
        raise ValueError('relationship_source_not_bound')
    if any(link.domain == "body" for link in links) and (
            not receipt.binding.get("body_source_bound") or getattr(context, "chat_lease", None) is None
            or any(link.validity != "VERIFIED_SOURCE" or link.usage not in {"MODEL_REPORTED_USED", "PRODUCT_USED"}
                for link in links if link.domain == "body")):
        raise ValueError("body_source_not_bound")
    if any(link.domain == "emotion" for link in links) and (
            receipt.binding.get("emotion_source_bound") is not True or getattr(context, "chat_lease", None) is None
            or any(link.validity != "VERIFIED_SOURCE" or link.usage not in {"MODEL_REPORTED_USED", "PRODUCT_USED"}
                for link in links if link.domain == "emotion")):
        raise ValueError("emotion_source_not_bound")
    if any(link.domain == "cognitive" for link in links) and (
            receipt.binding.get("cognitive_source_bound") is not True or getattr(context, "chat_lease", None) is None
            or any(link.validity != "VERIFIED_SOURCE" or link.usage not in {"MODEL_REPORTED_USED", "PRODUCT_USED"}
                for link in links if link.domain == "cognitive")):
        raise ValueError("cognitive_source_not_bound")
    if any(link.domain=='schedule' for link in links) and (
            receipt.binding.get('schedule_source_bound') is not True or getattr(context,'chat_lease',None) is None
            or not evidence_complete or any(link.validity!='VERIFIED_SOURCE' for link in links if link.domain=='schedule')):
        raise ValueError('schedule_source_not_bound')
    if any(link.domain=='goal' for link in links) and (
            receipt.binding.get('goal_source_bound') is not True or getattr(context,'chat_lease',None) is None
            or not evidence_complete or any(link.validity!='VERIFIED_SOURCE' for link in links if link.domain=='goal')):
        raise ValueError('goal_source_not_bound')
    sources = tuple(SourceBinding(domain=link.domain, evidence_ref=link.evidence_ref, owner_id=link.owner_id,
        record_id=link.record_id, message_ids=link.message_ids, snapshot_sha256=digest(link.snapshot), usage=link.usage)
        for link in links if link.validity == "VERIFIED_SOURCE" and link.record_id is not None and link.message_ids)
    previous = action.metadata_.get(KEY)
    old = _read_binding(action) if previous is not None else None
    decision = receipt.binding.get("decision")
    semantic = isinstance(decision, dict) and "semantic_selection" in decision
    # Verified reuse preserves the original seal; only newly captured semantic material opts in.
    version = old.version if old is not None else (SEMANTIC_BINDING_VERSION if semantic else LEGACY_BINDING_VERSION)
    from chat_recovery_service import capture_recovery_policy
    captured_at, recovery_policy = capture_recovery_policy(db, context)
    envelope = DeliveryBinding(version=version, user_id=context.user_id, conversation_id=context.conversation_id,
        request_id=context.request_id, message_id=context.user_message_id, source_sha256=receipt.binding["source_sha256"],
        reported_at=original.created_at, captured_at=captured_at,
        reply_source=receipt.binding["reply_source"], reply_sha256=receipt.binding["reply_sha256"],
        response_sha256=digest(jsonable_encoder(response)), response=jsonable_encoder(response), action_id=action.action_id,
        action_record_id=action.id, recommendation_id=row.id, receipt_sha256=digest(receipt.binding),
        evidence=sources, evidence_complete=evidence_complete and len(sources) == len(links),
        recovery_policy=recovery_policy,assistant_grounding=assistant_grounding,grounding_complete=grounding_complete)
    payload = envelope.model_dump(mode="json")
    metadata = {**action.metadata_, KEY: payload}
    if len(encoded(payload)) > MAX_BINDING_BYTES or len(encoded(metadata)) > MAX_ACTION_METADATA_BYTES:
        raise ValueError("binding_oversize")
    if previous is not None:
        envelope = envelope.model_copy(update={"captured_at": old.captured_at, "recovery_policy": old.recovery_policy})
        if old.model_dump(exclude={"captured_at"}) != envelope.model_dump(exclude={"captured_at"}):
            raise ValueError("binding_changed")
    else:
        action.metadata_ = metadata
        row.metadata_ = {**row.metadata_, "chat_recovery_sha256": digest(payload)}
    from agent.place_suggestion import marked
    from agent.joint_judgment import marked as joint_marked
    if marked(receipt.binding.get('decision')) or joint_marked(receipt.binding.get('decision')):
        # Flush only within this existing transaction; Place's read verifier must
        # not inspect a dirty ORM session. A failed verification still rolls back.
        db.flush()
    validate_recovery_binding(db, context, row, action, response=response)
    verify_usage(db)
    guard_context(db, context)
    db.commit()
