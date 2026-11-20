"""GP24 전용 앱 경계. 기존 승인·실행기는 그대로 사용합니다."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

import database
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal
from models import DreamGoal, DailyLifeEvent
from agent import goal_progress_card_service as cards, goal_progress_service as progress
from agent.goal_progress_card_schemas import CardReview
from agent.goal_progress_schemas import Contract, ProgressDefinition
from agent.action_service import ActionConflictError, ActionConfirmationError, ActionDatabaseError
from agent.executor_service import ExecutorBusyError, ExecutorConflictError, ExecutorDatabaseError
from agent.schedule_evidence_snapshot import readonly_session

router = APIRouter(prefix='/agent/goal-progress', tags=['goal-progress-cards'])


def principal_only(principal: AuthPrincipal | None = Depends(require_core_principal)):
    # 개발 AUTH OFF도 이 쓰기 경계를 익명 UUID 경로로 바꾸지 않습니다.
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, 'Authentication required')
    return principal


def card_factory():
    if database.SessionLocal is None:
        raise HTTPException(503, 'Progress storage unavailable')
    return database.SessionLocal


class Draft(Contract):
    request_id: UUID
    goal_id: UUID
    daily_id: UUID
    effects: list[dict] = Field(default_factory=list, max_length=32)
    definition: ProgressDefinition | None = None
    completion_choice: Literal['keep_completed', 'reopen_to_in_progress'] | None = None
    unlink_link_id: UUID | None = None


class CardCommand(Contract):
    card_digest: str = Field(pattern='^[a-f0-9]{64}$')


class Confirmation(CardCommand):
    confirmation_digest: str = Field(pattern='^[a-f0-9]{64}$')


def public_result(value):
    # 내부 오류/Tool 원문을 앱에 노출하지 않고 서버의 redaction 결과를 그대로 교체합니다.
    result = dict(value)
    result['steps'] = [{k: row[k] for k in ('action_id', 'tool', 'status', 'attempt_count')}
                       for row in value.get('steps', [])]
    return result


def call(fn, *args, **kwargs):
    try:
        result = fn(*args, **kwargs)
        return public_result(result) if isinstance(result, dict) and 'steps' in result else result
    except HTTPException:
        raise
    except (ActionConflictError, ActionConfirmationError, ExecutorBusyError, ExecutorConflictError):
        raise HTTPException(409, 'card_request_rejected') from None
    except ValueError as error:
        code = str(error)
        if code in ('evidence_unavailable', 'owner_unavailable', 'card_unavailable'):
            raise HTTPException(404, 'Progress resource unavailable') from None
        if code == 'source_restricted':
            raise HTTPException(403, 'Progress source restricted') from None
        safe = code if code in ('completion_choice_required', 'completion_choice_mismatch',
            'reconfirm_required', 'card_display_changed', 'card_request_changed',
            'card_confirmation_changed', 'card_busy', 'both_card_approvals_required') else 'card_request_rejected'
        raise HTTPException(409, safe) from None
    except (SQLAlchemyError, RuntimeError, ActionDatabaseError, ExecutorDatabaseError):
        # 저장 효과가 이미 발생했을 수 있으므로 rollback/success를 추측하지 않습니다.
        raise HTTPException(503, 'Progress result unverified; check saved result') from None


@router.get('/targets')
def targets(principal=Depends(principal_only), factory=Depends(card_factory)):
    def read():
        owner = progress.require_principal(principal)
        result = {'goals': [], 'dailies': []}
        with progress.internal(principal), readonly_session(factory) as db:
            for model, key, title in ((DreamGoal, 'goals', 'statement'), (DailyLifeEvent, 'dailies', 'summary')):
                query = select(model.id).where(model.user_id == owner).order_by(model.created_at.desc(), model.id).limit(50)
                for ident in db.scalars(query):
                    try:
                        row, _, _ = (progress._goal(db, owner, ident) if model is DreamGoal
                                     else progress._record(db, owner, model, ident))
                    except progress.GoalProgressError:
                        continue  # 제한·비정상 근거의 ID/표시 내용을 후보 목록에 노출하지 않습니다.
                    result[key].append({'id': str(row.id), 'label': getattr(row, title)})
        return result
    return call(read)


@router.get('/goals/{goal_id}')
def goal_view(goal_id: UUID, principal=Depends(principal_only), factory=Depends(card_factory)):
    def read():
        with progress.internal(principal), readonly_session(factory) as db:
            progress._goal(db, principal.user_id, goal_id)
            _, spec, _ = progress._stream(db, principal.user_id, goal_id)
            definition = None if spec is None else dict(target_quantity=format(spec.target_quantity, '.3f'),
                unit=spec.unit, period_start=spec.period_start.isoformat(), period_end=spec.period_end.isoformat(),
                timezone=spec.timezone)
        return dict(current=progress.get_goal_progress(factory, principal, goal_id), definition=definition)
    return call(read)


@router.post('/preview')
def preview(data: Draft, principal=Depends(principal_only), factory=Depends(card_factory)):
    def read():
        if data.unlink_link_id is not None:
            cards.require(not data.effects and data.definition is None, 'invalid_unlink_card')
            review = cards.preview_unlink_card(factory, principal, data.request_id, data.goal_id,
                data.unlink_link_id, completion_choice=data.completion_choice)
            cards.require(review.daily_id == data.daily_id, 'card_daily_changed')
        else:
            review = cards.preview_card(factory, principal, data.request_id, data.goal_id, data.daily_id,
                data.effects, definition=None if data.definition is None else data.definition.model_dump(mode='json'),
                completion_choice=data.completion_choice)
        context = goal_view(data.goal_id, principal, factory)
        return dict(review=review.model_dump(mode='json'), current=context['current'], definition=context['definition'])
    return call(read)


@router.post('/cards')
def prepare(data: CardReview, principal=Depends(principal_only), factory=Depends(card_factory)):
    return call(cards.prepare_card, factory, principal, data)


@router.get('/cards/{request_id}')
def get_card(request_id: UUID, principal=Depends(principal_only), factory=Depends(card_factory)):
    return call(cards.get_card, factory, principal, request_id)


@router.post('/cards/{request_id}/confirm-execute')
def confirm_execute(request_id: UUID, data: Confirmation, principal=Depends(principal_only), factory=Depends(card_factory)):
    # 이 명시적 사용자 요청만 기존 두 승인 경로를 호출합니다. GET/prepare는 승인하지 않습니다.
    call(cards.confirm_card, factory, principal, request_id, data.card_digest, data.confirmation_digest)
    return call(cards.execute_card, factory, principal, request_id, data.card_digest)


@router.post('/cards/{request_id}/retry')
def retry(request_id: UUID, data: CardCommand, principal=Depends(principal_only), factory=Depends(card_factory)):
    # 재승인/새 request 생성 없이 기존 guard·Receipt 검증에 맡기는 명시적 재시도입니다.
    return call(cards.execute_card, factory, principal, request_id, data.card_digest)


@router.post('/cards/{request_id}/cancel')
def cancel(request_id: UUID, data: CardCommand, principal=Depends(principal_only), factory=Depends(card_factory)):
    return call(cards.cancel_card, factory, principal, request_id, data.card_digest)
