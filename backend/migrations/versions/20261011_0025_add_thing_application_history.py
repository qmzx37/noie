"""Add separate single-Link Apply history without changing prepared plans."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261011_0025"
down_revision = "20261010_0024"
branch_labels = None
depends_on = None


def _id(name, target=None, *, nullable=False, primary_key=False):
    args = [postgresql.UUID(as_uuid=True)]
    if target is not None:
        args.append(sa.ForeignKey(target, ondelete="RESTRICT"))
    return sa.Column(name, *args, nullable=nullable, primary_key=primary_key,
        server_default=sa.text("gen_random_uuid()") if primary_key else None)


def _timestamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))]


def upgrade():
    op.create_table("thing_transition_applications",
        _id("id", primary_key=True), _id("user_id", "users.id"),
        _id("transition_id", "thing_identity_transitions.id"), _id("agent_action_id", "agent_actions.id"),
        _id("source_identity_id", "object_identities.id"), _id("target_identity_id", "object_identities.id"),
        sa.Column("transition_type", sa.String(20), nullable=False, server_default=sa.text("'correct_link'")),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'applied'")),
        sa.Column("contract_revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("source_before_revision", sa.Integer(), nullable=False),
        sa.Column("source_after_revision", sa.Integer(), nullable=False),
        sa.Column("target_before_revision", sa.Integer(), nullable=False),
        sa.Column("target_after_revision", sa.Integer(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("plan_digest", sa.String(64), nullable=False),
        sa.Column("approval_digest", sa.String(64), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("transition_id", name="uq_thing_applications_plan"),
        sa.UniqueConstraint("agent_action_id", name="uq_thing_applications_action"),
        sa.CheckConstraint("status = 'applied' AND contract_revision = 1 AND completed_at IS NOT NULL", name="ck_thing_applications_completed"),
        sa.CheckConstraint("source_identity_id != target_identity_id AND source_before_revision >= 1 AND target_before_revision >= 1 AND source_after_revision = source_before_revision + 1 AND target_after_revision = target_before_revision + 1", name="ck_thing_applications_revisions"),
        sa.CheckConstraint("transition_type = 'correct_link' AND item_count = 1", name="ck_thing_applications_single_link"),
        sa.CheckConstraint("length(plan_digest) = 64 AND length(approval_digest) = 64 AND length(source_digest) = 64", name="ck_thing_applications_digests"))
    op.create_index("ix_thing_applications_user_created", "thing_transition_applications", ["user_id", "created_at", "id"])
    op.create_index("ix_thing_applications_source", "thing_transition_applications", ["source_identity_id"])
    op.create_index("ix_thing_applications_target", "thing_transition_applications", ["target_identity_id"])
    op.create_table("thing_transition_application_items",
        _id("id", primary_key=True), _id("user_id", "users.id"),
        _id("application_id", "thing_transition_applications.id"),
        _id("transition_item_id", "thing_identity_transition_items.id"),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default=sa.text("0")),
        _id("old_link_id", "object_mention_identity_links.id"), _id("new_link_id", "object_mention_identity_links.id"),
        _id("before_identity_id", "object_identities.id"), _id("after_identity_id", "object_identities.id"),
        *_timestamps(),
        sa.UniqueConstraint("application_id", "ordinal", name="uq_thing_application_items_order"),
        sa.UniqueConstraint("transition_item_id", name="uq_thing_application_items_plan_item"),
        sa.UniqueConstraint("old_link_id", name="uq_thing_application_items_old_link"),
        sa.UniqueConstraint("new_link_id", name="uq_thing_application_items_new_link"),
        sa.CheckConstraint("ordinal = 0 AND old_link_id != new_link_id AND before_identity_id != after_identity_id", name="ck_thing_application_items_single_link"))
    op.create_index("ix_thing_application_items_user", "thing_transition_application_items", ["user_id"])
    op.create_index("ix_thing_application_items_before", "thing_transition_application_items", ["before_identity_id"])
    op.create_index("ix_thing_application_items_after", "thing_transition_application_items", ["after_identity_id"])


def downgrade():
    raise RuntimeError("application_history_requires_separate_review")
