"""Preserve expired Failed requests without deleting delivery material."""
from alembic import op
import sqlalchemy as sa

revision = "20261025_0027"
down_revision = "20261024_0026"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("chat_requests", sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_chat_requests_expiration", "chat_requests",
        "expired_at IS NULL OR (status = 'failed' AND fence_epoch > 0 "
        "AND assistant_message_id IS NULL AND response IS NULL)")

def downgrade():
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM chat_requests WHERE expired_at IS NOT NULL) "
        "THEN RAISE EXCEPTION 'expiration retention review required'; END IF; END $$")
    op.drop_constraint("ck_chat_requests_expiration", "chat_requests", type_="check")
    op.drop_column("chat_requests", "expired_at")
