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
    event._creator_action=action
    return True


def _current_projection(db, event, revision, actor):
    from agent.daily_revision_service import projection, sources
    view = projection(db, event, revision, actor)
    # Revision projections already validate their source grants. Unrevised rows
    # must enforce the same existing maintenance-use boundary on current reads.
    if revision is None:
        sources(db, event.user_id, [], new_ids=(event.message_id,))
    return view


def get_daily_life_event(db: Session, event_id: UUID, user_id: UUID) -> DailyLifeEvent:
    try:
        with db.no_autoflush:
            if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
                raise DailyLifeEventNotFoundError
            from agent.daily_revision_service import select_projection,unpack,projection,DailyRevisionError
            values = db.execute(select_projection().where(
                DailyLifeEvent.id == event_id, DailyLifeEvent.user_id == user_id,
            )).mappings().first()
            if values is None:
                raise DailyLifeEventNotFoundError
            event,revision,actor = unpack(values)
            if not _readable_record(db, event, user_id):
                raise DailyLifeEventNotFoundError
            try:return _current_projection(db,event,revision,actor)
            except (ValueError,TypeError,KeyError):raise DailyLifeEventNotFoundError from None
    except DailyLifeEventNotFoundError: raise
    except SQLAlchemyError as error: raise DailyLifeEventDatabaseError from error


def list_daily_life_events(db: Session, user_id: UUID, limit: int) -> list[DailyLifeEvent]:
    try:
        with db.no_autoflush:
            if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
                raise DailyLifeEventNotFoundError
            from agent.daily_revision_service import select_projection,unpack,projection
            values = db.execute(select_projection().where(DailyLifeEvent.user_id == user_id)
                .order_by(DailyLifeEvent.created_at.desc(), DailyLifeEvent.id.desc()).limit(limit)).mappings().all()
            events = [unpack(row) for row in values]
            # Keep the bounded candidate window; never repair or expand it to expose rejected rows.
            result=[]
            for event,revision,actor in events:
                if _readable_record(db,event,user_id):
                    try:result.append(_current_projection(db,event,revision,actor))
                    except (ValueError,TypeError,KeyError):pass
            return result
    except DailyLifeEventNotFoundError: raise
    except SQLAlchemyError as error: raise DailyLifeEventDatabaseError from error
