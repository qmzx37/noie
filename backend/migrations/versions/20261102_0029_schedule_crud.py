"""Schedule CRUD state and idempotent mutation history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261102_0029"
down_revision = "20261026_0028"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("schedules") as batch:
        batch.add_column(sa.Column("location", sa.String(240), nullable=True))
        batch.add_column(sa.Column("status", sa.String(12), server_default=sa.text("'active'"), nullable=False))
        batch.add_column(sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False))
        batch.add_column(sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_check_constraint("ck_schedules_revision_positive", "revision >= 1")
        batch.create_check_constraint("ck_schedules_status_shape", "(status = 'active' AND cancelled_at IS NULL) OR (status = 'cancelled' AND cancelled_at IS NOT NULL)")
    op.create_table("schedule_mutations",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("schedule_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_action_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("operation", sa.String(30), nullable=False),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.Column("arguments_sha256", sa.String(64), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_schedule_mutations"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_schedule_mutations_user_id_users", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["schedule_id"], ["schedules.id"], name="fk_schedule_mutations_schedule_id_schedules", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["agent_action_id"], ["agent_actions.id"], name="fk_schedule_mutations_agent_action_id_agent_actions", ondelete="RESTRICT"),
        sa.UniqueConstraint("agent_action_id", name="uq_schedule_mutations_agent_action_id"),
        sa.CheckConstraint("operation IN ('update_schedule', 'delete_schedule')", name="ck_schedule_mutations_operation"),
        sa.CheckConstraint("resulting_revision = expected_revision + 1 AND expected_revision >= 1", name="ck_schedule_mutations_revision"),
    )


def downgrade():
    raise RuntimeError("Schedule history must not be discarded by automatic downgrade")
