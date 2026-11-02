"""Memory와 원문 evidence의 검증·저장·조회 작업을 담당합니다."""

from __future__ import annotations

from uuid import UUID
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, aliased, joinedload, selectinload
from account_write_guard import AccountWriteRejected, require_active_account_for_write as _require_account_write

from memory_schemas import (MemoryCreate, MemoryCorrectionRequest, MemoryCorrectionTargetView,
    ChatMemoryCorrectionState, MemoryCorrectionChoice, MAX_MEMORY_CONTENT_CHARS, AssistantGroundedCorrectionRequest,
    PendingMemoryCorrectionRequest)
from memory_privacy import PrivacyClass, classify_memory_text, automatic_memory_allowed
from memory_ownership import owned_memory_evidence
from message_ownership import message_has_owner
from models.conversation import Conversation
from models.memory import Memory, MemoryEvidence
from models.message import Message
from models.user import User
from models.memory_extraction import MemoryExtraction
from models.chat_request import ChatRequestRecord
from resource_budget import PAGE_SIZE, page_statement, MAX_EVIDENCE_READ_ITEMS, MAX_READ_CONTENT_CHARS, ResourceBudgetExceeded, MAX_PAGE_OFFSET


def require_active_account_for_write(db, user_id):
    """M1 기억 수정은 첫 User 잠금부터 직렬화합니다. 기존 계정 검사는 그대로 재사용합니다."""
    from memory_temporal import memory_core_enabled
    if memory_core_enabled():
        from account_write_guard import bound_lifecycle_lock_wait
        with db.no_autoflush:
            if db.get_bind().dialect.name == 'postgresql' and db.connection().get_isolation_level() != 'READ COMMITTED':
                raise MemoryDatabaseError('memory_core_requires_read_committed')
            bound_lifecycle_lock_wait(db)
            db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    return _require_account_write(db, user_id)


def _check_evidence_read_budget(db, statement):
    """부모 필터/페이지를 유지한 SQL 집계로 과도한 Evidence 원문 eager loading을 막습니다."""
    ids = statement.with_only_columns(Memory.id)
    count, chars = db.execute(
        select(func.count(MemoryEvidence.id), func.coalesce(func.sum(func.length(Message.content)), 0))
        .join(Message, Message.id == MemoryEvidence.message_id)
        .where(MemoryEvidence.memory_id.in_(ids))
    ).one()
    if count > MAX_EVIDENCE_READ_ITEMS or chars > MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()


class MemoryNotFoundError(Exception):
    """활성 사용자, memory 또는 evidence 원문을 찾지 못했을 때 사용합니다."""


class MemoryEvidenceValidationError(Exception):
    """evidence가 memory 소유자와 논리적으로 맞지 않을 때 사용합니다."""


class MemoryDatabaseError(Exception):
    """내부 DB 오류가 API 사용자에게 직접 노출되지 않도록 감쌉니다."""


class MemoryCorrectionConflict(Exception):
    """The selected interpretation, source or correction request is no longer valid."""


CORRECTION_DEFERRED_REASON = "memory_correction_target_confirmation_required"


def _chat_correction_source(db, user_id, request_id):
    row = db.execute(select(Message, ChatRequestRecord).join(ChatRequestRecord,
        ChatRequestRecord.user_message_id == Message.id).join(Conversation, Conversation.id == Message.conversation_id)
        .join(User, User.id == Conversation.user_id).where(ChatRequestRecord.request_id == request_id,
            ChatRequestRecord.status == "completed", ChatRequestRecord.conversation_id == Conversation.id,
            Message.role == "user", Message.user_id == user_id, Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None), User.deleted_at.is_(None)).execution_options(populate_existing=True)).one_or_none()
    if row is None:
        raise MemoryNotFoundError
    source, request = row
    if (sha256(source.content.encode()).hexdigest() != request.request_hash
            or not automatic_memory_allowed(source.content)):
        raise MemoryCorrectionConflict
    if db.scalar(select(Message.id).where(Message.conversation_id == source.conversation_id,
            Message.role == "user", Message.id != source.id, Message.created_at >= source.created_at).limit(1)) is not None:
        raise MemoryCorrectionConflict
    return source


def read_chat_memory_correction(db, user_id, request_id, *, choices=False, offset=0):
    from memory_extractor import EXTRACTOR_VERSION
    try:
        source = _chat_correction_source(db, user_id, request_id)
        extraction = db.scalar(select(MemoryExtraction).where(MemoryExtraction.message_id == source.id,
            MemoryExtraction.extractor_version == EXTRACTOR_VERSION).execution_options(populate_existing=True))
        state = "pending" if extraction is None or extraction.status == "processing" else "not_required"
        if (extraction is not None and extraction.status == "completed" and extraction.should_remember is False
                and extraction.memory_id is None and extraction.reason == CORRECTION_DEFERRED_REASON):
            state = "deferred"
        result = ChatMemoryCorrectionState(chat_request_id=request_id, state=state)
        if state != "deferred":
            return result
        result.source_message_id = source.id
        result.source_text_sha256 = sha256(source.content.encode()).hexdigest()
        if choices:
            rows = list(db.scalars(page_statement(select(Memory).where(Memory.user_id == user_id,
                Memory.status == "active", Memory.deleted_at.is_(None), owned_memory_evidence(),
                select(MemoryEvidence.id).where(MemoryEvidence.memory_id == Memory.id).exists())
                .order_by(Memory.created_at.desc(), Memory.id.desc()), 10, offset)))
            result.choices = [MemoryCorrectionChoice(memory_id=m.id, content=m.content, kind=m.kind) for m in rows
                if len(m.content) <= MAX_MEMORY_CONTENT_CHARS and automatic_memory_allowed(m.content) and automatic_memory_allowed(m.kind)]
            if len(rows) == 10 and offset + 10 <= MAX_PAGE_OFFSET:
                result.next_offset = offset + 10
        return result
    except SQLAlchemyError as error:
        db.rollback()
        raise MemoryDatabaseError from error


def _memory_with_evidence_statement(memory_id: UUID):
    """Memory와 연결된 원문 메시지를 한 번에 조회할 statement를 만듭니다."""

    return (
        select(Memory)
        .join(User, Memory.user_id == User.id)
        .where(
            Memory.id == memory_id,
            Memory.deleted_at.is_(None),
            User.deleted_at.is_(None),
            owned_memory_evidence(),
        )
        .options(selectinload(Memory.evidence).joinedload(MemoryEvidence.message))
    )


def create_memory_in_transaction(
    db: Session,
    data: MemoryCreate,
    supersedes_memory_id: UUID | None = None,
) -> Memory:
    """검증과 INSERT만 수행하고 commit은 호출자가 결정하도록 둡니다."""

    # 조회와 INSERT 사이에 삭제가 commit되지 않도록 호출자의 transaction 끝까지 보호합니다.
    try:
        require_active_account_for_write(db, data.user_id)
    except AccountWriteRejected as error:
        raise MemoryNotFoundError("활성 사용자를 찾을 수 없습니다.") from error

    # Message.user_id가 NULL인 assistant/system 원문도 있으므로 conversation 소유자를 봅니다.
    evidence_rows = db.execute(
        select(Message, Conversation)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(Message.id.in_(data.evidence_message_ids))
    ).all()
    if len(evidence_rows) != len(data.evidence_message_ids):
        raise MemoryNotFoundError("일부 evidence 메시지를 찾을 수 없습니다.")

    for message, conversation in evidence_rows:
        if conversation.deleted_at is not None:
            raise MemoryEvidenceValidationError(
                "삭제된 conversation의 메시지는 evidence로 사용할 수 없습니다."
            )
        if conversation.user_id != data.user_id:
            raise MemoryEvidenceValidationError(
                "다른 사용자의 메시지는 evidence로 연결할 수 없습니다."
            )
        # source 원문은 보존하되 credential을 새 Memory의 근거로 복제/연결하지 않습니다.
        if not message_has_owner(message, data.user_id):
            raise MemoryEvidenceValidationError("근거 메시지의 소유권이 일치하지 않습니다.")
        if classify_memory_text(message.content) == PrivacyClass.RESTRICTED_SECRET:
            raise MemoryEvidenceValidationError("Credential/secret은 Memory 근거로 사용할 수 없습니다.")

    # explicit manual sensitive 저장은 유지하되 secret은 명시 요청이어도 Memory로 복제하지 않습니다.
    # 명시적 수동 sensitive 저장 정책은 유지하되 kind도 secret 저장 우회로가 되면 안 됩니다.
    if any(classify_memory_text(value) == PrivacyClass.RESTRICTED_SECRET for value in (data.content, data.kind)):
        raise MemoryEvidenceValidationError("Credential/secret은 Memory에 저장할 수 없습니다.")
    memory = Memory(
        user_id=data.user_id,
        supersedes_memory_id=supersedes_memory_id,
        content=data.content,
        kind=data.kind,
        importance=data.importance,
        confidence=data.confidence,
    )
    db.add(memory)
    db.flush()

    # 입력 순서대로 evidence를 추가하되 DB UNIQUE constraint도 중복을 최종 방어합니다.
    db.add_all(
        MemoryEvidence(memory_id=memory.id, message_id=message_id)
        for message_id in data.evidence_message_ids
    )
    db.flush()
    from memory_use_policy_service import inherit_policy
    inherit_policy(db, memory, supersedes_memory_id)
    return memory


