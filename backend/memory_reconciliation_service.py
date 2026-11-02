"""기존 Memory 후보 검색과 조정 결과의 원자적 DB 반영을 담당합니다."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.exc import SQLAlchemyError

from database import SessionLocal
from account_write_guard import AccountWriteRejected
from memory_constraint import constraint_candidate_supported
from models.message import Message
from models.conversation import Conversation
from memory_reconciler import (RECONCILER_VERSION, preference_review_matches, value_review_matches,
    value_candidate_grounded)
from memory_schemas import (
    MemoryCreate,
    MemoryExtractionDecision,
    MemoryReconciliationDecision,
)
from memory_service import create_memory_in_transaction, _memory_record_snapshot, _value_source_structure, require_active_account_for_write
from memory_privacy import automatic_memory_allowed
from memory_ownership import owned_memory_evidence, pending_memory_correction_ids
from models.user import User
from models.memory import Memory, MemoryEvidence
from models.memory_extraction import MemoryExtraction


MAX_RECONCILIATION_CANDIDATES = 30


class MemoryReconciliationValidationError(Exception):
    """AI가 후보 밖 ID나 행동과 맞지 않는 ID를 반환했을 때 사용합니다."""


class MemoryReconciliationDatabaseError(Exception):
    """최종 조정 transaction 실패를 외부에 안전하게 전달합니다."""


class MemorySourceScopeDeferred(MemoryReconciliationValidationError):
    """An original-turn confirmation does not authorize a permanent interpretation."""


class MemoryCorrectionTargetUnconfirmed(MemoryReconciliationValidationError):
    """A model-selected ID is not a user's authorization to invalidate a memory."""


class MemoryRevisedSourceDeferred(MemoryCorrectionTargetUnconfirmed):
    """A corrected original report is historical, not authority for a new active interpretation."""


def _unrevised_targets(db,user_id,memories):
    from memory_temporal import memory_core_enabled, revised_source_pairs
    if not memory_core_enabled() or not memories:
        return memories
    from resource_budget import MAX_EVIDENCE_READ_ITEMS, ResourceBudgetExceeded
    rows=db.execute(select(MemoryEvidence.memory_id,MemoryEvidence.message_id)
        .where(MemoryEvidence.memory_id.in_([m.id for m in memories])).limit(MAX_EVIDENCE_READ_ITEMS+1)).all()
    if len(rows)>MAX_EVIDENCE_READ_ITEMS:
        raise ResourceBudgetExceeded()
    revised=revised_source_pairs(db,user_id,[sid for _,sid in rows])
    kinds={m.id:m.kind for m in memories}
    held={mid for mid,sid in rows if (sid,kinds[mid]) in revised}
    return [m for m in memories if m.id not in held]


class MemoryConstraintDeferred(MemoryReconciliationValidationError):
    """Constraint v1 only admits a complete explicit source and a new record."""


MEMORY_SCOPE_DEFERRED_REASON = "preference_original_turn_scope_deferred"


def require_automatic_memory_scope(db, user_id, message_id):
    from agent.preference_confirmation_service import held_for_confirmation
    pending = db.execute(select(Message.metadata_["memory_correction_pending"].as_string(),
            Message.metadata_["memory_correction_resolution_source"].as_string())
        .where(Message.id == message_id, Message.user_id == user_id, Message.role == "user"))
    pending = pending.one_or_none()
    if (pending is not None and any(value is not None for value in pending)) or held_for_confirmation(db, user_id, message_id):
        raise MemorySourceScopeDeferred


def require_reconciliation_candidate_ownership(user_id, candidates):
    """SDK 직전 준비된 후보만 새 세션에서 확인합니다. 통신에는 세션/잠금을 넘기지 않습니다."""
    if SessionLocal is None:
        raise MemoryReconciliationDatabaseError
    ids = {UUID(str(item["id"])) for item in candidates}
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
            raise MemoryReconciliationValidationError
        found = set(db.scalars(select(Memory.id).where(
            Memory.id.in_(ids), Memory.user_id == user_id, Memory.deleted_at.is_(None),
            Memory.id.not_in(pending_memory_correction_ids(db, user_id)),
            Memory.status == "active", owned_memory_evidence(),
        )).all())
        if found != ids:
            raise MemoryReconciliationValidationError
        from memory_use_policy_service import approved_view, MemoryUseDenied
        prepared = {UUID(item["id"]):item for item in candidates}
        for row in db.scalars(select(Memory).where(Memory.id.in_(ids),Memory.user_id==user_id)):
            if (approved_view(row,"PERSONALIZATION_MAINTENANCE") != row.content
                    or prepared[row.id].get("_use_policy_revision",row.use_policy_revision)!=row.use_policy_revision):
                raise MemoryUseDenied("memory_use_reconciliation_changed")
        from memory_temporal import memory_core_enabled
        if memory_core_enabled():
            rows=list(db.scalars(select(Memory).where(Memory.id.in_(ids),Memory.user_id==user_id)))
            if {m.id for m in _unrevised_targets(db,user_id,rows)} != ids:
                raise MemoryReconciliationValidationError


