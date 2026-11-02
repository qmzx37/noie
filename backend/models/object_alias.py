"""User labels, including temporary names; equal labels do not imply identity."""

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from models.common import SoftDeleteMixin, TimestampMixin


class ObjectAlias(SoftDeleteMixin, TimestampMixin, Base):
    __tablename__ = "object_aliases"
    __table_args__ = (
        UniqueConstraint("agent_action_id", name="uq_object_aliases_action"),
        UniqueConstraint("supersedes_alias_id", name="uq_object_aliases_supersedes"),
        CheckConstraint("length(trim(label)) > 0 AND length(label) <= 500", name="ck_object_aliases_label"),
        CheckConstraint("naming_basis IN ('user_label','temporary')", name="ck_object_aliases_basis"),
        CheckConstraint("status IN ('active','superseded','retracted')", name="ck_object_aliases_status"),
        CheckConstraint("supersedes_alias_id IS NULL OR supersedes_alias_id != id", name="ck_object_aliases_not_self"),
        Index("uq_object_aliases_active_primary", "identity_id", unique=True,
              postgresql_where=text("status = 'active' AND deleted_at IS NULL AND is_primary = true"),
              sqlite_where=text("status = 'active' AND deleted_at IS NULL AND is_primary = 1")),
        Index("uq_object_aliases_active_label", "identity_id", "label", unique=True,
              postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
              sqlite_where=text("status = 'active' AND deleted_at IS NULL")),
        Index("ix_object_aliases_user_id", "user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_actions.id", ondelete="RESTRICT"), nullable=False)
    label: Mapped[str] = mapped_column(String(500), nullable=False)
    naming_basis: Mapped[str] = mapped_column(String(20), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default=text("'active'"))
    supersedes_alias_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("object_aliases.id", ondelete="RESTRICT"), nullable=True)