def create_memory(db: Session, data: MemoryCreate) -> Memory:
    """활성 사용자와 원문 소유권을 검증한 뒤 memory/evidence를 함께 저장합니다."""

    try:
        memory = create_memory_in_transaction(db, data)

        saved_memory = db.scalar(_memory_with_evidence_statement(memory.id))
        if saved_memory is None:
            raise MemoryDatabaseError
        # 검증, memory, evidence, 응답 조회까지 성공한 경우에만 전체를 확정합니다.
        db.commit()
        return saved_memory
    except (MemoryNotFoundError, MemoryEvidenceValidationError):
        db.rollback()
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise MemoryDatabaseError from error


def list_user_memories(db: Session, user_id: UUID, *, limit=PAGE_SIZE, offset=0) -> list[Memory]:
    """활성 사용자의 활성 memory를 최신 생성 순서로 반환합니다."""

    try:
        user = db.scalar(
            select(User.id).where(User.id == user_id, User.deleted_at.is_(None))
        )
        if user is None:
            raise MemoryNotFoundError("활성 사용자를 찾을 수 없습니다.")

        # 페이지의 원문 근거도 먼저 집계하고 허용 범위인 경우에만 로드합니다.
        statement = page_statement(select(Memory)
            .where(Memory.user_id == user_id, Memory.deleted_at.is_(None), owned_memory_evidence())
            .order_by(Memory.created_at.desc(), Memory.id.desc()), limit, offset)
        _check_evidence_read_budget(db, statement)
        return list(db.scalars(statement.options(
            selectinload(Memory.evidence).joinedload(MemoryEvidence.message)
        )).all())
    except MemoryNotFoundError:
        db.rollback()
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise MemoryDatabaseError from error


def get_memory(db: Session, memory_id: UUID) -> Memory:
    """활성 memory 한 건과 그 근거 원문을 반환합니다."""

    try:
        statement = _memory_with_evidence_statement(memory_id)
        _check_evidence_read_budget(db, statement)
        memory = db.scalar(statement)
        if memory is None:
            raise MemoryNotFoundError("활성 memory를 찾을 수 없습니다.")
        return memory
    except MemoryNotFoundError:
        db.rollback()
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise MemoryDatabaseError from error


def _claim_target(content, *, evidence_bound=False):
    # 원문 전체의 직접 부정 선호만 결속하며, 지속 범위나 수정 권한을 확정하지 않습니다.
    match = re.fullmatch(
        r"(?:사용자는 (?P<summary>[가-힣]{1,24})(?:을|를) 싫어한다\."
        r"|나는 (?:평소에 )?(?P<source>[가-힣]{1,24})"
        r"(?:(?:이|가) 싫어|(?:을|를) 싫어해)\.)", content)
    if match:
        return match["summary"] or match["source"]
    # 요약 문법만 읽습니다. 주체·범위·변경 권한은 원문·Evidence 경로에서 별도 검증합니다.
    summary = re.fullmatch(r"(?:사용자는 평소에 )?([가-힣]{1,24})(?:을|를) 싫어한다\.", content) if evidence_bound else None
    return summary[1] if summary else None


def _object_particle(target):
    return "을" if (ord(target[-1]) - ord("가")) % 28 else "를"


def _self_claims(target):
    claim = f"{target}{_object_particle(target)} 싫어하는구나."
    return {f"너는 {claim}"}


def _denies_claim(text, target):
    # One contrast construction, bound to an already displayed self-claim. Not an intent classifier.
    return re.fullmatch(r"(?:아니, )?(?:나는 (?:원래 )?)?" + re.escape(target)
        + r"(?:이|가|을|를)? 싫(?:은 게|어하는 건) 아니(?:라|고|야)"
          r"(?: (?:(?:오늘|요즘) )?(?:그냥 )?피곤한 거야)?\.?", text) is not None


def _related_preference(db, user_id, memory_id, target):
    # Text overlap is only a conservative deferral, never authority to change another memory.
    return db.scalar(select(Memory.id).where(Memory.user_id == user_id, Memory.id != memory_id,
        Memory.status == "active", Memory.deleted_at.is_(None), Memory.kind == "preference",
        Memory.content.contains(target, autoescape=True)).limit(1)) is not None


def prepare_assistant_memory_grounding(principal, context, selected):
    from auth_context import AuthPrincipal
    from database import SessionLocal
    if (not isinstance(principal, AuthPrincipal) or context is None or context.user_id != principal.user_id
            or not context.request_id or not 1 <= len(selected) <= 4 or SessionLocal is None):
        return None
    with SessionLocal() as db:
        source = db.get(Message, context.user_message_id)
        if (source is None or source.user_id != principal.user_id or source.role != "user"
                or source.conversation_id != context.conversation_id or not automatic_memory_allowed(source.content)):
            return None
        contexts = []
        for item in selected:
            if not getattr(item, "evidence_message_ids", None):
                continue
            memory = _correction_target(db, principal.user_id, item.memory_id)
            target = _claim_target(memory.content)
            if (memory.status != "active" or memory.kind != "preference" or target is None
                    or memory.content != item.content or memory.metadata_.get("scope") not in (None, "long_term")):
                continue
            version = _correction_version(db, memory)
            evidence = frozenset(db.scalars(select(MemoryEvidence.message_id)
                .where(MemoryEvidence.memory_id == memory.id).limit(101)))
            if evidence == item.evidence_message_ids:
                contexts.append(dict(schema="assistant-memory-context-v1", user_id=str(principal.user_id),
                    conversation_id=str(context.conversation_id), origin_user_message_id=str(source.id),
                    origin_request_id=str(context.request_id), origin_source_sha256=sha256(source.content.encode()).hexdigest(),
                    memory_id=str(memory.id), memory_version=version, target=target))
        return {"contexts": contexts} if contexts else None


def bind_assistant_memory_grounding(db, context, assistant, response, prepared):
    """Bind supplied context, not a claim that the assistant expressed or verified its meaning."""
    if (not prepared or assistant.metadata_.get("source") != "openai"
            or response.get("reply") != assistant.content):
        return
    source = db.get(Message, context.user_message_id, populate_existing=True)
    request = db.get(ChatRequestRecord, context.request_id, populate_existing=True)
    if (source is None or source.user_id != context.user_id or source.role != "user" or request is None
            or request.status != "processing"
            or request.user_message_id != source.id or request.conversation_id != context.conversation_id
            or request.request_hash != sha256(source.content.encode()).hexdigest()):
        return
    contexts = []
    for item in prepared["contexts"]:
        if (item["user_id"] != str(context.user_id) or item["conversation_id"] != str(context.conversation_id)
                or item["origin_request_id"] != str(context.request_id)
                or item["origin_user_message_id"] != str(source.id)
                or item["origin_source_sha256"] != request.request_hash):
            continue
        try:
            memory = _correction_target(db, context.user_id, UUID(item["memory_id"]), lock=True)
            if memory.status != "active" or _correction_version(db, memory) != item["memory_version"]:
                continue
        except (MemoryNotFoundError, MemoryCorrectionConflict, ResourceBudgetExceeded):
            continue
        ref = {**item, "assistant_message_id": str(assistant.id),
            "reply_sha256": sha256(assistant.content.encode()).hexdigest()}
        contexts.append({**ref, "binding": _correction_digest(ref)})
    if contexts:
        assistant.metadata_ = {**assistant.metadata_, "memory_contexts": contexts}
    if (len(contexts) == 1 and assistant.content in _self_claims(contexts[0]["target"])
            and not _related_preference(db, context.user_id, UUID(contexts[0]["memory_id"]), contexts[0]["target"])):
        ref = {**contexts[0], "schema": "assistant-memory-claim-v1"}
        ref.pop("binding")
        assistant.metadata_ = {**assistant.metadata_, "memory_claim": {**ref, "binding": _correction_digest(ref)}}


def _assistant_reference(db, user_id, source, request_id, *, context_ref=None):
    if db.scalar(select(Conversation.id).where(Conversation.id == source.conversation_id,
            Conversation.user_id == user_id, Conversation.deleted_at.is_(None))) is None:
        return None
    request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == request_id)
        .with_for_update().execution_options(populate_existing=True))
    if (request is None or request.status != "processing" or request.user_message_id != source.id
            or request.conversation_id != source.conversation_id
            or request.request_hash != sha256(source.content.encode()).hexdigest()):
        return None
    previous = list(db.scalars(select(Message).where(Message.conversation_id == source.conversation_id,
        Message.role == "assistant", Message.created_at <= source.created_at)
        .order_by(Message.created_at.desc()).limit(2).with_for_update(of=Message)
        .execution_options(populate_existing=True)))
    if (not previous or previous[0].created_at >= source.created_at
            or len(previous) == 2 and previous[0].created_at == previous[1].created_at):
        return None
    assistant = previous[0]
    ref = assistant.metadata_.get("memory_claim") if context_ref is None else context_ref
    if context_ref is not None and context_ref not in assistant.metadata_.get("memory_contexts", []):
        return None
    keys = {"schema", "user_id", "conversation_id", "origin_user_message_id", "origin_request_id",
            "origin_source_sha256", "memory_id", "memory_version", "target", "assistant_message_id", "reply_sha256", "binding"}
    if (not isinstance(ref, dict) or set(ref) != keys or any(type(v) is not str for v in ref.values())
            or ref["schema"] != ("assistant-memory-claim-v1" if context_ref is None else "assistant-memory-context-v1")
            or re.fullmatch(r"[가-힣]{1,24}", ref["target"]) is None
            or assistant.user_id not in (None, user_id)):
        return None
    body = {k: v for k, v in ref.items() if k != "binding"}
    if (ref.get("binding") != _correction_digest(body) or ref.get("user_id") != str(user_id)
            or ref.get("conversation_id") != str(source.conversation_id)
            or ref.get("assistant_message_id") != str(assistant.id)
            or ref.get("reply_sha256") != sha256(assistant.content.encode()).hexdigest()
            or (context_ref is None and assistant.content not in _self_claims(ref["target"]))):
        return None
    try:
        prior_id, origin_id = UUID(ref["origin_request_id"]), UUID(ref["origin_user_message_id"])
        UUID(ref["memory_id"])
    except ValueError:
        return None
    prior = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == prior_id)
        .with_for_update().execution_options(populate_existing=True))
    origin = db.scalar(select(Message).where(Message.id == origin_id).with_for_update()
        .execution_options(populate_existing=True))
    if (prior is None or origin is None or prior.status != "completed" or prior.assistant_message_id != assistant.id
            or prior.user_message_id != origin.id or prior.conversation_id != source.conversation_id
            or (prior.response or {}).get("reply") != assistant.content
            or origin.user_id != user_id or origin.role != "user" or origin.conversation_id != source.conversation_id
            or prior.request_hash != ref["origin_source_sha256"]
            or sha256(origin.content.encode()).hexdigest() != ref["origin_source_sha256"]):
        return None
    if db.scalar(select(Message.id).where(Message.conversation_id == source.conversation_id,
            Message.id.not_in([source.id, assistant.id, origin.id]), Message.created_at >= assistant.created_at).limit(1)):
        return None
    return ref, assistant


