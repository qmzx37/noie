"""Approved Place relationships. Original messages and events remain immutable."""
import uuid
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from database import Base
from models.common import TimestampMixin


def chain_constraints(prefix, table):
    return (
        ForeignKeyConstraint(['user_id','place_event_id'], ['place_events.user_id','place_events.id'], ondelete='RESTRICT', name=f'fk_{prefix}_event'),
        ForeignKeyConstraint(['user_id','agent_action_id'], ['agent_actions.user_id','agent_actions.id'], ondelete='RESTRICT', name=f'fk_{prefix}_action'),
        UniqueConstraint('agent_action_id', name=f'uq_{prefix}_action'),
        UniqueConstraint('place_event_id','revision', name=f'uq_{prefix}_revision'),
        UniqueConstraint('user_id','place_event_id','id','revision', name=f'uq_{prefix}_parent'),
        ForeignKeyConstraint(['user_id','place_event_id','previous_id','previous_revision'],
            [f'{table}.user_id',f'{table}.place_event_id',f'{table}.id',f'{table}.revision'],
            ondelete='RESTRICT', name=f'fk_{prefix}_parent'),
        UniqueConstraint('previous_id', name=f'uq_{prefix}_successor'),
        CheckConstraint('revision = previous_revision + 1 AND ((revision = 1 AND previous_id IS NULL) OR (revision > 1 AND previous_id IS NOT NULL))', name=f'ck_{prefix}_chain'),
        Index(f'ix_{prefix}_head','user_id','place_event_id','revision'),
    )


class PlaceEventIdentityLink(TimestampMixin, Base):
    __tablename__ = 'place_event_identity_links'
    __table_args__ = (*chain_constraints('peil', __tablename__),
        ForeignKeyConstraint(['user_id','identity_id','identity_kind'],
            ['object_identities.user_id','object_identities.id','object_identities.kind'], ondelete='RESTRICT', name='fk_peil_identity'),
        CheckConstraint("identity_kind = 'place' AND basis = 'user_confirmed'", name='ck_peil_kind_basis'),
        CheckConstraint("status IN ('active','superseded')", name='ck_peil_status'),
        Index('uq_peil_current','place_event_id',unique=True,
            postgresql_where=text("status = 'active'"),sqlite_where=text("status = 'active'")),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    place_event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    identity_kind: Mapped[str] = mapped_column(String(20),nullable=False,default='place')
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    revision: Mapped[int] = mapped_column(Integer,nullable=False)
    previous_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    previous_revision: Mapped[int] = mapped_column(Integer,nullable=False)
    status: Mapped[str] = mapped_column(String(16),nullable=False,default='active')
    basis: Mapped[str] = mapped_column(String(20),nullable=False,default='user_confirmed')


class PlaceReportRevision(TimestampMixin, Base):
    __tablename__ = 'place_report_revisions'
    __table_args__ = (*chain_constraints('prr', __tablename__),
        CheckConstraint("operation IN ('correct_report','change_preference','withdraw')", name='ck_prr_operation'),
        CheckConstraint("(operation = 'withdraw' AND projection IS NULL) OR (operation != 'withdraw' AND projection IS NOT NULL)", name='ck_prr_projection'),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    place_event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),nullable=False)
    revision: Mapped[int] = mapped_column(Integer,nullable=False)
    previous_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    previous_revision: Mapped[int] = mapped_column(Integer,nullable=False)
    operation: Mapped[str] = mapped_column(String(24),nullable=False)
    projection: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
