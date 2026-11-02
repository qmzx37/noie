"""An explicit user confirmation kept separate from immutable source mentions."""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from models.common import SoftDeleteMixin, TimestampMixin


class ObjectMentionIdentityLink(SoftDeleteMixin, TimestampMixin, Base):
    __tablename__ = "object_mention_identity_links"
    __table_args__ = (
        UniqueConstraint("agent_action_id", name="uq_object_links_action"),
        UniqueConstraint("supersedes_link_id", name="uq_object_links_supersedes"),
        CheckConstraint("basis = 'user_confirmed'", name="ck_object_links_basis"),
        CheckConstraint("status IN ('active','superseded','retracted')", name="ck_object_links_status"),
        CheckConstraint("supersedes_link_id IS NULL OR supersedes_link_id != id", name="ck_object_links_not_self"),
        Index("uq_object_links_active_mention", "mention_id", unique=True,
              postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
              sqlite_where=text("status = 'active' AND deleted_at IS NULL")),
        Index("ix_object_links_identity_id", "identity_id"),
        Index("ix_object_links_user_id", "user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    mention_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_mentions.id", ondelete="RESTRICT"), nullable=False)
    identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_actions.id", ondelete="RESTRICT"), nullable=False)
    basis: Mapped[str] = mapped_column(String(20), nullable=False, default="user_confirmed", server_default=text("'user_confirmed'"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default=text("'active'"))
    supersedes_link_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("object_mention_identity_links.id", ondelete="RESTRICT", name="fk_object_links_supersedes"), nullable=True)