def _retraction_scope_uncertain(db, memory):
    # A denial of today's reason does not retract a separately expressed lasting dislike.
    if memory.metadata_.get("scope") == "long_term":
        return True
    _check_evidence_read_budget(db, select(Memory).where(Memory.id == memory.id))
    sources = db.scalars(select(Message.content).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
        .where(MemoryEvidence.memory_id == memory.id).limit(101))
    return any(_claim_target(raw) is not None for raw in sources)


def _validate_assistant_correction(db, user_id, source, data):
    checked = _assistant_reference(db, user_id, source, data.source_chat_request_id)
    if checked is None:
        raise MemoryCorrectionConflict
    ref, assistant = checked
    memory = _correction_target(db, user_id, UUID(ref["memory_id"]), lock=True)
    if _retraction_scope_uncertain(db, memory):
        raise MemoryCorrectionConflict
    expected = f"사용자는 {ref['target']}{_object_particle(ref['target'])} 싫어한다는 이전 해석을 부정했다."
    if (data.assistant_message_id != assistant.id or data.assistant_binding != ref["binding"]
            or data.acknowledged_reply_sha256 != ref["reply_sha256"]
            or str(data.acknowledged_request_id) != ref["origin_request_id"] or data.target_version != ref["memory_version"]
            or data.replacement_content != expected or not _denies_claim(source.content, ref["target"])
            or _related_preference(db, user_id, UUID(ref["memory_id"]), ref["target"])):
        raise MemoryCorrectionConflict
    return ref


def try_correct_assistant_memory(principal, context, text, history):
    """Return (handled, applied); an unverified candidate never grants write authority."""
    from auth_context import AuthPrincipal
    from database import SessionLocal
    if (not isinstance(principal, AuthPrincipal) or context is None or context.user_id != principal.user_id
            or not context.request_id or not history or history[-1].role != "assistant" or SessionLocal is None):
        return False, False
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        source = db.scalar(select(Message).where(Message.id == context.user_message_id,
            Message.user_id == principal.user_id, Message.role == "user", Message.conversation_id == context.conversation_id)
            .with_for_update().execution_options(populate_existing=True))
        if source is None or source.content != text or not automatic_memory_allowed(text):
            return False, False
        checked = _assistant_reference(db, principal.user_id, source, context.request_id)
        if checked is None:
            return False, False
        ref, assistant = checked
        if (history[-1].content != assistant.content or str(history[-1].server_request_id) != ref["origin_request_id"]
                or not _denies_claim(text, ref["target"])):
            return False, False
        try:
            memory = _correction_target(db, principal.user_id, UUID(ref["memory_id"]), lock=True)
            if (memory.status != "active" or _claim_target(memory.content) != ref["target"]
                    or _related_preference(db, principal.user_id, memory.id, ref["target"])):
                return True, False
            if _retraction_scope_uncertain(db, memory):
                return False, False
            data = AssistantGroundedCorrectionRequest(source_message_id=source.id,
                source_text_sha256=sha256(text.encode()).hexdigest(), target_version=ref["memory_version"],
                replacement_content=f"사용자는 {ref['target']}{_object_particle(ref['target'])} 싫어한다는 이전 해석을 부정했다.",
                scope="interpretation_retraction", assistant_message_id=assistant.id, assistant_binding=ref["binding"],
                acknowledged_reply_sha256=sha256(history[-1].content.encode()).hexdigest(),
                acknowledged_request_id=history[-1].server_request_id,
                source_chat_request_id=context.request_id)
            correct_memory(db, principal.user_id, memory.id, data)
            return True, True
        except (MemoryCorrectionConflict, MemoryNotFoundError, MemoryDatabaseError, SQLAlchemyError, ResourceBudgetExceeded):
            db.rollback()
            return True, False



def _first_extracted_preference_targets(db, user_id, source, request_id, assistant, history):
    """첫 답변 뒤 생성된 기억은 완료된 추출과 원문 Evidence로만 보류에 연결합니다."""
    from memory_extractor import EXTRACTOR_VERSION
    from memory_ownership import pending_memory_correction_ids
    current = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == request_id)
        .with_for_update().execution_options(populate_existing=True))
    if (current is None or current.status != "processing" or current.user_message_id != source.id
            or current.conversation_id != source.conversation_id
            or current.request_hash != sha256(source.content.encode()).hexdigest()):
        return []
    rows = db.execute(select(Message, ChatRequestRecord, MemoryExtraction)
        .join(ChatRequestRecord, ChatRequestRecord.user_message_id == Message.id)
        .join(MemoryExtraction, MemoryExtraction.message_id == Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.user_id == user_id, Message.role == "user",
            Message.conversation_id == source.conversation_id, Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None), ChatRequestRecord.status == "completed",
            ChatRequestRecord.conversation_id == source.conversation_id,
            ChatRequestRecord.assistant_message_id == assistant.id,
            MemoryExtraction.extractor_version == EXTRACTOR_VERSION)
        .with_for_update(of=(Message, ChatRequestRecord, MemoryExtraction))
        .execution_options(populate_existing=True).limit(2)).all()
    if len(rows) != 1:
        return []
    origin, previous, extraction = rows[0]
    target = _claim_target(origin.content)
    if (not target or not origin.content.startswith("나는 ") or not automatic_memory_allowed(origin.content)
            or not (origin.created_at < assistant.created_at < source.created_at)
            or previous.request_hash != sha256(origin.content.encode()).hexdigest()
            or (previous.response or {}).get("reply") != assistant.content
            or assistant.user_id not in (None, user_id) or assistant.metadata_.get("source") != "openai"
            or history[-1].content != assistant.content or history[-1].server_request_id != previous.request_id
            or not _denies_claim(source.content, target)
            or extraction.status != "completed" or extraction.should_remember is not True
            or extraction.completed_at is None or extraction.memory_id is None
            or extraction.reconciliation_action != "new" or extraction.matched_memory_id is not None):
        return []
    if db.scalar(select(Message.id).where(Message.conversation_id == source.conversation_id,
            Message.id.not_in([origin.id, assistant.id, source.id]), Message.created_at >= origin.created_at,
            Message.created_at <= source.created_at).limit(1)) is not None:
        return []
    memory = _correction_target(db, user_id, extraction.memory_id, lock=True)
    if (memory.status != "active" or memory.id in pending_memory_correction_ids(db, user_id)
            or memory.kind != "preference" or memory.supersedes_memory_id is not None
            or memory.metadata_.get("scope") not in (None, "long_term")
            or _related_preference(db, user_id, memory.id, target)):
        return []
    evidence = list(db.scalars(select(MemoryEvidence.message_id).where(
        MemoryEvidence.memory_id == memory.id).limit(2)))
    interpretations = list(db.scalars(select(Memory.id).join(MemoryEvidence).where(
        MemoryEvidence.message_id == origin.id, Memory.status == "active", Memory.deleted_at.is_(None)).limit(2)))
    if evidence != [origin.id] or interpretations != [memory.id]:
        return []
    summary_target = _claim_target(memory.content, evidence_bound=True)
    if summary_target is not None and summary_target != target:
        return []
    # 미해석 요약도 검증된 원문의 단일 파생 기억이면 보류만 합니다.
    # 출처 결속은 요약의 의미 검증이 아닙니다. 해결 경로의 의미·버전 검사는 그대로 유지합니다.
    return [dict(memory_id=str(memory.id), memory_version=_correction_version(db, memory))]

def hold_unresolved_memory_correction(principal, context, text, history):
    if _hold_preference_memory_correction(principal, context, text, history):
        return True
    return _try_value_memory_correction(principal, context, text)


