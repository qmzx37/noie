"""Agent action의 lease, retry, fencing을 담당하는 공통 실행 계층입니다."""

from __future__ import annotations

import os
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from agent.executor_registry import ExecutorContext, ExecutorResult, get_executor
from database import SessionLocal
from chat_request_lifecycle import guard_action, ChatLeaseLost
from account_write_guard import lock_account_for_write, require_active_account_for_write
from models.agent_action import AgentAction


PROCESSING_TIMEOUT_SECONDS = max(
    1, int(os.getenv("NOIE_AGENT_ACTION_PROCESSING_TIMEOUT_SECONDS", "300"))
)
MAX_ATTEMPTS = max(1, int(os.getenv("NOIE_AGENT_ACTION_MAX_ATTEMPTS", "3")))
MAX_RESULT_BYTES = 16_384
SENSITIVE_RESULT_MARKERS = (
    "authorization",
    "database_url",
    "openai_api_key",
    "api_key",
    "password",
    "secret",
)


class ExecutorNotFoundError(Exception):
    """요청한 사용자 소유의 action이 없을 때 사용합니다."""


class ExecutorConflictError(Exception):
    """현재 상태에서 실행하거나 재시도할 수 없을 때 사용합니다."""


class ExecutorBusyError(Exception):
    """다른 worker가 유효한 lease로 처리 중일 때 사용합니다."""


class ExecutorDatabaseError(Exception):
    """내부 DB 오류를 API 응답에 직접 노출하지 않기 위한 예외입니다."""


@dataclass(frozen=True)
class Lease:
    action_id: UUID
    user_id: UUID
    tool_name: str | None
    attempt_count: int
    chat_lease: object | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class ExecutionOutcome:
    action: AgentAction
    executor_called: bool
    fenced: bool = False


def can_retry(action: AgentAction) -> bool:
    """실패 또는 만료 processing action이 시도 한도 안인지 계산합니다."""

    now = datetime.now(timezone.utc)
    stale = (
        action.status == "processing"
        and action.lease_expires_at is not None
        and action.lease_expires_at <= now
    )
    return (action.status == "failed" or stale) and action.attempt_count < MAX_ATTEMPTS


def _validate_result_for_storage(result: ExecutorResult) -> ExecutorResult:
    """JSONB 저장 가능 여부와 민감정보 포함 가능성을 보수적으로 검사합니다."""

    serialized = json.dumps(result.model_dump(mode="json"), ensure_ascii=False)
    lowered = serialized.lower()
    if len(serialized.encode("utf-8")) > MAX_RESULT_BYTES:
        raise ValueError("executor result is too large")
    if any(marker in lowered for marker in SENSITIVE_RESULT_MARKERS):
        raise ValueError("executor result contains sensitive data")
    return result


