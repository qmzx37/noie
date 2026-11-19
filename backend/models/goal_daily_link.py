"""Explicit approved associations, separate from source records and progress."""
from datetime import datetime
from uuid import UUID as UUIDValue, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from database import Base


class GoalDailyLink(Base):
    __tablename__ = 'goal_daily_links'
    __table_args__ = (
        UniqueConstraint('user_id','goal_id','daily_life_event_id','id',name='uq_gdl_owner_pair_id'),
        ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT', name='fk_gdl_owner'),
        ForeignKeyConstraint(['user_id', 'goal_id'], ['dream_goals.user_id', 'dream_goals.id'], ondelete='RESTRICT', name='fk_gdl_goal_owner'),
        ForeignKeyConstraint(['user_id', 'daily_life_event_id'], ['daily_life_events.user_id', 'daily_life_events.id'], ondelete='RESTRICT', name='fk_gdl_daily_owner'),
        ForeignKeyConstraint(['user_id', 'create_action_id'], ['agent_actions.user_id', 'agent_actions.id'], ondelete='RESTRICT', name='fk_gdl_create_owner'),
        ForeignKeyConstraint(['user_id', 'unlink_action_id'], ['agent_actions.user_id', 'agent_actions.id'], ondelete='RESTRICT', name='fk_gdl_unlink_owner'),
        UniqueConstraint('create_action_id', name='uq_gdl_create_action'),
        UniqueConstraint('unlink_action_id', name='uq_gdl_unlink_action'),
        CheckConstraint("basis = 'user_confirmed'", name='ck_gdl_basis'),
        CheckConstraint("snapshot_version = 'goal-daily-link-v1'", name='ck_gdl_snapshot_version'),
        CheckConstraint("approved_evidence_sha256 ~ '^[0-9a-f]{64}$'", name='ck_gdl_digest').ddl_if(dialect='postgresql'),
        CheckConstraint("length(approved_evidence_sha256) = 64 AND approved_evidence_sha256 NOT GLOB '*[^0-9a-f]*'",
                        name='ck_gdl_digest').ddl_if(dialect='sqlite'),
        CheckConstraint("(status = 'active' AND unlink_action_id IS NULL AND unlinked_at IS NULL) OR "
                        "(status = 'unlinked' AND unlink_action_id IS NOT NULL AND unlinked_at IS NOT NULL)", name='ck_gdl_lifecycle'),
        CheckConstraint('unlink_action_id IS NULL OR unlink_action_id <> create_action_id', name='ck_gdl_distinct_actions'),
        Index('uq_gdl_active_pair', 'user_id', 'goal_id', 'daily_life_event_id', unique=True,
              postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )
    id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text('gen_random_uuid()'))
    user_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), nullable=False)
    goal_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), nullable=False)
    daily_life_event_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), nullable=False)
    create_action_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True), nullable=False)
    unlink_action_id: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    basis: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    snapshot_version: Mapped[str] = mapped_column(String(32), nullable=False)
    approved_evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))
    unlinked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
