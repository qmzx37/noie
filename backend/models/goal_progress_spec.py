"""Immutable, explicitly approved quantitative Goal definitions."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID as UUIDValue, uuid4
from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKeyConstraint, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from database import Base
from models.exact_quantity import ExactQuantity


class GoalProgressSpec(Base):
    __tablename__ = 'goal_progress_specs'
    __table_args__ = (
        ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT', name='fk_gps_owner'),
        ForeignKeyConstraint(['user_id','goal_id'], ['dream_goals.user_id','dream_goals.id'], ondelete='RESTRICT', name='fk_gps_goal'),
        ForeignKeyConstraint(['user_id','create_action_id'], ['agent_actions.user_id','agent_actions.id'], ondelete='RESTRICT', name='fk_gps_action'),
        UniqueConstraint('user_id','goal_id','version',name='uq_gps_version'),
        UniqueConstraint('create_action_id',name='uq_gps_action'),
        UniqueConstraint('user_id','goal_id','id',name='uq_gps_owner_goal_id'),
        CheckConstraint('version > 0',name='ck_gps_version'),
        CheckConstraint('target_quantity > 0 AND target_quantity <= 999999999999999.999',name='ck_gps_quantity').ddl_if(dialect='postgresql'),
        CheckConstraint("typeof(target_quantity) = 'integer' AND target_quantity > 0 AND target_quantity <= 999999999999999999",name='ck_gps_quantity').ddl_if(dialect='sqlite'),
        CheckConstraint("unit IN ('page','count','minute')",name='ck_gps_unit'),
        CheckConstraint('period_end >= period_start',name='ck_gps_period'),
        CheckConstraint('length(goal_evidence_sha256) = 64',name='ck_gps_digest'),
        CheckConstraint("goal_evidence_sha256 ~ '^[0-9a-f]{64}$'",name='ck_gps_digest_hex').ddl_if(dialect='postgresql'),
        CheckConstraint("goal_evidence_sha256 NOT GLOB '*[^0-9a-f]*'",name='ck_gps_digest_hex').ddl_if(dialect='sqlite'),
    )
    id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid4,server_default=text('gen_random_uuid()'))
    user_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    goal_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    version: Mapped[int] = mapped_column(Integer,nullable=False)
    target_quantity: Mapped[Decimal] = mapped_column(ExactQuantity(),nullable=False)
    unit: Mapped[str] = mapped_column(String(16),nullable=False)
    period_start: Mapped[date] = mapped_column(Date,nullable=False)
    period_end: Mapped[date] = mapped_column(Date,nullable=False)
    timezone: Mapped[str] = mapped_column(String(64),nullable=False)
    goal_evidence_sha256: Mapped[str] = mapped_column(String(64),nullable=False)
    create_action_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False,server_default=text('now()'))