def _acquire_lease(action_id: UUID, user_id: UUID, *, _chat_capability=None, _chat_lease=None, _daily_principal=None) -> tuple[AgentAction, Lease | None]:
    """짧은 row lock transaction에서 한 worker만 실행 lease를 획득합니다."""

    if SessionLocal is None:
        raise ExecutorDatabaseError

    try:
        with SessionLocal() as db:
            # lease를 얻기 전에 원래 계정을 보호하며, 외부 executor 호출 전 commit으로 해제합니다.
            require_active_account_for_write(db, user_id)
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,user_id)
            status = db.scalar(select(AgentAction.status).where(AgentAction.action_id == action_id, AgentAction.user_id == user_id))
            guard_action(db, action_id, user_id, _chat_lease, write=status != "completed")
            from agent.object_action_admission import owned_object_action_context
            action = db.scalar(
                select(AgentAction)
                .where(AgentAction.action_id == action_id, AgentAction.user_id == user_id,
                       owned_object_action_context())
                .with_for_update()
            )
            if action is None:
                raise ExecutorNotFoundError
            if action.tool_name=='revise_daily_life_event':
                from agent import daily_revision_service as revisions
                try:
                    revisions.require_principal(_daily_principal,user_id)
                    committed=False
                    if action.status in ('failed','processing'):
                        committed=db.scalar(select(revisions.Revision.id).where(revisions.Revision.agent_action_id==action.id)) is not None
                    revisions.action_binding(action,fresh=action.status!='completed' and not committed)
                except (ValueError,TypeError,KeyError):raise ExecutorConflictError('daily_revision_review_required') from None

            if action.tool_name == 'record_daily_trace':
                if action.requires_confirmation and (_daily_principal is None or _daily_principal.user_id != user_id):
                    raise ExecutorConflictError('authenticated_daily_execution_required')
                from agent.daily_write_admission import validate_registration_identity
                try:
                    validate_registration_identity(action)
                except (ValueError, TypeError, KeyError):
                    raise ExecutorConflictError('daily_registration_review_required') from None
            from memory_use_policy_service import SIDECAR_KEY, validate_sidecar
            if action.metadata_.get(SIDECAR_KEY) is not None:
                from memory_use_policy_service import MemoryUseDenied
                try:validate_sidecar(db, user_id, action.metadata_[SIDECAR_KEY])
                except MemoryUseDenied:
                    if isinstance(action.metadata_[SIDECAR_KEY],dict) and 'daily' in action.metadata_[SIDECAR_KEY]:
                        raise ExecutorConflictError('daily_derived_result_stale') from None
                    raise

            from agent.recommendation_service import CHAT_DELIVERY_CAPABILITY, require_public_chat_action
            if _chat_capability is not CHAT_DELIVERY_CAPABILITY:
                try:
                    require_public_chat_action(db, action,_use_checked=action.metadata_.get(SIDECAR_KEY) is not None)
                except ValueError:
                    raise ExecutorNotFoundError from None

            from agent.object_action_admission import validate_execution
            from fastapi import HTTPException
            try:
                validate_execution(db, action)
            except (ValueError, HTTPException):
                raise ExecutorConflictError('Object approval/source unavailable') from None
            now = datetime.now(timezone.utc)
            from agent import goal_progress_service as progress
            if progress.is_progress(action):
                try: progress.validate_operation(db,action)
                except (ValueError,TypeError,KeyError): raise ExecutorConflictError('goal_progress_binding_invalid') from None
            from agent.goal_daily_link_service import is_link_operation, validate_operation, validate_history
            if is_link_operation(action):
                try:
                    validate_operation(db, action)
                except (ValueError, TypeError, KeyError):
                    raise ExecutorConflictError('goal_daily_binding_invalid') from None
            from agent.goal_progress_card_service import guard_execution
            try: guard_execution(db,action)
            except (ValueError,TypeError,KeyError): raise ExecutorConflictError('goal_progress_card_invalid') from None
            if action.status == "completed":
                from agent.declared_record_binding import is_declared_record, validate_declared_record
                if progress.is_progress(action):
                    try:
                        if progress.validate_history(db,action) is None: raise ValueError('missing_progress_history')
                    except (ValueError,TypeError,KeyError): raise ExecutorConflictError('completed_progress_binding_invalid') from None
                elif is_link_operation(action):
                    try:
                        validate_history(db, action)
                    except (ValueError, TypeError, KeyError):
                        raise ExecutorConflictError('completed_goal_daily_binding_invalid') from None
                elif action.tool_name=='revise_daily_life_event':
                    try:revisions.receipt(db,action)
                    except (ValueError,TypeError,KeyError):raise ExecutorConflictError('daily_revision_receipt_invalid') from None
                elif is_declared_record(action):
                    try:
                        validate_declared_record(db, action, completed=True)
                    except (ValueError, TypeError):
                        raise ExecutorConflictError('completed_declared_binding_invalid') from None
                if action.tool_name == 'record_relationship_event' or action.action_type == 'relationship':
                    from agent.relationship_action_binding import validate_completed_relationship
                    try:
                        validate_completed_relationship(db, action)
                    except (ValueError, TypeError):
                        raise ExecutorConflictError('completed_relationship_binding_invalid') from None
                from agent.state_record_binding import is_state_record, validate_state_record
                if is_state_record(action):
                    try:
                        validate_state_record(db, action, completed=True)
                    except (ValueError, TypeError):
                        raise ExecutorConflictError("completed_state_binding_invalid") from None
                return action, None
            if action.status == "processing":
                if action.lease_expires_at is not None and action.lease_expires_at > now:
                    raise ExecutorBusyError("action이 다른 worker에서 처리 중입니다.")
            elif action.status not in {"ready", "failed"}:
                raise ExecutorConflictError("현재 action 상태에서는 실행할 수 없습니다.")

            if action.requires_confirmation and action.confirmation_status != "confirmed":
                raise ExecutorConflictError("사용자 승인이 완료되지 않았습니다.")
            if action.attempt_count >= MAX_ATTEMPTS:
                if action.status == "processing":
                    action.status = "failed"
                    action.lease_expires_at = None
                    action.error_message = "executor_retry_limit_reached"
                    guard_action(db, action_id, user_id, _chat_lease)
                    guard_schedule_chat(db,user_id)
                    db.commit()
                raise ExecutorConflictError("최대 실행 시도 횟수를 초과했습니다.")

            action.status = "processing"
            action.attempt_count += 1
            action.processing_started_at = now
            action.lease_expires_at = now + timedelta(seconds=PROCESSING_TIMEOUT_SECONDS)
            action.result = None
            action.error_message = None
            action.completed_at = None
            attempt_count = action.attempt_count
            guard_action(db, action_id, user_id, _chat_lease)
            guard_schedule_chat(db,user_id)
            db.commit()
            db.refresh(action)
            return action, Lease(action.action_id, action.user_id, action.tool_name, attempt_count, _chat_lease)
    except (ExecutorNotFoundError, ExecutorConflictError, ExecutorBusyError):
        raise
    except SQLAlchemyError as error:
        raise ExecutorDatabaseError from error


