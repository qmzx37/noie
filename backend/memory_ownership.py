"""Memory 근거의 간접 소유권을 읽기/모델 전송에서도 검증하는 SQL 조건입니다."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased
from models.conversation import Conversation
from models.memory import Memory, MemoryEvidence
from models.message import Message
from models.user import User
from models.chat_request import ChatRequestRecord
from hashlib import sha256
import json
from uuid import UUID
from resource_budget import ResourceBudgetExceeded, MAX_READ_CONTENT_CHARS, MAX_EVIDENCE_READ_ITEMS


def original_turn_preference_held(db, user_id, message_id):
    """과거 1회 선호 확인은 완료·거절 후에도 장기 기억 저장 권한이 아닙니다."""
    from models.agent_action import AgentAction
    return db.scalar(select(AgentAction.id).where(
        AgentAction.tool_name == 'confirm_current_turn_preference',
        AgentAction.user_id == user_id, AgentAction.message_id == message_id).limit(1)) is not None


def pending_memory_correction_ids(db, user_id):
    """Pending source-bound doubts withhold context; they do not invalidate a Memory."""
    rows = db.execute(select(Message.id, Message.content, Message.metadata_, Conversation.id,
            ChatRequestRecord.request_id, ChatRequestRecord.request_hash)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(ChatRequestRecord, ChatRequestRecord.user_message_id == Message.id)
        .where(Message.user_id == user_id, Message.role == "user",
            Conversation.user_id == user_id, Conversation.deleted_at.is_(None),
            ChatRequestRecord.conversation_id == Conversation.id,
            Message.metadata_["memory_correction_pending"].as_string().is_not(None)).limit(101)).all()
    if len(rows) > 100 or sum(len(row[1]) for row in rows) > MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()
    validated = []
    for message_id, text, metadata, conversation_id, request_id, request_hash in rows:
        pending = metadata["memory_correction_pending"]
        if (not isinstance(pending, dict) or set(pending) != {"schema", "user_id", "conversation_id",
                "message_id", "source_sha256", "request_id", "targets", "binding"}
                or pending["schema"] != "pending-memory-correction-v1"
                or pending["user_id"] != str(user_id) or pending["conversation_id"] != str(conversation_id)
                or pending["message_id"] != str(message_id) or pending["source_sha256"] != sha256(text.encode()).hexdigest()
                or pending["request_id"] != str(request_id) or pending["source_sha256"] != request_hash
                or not isinstance(pending["targets"], list) or not 1 <= len(pending["targets"]) <= 4):
            raise ValueError("PENDING_CORRECTION_INVALID")
        body = {k: v for k, v in pending.items() if k != "binding"}
        if pending["binding"] != sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest():
            raise ValueError("PENDING_CORRECTION_INVALID")
        for target in pending["targets"]:
            if not isinstance(target, dict) or set(target) != {"memory_id", "memory_version"}:
                raise ValueError("PENDING_CORRECTION_INVALID")
            UUID(target["memory_id"])
        validated.append((message_id, text, metadata, conversation_id, pending))
    resolved = _resolved_pending_sources(db, user_id, validated)
    return {UUID(target["memory_id"]) for message_id, _, _, _, pending in validated
        if message_id not in resolved for target in pending["targets"]}


def _resolved_pending_sources(db, user_id, rows):
    """Recheck durable follow-up proofs in batches; invalid releases never restore context."""
    from memory_service import (_correction_digest, _memory_record_snapshot,
        literal_pending_resolution, _claim_target, _pending_followup_subjects,
        _contextual_correction_proof_valid, _value_resolution_valid)
    resolutions = []
    for pending_id, _, metadata, conversation_id, pending in rows:
        resolution = metadata.get("memory_correction_resolution")
        if resolution is None:
            continue
        if (not isinstance(resolution, dict) or set(resolution) != {"schema", "pending_binding",
                "message_id", "request_id", "source_sha256", "outcome", "memory_id",
                "result_memory_id", "result_version", "binding"}
                or resolution["schema"] != "pending-memory-resolution-v1"
                or resolution["pending_binding"] != pending["binding"]
                or len(pending["targets"]) != 1
                or resolution["memory_id"] != pending["targets"][0]["memory_id"]
                or resolution["binding"] != _correction_digest({k: v for k, v in resolution.items() if k != "binding"})):
            raise ValueError("PENDING_RESOLUTION_INVALID")
        resolutions.append((pending_id, conversation_id, pending, resolution))
    if not resolutions:
        return set()
    source_ids = {UUID(r[3]["message_id"]) for r in resolutions}
    sources = {m.id: (m, request) for m, request in db.execute(select(Message, ChatRequestRecord)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(ChatRequestRecord, ChatRequestRecord.user_message_id == Message.id)
        .where(Message.id.in_(source_ids), Message.user_id == user_id, Message.role == "user",
            Conversation.user_id == user_id, Conversation.deleted_at.is_(None),
            ChatRequestRecord.conversation_id == Conversation.id,
            # The committed proof concerns the user's statement, not later model/reply success.
            ChatRequestRecord.status.in_(["processing", "completed", "failed"]))
        .execution_options(populate_existing=True))}
    memory_ids = {UUID(r[3][key]) for r in resolutions for key in ("memory_id", "result_memory_id")}
    memories = {m.id: m for m in db.scalars(select(Memory).where(Memory.id.in_(memory_ids),
        Memory.user_id == user_id, Memory.deleted_at.is_(None), owned_memory_evidence())
        .execution_options(populate_existing=True))}
    evidence = db.execute(select(MemoryEvidence.memory_id, MemoryEvidence.id, Message.id, Message.content)
        .join(Message, Message.id == MemoryEvidence.message_id).where(MemoryEvidence.memory_id.in_(memory_ids))
        .order_by(MemoryEvidence.id).limit(MAX_EVIDENCE_READ_ITEMS + 1)).all()
    if (len(evidence) > MAX_EVIDENCE_READ_ITEMS
            or sum(len(row[3]) for row in evidence) + sum(len(m.content) for m, _ in sources.values()) > MAX_READ_CONTENT_CHARS):
        raise ResourceBudgetExceeded()
    grouped = {key: [] for key in memories}
    for memory_id, evidence_id, message_id, text in evidence:
        if memory_id in grouped:
            grouped[memory_id].append((str(evidence_id), str(message_id), sha256(text.encode()).hexdigest()))
    versions = {key: _correction_digest(dict(record=_memory_record_snapshot(memory), evidence=grouped[key]))
        for key, memory in memories.items() if 1 <= len(grouped[key]) <= 100}
    subject_pairs = []
    for pending_id, _, _, resolution in resolutions:
        row = sources.get(UUID(resolution["message_id"]))
        target = memories.get(UUID(resolution["memory_id"]))
        if (row is not None and target is not None and target.kind != "value"
                and (literal_pending_resolution(row[0].content) is None or _claim_target(target.content) is None)):
            meaning = literal_pending_resolution(row[0].content, subject_bound=True)
            subject_pairs.append((pending_id, row[0].id, target.id,
                _claim_target(target.content, evidence_bound=True) or (meaning[0] if meaning else None)))
    subject_bindings = _pending_followup_subjects(db, user_id, subject_pairs)
    resolved = set()
    for pending_id, conversation_id, pending, resolution in resolutions:
        row = sources.get(UUID(resolution["message_id"]))
        target = memories.get(UUID(resolution["memory_id"]))
        result = memories.get(UUID(resolution["result_memory_id"]))
        if row is None or target is None or result is None:
            continue
        source, request = row
        if target.kind == "value":
            if (source.id != pending_id and source.conversation_id == conversation_id
                    and str(request.request_id) == resolution["request_id"]
                    and sha256(source.content.encode()).hexdigest() == resolution["source_sha256"]
                    and request.request_hash == resolution["source_sha256"]
                    and source.metadata_.get("memory_correction_resolution_source") == str(pending_id)
                    and versions.get(result.id) == resolution["result_version"]
                    and _value_resolution_valid(db, user_id, pending_id, pending, source, request, target, result, resolution)):
                resolved.add(pending_id)
            continue
        subject_bound = (pending_id, source.id, target.id) in subject_bindings
        meaning = literal_pending_resolution(source.content,
            subject_bound=subject_bound)
        target_name = _claim_target(target.content, evidence_bound=subject_bound)
        if target_name is None and subject_bound and meaning is not None:
            pending_source = db.get(Message, pending_id)
            if (pending_source is not None and _contextual_correction_proof_valid(
                    db, user_id, source, request.request_id, (pending_source, pending, target, meaning))):
                target_name = meaning[0]
        if (source.id == pending_id or source.conversation_id != conversation_id
                or str(request.request_id) != resolution["request_id"]
                or sha256(source.content.encode()).hexdigest() != resolution["source_sha256"]
                or request.request_hash != resolution["source_sha256"]
                or source.metadata_.get("memory_correction_resolution_source") != str(pending_id)
                or meaning is None or meaning[:2] != (
                    target_name, resolution["outcome"])
                or result.status != "active" or versions.get(result.id) != resolution["result_version"]):
            continue
        if resolution["outcome"] == "retained" and result.id == target.id and target.status == "active":
            resolved.add(pending_id)
        elif (resolution["outcome"] == "retracted" and target.status == "superseded"
                and result.supersedes_memory_id == target.id and result.content == meaning[2]
                and {row[1] for row in grouped[result.id]} == {str(pending_id), str(source.id)}):
            resolved.add(pending_id)
    return resolved


def owned_memory_evidence(*, user_id=None):
    """타인/삭제된 대화/비활성 계정의 근거가 하나라도 있으면 원문을 보존하고 제외합니다."""
    owner = aliased(Memory) if user_id is not None else Memory
    invalid = select(MemoryEvidence.memory_id if user_id is not None else MemoryEvidence.id)
    if user_id is not None:
        # A non-correlated per-owner invalid set can be hashed once, not per ranked row.
        invalid = invalid.join(owner, owner.id == MemoryEvidence.memory_id).where(owner.user_id == user_id)
    invalid = invalid.outerjoin(Message, Message.id == MemoryEvidence.message_id).outerjoin(
        Conversation, Conversation.id == Message.conversation_id,
    ).outerjoin(User, User.id == Conversation.user_id).where(or_(
        Message.id.is_(None), Conversation.id.is_(None), User.id.is_(None),
        User.deleted_at.is_not(None),
        Conversation.user_id != owner.user_id, Conversation.deleted_at.is_not(None),
        and_(Message.role == "user", or_(Message.user_id.is_(None), Message.user_id != owner.user_id)),
        and_(Message.user_id.is_not(None), Message.user_id != owner.user_id),
    ))
    if user_id is not None:
        # memory_id is NOT NULL; this is a rejection set, not a bypass allowlist.
        return and_(Memory.user_id == user_id, ~Memory.id.in_(invalid))
    return ~invalid.where(MemoryEvidence.memory_id == Memory.id).correlate(Memory).exists()
