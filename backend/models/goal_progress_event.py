"""Approved absolute-quantity revisions, never inferred performance facts."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID as UUIDValue, uuid4
from sqlalchemy import BigInteger, CheckConstraint, Date, DateTime, ForeignKeyConstraint, Index, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from database import Base
from models.exact_quantity import ExactQuantity


class GoalProgressEvent(Base):
    __tablename__ = 'goal_progress_events'
    __table_args__ = (
        ForeignKeyConstraint(['user_id','goal_id','spec_id'], ['goal_progress_specs.user_id','goal_progress_specs.goal_id','goal_progress_specs.id'], ondelete='RESTRICT',name='fk_gpe_spec'),
        ForeignKeyConstraint(['user_id','action_id'], ['agent_actions.user_id','agent_actions.id'], ondelete='RESTRICT',name='fk_gpe_action'),
        ForeignKeyConstraint(['user_id','goal_id','daily_life_event_id','link_id'], ['goal_daily_links.user_id','goal_daily_links.goal_id','goal_daily_links.daily_life_event_id','goal_daily_links.id'],ondelete='RESTRICT',name='fk_gpe_link'),
        ForeignKeyConstraint(['user_id','goal_id','previous_goal_event_id'], ['goal_progress_events.user_id','goal_progress_events.goal_id','goal_progress_events.id'],ondelete='NO ACTION',deferrable=True,initially='DEFERRED',name='fk_gpe_previous_goal'),
        *[ForeignKeyConstraint(['user_id','goal_id','spec_id','daily_life_event_id','performed_on',field],
             ['goal_progress_events.user_id','goal_progress_events.goal_id','goal_progress_events.spec_id','goal_progress_events.daily_life_event_id','goal_progress_events.performed_on','goal_progress_events.id'],
             ondelete='NO ACTION',deferrable=True,initially='DEFERRED',name='fk_gpe_'+field)
          for field in ('root_event_id','previous_bucket_event_id')],
        UniqueConstraint('action_id','effect_index',name='uq_gpe_action_effect'),
        UniqueConstraint('user_id','goal_id','goal_sequence',name='uq_gpe_sequence'),
        UniqueConstraint('user_id','goal_id','id',name='uq_gpe_owner_goal_id'),
        UniqueConstraint('user_id','goal_id','spec_id','daily_life_event_id','performed_on','id',name='uq_gpe_bucket_id'),
        Index('uq_gpe_successor','user_id','goal_id','previous_goal_event_id',unique=True,
              postgresql_where=text('previous_goal_event_id IS NOT NULL'),sqlite_where=text('previous_goal_event_id IS NOT NULL')),
        Index('uq_gpe_apply','spec_id','daily_life_event_id','performed_on',unique=True,
              postgresql_where=text("kind = 'apply'"),sqlite_where=text("kind = 'apply'")),
        Index('ix_gpe_bucket','user_id','goal_id','spec_id','daily_life_event_id','performed_on','goal_sequence'),
        Index('ix_gpe_link','user_id','goal_id','daily_life_event_id','link_id'),
        Index('ix_gpe_root','user_id','goal_id','spec_id','root_event_id'),
        Index('ix_gpe_previous_bucket','user_id','goal_id','spec_id','previous_bucket_event_id'),
        CheckConstraint('goal_sequence > 0 AND effect_index BETWEEN 0 AND 31',name='ck_gpe_order'),
        CheckConstraint('(previous_goal_event_id IS NULL AND goal_sequence = 1) OR (previous_goal_event_id IS NOT NULL AND goal_sequence > 1)',name='ck_gpe_head'),
        CheckConstraint("kind IN ('configure','apply','revise','retract','reconfirm','review_definition','set_state')",name='ck_gpe_kind'),
        CheckConstraint("reported_state_after IN ('unreported','in_progress','completed')",name='ck_gpe_state'),
        CheckConstraint("snapshot_version = 'goal-progress-v1' AND length(approved_evidence_sha256) = 64",name='ck_gpe_version'),
        CheckConstraint("approved_evidence_sha256 ~ '^[0-9a-f]{64}$'",name='ck_gpe_digest_hex').ddl_if(dialect='postgresql'),
        CheckConstraint("approved_evidence_sha256 NOT GLOB '*[^0-9a-f]*'",name='ck_gpe_digest_hex').ddl_if(dialect='sqlite'),
        CheckConstraint("(kind IN ('configure','review_definition','set_state') AND daily_life_event_id IS NULL AND performed_on IS NULL AND link_id IS NULL AND root_event_id IS NULL AND previous_bucket_event_id IS NULL AND quantity_after IS NULL) OR "
            "(kind IN ('apply','revise','retract','reconfirm') AND daily_life_event_id IS NOT NULL AND performed_on IS NOT NULL AND link_id IS NOT NULL AND root_event_id IS NOT NULL AND quantity_after IS NOT NULL AND quantity_after >= 0 AND "
            "((kind = 'apply' AND root_event_id = id AND previous_bucket_event_id IS NULL AND quantity_after > 0) OR "
            "(kind IN ('revise','retract','reconfirm') AND root_event_id <> id AND previous_bucket_event_id IS NOT NULL AND "
            "((kind = 'revise' AND quantity_after > 0) OR (kind = 'retract' AND quantity_after = 0) OR kind = 'reconfirm'))))",name='ck_gpe_shape'),
        CheckConstraint('quantity_after IS NULL OR quantity_after <= 999999999999999.999',name='ck_gpe_quantity').ddl_if(dialect='postgresql'),
        CheckConstraint("quantity_after IS NULL OR (typeof(quantity_after) = 'integer' AND quantity_after <= 999999999999999999)",name='ck_gpe_quantity').ddl_if(dialect='sqlite'),
    )
    id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid4,server_default=text('gen_random_uuid()'))
    user_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    goal_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    spec_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    goal_sequence: Mapped[int] = mapped_column(BigInteger,nullable=False)
    previous_goal_event_id: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True),nullable=True)
    action_id: Mapped[UUIDValue] = mapped_column(UUID(as_uuid=True),nullable=False)
    effect_index: Mapped[int] = mapped_column(Integer,nullable=False)
    kind: Mapped[str] = mapped_column(String(24),nullable=False)
    daily_life_event_id: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True),nullable=True)
    performed_on: Mapped[date | None] = mapped_column(Date,nullable=True)
    link_id: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True),nullable=True)
    root_event_id: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True),nullable=True)
    previous_bucket_event_id: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True),nullable=True)
    quantity_after: Mapped[Decimal | None] = mapped_column(ExactQuantity(),nullable=True)
    reported_state_after: Mapped[str] = mapped_column(String(20),nullable=False)
    approved_evidence_sha256: Mapped[str] = mapped_column(String(64),nullable=False)
    snapshot_version: Mapped[str] = mapped_column(String(32),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False,server_default=text('now()'))
