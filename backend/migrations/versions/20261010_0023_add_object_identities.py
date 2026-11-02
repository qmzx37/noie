"""Add explicit object identities, aliases and links without existing-data changes."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261010_0023"
down_revision = "20261009_0022"
branch_labels = None
depends_on = None


def _columns():
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_action_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(20), server_default=sa.text("'active'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _keys(table, action_name):
    return [
        sa.PrimaryKeyConstraint("id", name="pk_" + table),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT", name="fk_" + table + "_user_id_users"),
        sa.ForeignKeyConstraint(["agent_action_id"], ["agent_actions.id"], ondelete="RESTRICT", name="fk_" + table + "_agent_action_id_agent_actions"),
        sa.UniqueConstraint("agent_action_id", name=action_name),
    ]


def upgrade():
    op.create_table("object_identities", *_columns(),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        *_keys("object_identities", "uq_object_identities_action"),
        sa.CheckConstraint("kind IN ('person','place','thing','project')", name="ck_object_identities_kind"),
        sa.CheckConstraint("status IN ('active','archived')", name="ck_object_identities_status"),
        sa.CheckConstraint("revision >= 1", name="ck_object_identities_revision"),
    )
    op.create_index("ix_object_identities_user_created_id", "object_identities", ["user_id", "created_at", "id"])
    op.create_table("object_aliases", *_columns(),
        sa.Column("identity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(500), nullable=False),
        sa.Column("naming_basis", sa.String(20), nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("supersedes_alias_id", postgresql.UUID(as_uuid=True), nullable=True),
        *_keys("object_aliases", "uq_object_aliases_action"),
        sa.ForeignKeyConstraint(["identity_id"], ["object_identities.id"], ondelete="RESTRICT", name="fk_object_aliases_identity_id_object_identities"),
        sa.ForeignKeyConstraint(["supersedes_alias_id"], ["object_aliases.id"], ondelete="RESTRICT", name="fk_object_aliases_supersedes_alias_id_object_aliases"),
        sa.UniqueConstraint("supersedes_alias_id", name="uq_object_aliases_supersedes"),
        sa.CheckConstraint("length(trim(label)) > 0 AND length(label) <= 500", name="ck_object_aliases_label"),
        sa.CheckConstraint("naming_basis IN ('user_label','temporary')", name="ck_object_aliases_basis"),
        sa.CheckConstraint("status IN ('active','superseded','retracted')", name="ck_object_aliases_status"),
        sa.CheckConstraint("supersedes_alias_id IS NULL OR supersedes_alias_id != id", name="ck_object_aliases_not_self"),
    )
    op.create_index("uq_object_aliases_active_primary", "object_aliases", ["identity_id"], unique=True,
        postgresql_where=sa.text("status = 'active' AND deleted_at IS NULL AND is_primary = true"))
    op.create_index("uq_object_aliases_active_label", "object_aliases", ["identity_id", "label"], unique=True,
        postgresql_where=sa.text("status = 'active' AND deleted_at IS NULL"))
    op.create_index("ix_object_aliases_user_id", "object_aliases", ["user_id"])
    op.create_table("object_mention_identity_links", *_columns(),
        sa.Column("mention_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("identity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("basis", sa.String(20), server_default=sa.text("'user_confirmed'"), nullable=False),
        sa.Column("supersedes_link_id", postgresql.UUID(as_uuid=True), nullable=True),
        *_keys("object_mention_identity_links", "uq_object_links_action"),
        sa.ForeignKeyConstraint(["mention_id"], ["object_mentions.id"], ondelete="RESTRICT", name="fk_object_mention_identity_links_mention_id_object_mentions"),
        sa.ForeignKeyConstraint(["identity_id"], ["object_identities.id"], ondelete="RESTRICT", name="fk_object_mention_identity_links_identity_id_object_identities"),
        sa.ForeignKeyConstraint(["supersedes_link_id"], ["object_mention_identity_links.id"], ondelete="RESTRICT", name="fk_object_links_supersedes"),
        sa.UniqueConstraint("supersedes_link_id", name="uq_object_links_supersedes"),
        sa.CheckConstraint("basis = 'user_confirmed'", name="ck_object_links_basis"),
        sa.CheckConstraint("status IN ('active','superseded','retracted')", name="ck_object_links_status"),
        sa.CheckConstraint("supersedes_link_id IS NULL OR supersedes_link_id != id", name="ck_object_links_not_self"),
    )
    op.create_index("uq_object_links_active_mention", "object_mention_identity_links", ["mention_id"], unique=True,
        postgresql_where=sa.text("status = 'active' AND deleted_at IS NULL"))
    op.create_index("ix_object_links_identity_id", "object_mention_identity_links", ["identity_id"])
    op.create_index("ix_object_links_user_id", "object_mention_identity_links", ["user_id"])


def downgrade():
    """Only new identity data is removed; original mentions/messages/activities remain."""
    op.drop_table("object_mention_identity_links")
    op.drop_table("object_aliases")
    op.drop_table("object_identities")