def find_reconciliation_candidates(
    user_id: UUID,
    candidate_kind: str,
) -> list[dict[str, Any]]:
    """같은 사용자의 active Memory를 동일 kind 우선으로 최대 30개 조회합니다."""

    if SessionLocal is None:
        raise MemoryReconciliationDatabaseError
    try:
        with SessionLocal() as db:
            # 독립적인 후보 조회도 비활성 사용자의 기억을 모델 context로 준비하지 않습니다.
            if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
                raise MemoryReconciliationValidationError
            held = pending_memory_correction_ids(db, user_id)
            from memory_use_policy_service import use_predicate
            memories = list(
                db.scalars(
                    select(Memory)
                    .where(
                        Memory.user_id == user_id,
                        Memory.deleted_at.is_(None),
                        Memory.status == "active",
                        use_predicate("PERSONALIZATION_MAINTENANCE"),
                        Memory.id.not_in(held),
                        owned_memory_evidence(),
                    )
                    .order_by(
                        case((Memory.kind == candidate_kind, 0), else_=1),
                        Memory.importance.desc().nullslast(),
                        Memory.updated_at.desc(),
                        Memory.id.desc(),
                    )
                    .limit(MAX_RECONCILIATION_CANDIDATES)
                ).all()
            )
            memories = _unrevised_targets(db,user_id,memories)
            return [
                {
                    "id": str(memory.id),
                    "content": memory.content,
                    "kind": memory.kind,
                    "importance": memory.importance,
                    "confidence": memory.confidence,
                    "_target_snapshot": _memory_record_snapshot(memory),
                    "_use_policy_revision": memory.use_policy_revision,
                }
                for memory in memories if automatic_memory_allowed(memory.content)
            ]
    except SQLAlchemyError as error:
        raise MemoryReconciliationDatabaseError from error


def validate_reconciliation_decision(
    decision: MemoryReconciliationDecision,
    candidates: list[dict[str, Any]],
) -> None:
    """AI가 실제 제공된 candidate ID만 행동 규칙에 맞게 선택했는지 확인합니다."""

    candidate_ids = {UUID(str(candidate["id"])) for candidate in candidates}
    if decision.action == "new":
        if decision.matched_memory_id is not None:
            raise MemoryReconciliationValidationError
        return
    if (
        decision.matched_memory_id is None
        or decision.matched_memory_id not in candidate_ids
    ):
        raise MemoryReconciliationValidationError