def _hold_preference_memory_correction(principal, context, text, history):
    """Source-bound uncertainty may withhold context, never authorize supersede."""
    from auth_context import AuthPrincipal
    from database import SessionLocal
    if (not isinstance(principal, AuthPrincipal) or context is None or context.user_id != principal.user_id
            or not context.request_id or SessionLocal is None or not history or history[-1].role != "assistant"
            or not automatic_memory_allowed(text)):
        return False
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        source = db.scalar(select(Message).where(Message.id == context.user_message_id,
            Message.user_id == principal.user_id, Message.role == "user",
            Message.conversation_id == context.conversation_id).with_for_update().execution_options(populate_existing=True))
        if source is None or source.content != text:
            return False
        assistant = db.scalar(select(Message).where(Message.conversation_id == context.conversation_id,
            Message.role == "assistant", Message.created_at < source.created_at)
            .order_by(Message.created_at.desc()).limit(1))
        if assistant is None:
            return False
        contexts = assistant.metadata_.get("memory_contexts", [])
        if not isinstance(contexts, list) or len(contexts) > 4:
            return False
        targets = []
        for ref in contexts:
            checked = _assistant_reference(db, principal.user_id, source, context.request_id, context_ref=ref)
            if checked is None:
                continue
            ref, actual = checked
            if (history[-1].content != actual.content or str(history[-1].server_request_id) != ref["origin_request_id"]
                    or not _denies_claim(text, ref["target"])):
                continue
            memory = _correction_target(db, principal.user_id, UUID(ref["memory_id"]), lock=True)
            if (memory.status == "active" and memory.kind == "preference"
                    and _claim_target(memory.content) == ref["target"]):
                # Withholding grants no mutation authority. Re-read the current version:
                # reinforcement may have advanced it after the reply, without resolving scope.
                targets.append(dict(memory_id=str(memory.id), memory_version=_correction_version(db, memory)))
        if not targets and not contexts:
            targets = _first_extracted_preference_targets(
                db, principal.user_id, source, context.request_id, assistant, history)
        if not targets:
            return False
        pending = dict(schema="pending-memory-correction-v1", user_id=str(principal.user_id),
            conversation_id=str(context.conversation_id), message_id=str(source.id),
            source_sha256=sha256(text.encode()).hexdigest(), request_id=str(context.request_id), targets=targets)
        source.metadata_ = {**source.metadata_, "memory_correction_pending":
            {**pending, "binding": _correction_digest(pending)}}
        db.commit()
        return True


def _value_origin(db, user_id, target):
    """Only a single completed, owned extraction may seed this limited Value bridge."""
    from memory_extractor import EXTRACTOR_VERSION
    origins = list(db.scalars(select(Message).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
        .where(MemoryEvidence.memory_id == target.id).limit(2)))
    if len(origins) != 1:
        return None
    origin = origins[0]
    audit = db.scalar(select(MemoryExtraction).where(MemoryExtraction.message_id == origin.id,
        MemoryExtraction.extractor_version == EXTRACTOR_VERSION).execution_options(populate_existing=True))
    request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.user_message_id == origin.id))
    if (origin.role != "user" or origin.user_id != user_id or audit is None or request is None
            or audit.status != "completed" or audit.completed_at is None or audit.attempt_count < 1 or audit.should_remember is not True
            or audit.memory_id != target.id or audit.reconciliation_action != "new" or audit.matched_memory_id is not None
            or request.status != "completed" or request.conversation_id != origin.conversation_id
            or request.request_hash != sha256(origin.content.encode()).hexdigest()):
        return None
    signature = _correction_digest(dict(message_id=str(origin.id), source_sha256=request.request_hash,
        audit_id=str(audit.id), attempt=audit.attempt_count, completed_at=str(audit.completed_at),
        request_id=str(request.request_id), source_created_at=str(origin.created_at)))
    return origin, signature


def _value_correction_snapshot(db, user_id, context, text, *, lock=False):
    from memory_extractor import EXTRACTOR_VERSION
    from memory_ownership import pending_memory_correction_ids
    source_query = select(Message).join(Conversation).join(User, User.id == Conversation.user_id)
    source_query = source_query.where(Message.id == context.user_message_id, Message.user_id == user_id, Message.role == "user",
        Message.conversation_id == context.conversation_id, Conversation.user_id == user_id,
        Conversation.deleted_at.is_(None), User.deleted_at.is_(None))
    if lock:
        source_query = source_query.with_for_update(of=Message)
    source = db.scalar(source_query.execution_options(populate_existing=True))
    request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == context.request_id))
    if (source is None or source.content != text or request is None or request.status != "processing"
            or request.user_message_id != source.id or request.conversation_id != source.conversation_id
            or request.request_hash != sha256(text.encode()).hexdigest()
            or db.scalar(select(MemoryExtraction.id).where(MemoryExtraction.message_id == source.id,
                MemoryExtraction.extractor_version == EXTRACTOR_VERSION)) is not None
            or db.scalar(select(Message.id).where(Message.conversation_id == source.conversation_id,
                Message.role == "user", Message.id != source.id, Message.created_at >= source.created_at).limit(1)) is not None):
        return None
    targets = list(db.scalars(select(Memory).join(MemoryEvidence).join(Message, Message.id == MemoryEvidence.message_id)
        .where(Memory.user_id == user_id, Memory.kind == "value", Memory.status == "active", Memory.deleted_at.is_(None),
            Message.conversation_id == source.conversation_id, owned_memory_evidence()).distinct().limit(2)))
    if len(targets) != 1:
        return None
    target = _correction_target(db, user_id, targets[0].id, lock=lock)
    if target.status != "active" or target.kind != "value":
        return None
    origin_data = _value_origin(db, user_id, target)
    if origin_data is None:
        return None
    origin, signature = origin_data
    source_statement = target.metadata_.get("representation") == "source_statement"
    if source_statement:
        from memory_reconciler import value_source_correction_matches
        if target.content != origin.content or not value_source_correction_matches(origin.content, text):
            return None
    if (origin.conversation_id != source.conversation_id or origin.created_at >= source.created_at
            or db.scalar(select(MemoryExtraction.completed_at).where(MemoryExtraction.message_id == origin.id,
                MemoryExtraction.extractor_version == EXTRACTOR_VERSION)) > source.created_at):
        return None
    interpretations = list(db.scalars(select(Memory.id).join(MemoryEvidence).where(
        MemoryEvidence.message_id == origin.id, Memory.status == "active", Memory.deleted_at.is_(None)).limit(2)))
    if interpretations != [target.id]:
        return None
    previous = db.scalar(select(Message).where(Message.conversation_id == source.conversation_id,
        Message.role == "user", Message.created_at < source.created_at).order_by(Message.created_at.desc()).limit(1))
    if previous is None:
        return None
    pending = previous.metadata_.get("memory_correction_pending")
    held = pending_memory_correction_ids(db, user_id)
    version = _correction_version(db, target)
    if pending is None:
        if previous.id != origin.id or target.id in held:
            return None
    else:
        if source_statement:
            return None
        previous_request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.user_message_id == previous.id))
        if (previous.user_id != user_id or target.id not in held or len(pending["targets"]) != 1
                or pending["targets"] != [dict(memory_id=str(target.id), memory_version=version)]
                or previous_request is None or previous_request.status != "completed"):
            return None
    payload = dict(current_user_utterance=text,
        recent_user_utterances=[origin.content] + ([previous.content] if pending else []),
        candidates=[dict(candidate_id="candidate-1", kind="value", summary=target.content, source_evidence=origin.content)])
    from memory_privacy import automatic_memory_payload_allowed
    if (any(not 1 <= len(v) <= 1024 for v in [text, origin.content, target.content, previous.content])
            or not automatic_memory_payload_allowed(payload)):
        return None
    proof = dict(target_id=str(target.id), target_version=version, origin_signature=signature,
        pending_id=str(previous.id) if pending else None, pending_binding=pending["binding"] if pending else None,
        source_id=str(source.id), request_id=str(context.request_id), context_sha256=_correction_digest(payload))
    if source_statement:
        proof["source_statement_correction"] = True
    return proof, payload


def _finish_value_correction_audit(db, source):
    from memory_extractor import EXTRACTOR_VERSION
    db.add(MemoryExtraction(message_id=source.id, extractor_version=EXTRACTOR_VERSION, attempt_count=0,
        status="completed", should_remember=False, reason="value_contextual_correction",
        completed_at=datetime.now(timezone.utc)))


def _value_source_structure(source, message_id):
    """기존 원문 문법의 결과만 투영합니다. 저장 승인이나 독립 의미 검증은 아닙니다."""
    from memory_reconciler import (_value_literal_claim, _value_correction_statement,
        value_source_statement_supported)
    if (not isinstance(source, str) or not 1 <= len(source) <= MAX_MEMORY_CONTENT_CHARS
            or not isinstance(message_id, UUID)):
        return None
    if not (value_source_statement_supported(source) or _value_correction_statement(source) is not None):
        return None
    claim = _value_literal_claim(source)
    if claim is None:
        return None
    markers, context, relation, criteria, emphasis = claim
    contexts = {("choice", "직장"): dict(type="choice", target="직장"),
        ("literal", "인간관계에서"): dict(type="domain", target="인간관계"),
        ("literal", "공부할 때"): dict(type="activity", target="공부"),
        ("literal", "여행할 때"): dict(type="activity", target="여행")}
    if context not in contexts or emphasis or markers not in ((), ("지금",), ("요즘",)):
        return None
    if relation == "important" and len(criteria) == 1 and markers in ((), ("요즘",)):
        comparison = dict(type="important", criterion=criteria[0])
    elif relation == "prefer_over" and len(criteria) == 2:
        comparison = dict(type="prefer_over", higher=criteria[0], lower=criteria[1])
    else:
        return None
    return dict(schema="value-source-structure-v1", context=contexts[context],
        relation=comparison, time=dict(marker=markers[0], meaning="current" if markers[0] == "지금" else "recent") if markers else None,
        source=dict(evidence_message_ids=[str(message_id)]), basis="SOURCE_LITERAL_RULES")


