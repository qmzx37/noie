"""Explicit Goal/Daily links; no backfill or source data transformation."""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = '20261119_0031'
down_revision = '20261102_0030'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('dream_goals', 'daily_life_events', 'agent_actions'):
        op.create_unique_constraint(f'uq_{table}_user_id_id', table, ['user_id', 'id'])
    columns = [sa.Column('id', pg.UUID(as_uuid=True), nullable=False, server_default=sa.text('gen_random_uuid()'))]
    columns += [sa.Column(name, pg.UUID(as_uuid=True), nullable=name == 'unlink_action_id') for name in
                ('user_id', 'goal_id', 'daily_life_event_id', 'create_action_id', 'unlink_action_id')]
    op.create_table('goal_daily_links', *columns,
        sa.Column('basis', sa.String(20), nullable=False), sa.Column('status', sa.String(16), nullable=False),
        sa.Column('snapshot_version', sa.String(32), nullable=False),
        sa.Column('approved_evidence_sha256', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('unlinked_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_goal_daily_links'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT', name='fk_gdl_owner'),
        sa.ForeignKeyConstraint(['user_id', 'goal_id'], ['dream_goals.user_id', 'dream_goals.id'], ondelete='RESTRICT', name='fk_gdl_goal_owner'),
        sa.ForeignKeyConstraint(['user_id', 'daily_life_event_id'], ['daily_life_events.user_id', 'daily_life_events.id'], ondelete='RESTRICT', name='fk_gdl_daily_owner'),
        sa.ForeignKeyConstraint(['user_id', 'create_action_id'], ['agent_actions.user_id', 'agent_actions.id'], ondelete='RESTRICT', name='fk_gdl_create_owner'),
        sa.ForeignKeyConstraint(['user_id', 'unlink_action_id'], ['agent_actions.user_id', 'agent_actions.id'], ondelete='RESTRICT', name='fk_gdl_unlink_owner'),
        sa.UniqueConstraint('create_action_id', name='uq_gdl_create_action'),
        sa.UniqueConstraint('unlink_action_id', name='uq_gdl_unlink_action'),
        sa.CheckConstraint("basis = 'user_confirmed'", name='ck_gdl_basis'),
        sa.CheckConstraint("snapshot_version = 'goal-daily-link-v1'", name='ck_gdl_snapshot_version'),
        sa.CheckConstraint("approved_evidence_sha256 ~ '^[0-9a-f]{64}$'", name='ck_gdl_digest'),
        sa.CheckConstraint("(status = 'active' AND unlink_action_id IS NULL AND unlinked_at IS NULL) OR "
                           "(status = 'unlinked' AND unlink_action_id IS NOT NULL AND unlinked_at IS NOT NULL)", name='ck_gdl_lifecycle'),
        sa.CheckConstraint('unlink_action_id IS NULL OR unlink_action_id <> create_action_id', name='ck_gdl_distinct_actions'))
    op.create_index('uq_gdl_active_pair', 'goal_daily_links', ['user_id', 'goal_id', 'daily_life_event_id'],
                    unique=True, postgresql_where=sa.text("status = 'active'"))


def downgrade():
    if context.is_offline_mode():
        raise RuntimeError('Online empty-table verification required before destructive downgrade')
    if op.get_bind().scalar(sa.text('SELECT EXISTS (SELECT 1 FROM goal_daily_links)')):
        raise RuntimeError('Preserve link/approval/unlink history; populated table downgrade refused')
    op.drop_index('uq_gdl_active_pair', table_name='goal_daily_links')
    op.drop_table('goal_daily_links')
    for table in ('agent_actions', 'daily_life_events', 'dream_goals'):
        op.drop_constraint(f'uq_{table}_user_id_id', table, type_='unique')
