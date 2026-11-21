"""Daily-only append-only correction/withdrawal history. No backfill."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '20261121_0033'
down_revision = '20261119_0032'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'daily_life_event_revisions',
        sa.Column('id', UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('user_id', UUID(as_uuid=True), nullable=False),
        sa.Column('daily_life_event_id', UUID(as_uuid=True), nullable=False),
        sa.Column('agent_action_id', UUID(as_uuid=True), nullable=False),
        sa.Column('sequence', sa.BigInteger(), nullable=False),
        sa.Column('previous_revision_id', UUID(as_uuid=True), nullable=True),
        sa.Column('operation', sa.String(16), nullable=False),
        sa.Column('expected_projection_sha256', sa.String(64), nullable=False),
        sa.Column('summary_after', sa.Text(), nullable=True),
        sa.Column('category_after', sa.String(50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT', name='fk_dlr_owner'),
        sa.ForeignKeyConstraint(['user_id', 'daily_life_event_id'], ['daily_life_events.user_id', 'daily_life_events.id'], ondelete='RESTRICT', name='fk_dlr_daily'),
        sa.ForeignKeyConstraint(['user_id', 'agent_action_id'], ['agent_actions.user_id', 'agent_actions.id'], ondelete='RESTRICT', name='fk_dlr_action'),
        sa.UniqueConstraint('agent_action_id', name='uq_dlr_action'),
        sa.UniqueConstraint('daily_life_event_id', 'sequence', name='uq_dlr_sequence'),
        sa.UniqueConstraint('user_id', 'daily_life_event_id', 'id', name='uq_dlr_owner_daily_id'),
        sa.ForeignKeyConstraint(['user_id', 'daily_life_event_id', 'previous_revision_id'], ['daily_life_event_revisions.user_id', 'daily_life_event_revisions.daily_life_event_id', 'daily_life_event_revisions.id'], ondelete='NO ACTION', deferrable=True, initially='DEFERRED', name='fk_dlr_previous'),
        sa.CheckConstraint('(sequence = 1 AND previous_revision_id IS NULL) OR (sequence > 1 AND previous_revision_id IS NOT NULL)', name='ck_dlr_head'),
        sa.CheckConstraint("(operation = 'correct' AND summary_after IS NOT NULL AND length(summary_after) BETWEEN 1 AND 200) OR (operation = 'withdraw' AND summary_after IS NULL AND category_after IS NULL)", name='ck_dlr_shape'),
        sa.CheckConstraint('length(expected_projection_sha256) = 64', name='ck_dlr_digest'),
    )
    op.create_index('uq_dlr_first', 'daily_life_event_revisions', ['daily_life_event_id'], unique=True,
                    postgresql_where=sa.text('previous_revision_id IS NULL'), sqlite_where=sa.text('previous_revision_id IS NULL'))
    op.create_index('uq_dlr_successor', 'daily_life_event_revisions', ['previous_revision_id'], unique=True,
                    postgresql_where=sa.text('previous_revision_id IS NOT NULL'), sqlite_where=sa.text('previous_revision_id IS NOT NULL'))
    op.create_index('ix_dlr_latest', 'daily_life_event_revisions', ['user_id', 'daily_life_event_id', 'sequence'])
    op.create_index('ix_dlr_owner_time', 'daily_life_event_revisions', ['user_id', 'created_at'])


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError('Online empty-table verification required')
    if op.get_bind().scalar(sa.text('SELECT EXISTS (SELECT 1 FROM daily_life_event_revisions)')):
        raise RuntimeError('Populated Daily revision downgrade refused')
    op.drop_table('daily_life_event_revisions')