def _try_source_statement_value_correction(principal, context, text, snapshot):
    """직전 원문 기억 하나의 명시적 현재 순위 정정만 기존 저장 트랜잭션에 연결합니다."""
    from database import SessionLocal
    from memory_extractor import extract_memory_with_openai
    from memory_privacy import validate_auto_decision
    from memory_reconciler import (propose_contextual_correction, valid_value_correction_proposal,
        review_value_candidate, value_review_matches, value_candidate_grounded)
    from private_model_access import private_model_access_scope
    proof, payload = snapshot

    def still_current():
        with SessionLocal() as db:
            if _value_correction_snapshot(db, principal.user_id, context, text) != snapshot:
                raise MemoryCorrectionConflict

    proposal, candidate, review = None, None, None
    try:
        with private_model_access_scope(still_current):
            proposal = propose_contextual_correction(payload)
            if (valid_value_correction_proposal(proposal) and proposal["candidate_id"] == "candidate-1"
                    and proposal["correction_type"] in ("CHANGE", "CONTEXTUAL_PRIORITY")
                    and proposal["subject"] == "self" and proposal["attribution"] == "direct"
                    and all(proposal[k] for k in ("explicit_change", "same_context", "same_criterion"))):
                candidate = validate_auto_decision(extract_memory_with_openai(text))
                if candidate.should_remember and candidate.kind == "value":
                    candidate = candidate.model_copy(update={"content": text})
                    review = review_value_candidate(text, candidate, source_correction=True)
    except Exception:
        review = None
    accepted = (isinstance(review, dict) and review.get("representation") == "source_statement_correction"
        and value_review_matches(review, text, candidate)
        and value_candidate_grounded(text, candidate, review["proposal"]))
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        if _value_correction_snapshot(db, principal.user_id, context, text, lock=True) != snapshot:
            return False
        source = db.get(Message, context.user_message_id)
        target = _correction_target(db, principal.user_id, UUID(proof["target_id"]), lock=True)
        if accepted:
            # 이전 기준의 부정을 추가하지 않고, 과거 원문과 Evidence는 이력으로 보존합니다.
            result = create_memory_in_transaction(db, MemoryCreate(user_id=principal.user_id, kind="value",
                content=text, importance=target.importance, confidence=candidate.confidence,
                evidence_message_ids=[source.id]), supersedes_memory_id=target.id)
            result.metadata_ = dict(representation="source_statement", semantic_status="UNVERIFIED",
                scope="contextual", correction_type="explicit_contextual_priority")
            try:
                structure = _value_source_structure(text, source.id)
                if structure is not None:
                    result.metadata_ = {**result.metadata_, "value_structure": structure}
            except Exception:
                pass  # 선택적 구조화 실패는 원문·Evidence 저장을 막지 않습니다.
            target.status = "superseded"
            db.flush()
            result.metadata_ = {**result.metadata_, "superseded_target_snapshot": _memory_record_snapshot(target)}
            durable = dict(schema="value-source-statement-correction-v1", **proof, result_id=str(result.id),
                source_sha256=sha256(text.encode()).hexdigest(), target_version_after=_correction_version(db, target))
            source.metadata_ = {**source.metadata_, "value_source_statement_correction":
                {**durable, "binding": _correction_digest(durable)}}
        else:
            pending = dict(schema="pending-memory-correction-v1", user_id=str(principal.user_id),
                conversation_id=str(context.conversation_id), message_id=str(source.id),
                source_sha256=sha256(text.encode()).hexdigest(), request_id=str(context.request_id),
                targets=[dict(memory_id=str(target.id), memory_version=proof["target_version"])])
            source.metadata_ = {**source.metadata_, "memory_correction_pending":
                {**pending, "binding": _correction_digest(pending)}}
        _finish_value_correction_audit(db, source)
        db.commit()
        return True


def _try_value_memory_correction(principal, context, text):
    from auth_context import AuthPrincipal
    from database import SessionLocal
    from memory_reconciler import (propose_contextual_correction, valid_value_correction_proposal,
        review_value_candidate, value_review_matches, value_source_attribution_supported, value_candidate_grounded)
    from memory_extractor import extract_memory_with_openai
    from memory_privacy import validate_auto_decision
    from memory_schemas import ValuePendingMemoryCorrectionRequest
    from private_model_access import private_model_access_scope
    if (not isinstance(principal, AuthPrincipal) or context is None or context.user_id != principal.user_id
            or not context.request_id or SessionLocal is None or not automatic_memory_allowed(text)):
        return False
    with SessionLocal() as db:
        snapshot = _value_correction_snapshot(db, principal.user_id, context, text)
    if snapshot is None:
        return False
    if snapshot[0].get("source_statement_correction") is True:
        return _try_source_statement_value_correction(principal, context, text, snapshot)
    proof, payload = snapshot

    def still_current():
        with SessionLocal() as check_db:
            if _value_correction_snapshot(check_db, principal.user_id, context, text) != snapshot:
                raise MemoryCorrectionConflict

    proposal, candidate, review = None, None, None
    try:
        # Every model/SDK boundary is outside the transaction, including nested source review.
        with private_model_access_scope(still_current):
            proposal = propose_contextual_correction(payload)
            if (valid_value_correction_proposal(proposal) and proposal["candidate_id"] == "candidate-1"
                    and proposal["subject"] == "self" and proposal["attribution"] == "direct"
                    and proposal["same_context"] and proposal["same_criterion"]
                    and proposal["explicit_change"] and proposal["correction_type"] in ("CHANGE", "RETRACT")
                    and proof["pending_id"] is not None):
                candidate = validate_auto_decision(extract_memory_with_openai(text))
                if candidate.should_remember and candidate.kind == "value":
                    review = review_value_candidate(text, candidate)
                    if (not value_review_matches(review, text, candidate)
                            or review["proposal"]["source_scope"] not in ("contextual", "unspecified")):
                        review = None
    except Exception:
        # No exception payload, source, model reason or response is copied into diagnostics.
        review = None
    valid_change = (valid_value_correction_proposal(proposal) and proposal["candidate_id"] == "candidate-1"
        and proposal["subject"] == "self" and proposal["attribution"] == "direct"
        and proposal["same_context"] and proposal["same_criterion"] and proposal["explicit_change"]
        and proposal["correction_type"] in ("CHANGE", "RETRACT"))
    if proof["pending_id"] is None and not valid_change:
        return False
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        if _value_correction_snapshot(db, principal.user_id, context, text, lock=True) != snapshot:
            return False
        source = db.get(Message, context.user_message_id)
        target = _correction_target(db, principal.user_id, UUID(proof["target_id"]), lock=True)
        if proof["pending_id"] is None:
            pending = dict(schema="pending-memory-correction-v1", user_id=str(principal.user_id),
                conversation_id=str(context.conversation_id), message_id=str(source.id),
                source_sha256=sha256(text.encode()).hexdigest(), request_id=str(context.request_id),
                targets=[dict(memory_id=str(target.id), memory_version=proof["target_version"])])
            source.metadata_ = {**source.metadata_, "memory_correction_pending":
                {**pending, "binding": _correction_digest(pending)}}
        elif (valid_change and review is not None and value_review_matches(review, text, candidate)
                and value_source_attribution_supported(payload["candidates"][0]["source_evidence"],
                    dict(source_start=0, source_end=len(payload["candidates"][0]["source_evidence"])))
                and value_source_attribution_supported(text, review["proposal"], subject_bound=True)
                and (proposal["correction_type"] == "RETRACT"
                    or value_candidate_grounded(text, candidate, review["proposal"], subject_bound=True))):
            pending_source = db.get(Message, UUID(proof["pending_id"]))
            pending = pending_source.metadata_["memory_correction_pending"]
            data = ValuePendingMemoryCorrectionRequest(source_message_id=source.id,
                source_text_sha256=sha256(text.encode()).hexdigest(), target_version=proof["target_version"],
                replacement_content=candidate.content, scope=review["proposal"]["source_scope"],
                pending_message_id=pending_source.id, pending_binding=pending["binding"], resolution_request_id=context.request_id)
            result = target
            if proposal["correction_type"] == "CHANGE":
                result = create_memory_in_transaction(db, MemoryCreate(user_id=principal.user_id, kind="value",
                    content=data.replacement_content, importance=candidate.importance, confidence=candidate.confidence,
                    evidence_message_ids=[pending_source.id, source.id]), supersedes_memory_id=target.id)
                result.metadata_ = {"scope": data.scope}
            target.status = "superseded"
            db.flush()
            durable = dict(schema="value-contextual-resolution-v1", **proof, proposal=proposal, scope=data.scope,
                result_id=str(result.id), target_version_after=_correction_version(db, target),
                source_sha256=data.source_text_sha256, review_proposal=review["proposal"],
                candidate_sha256=sha256(candidate.content.encode()).hexdigest())
            source.metadata_ = {**source.metadata_, "value_correction_resolution":
                {**durable, "binding": _correction_digest(durable)}}
            _record_pending_resolution(db, pending_source, pending, source, context.request_id, "retracted", target, result)
        # ABSTAIN, failed review, ADD, COEXIST and temporary priority never release an existing doubt.
        _finish_value_correction_audit(db, source)
        db.commit()
        return True


