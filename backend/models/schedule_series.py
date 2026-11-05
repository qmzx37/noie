"""Recurring schedules remain separate from single schedules and Today Me routines."""
import uuid
from datetime import datetime
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from database import Base
from models.common import TimestampMixin


class ScheduleSeries(TimestampMixin, Base):
    __tablename__ = 'schedule_series'
    __table_args__ = (CheckConstraint('revision >= 1', name='ck_schedule_series_revision'),
                     CheckConstraint("status IN ('active','cancelled')", name='ck_schedule_series_status'),
                     UniqueConstraint('agent_action_id', name='uq_schedule_series_action'),
                     Index('ix_schedule_series_user_status', 'user_id', 'status'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text('gen_random_uuid()'))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('conversations.id', ondelete='RESTRICT'))
    message_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('messages.id', ondelete='RESTRICT'))
    agent_action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('agent_actions.id', ondelete='RESTRICT'), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default='active')
    conflict_checked_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ScheduleSegment(TimestampMixin, Base):
    """Append-only range overlay. Latest revision wins; cancellation is a tombstone."""
    __tablename__ = 'schedule_segments'
    __table_args__ = (UniqueConstraint('series_id','revision',name='uq_schedule_segments_revision'),
                     CheckConstraint('first_index >= 1 AND revision >= 1', name='ck_schedule_segments_range'),
                     CheckConstraint('(cancelled AND spec IS NULL) OR (NOT cancelled AND spec IS NOT NULL)', name='ck_schedule_segments_spec'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text('gen_random_uuid()'))
    series_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('schedule_series.id', ondelete='RESTRICT'), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('agent_actions.id', ondelete='RESTRICT'), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    first_index: Mapped[int] = mapped_column(Integer, nullable=False)
    cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    spec: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))


class ScheduleException(TimestampMixin, Base):
    __tablename__ = 'schedule_exceptions'
    __table_args__ = (UniqueConstraint('series_id','occurrence_index',name='uq_schedule_exceptions_occurrence'),
                     CheckConstraint('occurrence_index >= 1 AND revision >= 1', name='ck_schedule_exceptions_revision'),
                     CheckConstraint('(cancelled AND replacement IS NULL) OR (NOT cancelled AND replacement IS NOT NULL)', name='ck_schedule_exceptions_value'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text('gen_random_uuid()'))
    series_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('schedule_series.id', ondelete='RESTRICT'), nullable=False)
    occurrence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    original_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    replacement: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    agent_action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('agent_actions.id', ondelete='RESTRICT'), nullable=False)


class ScheduleSeriesMutation(TimestampMixin, Base):
    __tablename__ = 'schedule_series_mutations'
    __table_args__ = (UniqueConstraint('agent_action_id', name='uq_schedule_series_mutations_action'),
                     CheckConstraint("scope IN ('CREATE','THIS_OCCURRENCE','THIS_AND_FOLLOWING','ENTIRE_SERIES')", name='ck_schedule_series_mutations_scope'))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text('gen_random_uuid()'))
    series_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('schedule_series.id', ondelete='RESTRICT'), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('agent_actions.id', ondelete='RESTRICT'), nullable=False)
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    occurrence_index: Mapped[int | None] = mapped_column(Integer)
    arguments_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    before: Mapped[dict] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict] = mapped_column(JSONB, nullable=False)
