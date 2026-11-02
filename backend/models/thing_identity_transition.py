"""Append-only approved plans; these rows never claim an applied domain change."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from models.common import TimestampMixin


class ThingIdentityTransition(TimestampMixin, Base):
    __tablename__ = "thing_identity_transitions"
    __table_args__ = (
        UniqueConstraint("agent_action_id", name="uq_thing_transitions_action"),
        CheckConstraint("transition_type IN ('correct_link','merge','split','archive','restore')", name="ck_thing_transitions_type"),
        CheckConstraint("status = 'prepared' AND contract_revision = 1 AND completed_at IS NULL", name="ck_thing_transitions_prepared"),
        CheckConstraint("source_revision >= 1 AND (target_revision IS NULL OR target_revision >= 1)", name="ck_thing_transitions_revisions"),
        CheckConstraint("(target_identity_id IS NULL AND target_revision IS NULL) OR (target_identity_id IS NOT NULL AND target_revision IS NOT NULL AND source_identity_id != target_identity_id)", name="ck_thing_transitions_target"),
        CheckConstraint("item_count >= 1 AND item_count <= 100", name="ck_thing_transitions_item_count"),
        CheckConstraint("length(approval_digest) = 64 AND length(source_digest) = 64", name="ck_thing_transitions_digests"),
        Index("ix_thing_transitions_user_created", "user_id", "created_at", "id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    agent_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_actions.id", ondelete="RESTRICT"), nullable=False)
    source_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    target_identity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"))
    transition_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="prepared", server_default=text("'prepared'"))
    contract_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    source_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    target_revision: Mapped[int | None] = mapped_column(Integer)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    approval_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ThingIdentityTransitionItem(TimestampMixin, Base):
    __tablename__ = "thing_identity_transition_items"
    __table_args__ = (
        ForeignKeyConstraint(["transition_id"], ["thing_identity_transitions.id"], ondelete="RESTRICT", name="fk_thing_transition_items_header"),
        UniqueConstraint("transition_id", "ordinal", name="uq_thing_transition_items_order"),
        UniqueConstraint("transition_id", "record_key", name="uq_thing_transition_items_record"),
        CheckConstraint("ordinal >= 0 AND ordinal < 100", name="ck_thing_transition_items_order"),
        CheckConstraint("(record_type = 'alias' AND alias_id IS NOT NULL AND link_id IS NULL) OR (record_type = 'link' AND link_id IS NOT NULL AND alias_id IS NULL)", name="ck_thing_transition_items_reference"),
        CheckConstraint("reason_code IN ('user_correction','user_grouping','user_separation','user_archive','user_restore')", name="ck_thing_transition_items_reason"),
        Index("ix_thing_transition_items_user", "user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    transition_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    record_key: Mapped[str] = mapped_column(String(42), nullable=False)
    record_type: Mapped[str] = mapped_column(String(10), nullable=False)
    alias_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("object_aliases.id", ondelete="RESTRICT"))
    link_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("object_mention_identity_links.id", ondelete="RESTRICT"))
    before_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    proposed_identity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("object_identities.id", ondelete="RESTRICT"), nullable=False)
    evidence_action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_actions.id", ondelete="RESTRICT"), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(20), nullable=False)