def _finish_success(lease: Lease, result: ExecutorResult) -> tuple[AgentAction, bool]:
    """현재 attempt 소유자만 성공 결과를 반영합니다."""

    if SessionLocal is None:
        raise ExecutorDatabaseError
    try:
        with SessionLocal() as db:
            # inactive 상태도 User-first 잠금 안에서 최소 실패 상태만 기록할 수 있습니다.
            active = lock_account_for_write(db, lease.user_id)
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,lease.user_id)
            if not active and lease.chat_lease is not None:
                raise ChatLeaseLost("chat_owner_unavailable")
            guard_action(db, lease.action_id, lease.user_id, lease.chat_lease)
            action = db.scalar(
                select(AgentAction).where(
                    AgentAction.action_id == lease.action_id, AgentAction.user_id == lease.user_id,
                ).with_for_update()
            )
            if action is None:
                raise ExecutorDatabaseError
            if not active:
                return _cancel_inactive_attempt(db, action, lease), True
            if action.status != "processing" or action.attempt_count != lease.attempt_count:
                return action, True
            action.status = "completed"
            action.result = result.model_dump(mode="json")
            action.error_message = None
            action.lease_expires_at = None
            action.completed_at = datetime.now(timezone.utc)
            guard_action(db, lease.action_id, lease.user_id, lease.chat_lease)
            guard_schedule_chat(db,lease.user_id)
            db.commit()
            db.refresh(action)
            return action, False
    except SQLAlchemyError as error:
        raise ExecutorDatabaseError from error


