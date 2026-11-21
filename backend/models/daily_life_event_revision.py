"""Append-only Daily corrections/withdrawals; creator records remain immutable."""
import uuid
from datetime import datetime
from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKeyConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from database import Base

class DailyLifeEventRevision(Base):
    __tablename__='daily_life_event_revisions'
    __table_args__=(
        ForeignKeyConstraint(['user_id'],['users.id'],ondelete='RESTRICT',name='fk_dlr_owner'),
        ForeignKeyConstraint(['user_id','daily_life_event_id'],['daily_life_events.user_id','daily_life_events.id'],ondelete='RESTRICT',name='fk_dlr_daily'),
        ForeignKeyConstraint(['user_id','agent_action_id'],['agent_actions.user_id','agent_actions.id'],ondelete='RESTRICT',name='fk_dlr_action'),
        UniqueConstraint('agent_action_id',name='uq_dlr_action'),
        UniqueConstraint('daily_life_event_id','sequence',name='uq_dlr_sequence'),
        UniqueConstraint('user_id','daily_life_event_id','id',name='uq_dlr_owner_daily_id'),
        ForeignKeyConstraint(['user_id','daily_life_event_id','previous_revision_id'],['daily_life_event_revisions.user_id','daily_life_event_revisions.daily_life_event_id','daily_life_event_revisions.id'],ondelete='NO ACTION',deferrable=True,initially='DEFERRED',name='fk_dlr_previous'),
        CheckConstraint("(sequence = 1 AND previous_revision_id IS NULL) OR (sequence > 1 AND previous_revision_id IS NOT NULL)",name='ck_dlr_head'),
        CheckConstraint("(operation = 'correct' AND summary_after IS NOT NULL AND length(summary_after) BETWEEN 1 AND 200) OR (operation = 'withdraw' AND summary_after IS NULL AND category_after IS NULL)",name='ck_dlr_shape'),
        CheckConstraint('length(expected_projection_sha256) = 64',name='ck_dlr_digest'),
        Index('uq_dlr_first','daily_life_event_id',unique=True,postgresql_where=text('previous_revision_id IS NULL'),sqlite_where=text('previous_revision_id IS NULL')),
        Index('uq_dlr_successor','previous_revision_id',unique=True,postgresql_where=text('previous_revision_id IS NOT NULL'),sqlite_where=text('previous_revision_id IS NOT NULL')),
        Index('ix_dlr_latest','user_id','daily_life_event_id','sequence'),
        Index('ix_dlr_owner_time','user_id','created_at'),
    )
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4,server_default=text('gen_random_uuid()'))
    user_id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    daily_life_event_id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    agent_action_id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    sequence: Mapped[int]=mapped_column(BigInteger,nullable=False)
    previous_revision_id: Mapped[uuid.UUID | None]=mapped_column(UUID(as_uuid=True),nullable=True)
    operation: Mapped[str]=mapped_column(String(16),nullable=False)
    expected_projection_sha256: Mapped[str]=mapped_column(String(64),nullable=False)
    summary_after: Mapped[str | None]=mapped_column(Text,nullable=True)
    category_after: Mapped[str | None]=mapped_column(String(50),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text('now()'),nullable=False)
