"""Add explicit request authority. Existing records remain legacy epoch zero."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261024_0026"
down_revision = "20261011_0025"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_requests", sa.Column("lease_owner", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("chat_requests", sa.Column("fence_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("0")))
    op.add_column("chat_requests", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_chat_requests_fence_epoch", "chat_requests", "fence_epoch >= 0")
    op.create_check_constraint("ck_chat_requests_lease_shape", "chat_requests",
        "(fence_epoch = 0 AND lease_owner IS NULL AND lease_expires_at IS NULL) OR "
        "(fence_epoch > 0 AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)")


def downgrade():
    # Never silently discard already-issued authority during a downgrade.
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM chat_requests WHERE fence_epoch > 0) "
               "THEN RAISE EXCEPTION 'chat lease drain and explicit downgrade review required'; END IF; END $$")
    op.drop_constraint("ck_chat_requests_lease_shape", "chat_requests", type_="check")
    op.drop_constraint("ck_chat_requests_fence_epoch", "chat_requests", type_="check")
    op.drop_column("chat_requests", "lease_expires_at")
    op.drop_column("chat_requests", "fence_epoch")
    op.drop_column("chat_requests", "lease_owner")