def _finish_failure(lease: Lease, error: Exception) -> tuple[AgentAction, bool]:
    """예외 원문 대신 안전한 종류만 저장하고 현재 attempt만 실패 처리합니다."""

    if SessionLocal is None:
        raise ExecutorDatabaseError
    try:
        with SessionLocal() as db:
            # 실패 처리에서도 다른 계정으로 재연결하거나 결과 payload를 복구하지 않습니다.
            active = lock_account_for_write(db, lease.user_id)
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,lease.user_id)
            if not active and lease.chat_lease is not None:
                raise ChatLeaseLost("chat_owner_unavailable")
            guard_action(db, lease.action_id, lease.user_id, lease.chat_lease)
            action = db.scalar(
                select(AgentAction).where(
                    AgentAction.action_id == lease.action_id, AgentAction.user_id == lease.user_id,
                ).with_for_update()
            )
            if action is None:
                raise ExecutorDatabaseError
            if not active:
                return _cancel_inactive_attempt(db, action, lease), True
            if action.status != "processing" or action.attempt_count != lease.attempt_count:
                return action, True
            action.status = "failed"
            action.result = None
            action.error_message = f"executor_failed:{type(error).__name__}"
            action.lease_expires_at = None
            action.completed_at = None
            guard_action(db, lease.action_id, lease.user_id, lease.chat_lease)
            guard_schedule_chat(db,lease.user_id)
            db.commit()
            db.refresh(action)
            return action, False
    except SQLAlchemyError as database_error:
        raise ExecutorDatabaseError from database_error


def _cancel_inactive_attempt(db, action: AgentAction, lease: Lease) -> AgentAction:
    """현재 attempt의 상태만 취소합니다. 새 행이나 개인정보를 추가하지 않습니다."""
    if action.status == "processing" and action.attempt_count == lease.attempt_count:
        action.status = "failed"
        action.result = None
        action.error_message = "account_inactive"
        action.lease_expires_at = None
        action.completed_at = None
        db.commit()
        db.refresh(action)
    # 호출자에게 기존 payload를 돌려주지 않는 표식이며 DB에는 저장하지 않습니다.
    action._account_write_rejected = True
    return action


def execute_action(action_id: UUID, user_id: UUID, *, _chat_capability=None, _chat_lease=None, _daily_principal=None) -> ExecutionOutcome:
    """lease 밖에서 executor를 호출하고 결과를 fencing과 함께 반영합니다."""

    if _daily_principal is not None:
        action,lease=_acquire_lease(action_id,user_id,_chat_capability=_chat_capability,_chat_lease=_chat_lease,_daily_principal=_daily_principal)
    else:
        action, lease = (_acquire_lease(action_id, user_id) if _chat_capability is None and _chat_lease is None else
            _acquire_lease(action_id, user_id, _chat_capability=_chat_capability, _chat_lease=_chat_lease))
    if lease is None:
        return ExecutionOutcome(action=action, executor_called=False)

    executor = get_executor(lease.tool_name)
    if executor is None:
        action, fenced = _finish_failure(lease, NotImplementedError())
        # 미등록 도구의 실패 경로에서도 삭제된 계정의 기존 arguments/result를 반환하지 않습니다.
        if getattr(action, "_account_write_rejected", False):
            raise ExecutorNotFoundError
        return ExecutionOutcome(action=action, executor_called=False, fenced=fenced)

    context = ExecutorContext(
        action_id=str(lease.action_id),
        user_id=str(lease.user_id),
        tool_name=lease.tool_name or "",
        attempt_count=lease.attempt_count,
        chat_lease=lease.chat_lease,
    )
    try:
        result = executor(context)
        if not isinstance(result, ExecutorResult):
            result = ExecutorResult.model_validate(result)
        result = _validate_result_for_storage(result)
        action, fenced = _finish_success(lease, result)
        if getattr(action, "_account_write_rejected", False):
            raise ExecutorNotFoundError
        return ExecutionOutcome(action=action, executor_called=True, fenced=fenced)
    except Exception as error:
        action, fenced = _finish_failure(lease, error)
        if getattr(action, "_account_write_rejected", False):
            raise ExecutorNotFoundError from error
        return ExecutionOutcome(action=action, executor_called=True, fenced=fenced)
