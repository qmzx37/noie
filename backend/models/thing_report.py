"""Immutable user reports and explicit revisions; not physical ownership certificates."""
import uuid
from sqlalchemy import ForeignKey,ForeignKeyConstraint,UniqueConstraint,CheckConstraint,Index,Integer,String
from sqlalchemy.dialects.postgresql import UUID,JSONB
from sqlalchemy.orm import Mapped,mapped_column
from database import Base
from models.common import TimestampMixin


class ThingReport(TimestampMixin,Base):
    __tablename__='thing_reports'
    __table_args__=(
        UniqueConstraint('user_id','id',name='uq_tr_owner'),
        UniqueConstraint('agent_action_id',name='uq_tr_action'),
        UniqueConstraint('user_id','identity_id','message_id',name='uq_tr_source'),
        ForeignKeyConstraint(['user_id','identity_id','identity_kind'],['object_identities.user_id','object_identities.id','object_identities.kind'],ondelete='RESTRICT',name='fk_tr_identity'),
        ForeignKeyConstraint(['user_id','agent_action_id'],['agent_actions.user_id','agent_actions.id'],ondelete='RESTRICT',name='fk_tr_action'),
        CheckConstraint("identity_kind='thing' AND length(source_digest)=64",name='ck_tr_contract'),
        Index('ix_tr_owner_identity','user_id','identity_id'),)
    id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    identity_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    identity_kind:Mapped[str]=mapped_column(String(20),nullable=False,default='thing')
    agent_action_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    message_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),ForeignKey('messages.id',ondelete='RESTRICT'),nullable=False)
    payload:Mapped[dict]=mapped_column(JSONB(none_as_null=True),nullable=False)
    source_digest:Mapped[str]=mapped_column(String(64),nullable=False)


class ThingReportRevision(TimestampMixin,Base):
    __tablename__='thing_report_revisions'
    __table_args__=(
        ForeignKeyConstraint(['user_id','report_id'],['thing_reports.user_id','thing_reports.id'],ondelete='RESTRICT',name='fk_trr_report'),
        ForeignKeyConstraint(['user_id','identity_id','identity_kind'],['object_identities.user_id','object_identities.id','object_identities.kind'],ondelete='RESTRICT',name='fk_trr_identity'),
        ForeignKeyConstraint(['user_id','agent_action_id'],['agent_actions.user_id','agent_actions.id'],ondelete='RESTRICT',name='fk_trr_action'),
        UniqueConstraint('agent_action_id',name='uq_trr_action'),UniqueConstraint('report_id','revision',name='uq_trr_version'),
        UniqueConstraint('user_id','report_id','id','revision',name='uq_trr_parent'),UniqueConstraint('previous_id',name='uq_trr_successor'),
        ForeignKeyConstraint(['user_id','report_id','previous_id','previous_revision'],['thing_report_revisions.user_id','thing_report_revisions.report_id','thing_report_revisions.id','thing_report_revisions.revision'],ondelete='RESTRICT',name='fk_trr_parent'),
        CheckConstraint("revision=previous_revision+1 AND ((revision=2 AND previous_id IS NULL) OR (revision>2 AND previous_id IS NOT NULL))",name='ck_trr_chain'),
        CheckConstraint("identity_kind='thing' AND operation IN ('correct','withdraw','rebind') AND length(source_digest)=64",name='ck_trr_contract'),
        CheckConstraint("(operation='withdraw' AND payload IS NULL) OR (operation!='withdraw' AND payload IS NOT NULL)",name='ck_trr_payload'),
        Index('ix_trr_owner_report','user_id','report_id','revision'),Index('ix_trr_owner_identity','user_id','identity_id'))
    id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    report_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    agent_action_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    identity_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),nullable=False)
    identity_kind:Mapped[str]=mapped_column(String(20),nullable=False,default='thing')
    revision:Mapped[int]=mapped_column(Integer,nullable=False)
    previous_revision:Mapped[int]=mapped_column(Integer,nullable=False)
    previous_id:Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True))
    operation:Mapped[str]=mapped_column(String(16),nullable=False)
    payload_message_id:Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),ForeignKey('messages.id',ondelete='RESTRICT'),nullable=False)
    payload:Mapped[dict|None]=mapped_column(JSONB(none_as_null=True))
    source_digest:Mapped[str]=mapped_column(String(64),nullable=False)