def apply_reconciliation(
    extraction_id: UUID,
    user_id: UUID,
    message_id: UUID,
    candidate: MemoryExtractionDecision,
    decision: MemoryReconciliationDecision,
    candidates: list[dict[str, Any]],
    expected_attempt_count: int,
    expected_source_content: str | None = None,
    preference_review: dict | None = None,
    value_review: dict | None = None,
) -> MemoryExtraction:
    """조정 행동과 extraction 감사를 하나의 짧은 transaction으로 확정합니다."""

    # 직접 service 호출도 private 후보/reason을 저장하지 못하도록 짧은 최종 gate를 둡니다.
    if not all(automatic_memory_allowed(value) for value in (candidate.content, candidate.reason, decision.reason)):
        raise MemoryReconciliationValidationError
    validate_reconciliation_decision(decision, candidates)
    if SessionLocal is None:
        raise MemoryReconciliationDatabaseError

    try:
        with SessionLocal() as db:
            # NEW뿐 아니라 REINFORCE/SUPERSEDE/evidence도 동일한 User-first 경계로 보호합니다.
            require_active_account_for_write(db, user_id)
            source_content = db.scalar(select(Message.content).join(Conversation).where(
                Message.id == message_id, Message.role == "user", Message.user_id == user_id,
                Conversation.user_id == user_id, Conversation.deleted_at.is_(None),
            ).with_for_update(of=Message))
            if source_content is None:
                raise MemoryReconciliationValidationError
            if expected_source_content is not None and source_content != expected_source_content:
                raise MemoryReconciliationValidationError
            from memory_grounding import experience_source_supported
            if not experience_source_supported(source_content,candidate):
                raise MemoryReconciliationValidationError('unsupported_experience_source')
            require_automatic_memory_scope(db, user_id, message_id)
            from memory_temporal import memory_core_enabled, revised_source_pairs
            if memory_core_enabled() and (message_id,candidate.kind) in revised_source_pairs(db,user_id,[message_id]):
                raise MemoryRevisedSourceDeferred
            if (not constraint_candidate_supported(source_content, candidate)
                    or (candidate.kind == "constraint" and decision.action != "new")):
                raise MemoryConstraintDeferred
            if candidate.kind == "preference" and not preference_review_matches(preference_review, source_content, candidate,
                    scope=dict(user_id=str(user_id), message_id=str(message_id), extraction_id=str(extraction_id),
                        attempt_count=expected_attempt_count)):
                raise MemorySourceScopeDeferred
            if candidate.kind == "value" and (not value_review_matches(value_review, source_content, candidate,
                    scope=dict(user_id=str(user_id), message_id=str(message_id), extraction_id=str(extraction_id),
                        attempt_count=expected_attempt_count))
                    or not value_candidate_grounded(source_content, candidate, value_review["proposal"])):
                raise MemorySourceScopeDeferred
            source_statement = candidate.kind == "value" and value_review.get("representation") == "source_statement"
            if source_statement and decision.action != "new":
                raise MemorySourceScopeDeferred
            # 후보가 평범해도 민감 원문을 Evidence에 연결하면 안 됩니다.
            # NEW/REINFORCE/SUPERSEDE 쓰기 전에 공통 원문 검사를 적용합니다.
            if not automatic_memory_allowed(source_content):
                raise MemoryReconciliationValidationError
            extraction = db.scalar(
                select(MemoryExtraction)
                .where(MemoryExtraction.id == extraction_id)
                .with_for_update()
            )
            if extraction is None:
                raise MemoryReconciliationDatabaseError
            if extraction.message_id != message_id:
                raise MemoryReconciliationValidationError
            # lease가 만료되어 새 worker가 시작됐다면 이전 worker의 결과를 반영하지 않습니다.
            if (
                extraction.status != "processing"
                or extraction.attempt_count != expected_attempt_count
            ):
                return extraction

            matched_memory = None
            from memory_temporal import memory_core_enabled, scoped_reinforcement
            if memory_core_enabled() and candidate.kind == 'preference' and decision.action == 'new':
                exact = list(db.scalars(select(Memory).where(Memory.user_id == user_id, Memory.status == 'active',
                    Memory.deleted_at.is_(None), Memory.id.not_in(pending_memory_correction_ids(db, user_id)),
                    Memory.kind == candidate.kind, Memory.content == candidate.content, owned_memory_evidence())
                    .order_by(Memory.id).limit(2).with_for_update()).all())
                exact = _unrevised_targets(db,user_id,exact)
                if len(exact) == 1 and exact[0].metadata_.get('scope') in (None, 'long_term'):
                    previous = list(db.scalars(select(Message).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
                        .where(MemoryEvidence.memory_id == exact[0].id).limit(101)).all())
                    if len(previous) <= 100 and scoped_reinforcement(source_content, candidate, exact[0], previous):
                        decision = decision.model_copy(update=dict(action='reinforce', matched_memory_id=exact[0].id,
                            reason='exact_owned_source_preference_reinforcement'))
                        candidates = [*candidates, dict(id=str(exact[0].id), _target_snapshot=_memory_record_snapshot(exact[0]))]
            if decision.matched_memory_id is not None:
                matched_memory = db.scalar(
                    select(Memory)
                    .where(
                        Memory.id == decision.matched_memory_id,
                        Memory.id.not_in(pending_memory_correction_ids(db, user_id)),
                        Memory.user_id == user_id,
                        Memory.deleted_at.is_(None),
                        Memory.status == "active",
                        owned_memory_evidence(),
                    )
                    .with_for_update()
                )
                if matched_memory is None:
                    raise MemoryReconciliationValidationError
                if not automatic_memory_allowed(matched_memory.content):
                    raise MemoryReconciliationValidationError
                if not _unrevised_targets(db,user_id,[matched_memory]):
                    raise MemoryRevisedSourceDeferred
                if memory_core_enabled() and decision.action == 'reinforce' and candidate.kind == 'preference':
                    prior = list(db.scalars(select(Message).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
                        .where(MemoryEvidence.memory_id == matched_memory.id).limit(101)).all())
                    if (len(prior) > 100 or matched_memory.metadata_.get('scope') not in (None, 'long_term')
                            or not scoped_reinforcement(source_content, candidate, matched_memory, prior)):
                        raise MemoryCorrectionTargetUnconfirmed
                if matched_memory.kind == "constraint":
                    raise MemoryConstraintDeferred
                if matched_memory.kind == "value" and matched_memory.metadata_.get("representation") == "source_statement":
                    raise MemoryCorrectionTargetUnconfirmed
                # 종류가 다른 선호/목표를 같은 기억의 추가 근거로 연결하지 않습니다.
                if (decision.action == "reinforce" and candidate.kind != matched_memory.kind
                        and {"preference", "value"}.intersection((candidate.kind, matched_memory.kind))):
                    raise MemoryReconciliationValidationError
                # Value v1은 정확히 같은 해석만 자동 보강합니다. 다른 표현/범위는 임의 결합하지 않습니다.
                if (decision.action == "reinforce" and candidate.kind == "value"
                        and candidate.content != matched_memory.content):
                    raise MemoryCorrectionTargetUnconfirmed

            if decision.action == "supersede":
                raise MemoryCorrectionTargetUnconfirmed
            if matched_memory is not None:
                original = next(item for item in candidates if UUID(str(item["id"])) == matched_memory.id)
                if original.get("_target_snapshot") != _memory_record_snapshot(matched_memory):
                    raise MemoryReconciliationValidationError
                from memory_use_policy_service import approved_view, MemoryUseDenied
                if (approved_view(matched_memory,"PERSONALIZATION_MAINTENANCE") != matched_memory.content
                        or original.get("_use_policy_revision",matched_memory.use_policy_revision) != matched_memory.use_policy_revision):
                    raise MemoryUseDenied("memory_use_reconciliation_changed")

            memory_data = MemoryCreate(
                user_id=user_id,
                content=candidate.content,
                kind=candidate.kind,
                importance=candidate.importance,
                confidence=candidate.confidence,
                evidence_message_ids=[message_id],
            )

            if decision.action == "new":
                result_memory = create_memory_in_transaction(db, memory_data)
                if candidate.kind == "constraint":
                    try:
                        from memory_constraint import budget_constraint_statement
                        structure = budget_constraint_statement(source_content)
                        if structure is not None:
                            result_memory.metadata_ = {**result_memory.metadata_, "constraint_structure": {
                                **structure, "source_message_id": str(message_id),
                                "validation": "EXACT_SOURCE_RULE_MATCH", "semantic_status": "UNVERIFIED"}}
                    except Exception:
                        pass  # 선택적 구조화 실패는 검증된 원문·Evidence 저장을 막지 않습니다.
                if source_statement:
                    result_memory.metadata_ = dict(result_memory.metadata_, representation="source_statement",
                        semantic_status="UNVERIFIED")
                    try:
                        structure = _value_source_structure(source_content, message_id)
                        if structure is not None:
                            result_memory.metadata_ = {**result_memory.metadata_, "value_structure": structure}
                    except Exception:
                        pass  # 선택적 구조화 실패는 기존 저장·검색 계약에 영향을 주지 않습니다.
            elif decision.action == "reinforce":
                # 같은 evidence는 UNIQUE constraint와 사전 조회로 이중 방어합니다.
                evidence_exists = db.scalar(
                    select(MemoryEvidence.id).where(
                        MemoryEvidence.memory_id == matched_memory.id,
                        MemoryEvidence.message_id == message_id,
                    )
                )
                if evidence_exists is None:
                    db.add(
                        MemoryEvidence(
                            memory_id=matched_memory.id,
                            message_id=message_id,
                        )
                    )
                matched_memory.updated_at = func.now()
                result_memory = matched_memory
            extraction.status = "completed"
            extraction.should_remember = True
            extraction.reason = candidate.reason
            extraction.memory_id = result_memory.id
            extraction.reconciliation_action = decision.action
            extraction.matched_memory_id = (
                matched_memory.id if matched_memory is not None else None
            )
            extraction.reconciliation_reason = decision.reason
            extraction.reconciler_version = RECONCILER_VERSION
            extraction.error_message = None
            extraction.lease_expires_at = None
            extraction.completed_at = func.now()
            db.flush()
            db.commit()
            db.refresh(extraction)
            return extraction
    except AccountWriteRejected as error:
        raise MemoryReconciliationValidationError from error
    except MemoryReconciliationValidationError:
        raise
    except SQLAlchemyError as error:
        raise MemoryReconciliationDatabaseError from error
