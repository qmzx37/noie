"""A user-confirmed object grouping, not an objectively verified identity."""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from models.common import SoftDeleteMixin, TimestampMixin


class ObjectIdentity(SoftDeleteMixin, TimestampMixin, Base):
    __tablename__ = "object_identities"
    __table_args__ = (
        UniqueConstraint('user_id', 'id', 'kind', name='uq_object_identities_owner_kind'),
        UniqueConstraint("agent_action_id", name="uq_object_identities_action"),
        CheckConstraint("kind IN ('person','place','thing','project')", name="ck_object_identities_kind"),
        CheckConstraint("status IN ('active','archived')", name="ck_object_identities_status"),
        CheckConstraint("revision >= 1", name="ck_object_identities_revision"),
        Index("ix_object_identities_user_created_id", "user_id", "created_at", "id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_actions.id", ondelete="RESTRICT"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default=text("'active'"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
