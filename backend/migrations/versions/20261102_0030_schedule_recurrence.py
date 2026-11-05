"""Bounded recurring series, append-only range lineage and occurrence exceptions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision='20261102_0030'
down_revision='20261102_0029'
branch_labels=None
depends_on=None


def _identity(table):
    return [sa.Column('id',pg.UUID(as_uuid=True),nullable=False,server_default=sa.text('gen_random_uuid()')),
            sa.PrimaryKeyConstraint('id',name='pk_'+table),
            sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.text('now()')),
            sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.text('now()'))]


def _fk(table,name,target,nullable=False):
    constraint='fk_'+table+'_'+name+'_'+target.split('.')[0]
    return sa.Column(name,pg.UUID(as_uuid=True),sa.ForeignKey(target,ondelete='RESTRICT',name=constraint),nullable=nullable)


def upgrade():
    op.create_table('schedule_series',*_identity('schedule_series'),
        _fk('schedule_series','user_id','users.id'),_fk('schedule_series','conversation_id','conversations.id',True),_fk('schedule_series','message_id','messages.id',True),
        _fk('schedule_series','agent_action_id','agent_actions.id'),sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('status',sa.String(12),nullable=False),sa.Column('conflict_checked_until',sa.DateTime(timezone=True),nullable=False),
        sa.UniqueConstraint('agent_action_id',name='uq_schedule_series_action'),
        sa.CheckConstraint('revision >= 1',name='ck_schedule_series_revision'),
        sa.CheckConstraint("status IN ('active','cancelled')",name='ck_schedule_series_status'))
    op.create_index('ix_schedule_series_user_status','schedule_series',['user_id','status'])
    op.create_table('schedule_segments',*_identity('schedule_segments'),_fk('schedule_segments','series_id','schedule_series.id'),_fk('schedule_segments','agent_action_id','agent_actions.id'),
        sa.Column('revision',sa.Integer(),nullable=False),sa.Column('first_index',sa.Integer(),nullable=False),
        sa.Column('cancelled',sa.Boolean(),nullable=False),sa.Column('spec',pg.JSONB(none_as_null=True)),
        sa.UniqueConstraint('series_id','revision',name='uq_schedule_segments_revision'),
        sa.CheckConstraint('first_index >= 1 AND revision >= 1',name='ck_schedule_segments_range'),
        sa.CheckConstraint('(cancelled AND spec IS NULL) OR (NOT cancelled AND spec IS NOT NULL)',name='ck_schedule_segments_spec'))
    op.create_table('schedule_exceptions',*_identity('schedule_exceptions'),_fk('schedule_exceptions','series_id','schedule_series.id'),_fk('schedule_exceptions','agent_action_id','agent_actions.id'),
        sa.Column('occurrence_index',sa.Integer(),nullable=False),sa.Column('original_start_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('revision',sa.Integer(),nullable=False),sa.Column('cancelled',sa.Boolean(),nullable=False),
        sa.Column('replacement',pg.JSONB(none_as_null=True)),
        sa.UniqueConstraint('series_id','occurrence_index',name='uq_schedule_exceptions_occurrence'),
        sa.CheckConstraint('occurrence_index >= 1 AND revision >= 1',name='ck_schedule_exceptions_revision'),
        sa.CheckConstraint('(cancelled AND replacement IS NULL) OR (NOT cancelled AND replacement IS NOT NULL)',name='ck_schedule_exceptions_value'))
    op.create_table('schedule_series_mutations',*_identity('schedule_series_mutations'),_fk('schedule_series_mutations','series_id','schedule_series.id'),_fk('schedule_series_mutations','agent_action_id','agent_actions.id'),
        sa.Column('scope',sa.String(24),nullable=False),sa.Column('occurrence_index',sa.Integer()),
        sa.Column('arguments_sha256',sa.String(64),nullable=False),sa.Column('before',pg.JSONB(),nullable=False),
        sa.Column('result',pg.JSONB(),nullable=False),
        sa.UniqueConstraint('agent_action_id',name='uq_schedule_series_mutations_action'),
        sa.CheckConstraint("scope IN ('CREATE','THIS_OCCURRENCE','THIS_AND_FOLLOWING','ENTIRE_SERIES')",name='ck_schedule_series_mutations_scope'))


def downgrade():
    raise RuntimeError('Recurring schedule lineage and exception history must not be discarded')
