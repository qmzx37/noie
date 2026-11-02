"""Separate committed Apply history; a prepared plan is never rewritten."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from models.common import TimestampMixin


class ThingTransitionApplication(TimestampMixin, Base):
    __tablename__ = "thing_transition_applications"
    __table_args__ = (
        UniqueConstraint("transition_id", name="uq_thing_applications_plan"),
        UniqueConstraint("agent_action_id", name="uq_thing_applications_action"),
        CheckConstraint("status = 'applied' AND contract_revision = 1 AND completed_at IS NOT NULL", name="ck_thing_applications_completed"),
        CheckConstraint("source_identity_id != target_identity_id AND source_before_revision >= 1 AND target_before_revision >= 1 AND source_after_revision = source_before_revision + 1 AND target_after_revision = target_before_revision + 1", name="ck_thing_applications_revisions"),
        CheckConstraint("transition_type = 'correct_link' AND item_count = 1", name="ck_thing_applications_single_link"),
        CheckConstraint("length(plan_digest) = 64 AND length(approval_digest) = 64 AND length(source_digest) = 64", name="ck_thing_applications_digests"),
        Index("ix_thing_applications_user_created", "user_id", "created_at", "id"),
        Index("ix_thing_applications_source", "source_identity_id"),
        Index("ix_thing_applications_target", "target_identity_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    transition_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("thing_identity_transitions.id", ondelete="RESTRICT"), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_actions.id", ondelete="RESTRICT"), nullable=False)
    source_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    target_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    transition_type: Mapped[str] = mapped_column(String(20), nullable=False, default="correct_link", server_default=text("'correct_link'"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="applied", server_default=text("'applied'"))
    contract_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    source_before_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_after_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    target_before_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    target_after_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    plan_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ThingTransitionApplicationItem(TimestampMixin, Base):
    __tablename__ = "thing_transition_application_items"
    __table_args__ = (
        UniqueConstraint("application_id", "ordinal", name="uq_thing_application_items_order"),
        UniqueConstraint("transition_item_id", name="uq_thing_application_items_plan_item"),
        UniqueConstraint("old_link_id", name="uq_thing_application_items_old_link"),
        UniqueConstraint("new_link_id", name="uq_thing_application_items_new_link"),
        CheckConstraint("ordinal = 0 AND old_link_id != new_link_id AND before_identity_id != after_identity_id", name="ck_thing_application_items_single_link"),
        Index("ix_thing_application_items_user", "user_id"),
        Index("ix_thing_application_items_before", "before_identity_id"),
        Index("ix_thing_application_items_after", "after_identity_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    application_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("thing_transition_applications.id", ondelete="RESTRICT"), nullable=False)
    transition_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("thing_identity_transition_items.id", ondelete="RESTRICT"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    old_link_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_mention_identity_links.id", ondelete="RESTRICT"), nullable=False)
    new_link_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_mention_identity_links.id", ondelete="RESTRICT"), nullable=False)
    before_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    after_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
