"""Typed Object reports and append-only revisions. No inferred backfill."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID,JSONB

revision='20261127_0035'
down_revision='20261127_0034'
branch_labels=None
depends_on=None


def create(table,prefix,history=False):
    columns=[sa.Column('id',UUID(as_uuid=True),primary_key=True),sa.Column('user_id',UUID(as_uuid=True),nullable=False),
        sa.Column('identity_id',UUID(as_uuid=True),nullable=False),sa.Column('identity_kind',sa.String(20),nullable=False),
        sa.Column('agent_action_id',UUID(as_uuid=True),nullable=False),sa.Column('payload',JSONB(none_as_null=True),nullable=history),
        sa.Column('source_digest',sa.String(64),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now())]
    constraints=[sa.ForeignKeyConstraint(['user_id','identity_id','identity_kind'],['object_identities.user_id','object_identities.id','object_identities.kind'],ondelete='RESTRICT',name=f'fk_{prefix}_identity'),
        sa.ForeignKeyConstraint(['user_id','agent_action_id'],['agent_actions.user_id','agent_actions.id'],ondelete='RESTRICT',name=f'fk_{prefix}_action'),
        sa.UniqueConstraint('agent_action_id',name=f'uq_{prefix}_action')]
    if history:
        columns.extend([sa.Column('report_id',UUID(as_uuid=True),nullable=False),sa.Column('revision',sa.Integer(),nullable=False),
            sa.Column('previous_revision',sa.Integer(),nullable=False),sa.Column('previous_id',UUID(as_uuid=True)),
            sa.Column('operation',sa.String(16),nullable=False),sa.Column('payload_message_id',UUID(as_uuid=True),sa.ForeignKey('messages.id',ondelete='RESTRICT'),nullable=False)])
        constraints.extend([sa.ForeignKeyConstraint(['user_id','report_id'],['thing_reports.user_id','thing_reports.id'],ondelete='RESTRICT',name='fk_trr_report'),
            sa.UniqueConstraint('report_id','revision',name='uq_trr_version'),sa.UniqueConstraint('previous_id',name='uq_trr_successor'),
            sa.UniqueConstraint('user_id','report_id','id','revision',name='uq_trr_parent'),
            sa.ForeignKeyConstraint(['user_id','report_id','previous_id','previous_revision'],['thing_report_revisions.user_id','thing_report_revisions.report_id','thing_report_revisions.id','thing_report_revisions.revision'],ondelete='RESTRICT',name='fk_trr_parent'),
            sa.CheckConstraint("revision=previous_revision+1 AND ((revision=2 AND previous_id IS NULL) OR (revision>2 AND previous_id IS NOT NULL))",name='ck_trr_chain'),
            sa.CheckConstraint("identity_kind='thing' AND operation IN ('correct','withdraw','rebind') AND length(source_digest)=64",name='ck_trr_contract'),
            sa.CheckConstraint("(operation='withdraw' AND payload IS NULL) OR (operation!='withdraw' AND payload IS NOT NULL)",name='ck_trr_payload')])
    else:
        columns.append(sa.Column('message_id',UUID(as_uuid=True),sa.ForeignKey('messages.id',ondelete='RESTRICT'),nullable=False))
        constraints.extend([sa.UniqueConstraint('user_id','id',name='uq_tr_owner'),sa.UniqueConstraint('user_id','identity_id','message_id',name='uq_tr_source'),sa.CheckConstraint("identity_kind='thing' AND length(source_digest)=64",name='ck_tr_contract')])
    op.create_table(table,*columns,*constraints)
    op.create_index(f'ix_{prefix}_owner_identity',table,['user_id','identity_id'])
    if history:op.create_index('ix_trr_owner_report',table,['user_id','report_id','revision'])


def upgrade():
    create('thing_reports','tr');create('thing_report_revisions','trr',True)


def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Online empty-history check required')
    for table in ('thing_reports','thing_report_revisions'):
        if op.get_bind().scalar(sa.text(f'SELECT EXISTS(SELECT 1 FROM {table})')):raise RuntimeError('Populated Object history downgrade refused')
    op.drop_table('thing_report_revisions');op.drop_table('thing_reports')
