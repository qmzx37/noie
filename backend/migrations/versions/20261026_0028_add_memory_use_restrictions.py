"""Owner-controlled Memory use policies and scoped provenance.

Drain old workers before rollout. This revision does not enable policy writes.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "20261026_0028"
down_revision = "20261025_0027"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("memories",sa.Column("explicit_use_deny_mask",sa.SmallInteger(),nullable=False,server_default="0"))
    op.add_column("memories",sa.Column("effective_use_deny_mask",sa.SmallInteger(),nullable=False,server_default="0"))
    op.add_column("memories",sa.Column("use_policy_revision",sa.BigInteger(),nullable=False,server_default="1"))
    op.add_column("memories",sa.Column("use_policy_rules",pg.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")))
    op.add_column("memory_evidence",sa.Column("use_provenance",pg.JSONB(),nullable=True))
    op.create_unique_constraint("uq_memories_owner_id","memories",["user_id","id"])
    for name,condition in (
        ("ck_memories_explicit_use_mask","explicit_use_deny_mask IN (0,1,3)"),
        ("ck_memories_effective_use_mask","effective_use_deny_mask IN (0,1,3)"),
        ("ck_memories_use_mask_inheritance","(effective_use_deny_mask | explicit_use_deny_mask) = effective_use_deny_mask"),
        ("ck_memories_use_revision","use_policy_revision >= 1"),
        ("ck_memories_use_rules_object","jsonb_typeof(use_policy_rules) = 'object'"),
    ):
        op.create_check_constraint(name,"memories",condition)
    op.create_check_constraint("ck_memory_evidence_use_provenance_object","memory_evidence",
                               "use_provenance IS NULL OR jsonb_typeof(use_provenance) = 'object'")
    op.create_table("memory_use_policy_events",
        sa.Column("id",pg.UUID(as_uuid=True),primary_key=True),
        sa.Column("user_id",pg.UUID(as_uuid=True),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("actor_user_id",pg.UUID(as_uuid=True),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("operation_id",pg.UUID(as_uuid=True),nullable=False),
        sa.Column("event_kind",sa.String(20),nullable=False),
        sa.Column("target_memory_id",pg.UUID(as_uuid=True),nullable=False),
        sa.Column("root_memory_id",pg.UUID(as_uuid=True),nullable=False),
        sa.Column("request_sha256",sa.String(64),nullable=False),
        sa.Column("policy_schema_version",sa.String(32),nullable=False),
        sa.Column("reason_code",sa.String(32),nullable=False),
        sa.Column("before_explicit_mask",sa.SmallInteger(),nullable=False),
        sa.Column("after_explicit_mask",sa.SmallInteger(),nullable=False),
        sa.Column("before_effective_mask",sa.SmallInteger(),nullable=False),
        sa.Column("after_effective_mask",sa.SmallInteger(),nullable=False),
        sa.Column("before_revision",sa.BigInteger(),nullable=False),
        sa.Column("after_revision",sa.BigInteger(),nullable=False),
        sa.Column("before_rules",pg.JSONB(),nullable=False),
        sa.Column("after_rules",pg.JSONB(),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id","target_memory_id"],["memories.user_id","memories.id"],ondelete="RESTRICT",name="fk_mem_use_event_target_owner"),
        sa.ForeignKeyConstraint(["user_id","root_memory_id"],["memories.user_id","memories.id"],ondelete="RESTRICT",name="fk_mem_use_event_root_owner"),
        sa.CheckConstraint("actor_user_id = user_id",name="ck_memory_use_events_actor"),
        sa.CheckConstraint("event_kind IN ('POLICY_CHANGE','DERIVED_EFFECT')",name="ck_memory_use_events_kind"),
        sa.CheckConstraint("before_explicit_mask IN (0,1,3) AND after_explicit_mask IN (0,1,3) AND "
                           "before_effective_mask IN (0,1,3) AND after_effective_mask IN (0,1,3)",name="ck_memory_use_events_masks"),
        sa.CheckConstraint("before_revision >= 1 AND after_revision >= before_revision",name="ck_memory_use_events_revision"),
        sa.CheckConstraint("reason_code IN ('owner_restrict','owner_release','dependency_changed')",name="ck_memory_use_events_reason"),
        sa.UniqueConstraint("user_id","operation_id","target_memory_id","event_kind",name="uq_memory_use_events_effect"))
    op.create_index("uq_memory_use_events_operation","memory_use_policy_events",["user_id","operation_id"],unique=True,
                    postgresql_where=sa.text("event_kind = 'POLICY_CHANGE'"))
    op.create_index("ix_memory_use_events_owner_target_time","memory_use_policy_events",["user_id","target_memory_id","created_at","id"])
    op.create_table("memory_use_dependencies",
        sa.Column("id",pg.UUID(as_uuid=True),primary_key=True),
        sa.Column("user_id",pg.UUID(as_uuid=True),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("child_memory_id",pg.UUID(as_uuid=True),nullable=False),
        sa.Column("parent_memory_id",pg.UUID(as_uuid=True),nullable=False),
        sa.Column("parent_scope_key",sa.String(64),nullable=False),
        sa.Column("child_scope_key",sa.String(64),nullable=False),
        sa.Column("relation_kind",sa.String(24),nullable=False),
        sa.Column("parent_content_sha256",sa.String(64),nullable=False),
        sa.Column("child_content_sha256",sa.String(64),nullable=False),
        sa.Column("provenance_sha256",sa.String(64),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["user_id","child_memory_id"],["memories.user_id","memories.id"],ondelete="RESTRICT",name="fk_mem_use_dep_child_owner"),
        sa.ForeignKeyConstraint(["user_id","parent_memory_id"],["memories.user_id","memories.id"],ondelete="RESTRICT",name="fk_mem_use_dep_parent_owner"),
        sa.CheckConstraint("child_memory_id <> parent_memory_id",name="ck_memory_use_dependencies_self"),
        sa.CheckConstraint("relation_kind IN ('SUPERSEDES','DERIVED','SCOPE_UNRESOLVED')",name="ck_memory_use_dependencies_kind"),
        sa.UniqueConstraint("user_id","child_memory_id","parent_memory_id","parent_scope_key","child_scope_key",name="uq_memory_use_dependencies_scope"))
    op.create_index("ix_memory_use_dependencies_parent","memory_use_dependencies",["user_id","parent_memory_id","child_memory_id"])
    op.create_index("ix_memory_use_dependencies_child","memory_use_dependencies",["user_id","child_memory_id","parent_memory_id"])


def downgrade():
    # Downgrade is a structural test only. Do not discard live policy/audit data.
    connection=op.get_bind()
    if connection.execute(sa.text("SELECT 1 FROM memory_use_policy_events LIMIT 1")).first() is not None:
        raise RuntimeError("Memory use policies require a compatible runtime")
    if connection.execute(sa.text("SELECT 1 FROM memory_use_dependencies LIMIT 1")).first() is not None:
        raise RuntimeError("Memory dependencies must be preserved")
    if connection.execute(sa.text("SELECT 1 FROM memories WHERE explicit_use_deny_mask <> 0 OR effective_use_deny_mask <> 0 LIMIT 1")).first() is not None:
        raise RuntimeError("Memory restrictions must be preserved")
    op.drop_table("memory_use_dependencies")
    op.drop_table("memory_use_policy_events")
    op.drop_constraint("ck_memory_evidence_use_provenance_object","memory_evidence",type_="check")
    op.drop_column("memory_evidence","use_provenance")
    for name in ("ck_memories_use_rules_object","ck_memories_use_revision","ck_memories_use_mask_inheritance",
                 "ck_memories_effective_use_mask","ck_memories_explicit_use_mask"):
        op.drop_constraint(name,"memories",type_="check")
    op.drop_constraint("uq_memories_owner_id","memories",type_="unique")
    for name in ("use_policy_rules","use_policy_revision","effective_use_deny_mask","explicit_use_deny_mask"):
        op.drop_column("memories",name)
