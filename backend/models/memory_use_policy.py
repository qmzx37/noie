"""Owner-bound use-policy events and direct Memory dependencies."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, SmallInteger, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class MemoryUsePolicyEvent(Base):
    __tablename__ = "memory_use_policy_events"
    __table_args__ = (
        ForeignKeyConstraint(["user_id", "target_memory_id"], ["memories.user_id", "memories.id"], ondelete="RESTRICT", name="fk_mem_use_event_target_owner"),
        ForeignKeyConstraint(["user_id", "root_memory_id"], ["memories.user_id", "memories.id"], ondelete="RESTRICT", name="fk_mem_use_event_root_owner"),
        CheckConstraint("actor_user_id = user_id", name="ck_memory_use_events_actor"),
        CheckConstraint("event_kind IN ('POLICY_CHANGE','DERIVED_EFFECT')", name="ck_memory_use_events_kind"),
        CheckConstraint("before_explicit_mask IN (0,1,3) AND after_explicit_mask IN (0,1,3) AND "
                        "before_effective_mask IN (0,1,3) AND after_effective_mask IN (0,1,3)", name="ck_memory_use_events_masks"),
        CheckConstraint("before_revision >= 1 AND after_revision >= before_revision", name="ck_memory_use_events_revision"),
        CheckConstraint("reason_code IN ('owner_restrict','owner_release','dependency_changed')", name="ck_memory_use_events_reason"),
        UniqueConstraint("user_id", "operation_id", "target_memory_id", "event_kind", name="uq_memory_use_events_effect"),
        Index("uq_memory_use_events_operation", "user_id", "operation_id", unique=True,
              postgresql_where=text("event_kind = 'POLICY_CHANGE'"), sqlite_where=text("event_kind = 'POLICY_CHANGE'")),
        Index("ix_memory_use_events_owner_target_time", "user_id", "target_memory_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    operation_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    event_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target_memory_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    root_memory_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="memory-use-v1")
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    before_explicit_mask: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    after_explicit_mask: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    before_effective_mask: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    after_effective_mask: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    before_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    after_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    before_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    after_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class MemoryUseDependency(Base):
    __tablename__ = "memory_use_dependencies"
    __table_args__ = (
        ForeignKeyConstraint(["user_id", "child_memory_id"], ["memories.user_id", "memories.id"], ondelete="RESTRICT", name="fk_mem_use_dep_child_owner"),
        ForeignKeyConstraint(["user_id", "parent_memory_id"], ["memories.user_id", "memories.id"], ondelete="RESTRICT", name="fk_mem_use_dep_parent_owner"),
        CheckConstraint("child_memory_id <> parent_memory_id", name="ck_memory_use_dependencies_self"),
        CheckConstraint("relation_kind IN ('SUPERSEDES','DERIVED','SCOPE_UNRESOLVED')", name="ck_memory_use_dependencies_kind"),
        UniqueConstraint("user_id", "child_memory_id", "parent_memory_id", "parent_scope_key", "child_scope_key",
                         name="uq_memory_use_dependencies_scope"),
        Index("ix_memory_use_dependencies_parent", "user_id", "parent_memory_id", "child_memory_id"),
        Index("ix_memory_use_dependencies_child", "user_id", "child_memory_id", "parent_memory_id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    child_memory_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    parent_memory_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    parent_scope_key: Mapped[str] = mapped_column(String(64), nullable=False)
    child_scope_key: Mapped[str] = mapped_column(String(64), nullable=False)
    relation_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    parent_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    child_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