def _value_resolution_valid(db, user_id, pending_id, pending, source, request, target, result, resolution):
    """Recheck durable Value release against actual DB state, not the model's APPLIED claim."""
    from memory_reconciler import valid_value_correction_proposal, value_source_attribution_supported
    value = source.metadata_.get("value_correction_resolution")
    keys = {"schema", "target_id", "target_version", "origin_signature", "pending_id", "pending_binding",
        "source_id", "request_id", "context_sha256", "proposal", "scope", "result_id", "target_version_after",
        "source_sha256", "review_proposal", "candidate_sha256", "binding"}
    if (not isinstance(value, dict) or set(value) != keys or value["schema"] != "value-contextual-resolution-v1"
            or value["binding"] != _correction_digest({k: v for k, v in value.items() if k != "binding"})
            or value["target_id"] != str(target.id) or value["pending_id"] != str(pending_id)
            or value["pending_binding"] != pending["binding"]
            or value["target_version"] != pending["targets"][0]["memory_version"]
            or value["source_id"] != str(source.id) or value["request_id"] != str(request.request_id)
            or value["source_sha256"] != sha256(source.content.encode()).hexdigest()
            or value["result_id"] != str(result.id) or value["scope"] not in ("contextual", "unspecified")
            or value["target_version_after"] != _correction_version(db, target)
            or target.kind != "value" or target.status != "superseded"
            or target.user_id != user_id or result.user_id != user_id
            or not valid_value_correction_proposal(value["proposal"])):
        return False
    p = value["proposal"]
    origin_data = _value_origin(db, user_id, target)
    if (origin_data is None or origin_data[1] != value["origin_signature"]
            or origin_data[0].conversation_id != source.conversation_id
            or p["candidate_id"] != "candidate-1" or p["subject"] != "self" or p["attribution"] != "direct"
            or not all(p[k] for k in ("explicit_change", "same_context", "same_criterion"))):
        return False
    if (not value_source_attribution_supported(origin_data[0].content,
                dict(source_start=0, source_end=len(origin_data[0].content)))
            or not value_source_attribution_supported(source.content, value["review_proposal"], subject_bound=True)):
        return False
    pending_source = db.get(Message, pending_id)
    if (pending_source is None or pending_source.user_id != user_id
            or pending_source.conversation_id != source.conversation_id
            or not origin_data[0].created_at < pending_source.created_at < source.created_at):
        return False
    payload = dict(current_user_utterance=source.content,
        recent_user_utterances=[origin_data[0].content, pending_source.content],
        candidates=[dict(candidate_id="candidate-1", kind="value", summary=target.content, source_evidence=origin_data[0].content)])
    if value["context_sha256"] != _correction_digest(payload):
        return False
    if p["correction_type"] == "RETRACT":
        return result.id == target.id
    evidence = set(db.scalars(select(MemoryEvidence.message_id).where(MemoryEvidence.memory_id == result.id)))
    return (p["correction_type"] == "CHANGE" and result.kind == "value" and result.status == "active"
        and result.supersedes_memory_id == target.id and result.metadata_.get("scope") == value["scope"]
        and sha256(result.content.encode()).hexdigest() == value["candidate_sha256"]
        and evidence == {pending_id, source.id})


def literal_chat_correction(original_text):
    """Closed, direct self-correction syntax; never a general semantic verification label."""
    meaning = re.fullmatch(
        r"아니, (?P<replacement>나는 원래 (?P<target>[가-힣]{1,24})(?:을|를) 싫어하는 건 아니야\.)"
        r"(?: 요즘 피곤한 거야\.)?", original_text)
    return (meaning["target"], meaning["replacement"]) if meaning is not None else None


def literal_pending_resolution(text, *, subject_bound=False):
    """Direct, explicitly enduring self-statements only; not general semantic verification."""
    retraction = literal_chat_correction(text)
    if retraction is not None:
        return retraction[0], "retracted", retraction[1]
    if subject_bound:
        followup = re.fullmatch(r"평소에 (?P<target>[가-힣]{1,24})(?:을|를) 싫어하는 건 아니야\.", text)
        if followup is not None:
            return followup["target"], "retracted", text
    retained = re.fullmatch(r"나는 원래 (?P<target>[가-힣]{1,24})(?:을|를) 싫어해\."
        r"(?: 오늘만 피곤한 거야\.)?", text)
    return (retained["target"], "retained", None) if retained is not None else None


def _pending_followup_subjects(db, user_id, pairs):
    """Bind omitted subjects to direct self-evidence and the immediately preceding user correction."""
    if not pairs:
        return set()
    pending, source, origin, intervening = [aliased(Message) for _ in range(4)]
    request = aliased(ChatRequestRecord)
    later_user = select(intervening.id).where(intervening.conversation_id == pending.conversation_id,
        intervening.role == "user", intervening.id.not_in([pending.id, source.id]),
        intervening.created_at >= pending.created_at, intervening.created_at <= source.created_at
        ).correlate(pending, source).exists()
    rows = db.execute(select(pending, source, origin, request, MemoryEvidence.memory_id)
        .select_from(MemoryEvidence).join(origin, origin.id == MemoryEvidence.message_id)
        .join(pending, pending.id.in_({pair[0] for pair in pairs}))
        .join(source, source.id.in_({pair[1] for pair in pairs}))
        .outerjoin(request, request.user_message_id == origin.id)
        .join(Conversation, Conversation.id == pending.conversation_id)
        .where(Conversation.user_id == user_id, Conversation.deleted_at.is_(None), ~later_user,
            or_(*(and_(pending.id == p, source.id == s, MemoryEvidence.memory_id == m) for p, s, m, _ in pairs)))
        .execution_options(populate_existing=True).limit(MAX_EVIDENCE_READ_ITEMS + 1)).all()
    if len(rows) > MAX_EVIDENCE_READ_ITEMS or sum(len(m.content) for row in rows for m in row[:3]) > MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()
    grouped = {}
    targets = {(p, s, m): text for p, s, m, text in pairs}
    for p, s, o, r, memory_id in rows:
        grouped.setdefault((p.id, s.id, memory_id), []).append((p, s, o, r))
    bound = set()
    for key, evidence in grouped.items():
        if len(evidence) != 1:
            continue
        p, s, o, r = evidence[0]
        target = targets[key]
        if target is None:
            continue
        meaning = literal_pending_resolution(s.content, subject_bound=True)
        if (any(m.role != "user" or m.user_id != user_id for m in (p, s, o))
                or not (o.conversation_id == p.conversation_id == s.conversation_id)
                or not (o.created_at < p.created_at < s.created_at)
                or r is None or r.status not in {"completed", "failed"} or r.conversation_id != o.conversation_id
                or r.request_hash != sha256(o.content.encode()).hexdigest()
                or not automatic_memory_allowed(o.content) or not o.content.startswith("나는 ")
                or _claim_target(o.content) != target or not _denies_claim(p.content, target)
                or meaning is None or meaning[0] != target):
            continue
        bound.add(key)
    return bound


def _contextual_correction_snapshot(db, user_id, source, request_id, prepared):
    """정정 가능한 원문 명제와 완료된 단일 추출을 검증하고 전송용 값만 분리합니다."""
    from memory_extractor import EXTRACTOR_VERSION
    pending_source, pending, target, meaning = prepared
    key = (pending_source.id, source.id, target.id)
    if key not in _pending_followup_subjects(db, user_id, [(*key, meaning[0])]):
        return None
    origins = list(db.scalars(select(Message).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
        .where(MemoryEvidence.memory_id == target.id).limit(2)))
    if len(origins) != 1:
        return None
    origin = origins[0]
    audit = db.scalar(select(MemoryExtraction).where(MemoryExtraction.message_id == origin.id,
        MemoryExtraction.extractor_version == EXTRACTOR_VERSION).execution_options(populate_existing=True))
    if (audit is None or audit.status != "completed" or audit.completed_at is None
            or audit.should_remember is not True or audit.memory_id != target.id
            or audit.reconciliation_action != "new" or audit.matched_memory_id is not None):
        return None
    interpretations = list(db.scalars(select(Memory.id).join(MemoryEvidence).where(
        MemoryEvidence.message_id == origin.id, Memory.status == "active",
        Memory.deleted_at.is_(None)).limit(2)))
    if interpretations != ([target.id] if target.status == "active" else []):
        return None
    values = (origin.content, pending_source.content, source.content, target.content)
    if any(not isinstance(value, str) or not 1 <= len(value) <= 1024
            or not automatic_memory_allowed(value) for value in values):
        return None
    payload = dict(current_user_utterance=source.content,
        recent_user_utterances=[origin.content, pending_source.content],
        candidates=[dict(candidate_id="candidate-1", summary=target.content, source_evidence=origin.content)])
    proof = dict(schema="contextual-memory-proposal-v1", user_id=str(user_id),
        conversation_id=str(source.conversation_id), message_id=str(source.id), request_id=str(request_id),
        pending_binding=pending["binding"], memory_id=str(target.id),
        memory_version=pending["targets"][0]["memory_version"],
        context_sha256=_correction_digest(payload), outcome=meaning[1])
    return proof, payload


def _contextual_correction_proof_valid(db, user_id, source, request_id, prepared):
    snapshot = _contextual_correction_snapshot(db, user_id, source, request_id, prepared)
    if snapshot is None:
        return False
    proof, _ = snapshot
    # 이 메타데이터는 서버가 제안과 재검증을 마친 뒤에만 작성합니다. 의미 VERIFIED 표시는 아닙니다.
    return source.metadata_.get("memory_correction_proposal") == {
        **proof, "binding": _correction_digest(proof)}


