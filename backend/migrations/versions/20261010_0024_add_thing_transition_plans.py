"""Add dormant Thing transition plans; no existing data or domain FK is changed."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261010_0024"
down_revision = "20261010_0023"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("thing_identity_transitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("agent_action_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_identity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_identity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("transition_type", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), server_default=sa.text("'prepared'"), nullable=False),
        sa.Column("contract_revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("source_revision", sa.Integer(), nullable=False),
        sa.Column("target_revision", sa.Integer(), nullable=True),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("approval_digest", sa.String(64), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["agent_action_id"], ["agent_actions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["source_identity_id"], ["object_identities.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_identity_id"], ["object_identities.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("agent_action_id", name="uq_thing_transitions_action"),
        sa.CheckConstraint("transition_type IN ('correct_link','merge','split','archive','restore')", name="ck_thing_transitions_type"),
        sa.CheckConstraint("status = 'prepared' AND contract_revision = 1 AND completed_at IS NULL", name="ck_thing_transitions_prepared"),
        sa.CheckConstraint("source_revision >= 1 AND (target_revision IS NULL OR target_revision >= 1)", name="ck_thing_transitions_revisions"),
        sa.CheckConstraint("(target_identity_id IS NULL AND target_revision IS NULL) OR (target_identity_id IS NOT NULL AND target_revision IS NOT NULL AND source_identity_id != target_identity_id)", name="ck_thing_transitions_target"),
        sa.CheckConstraint("item_count >= 1 AND item_count <= 100", name="ck_thing_transitions_item_count"),
        sa.CheckConstraint("length(approval_digest) = 64 AND length(source_digest) = 64", name="ck_thing_transitions_digests"),
    )
    op.create_index("ix_thing_transitions_user_created", "thing_identity_transitions", ["user_id", "created_at", "id"])
    op.create_table("thing_identity_transition_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("transition_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("record_key", sa.String(42), nullable=False),
        sa.Column("record_type", sa.String(10), nullable=False),
        sa.Column("alias_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("link_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("before_identity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposed_identity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("evidence_action_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason_code", sa.String(20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["transition_id"], ["thing_identity_transitions.id"], ondelete="RESTRICT", name="fk_thing_transition_items_header"),
        sa.ForeignKeyConstraint(["alias_id"], ["object_aliases.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["link_id"], ["object_mention_identity_links.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["before_identity_id"], ["object_identities.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["proposed_identity_id"], ["object_identities.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["evidence_action_id"], ["agent_actions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("transition_id", "ordinal", name="uq_thing_transition_items_order"),
        sa.UniqueConstraint("transition_id", "record_key", name="uq_thing_transition_items_record"),
        sa.CheckConstraint("ordinal >= 0 AND ordinal < 100", name="ck_thing_transition_items_order"),
        sa.CheckConstraint("(record_type = 'alias' AND alias_id IS NOT NULL AND link_id IS NULL) OR (record_type = 'link' AND link_id IS NOT NULL AND alias_id IS NULL)", name="ck_thing_transition_items_reference"),
        sa.CheckConstraint("reason_code IN ('user_correction','user_grouping','user_separation','user_archive','user_restore')", name="ck_thing_transition_items_reason"),
    )
    op.create_index("ix_thing_transition_items_user", "thing_identity_transition_items", ["user_id"])


def downgrade():
    # Destructive rollback is deliberately unavailable for immutable history.
    raise RuntimeError("transition_history_downgrade_requires_separate_review")
