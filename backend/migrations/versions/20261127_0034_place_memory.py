"""Explicit Place links and append-only report revisions; no backfill."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID,JSONB

revision = '20261127_0034'
down_revision = '20261121_0033'
branch_labels = None
depends_on = None


def create_history(table,prefix,link=False):
    columns=[sa.Column('id',UUID(as_uuid=True),primary_key=True),
        sa.Column('user_id',UUID(as_uuid=True),nullable=False),
        sa.Column('place_event_id',UUID(as_uuid=True),nullable=False),
        sa.Column('agent_action_id',UUID(as_uuid=True),nullable=False),
        sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('previous_id',UUID(as_uuid=True)),
        sa.Column('previous_revision',sa.Integer(),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column('updated_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False)]
    constraints=[
        sa.ForeignKeyConstraint(['user_id','place_event_id'],['place_events.user_id','place_events.id'],ondelete='RESTRICT',name=f'fk_{prefix}_event'),
        sa.ForeignKeyConstraint(['user_id','agent_action_id'],['agent_actions.user_id','agent_actions.id'],ondelete='RESTRICT',name=f'fk_{prefix}_action'),
        sa.UniqueConstraint('agent_action_id',name=f'uq_{prefix}_action'),
        sa.UniqueConstraint('place_event_id','revision',name=f'uq_{prefix}_revision'),
        sa.UniqueConstraint('user_id','place_event_id','id','revision',name=f'uq_{prefix}_parent'),
        sa.ForeignKeyConstraint(['user_id','place_event_id','previous_id','previous_revision'],
            [f'{table}.user_id',f'{table}.place_event_id',f'{table}.id',f'{table}.revision'],ondelete='RESTRICT',name=f'fk_{prefix}_parent'),
        sa.UniqueConstraint('previous_id',name=f'uq_{prefix}_successor'),
        sa.CheckConstraint('revision = previous_revision + 1 AND ((revision = 1 AND previous_id IS NULL) OR (revision > 1 AND previous_id IS NOT NULL))',name=f'ck_{prefix}_chain')]
    if link:
        columns.extend([sa.Column('identity_id',UUID(as_uuid=True),nullable=False),sa.Column('identity_kind',sa.String(20),nullable=False),
            sa.Column('status',sa.String(16),nullable=False),sa.Column('basis',sa.String(20),nullable=False)])
        constraints.extend([
            sa.ForeignKeyConstraint(['user_id','identity_id','identity_kind'],['object_identities.user_id','object_identities.id','object_identities.kind'],ondelete='RESTRICT',name='fk_peil_identity'),
            sa.CheckConstraint("identity_kind = 'place' AND basis = 'user_confirmed'",name='ck_peil_kind_basis'),
            sa.CheckConstraint("status IN ('active','superseded')",name='ck_peil_status')])
    else:
        columns.extend([sa.Column('operation',sa.String(24),nullable=False),sa.Column('projection',JSONB(none_as_null=True))])
        constraints.extend([
            sa.CheckConstraint("operation IN ('correct_report','change_preference','withdraw')",name='ck_prr_operation'),
            sa.CheckConstraint("(operation = 'withdraw' AND projection IS NULL) OR (operation != 'withdraw' AND projection IS NOT NULL)",name='ck_prr_projection')])
    op.create_table(table,*columns,*constraints)
    op.create_index(f'ix_{prefix}_head',table,['user_id','place_event_id','revision'])
    if link:
        op.create_index('uq_peil_current',table,['place_event_id'],unique=True,
            postgresql_where=sa.text("status = 'active'"),sqlite_where=sa.text("status = 'active'"))


def upgrade():
    with op.batch_alter_table('place_events') as batch:
        batch.create_unique_constraint('uq_place_events_owner_id', ['user_id','id'])
    with op.batch_alter_table('object_identities') as batch:
        batch.create_unique_constraint('uq_object_identities_owner_kind', ['user_id','id','kind'])
    create_history('place_event_identity_links','peil',link=True)
    create_history('place_report_revisions','prr')


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError('Online empty-table verification required')
    for table in ('place_report_revisions','place_event_identity_links'):
        if op.get_bind().scalar(sa.text(f'SELECT EXISTS (SELECT 1 FROM {table})')):
            raise RuntimeError('Populated Place history downgrade refused')
    op.drop_table('place_report_revisions')
    op.drop_table('place_event_identity_links')
    with op.batch_alter_table('object_identities') as batch:
        batch.drop_constraint('uq_object_identities_owner_kind',type_='unique')
    with op.batch_alter_table('place_events') as batch:
        batch.drop_constraint('uq_place_events_owner_id',type_='unique')
