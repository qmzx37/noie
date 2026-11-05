"""활성 사용자와 대화 소유권을 적용한 일정 조회 서비스입니다."""

from uuid import UUID
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models.conversation import Conversation
from models.schedule import Schedule
from models.user import User


class ScheduleNotFoundError(Exception):
    """다른 사용자 일정도 존재하지 않는 일정과 동일하게 응답합니다."""


class ScheduleDatabaseError(Exception):
    """내부 DB 오류 정보를 응답에서 숨깁니다."""


def _visible_schedules(user_id: UUID, *, include_cancelled=False):
    """삭제된 사용자/대화의 일정은 기본 읽기 API에서 제외합니다."""
    return (
        select(Schedule).join(User, Schedule.user_id == User.id)
        .outerjoin(Conversation, Schedule.conversation_id == Conversation.id)
        .where(Schedule.user_id == user_id, User.deleted_at.is_(None),
               or_(Schedule.conversation_id.is_(None), and_(Conversation.user_id == user_id, Conversation.deleted_at.is_(None))))
        .where(True if include_cancelled else Schedule.status == "active")
    )


def get_schedule(db: Session, schedule_id: UUID, user_id: UUID, *, include_cancelled=False) -> Schedule:
    """요청한 사용자의 일정 한 개를 조회합니다."""
    try:
        item = db.scalar(_visible_schedules(user_id, include_cancelled=include_cancelled).where(Schedule.id == schedule_id))
        if item is None:
            raise ScheduleNotFoundError
        return item
    except SQLAlchemyError as error:
        raise ScheduleDatabaseError from error


def list_schedules(db: Session, user_id: UUID, limit: int, *, from_at=None, to_at=None, include_cancelled=False) -> list[Schedule]:
    """시작 시각과 UUID 순서로 일정 목록을 반환합니다."""
    try:
        if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
            raise ScheduleNotFoundError
        if not 1 <= limit <= 100:
            raise ValueError("Schedule limit must be between 1 and 100")
        if any(v is not None and (v.tzinfo is None or v.utcoffset() is None) for v in (from_at,to_at)):
            raise ValueError("Schedule range requires timezone offsets")
        if from_at is not None and to_at is not None and to_at <= from_at:
            raise ValueError("Schedule range must be increasing")
        statement = _visible_schedules(user_id, include_cancelled=include_cancelled)
        if from_at is not None:
            statement = statement.where(or_(Schedule.start_at >= from_at, Schedule.end_at > from_at))
        if to_at is not None:
            statement = statement.where(Schedule.start_at < to_at)
        return list(db.scalars(statement.order_by(Schedule.start_at, Schedule.id).limit(limit)).all())
    except SQLAlchemyError as error:
        raise ScheduleDatabaseError from error


def utc_time(value):
    """SQLite 조회 값만 UTC로 복원합니다. 입력 시각은 AwareDatetime으로 별도 검증합니다."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def find_schedule_conflicts(db, user_id, start_at, end_at, *, exclude_id=None, include_series=True):
    """반열린 구간을 비교합니다. 종료 미상 일정은 보고된 시작 순간만 비교합니다."""
    start_at = utc_time(start_at)
    if end_at is not None:
        end_at = utc_time(end_at)
        overlap = or_(and_(Schedule.end_at.is_(None), Schedule.start_at >= start_at, Schedule.start_at < end_at),
                      and_(Schedule.end_at.is_not(None), Schedule.start_at < end_at, Schedule.end_at > start_at))
    else:
        overlap = or_(and_(Schedule.end_at.is_(None), Schedule.start_at == start_at),
                      and_(Schedule.start_at <= start_at, Schedule.end_at > start_at))
    statement = _visible_schedules(user_id).where(overlap)
    if exclude_id is not None:
        statement = statement.where(Schedule.id != exclude_id)
    result=list(db.scalars(statement.order_by(Schedule.start_at, Schedule.id).limit(10)).all())
    if include_series:
        from agent.schedule_recurrence import recurrence_conflicts
        result.extend(recurrence_conflicts(db,user_id,start_at,end_at))
    return result