def _pending_resolution_context(db, user_id, source, request_id, *, contextual_preflight=False):
    from memory_ownership import pending_memory_correction_ids
    meaning = literal_pending_resolution(source.content, subject_bound=True)
    request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == request_id)
        .with_for_update().execution_options(populate_existing=True))
    if (meaning is None or request is None or request.status != "processing"
            or request.user_message_id != source.id or request.conversation_id != source.conversation_id
            or request.request_hash != sha256(source.content.encode()).hexdigest()
            or not automatic_memory_allowed(source.content)):
        return None
    if db.scalar(select(Message.id).where(Message.conversation_id == source.conversation_id,
            Message.role == "user", Message.id != source.id, Message.created_at >= source.created_at).limit(1)) is not None:
        return None
    held = pending_memory_correction_ids(db, user_id)
    rows = db.execute(select(Message, ChatRequestRecord).join(ChatRequestRecord,
        ChatRequestRecord.user_message_id == Message.id).where(Message.user_id == user_id,
            Message.role == "user", Message.conversation_id == source.conversation_id,
            ChatRequestRecord.conversation_id == source.conversation_id,
            ChatRequestRecord.status.in_(["completed", "failed"]), Message.created_at < source.created_at,
            Message.metadata_["memory_correction_pending"].as_string().is_not(None))
        .with_for_update(of=Message).execution_options(populate_existing=True).limit(101)).all()
    if len(rows) > 100:
        raise ResourceBudgetExceeded()
    candidates = [(message, message.metadata_["memory_correction_pending"]) for message, _ in rows
        if message.metadata_.get("memory_correction_resolution") is None
        and any(UUID(target["memory_id"]) in held for target in message.metadata_["memory_correction_pending"]["targets"])]
    # Neither a model-selected ID nor candidate count proves meaning: the complete direct statement
    # must also address the exact source-bound proposition, scope and unchanged evidence version.
    if len(candidates) != 1 or len(candidates[0][1]["targets"]) != 1:
        return None
    pending_source, pending = candidates[0]
    target_ref = pending["targets"][0]
    target = _correction_target(db, user_id, UUID(target_ref["memory_id"]), lock=True)
    if (target.status != "active" or target.kind != "preference"
            or target.metadata_.get("scope") not in (None, "long_term")
            or _correction_version(db, target) != target_ref["memory_version"]):
        return None
    summary_target = _claim_target(target.content, evidence_bound=True)
    if summary_target != meaning[0]:
        if summary_target is not None:
            return None
        prepared = pending_source, pending, target, meaning
        if contextual_preflight:
            if _contextual_correction_snapshot(db, user_id, source, request_id, prepared) is None:
                return None
        elif not _contextual_correction_proof_valid(db, user_id, source, request_id, prepared):
            return None
    if literal_pending_resolution(source.content) is None or _claim_target(target.content) is None:
        key = (pending_source.id, source.id, target.id)
        if key not in _pending_followup_subjects(db, user_id, [(*key, meaning[0])]):
            return None
    return pending_source, pending, target, meaning


def _record_pending_resolution(db, pending_source, pending, source, request_id, outcome, target, result):
    source.metadata_ = {**source.metadata_, "memory_correction_resolution_source": str(pending_source.id)}
    db.flush()
    resolution = dict(schema="pending-memory-resolution-v1", pending_binding=pending["binding"],
        message_id=str(source.id), request_id=str(request_id), source_sha256=sha256(source.content.encode()).hexdigest(),
        outcome=outcome, memory_id=str(target.id), result_memory_id=str(result.id), result_version=_correction_version(db, result))
    pending_source.metadata_ = {**pending_source.metadata_, "memory_correction_resolution":
        {**resolution, "binding": _correction_digest(resolution)}}
    db.flush()


def _apply_pending_resolution(db, user_id, source, request_id, prepared):
    from memory_reconciliation_service import require_automatic_memory_scope
    pending_source, pending, target, meaning = prepared
    if meaning[1] == "retracted":
        correct_memory(db, user_id, target.id, PendingMemoryCorrectionRequest(
            source_message_id=source.id, source_text_sha256=sha256(source.content.encode()).hexdigest(),
            target_version=pending["targets"][0]["memory_version"], replacement_content=meaning[2], scope="long_term",
            pending_message_id=pending_source.id, pending_binding=pending["binding"], resolution_request_id=request_id))
    else:
        require_automatic_memory_scope(db, user_id, source.id)
        _record_pending_resolution(db, pending_source, pending, source, request_id, "retained", target, target)
        db.commit()


def try_resolve_pending_memory_correction(principal, context, original_text):
    from auth_context import AuthPrincipal
    from database import SessionLocal
    if (not isinstance(principal, AuthPrincipal) or context is None or context.user_id != principal.user_id
            or not context.request_id or not context.user_message_id or SessionLocal is None
            or literal_pending_resolution(original_text, subject_bound=True) is None):
        return False
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        source = db.scalar(select(Message).join(Conversation).where(Message.id == context.user_message_id,
            Message.conversation_id == context.conversation_id, Message.user_id == principal.user_id,
            Message.role == "user", Conversation.user_id == principal.user_id, Conversation.deleted_at.is_(None))
            .with_for_update(of=Message).execution_options(populate_existing=True))
        if source is None or source.content != original_text:
            return False
        prepared = _pending_resolution_context(db, principal.user_id, source, context.request_id)
        if prepared is None:
            prepared = _pending_resolution_context(db, principal.user_id, source, context.request_id,
                contextual_preflight=True)
            if prepared is None:
                return False
            snapshot = _contextual_correction_snapshot(db, principal.user_id, source, context.request_id, prepared)
        else:
            _apply_pending_resolution(db, principal.user_id, source, context.request_id, prepared)
            return True
    # DB 세션/잠금이 끝난 뒤 모델을 호출합니다. 원문이나 모델 응답을 로그에 복사하지 않습니다.
    from memory_reconciler import propose_contextual_correction
    if snapshot is None:
        return False
    proof, payload = snapshot
    try:
        proposal = propose_contextual_correction(payload)
    except Exception:
        return False
    if proposal != dict(candidate_id="candidate-1", correction_type=proof["outcome"]):
        return False
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        source = db.scalar(select(Message).where(Message.id == context.user_message_id,
            Message.user_id == principal.user_id, Message.conversation_id == context.conversation_id,
            Message.role == "user").with_for_update().execution_options(populate_existing=True))
        if source is None or source.content != original_text:
            return False
        prepared = _pending_resolution_context(db, principal.user_id, source, context.request_id,
            contextual_preflight=True)
        if prepared is None:
            return False
        fresh = _contextual_correction_snapshot(db, principal.user_id, source, context.request_id, prepared)
        if fresh != snapshot:
            return False
        source.metadata_ = {**source.metadata_, "memory_correction_proposal":
            {**proof, "binding": _correction_digest(proof)}}
        db.flush()
        _apply_pending_resolution(db, principal.user_id, source, context.request_id, prepared)
        return True


def try_correct_chat_memory(principal, context, original_text):
    """Use source provenance and the existing versioned correction, never a model-selected ID."""
    from auth_context import AuthPrincipal
    from database import SessionLocal
    from memory_extractor import EXTRACTOR_VERSION

    if (not isinstance(principal, AuthPrincipal) or context is None
            or context.user_id != principal.user_id or not context.request_id
            or not context.user_message_id or SessionLocal is None):
        return False
    # Only an explicit first-person, unqualified enduring negation is supported.
    # Full matching excludes reported speech, quotations, extra clauses and temporary qualifiers.
    meaning = literal_chat_correction(original_text)
    if meaning is None or not automatic_memory_allowed(original_text):
        return False
    target_text, replacement = meaning
    with SessionLocal() as db:
        require_active_account_for_write(db, principal.user_id)
        source = db.scalar(select(Message).join(Conversation).where(
            Message.id == context.user_message_id, Message.conversation_id == context.conversation_id,
            Message.user_id == principal.user_id, Message.role == "user",
            Conversation.user_id == principal.user_id, Conversation.deleted_at.is_(None))
            .with_for_update(of=Message).execution_options(populate_existing=True))
        request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id == context.request_id)
            .with_for_update().execution_options(populate_existing=True))
        if (source is None or source.content != original_text or request is None or request.status != "processing"
                or request.user_message_id != source.id or request.conversation_id != source.conversation_id
                or request.request_hash != sha256(original_text.encode()).hexdigest()):
            return False
        # The latest actual DB turn, never client-supplied history or a model's candidate ID.
        previous = list(db.scalars(select(Message).where(Message.conversation_id == source.conversation_id,
            Message.role == "user", Message.id != source.id, Message.created_at <= source.created_at)
            .order_by(Message.created_at.desc()).limit(2).with_for_update(of=Message)
            .execution_options(populate_existing=True)))
        if (not previous or previous[0].created_at == source.created_at
                or len(previous) == 2 and previous[0].created_at == previous[1].created_at):
            return False
        prior = previous[0]
        assertion = re.fullmatch(r"나는 (?P<target>[가-힣]{1,24})(?:이|가) 싫어\.", prior.content)
        if (prior.user_id != principal.user_id or assertion is None or assertion["target"] != target_text
                or not automatic_memory_allowed(prior.content)):
            return False
        prior_request = db.scalar(select(ChatRequestRecord).where(
            ChatRequestRecord.user_message_id == prior.id, ChatRequestRecord.conversation_id == source.conversation_id)
            .with_for_update().execution_options(populate_existing=True))
        audit = db.scalar(select(MemoryExtraction).where(MemoryExtraction.message_id == prior.id,
            MemoryExtraction.extractor_version == EXTRACTOR_VERSION).with_for_update()
            .execution_options(populate_existing=True))
        if (prior_request is None or prior_request.status != "completed"
                or prior_request.request_hash != sha256(prior.content.encode()).hexdigest()
                or audit is None or audit.status != "completed" or audit.should_remember is not True
                or audit.reconciliation_action != "new" or audit.matched_memory_id is not None or audit.memory_id is None):
            return False
        # Provenance plus a whole, literal interpretation: no multi-claim or reinforced memory is replaced.
        interpretations = list(db.scalars(select(Memory.id).join(MemoryEvidence).where(
            MemoryEvidence.message_id == prior.id, Memory.status == "active", Memory.deleted_at.is_(None))
            .limit(2)))
        if interpretations != [audit.memory_id]:
            return False
        memory = _correction_target(db, principal.user_id, audit.memory_id, lock=True)
        evidence = list(db.scalars(select(MemoryEvidence.message_id).where(MemoryEvidence.memory_id == memory.id)
            .limit(2)))
        literal_interpretations = {prior.content, f"사용자는 {target_text}을 싫어한다.", f"사용자는 {target_text}를 싫어한다."}
        if (memory.status != "active" or memory.kind != "preference" or evidence != [prior.id]
                or memory.supersedes_memory_id is not None or memory.metadata_
                or memory.content not in literal_interpretations):
            return False
        # Existing correction rechecks the complete target/evidence version, newest turn, source,
        # ownership, extraction audit and unique successor in one transaction; it preserves nullable confidence.
        data = MemoryCorrectionRequest(source_message_id=source.id,
            source_text_sha256=sha256(original_text.encode()).hexdigest(),
            target_version=_correction_version(db, memory), replacement_content=replacement, scope="long_term")
        correct_memory(db, principal.user_id, memory.id, data)
        return True


