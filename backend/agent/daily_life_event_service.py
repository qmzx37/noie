"""사용자 소유권을 적용한 Daily Life Event 조회 서비스입니다."""
from uuid import UUID
from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from agent.declared_record_binding import validate_declared_record
from models.agent_action import AgentAction
from models.daily_life_event import DailyLifeEvent
from models.user import User


class DailyLifeEventNotFoundError(Exception): pass
class DailyLifeEventDatabaseError(Exception): pass


def _snapshot_select(model):
    # Column mappings bypass identity-map caches without refreshing away pending edits.
    return select(*(getattr(model, field.key).label(field.key) for field in inspect(model).column_attrs))


def _readable_record(db: Session, event: DailyLifeEvent, user_id: UUID) -> bool:
    values = db.execute(_snapshot_select(AgentAction).where(
        AgentAction.id == event.agent_action_id, AgentAction.user_id == user_id,
    )).mappings().first()
    if values is None:
        return False
    action = AgentAction(**dict(values))
    if action.tool_name != 'record_daily_trace':
        return False
    try:
        # A domain commit can precede Action finalize; reading is not a completed-receipt claim.
        validate_declared_record(db, action, item=event)
    except (ValueError, TypeError):
        return False
    return True


def get_daily_life_event(db: Session, event_id: UUID, user_id: UUID) -> DailyLifeEvent:
    try:
        with db.no_autoflush:
            if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
                raise DailyLifeEventNotFoundError
            values = db.execute(_snapshot_select(DailyLifeEvent).where(
                DailyLifeEvent.id == event_id, DailyLifeEvent.user_id == user_id,
            )).mappings().first()
            if values is None:
                raise DailyLifeEventNotFoundError
            event = DailyLifeEvent(**dict(values))
            if not _readable_record(db, event, user_id):
                raise DailyLifeEventNotFoundError
            return event
    except DailyLifeEventNotFoundError: raise
    except SQLAlchemyError as error: raise DailyLifeEventDatabaseError from error


def list_daily_life_events(db: Session, user_id: UUID, limit: int) -> list[DailyLifeEvent]:
    try:
        with db.no_autoflush:
            if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
                raise DailyLifeEventNotFoundError
            values = db.execute(_snapshot_select(DailyLifeEvent).where(DailyLifeEvent.user_id == user_id)
                .order_by(DailyLifeEvent.created_at.desc(), DailyLifeEvent.id.desc()).limit(limit)).mappings().all()
            events = [DailyLifeEvent(**dict(row)) for row in values]
            # Keep the bounded candidate window; never repair or expand it to expose rejected rows.
            return [event for event in events if _readable_record(db, event, user_id)]
    except DailyLifeEventNotFoundError: raise
    except SQLAlchemyError as error: raise DailyLifeEventDatabaseError from error
