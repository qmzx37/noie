"""Explicit progress definitions and revisions. No backfill or data conversion.

DDL is frozen at this revision rather than importing mutable runtime models.
schema_static.py verifies exact correspondence and compiles it without a DB.
"""
from alembic import context,op
import sqlalchemy as sa

revision='20261119_0032'
down_revision='20261119_0031'
branch_labels=None
depends_on=None

FROZEN_DDL = (
    "CREATE TABLE goal_progress_specs (\n\tid UUID DEFAULT gen_random_uuid() NOT NULL, \n\tuser_id UUID NOT NULL, \n\tgoal_id UUID NOT NULL, \n\tversion INTEGER NOT NULL, \n\ttarget_quantity NUMERIC(18, 3) NOT NULL, \n\tunit VARCHAR(16) NOT NULL, \n\tperiod_start DATE NOT NULL, \n\tperiod_end DATE NOT NULL, \n\ttimezone VARCHAR(64) NOT NULL, \n\tgoal_evidence_sha256 VARCHAR(64) NOT NULL, \n\tcreate_action_id UUID NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tCONSTRAINT pk_goal_progress_specs PRIMARY KEY (id), \n\tCONSTRAINT fk_gps_owner FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_gps_goal FOREIGN KEY(user_id, goal_id) REFERENCES dream_goals (user_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_gps_action FOREIGN KEY(user_id, create_action_id) REFERENCES agent_actions (user_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT uq_gps_version UNIQUE (user_id, goal_id, version), \n\tCONSTRAINT uq_gps_action UNIQUE (create_action_id), \n\tCONSTRAINT uq_gps_owner_goal_id UNIQUE (user_id, goal_id, id), \n\tCONSTRAINT ck_gps_version CHECK (version > 0), \n\tCONSTRAINT ck_gps_quantity CHECK (target_quantity > 0 AND target_quantity <= 999999999999999.999), \n\tCONSTRAINT ck_gps_unit CHECK (unit IN ('page','count','minute')), \n\tCONSTRAINT ck_gps_period CHECK (period_end >= period_start), \n\tCONSTRAINT ck_gps_digest CHECK (length(goal_evidence_sha256) = 64), \n\tCONSTRAINT ck_gps_digest_hex CHECK (goal_evidence_sha256 ~ '^[0-9a-f]{64}$')\n)",
    "CREATE TABLE goal_progress_events (\n\tid UUID DEFAULT gen_random_uuid() NOT NULL, \n\tuser_id UUID NOT NULL, \n\tgoal_id UUID NOT NULL, \n\tspec_id UUID NOT NULL, \n\tgoal_sequence BIGINT NOT NULL, \n\tprevious_goal_event_id UUID, \n\taction_id UUID NOT NULL, \n\teffect_index INTEGER NOT NULL, \n\tkind VARCHAR(24) NOT NULL, \n\tdaily_life_event_id UUID, \n\tperformed_on DATE, \n\tlink_id UUID, \n\troot_event_id UUID, \n\tprevious_bucket_event_id UUID, \n\tquantity_after NUMERIC(18, 3), \n\treported_state_after VARCHAR(20) NOT NULL, \n\tapproved_evidence_sha256 VARCHAR(64) NOT NULL, \n\tsnapshot_version VARCHAR(32) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tCONSTRAINT pk_goal_progress_events PRIMARY KEY (id), \n\tCONSTRAINT fk_gpe_spec FOREIGN KEY(user_id, goal_id, spec_id) REFERENCES goal_progress_specs (user_id, goal_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_gpe_action FOREIGN KEY(user_id, action_id) REFERENCES agent_actions (user_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_gpe_link FOREIGN KEY(user_id, goal_id, daily_life_event_id, link_id) REFERENCES goal_daily_links (user_id, goal_id, daily_life_event_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_gpe_previous_goal FOREIGN KEY(user_id, goal_id, previous_goal_event_id) REFERENCES goal_progress_events (user_id, goal_id, id) ON DELETE NO ACTION DEFERRABLE INITIALLY DEFERRED, \n\tCONSTRAINT fk_gpe_root_event_id FOREIGN KEY(user_id, goal_id, spec_id, daily_life_event_id, performed_on, root_event_id) REFERENCES goal_progress_events (user_id, goal_id, spec_id, daily_life_event_id, performed_on, id) ON DELETE NO ACTION DEFERRABLE INITIALLY DEFERRED, \n\tCONSTRAINT fk_gpe_previous_bucket_event_id FOREIGN KEY(user_id, goal_id, spec_id, daily_life_event_id, performed_on, previous_bucket_event_id) REFERENCES goal_progress_events (user_id, goal_id, spec_id, daily_life_event_id, performed_on, id) ON DELETE NO ACTION DEFERRABLE INITIALLY DEFERRED, \n\tCONSTRAINT uq_gpe_action_effect UNIQUE (action_id, effect_index), \n\tCONSTRAINT uq_gpe_sequence UNIQUE (user_id, goal_id, goal_sequence), \n\tCONSTRAINT uq_gpe_owner_goal_id UNIQUE (user_id, goal_id, id), \n\tCONSTRAINT uq_gpe_bucket_id UNIQUE (user_id, goal_id, spec_id, daily_life_event_id, performed_on, id), \n\tCONSTRAINT ck_gpe_order CHECK (goal_sequence > 0 AND effect_index BETWEEN 0 AND 31), \n\tCONSTRAINT ck_gpe_head CHECK ((previous_goal_event_id IS NULL AND goal_sequence = 1) OR (previous_goal_event_id IS NOT NULL AND goal_sequence > 1)), \n\tCONSTRAINT ck_gpe_kind CHECK (kind IN ('configure','apply','revise','retract','reconfirm','review_definition','set_state')), \n\tCONSTRAINT ck_gpe_state CHECK (reported_state_after IN ('unreported','in_progress','completed')), \n\tCONSTRAINT ck_gpe_version CHECK (snapshot_version = 'goal-progress-v1' AND length(approved_evidence_sha256) = 64), \n\tCONSTRAINT ck_gpe_digest_hex CHECK (approved_evidence_sha256 ~ '^[0-9a-f]{64}$'), \n\tCONSTRAINT ck_gpe_shape CHECK ((kind IN ('configure','review_definition','set_state') AND daily_life_event_id IS NULL AND performed_on IS NULL AND link_id IS NULL AND root_event_id IS NULL AND previous_bucket_event_id IS NULL AND quantity_after IS NULL) OR (kind IN ('apply','revise','retract','reconfirm') AND daily_life_event_id IS NOT NULL AND performed_on IS NOT NULL AND link_id IS NOT NULL AND root_event_id IS NOT NULL AND quantity_after IS NOT NULL AND quantity_after >= 0 AND ((kind = 'apply' AND root_event_id = id AND previous_bucket_event_id IS NULL AND quantity_after > 0) OR (kind IN ('revise','retract','reconfirm') AND root_event_id <> id AND previous_bucket_event_id IS NOT NULL AND ((kind = 'revise' AND quantity_after > 0) OR (kind = 'retract' AND quantity_after = 0) OR kind = 'reconfirm'))))), \n\tCONSTRAINT ck_gpe_quantity CHECK (quantity_after IS NULL OR quantity_after <= 999999999999999.999)\n)",
    "CREATE INDEX ix_gpe_bucket ON goal_progress_events (user_id, goal_id, spec_id, daily_life_event_id, performed_on, goal_sequence)",
    "CREATE INDEX ix_gpe_link ON goal_progress_events (user_id, goal_id, daily_life_event_id, link_id)",
    "CREATE INDEX ix_gpe_previous_bucket ON goal_progress_events (user_id, goal_id, spec_id, previous_bucket_event_id)",
    "CREATE INDEX ix_gpe_root ON goal_progress_events (user_id, goal_id, spec_id, root_event_id)",
    "CREATE UNIQUE INDEX uq_gpe_apply ON goal_progress_events (spec_id, daily_life_event_id, performed_on) WHERE kind = 'apply'",
    "CREATE UNIQUE INDEX uq_gpe_successor ON goal_progress_events (user_id, goal_id, previous_goal_event_id) WHERE previous_goal_event_id IS NOT NULL",
)


def upgrade():
    op.create_unique_constraint('uq_gdl_owner_pair_id','goal_daily_links',
        ['user_id','goal_id','daily_life_event_id','id'])
    for sql in FROZEN_DDL:op.execute(sa.text(sql))


def downgrade():
    if context.is_offline_mode():raise RuntimeError('Online empty-table verification required')
    if op.get_bind().scalar(sa.text('SELECT EXISTS (SELECT 1 FROM goal_progress_events) OR EXISTS (SELECT 1 FROM goal_progress_specs)')):
        raise RuntimeError('Populated progress history downgrade refused')
    op.drop_table('goal_progress_events')
    op.drop_table('goal_progress_specs')
    op.drop_constraint('uq_gdl_owner_pair_id','goal_daily_links',type_='unique')