def _correction_target(db, user_id, memory_id, *, lock=False):
    statement = select(Memory).join(User).where(Memory.id == memory_id,
        Memory.user_id == user_id, Memory.deleted_at.is_(None), User.deleted_at.is_(None),
        owned_memory_evidence()).execution_options(populate_existing=True)
    if lock:
        statement = statement.with_for_update(of=Memory)
    memory = db.scalar(statement)
    if memory is None:
        raise MemoryNotFoundError
    return memory


def _correction_digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _memory_record_snapshot(memory):
    # Freeze the legacy content contract; permission columns have their own revision.
    keys = ("id", "user_id", "supersedes_memory_id", "content", "kind", "importance", "confidence",
            "status", "metadata", "created_at", "updated_at", "deleted_at")
    return _correction_digest({key: getattr(memory, key if key != "metadata" else "metadata_") for key in keys})


def _correction_version(db, memory):
    _check_evidence_read_budget(db, select(Memory).where(Memory.id == memory.id))
    rows = db.execute(select(MemoryEvidence.id, Message.id, Message.content)
        .join(Message, Message.id == MemoryEvidence.message_id)
        .where(MemoryEvidence.memory_id == memory.id).order_by(MemoryEvidence.id).limit(101)).all()
    if not rows or len(rows) > 100 or not automatic_memory_allowed(memory.content) or any(
            not automatic_memory_allowed(row.content) for row in rows):
        raise MemoryCorrectionConflict
    return _correction_digest(dict(record=_memory_record_snapshot(memory),
        evidence=[(str(row[0]), str(row[1]), sha256(row[2].encode()).hexdigest()) for row in rows]))


def preview_memory_correction(db: Session, user_id: UUID, memory_id: UUID):
    try:
        memory = _correction_target(db, user_id, memory_id)
        if memory.status != "active":
            raise MemoryCorrectionConflict
        return MemoryCorrectionTargetView(memory_id=memory.id, content=memory.content, kind=memory.kind,
            version=_correction_version(db, memory))
    except SQLAlchemyError as error:
        db.rollback()
        raise MemoryDatabaseError from error


def correct_memory(db: Session, user_id: UUID, memory_id: UUID, data: MemoryCorrectionRequest):
    """One explicit interpretation, protected by source/target locks and the active-account guard."""
    from memory_extractor import EXTRACTOR_VERSION
    from memory_reconciliation_service import require_automatic_memory_scope, MemorySourceScopeDeferred
    try:
        require_active_account_for_write(db, user_id)
        source = db.scalar(select(Message).join(Conversation).where(Message.id == data.source_message_id,
            Message.user_id == user_id, Message.role == "user", Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None)).with_for_update(of=Message).execution_options(populate_existing=True))
        if source is None:
            raise MemoryNotFoundError
        if (sha256(source.content.encode()).hexdigest() != data.source_text_sha256
                or not automatic_memory_allowed(source.content) or not automatic_memory_allowed(data.replacement_content)):
            raise MemoryCorrectionConflict
        from memory_schemas import TemporalMemoryCorrectionRequest
        if isinstance(data, TemporalMemoryCorrectionRequest):
            from memory_temporal import source_scope
            if source_scope(source.content) != 'contextual' or data.replacement_content != source.content:
                raise MemoryCorrectionConflict
        require_automatic_memory_scope(db, user_id, source.id)
        pending_context = None
        if isinstance(data, PendingMemoryCorrectionRequest):
            pending_context = _pending_resolution_context(db, user_id, source, data.resolution_request_id)
            if (pending_context is None or pending_context[0].id != data.pending_message_id
                    or pending_context[1]["binding"] != data.pending_binding
                    or pending_context[2].id != memory_id or pending_context[3] !=
                       literal_pending_resolution(source.content, subject_bound=True)
                    or pending_context[3][1:] != ("retracted", data.replacement_content)
                    or pending_context[1]["targets"][0]["memory_version"] != data.target_version):
                raise MemoryCorrectionConflict
        if isinstance(data, AssistantGroundedCorrectionRequest):
            ref = _validate_assistant_correction(db, user_id, source, data)
            if ref["memory_id"] != str(memory_id):
                raise MemoryCorrectionConflict
        chat_reason = None
        if data.chat_request_id is not None:
            bound_source = _chat_correction_source(db, user_id, data.chat_request_id)
            if bound_source.id != source.id:
                raise MemoryCorrectionConflict
            audit = db.scalar(select(MemoryExtraction).where(MemoryExtraction.message_id == source.id,
                MemoryExtraction.extractor_version == EXTRACTOR_VERSION).execution_options(populate_existing=True))
            if audit is None or audit.status != "completed" or audit.should_remember is not False or audit.memory_id is not None:
                raise MemoryCorrectionConflict
            chat_reason = audit.reason
        target = _correction_target(db, user_id, memory_id, lock=True)
        binding = _correction_digest(dict(user=str(user_id), target=str(memory_id), request=data.model_dump(mode="json", exclude_none=True)))
        successor = db.scalar(select(Memory).where(Memory.supersedes_memory_id == target.id,
            Memory.user_id == user_id, Memory.deleted_at.is_(None), owned_memory_evidence()))
        if successor is not None:
            if (target.status != "superseded" or successor.status != "active"
                    or successor.metadata_.get("explicit_correction_binding") != binding
                    or successor.metadata_.get("superseded_target_snapshot") != _memory_record_snapshot(target)
                    or (successor.content, successor.kind, successor.importance, successor.confidence)
                       != (data.replacement_content, target.kind, target.importance, target.confidence)
                    or list(db.scalars(select(MemoryEvidence.message_id).where(MemoryEvidence.memory_id == successor.id))) != [source.id]):
                raise MemoryCorrectionConflict
            return get_memory(db, successor.id)
        if data.chat_request_id is not None and chat_reason != CORRECTION_DEFERRED_REASON:
            raise MemoryCorrectionConflict
        if target.status != "active" or _correction_version(db, target) != data.target_version:
            raise MemoryCorrectionConflict
        if db.scalar(select(Message.id).where(Message.conversation_id == source.conversation_id,
                Message.role == "user", Message.id != source.id, Message.created_at >= source.created_at).limit(1)) is not None:
            raise MemoryCorrectionConflict
        extraction = db.scalar(select(MemoryExtraction).where(MemoryExtraction.message_id == source.id,
            MemoryExtraction.extractor_version == EXTRACTOR_VERSION).with_for_update())
        if extraction is not None and (extraction.status == "processing" or extraction.memory_id is not None):
            raise MemoryCorrectionConflict
        # Prevent a later scheduled extraction of the same explicit correction from creating a second interpretation.
        if extraction is None:
            extraction = MemoryExtraction(message_id=source.id, extractor_version=EXTRACTOR_VERSION, attempt_count=0)
            db.add(extraction)
        extraction.status = "completed"
        extraction.should_remember = False
        extraction.reason = "explicit_memory_correction"
        extraction.error_message = None
        extraction.lease_expires_at = None
        extraction.completed_at = datetime.now(timezone.utc)
        result = create_memory_in_transaction(db, MemoryCreate(user_id=user_id, content=data.replacement_content,
            kind=target.kind, importance=target.importance, confidence=target.confidence,
            evidence_message_ids=[pending_context[0].id, source.id] if pending_context else [source.id]), supersedes_memory_id=target.id)
        result.metadata_ = {"explicit_correction_binding": binding, "scope": data.scope}
        target.status = "superseded"
        db.flush()
        result.metadata_ = {**result.metadata_, "superseded_target_snapshot": _memory_record_snapshot(target)}
        db.flush()
        if pending_context:
            _record_pending_resolution(db, pending_context[0], pending_context[1], source,
                data.resolution_request_id, "retracted", target, result)
        saved = get_memory(db, result.id)
        db.commit()
        return saved
    except (MemoryCorrectionConflict, MemorySourceScopeDeferred):
        db.rollback()
        raise MemoryCorrectionConflict from None
    except (MemoryNotFoundError, MemoryEvidenceValidationError, AccountWriteRejected) as error:
        db.rollback()
        raise MemoryNotFoundError from error
    except SQLAlchemyError as error:
        db.rollback()
        raise MemoryDatabaseError from error
