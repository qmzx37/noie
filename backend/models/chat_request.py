"""채팅 요청의 중복 처리 방지와 완료 응답 재사용을 위한 모델입니다."""

from __future__ import annotations

from typing import Any
from datetime import datetime
from uuid import UUID as UUIDValue

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from models.common import TimestampMixin


class ChatRequestRecord(TimestampMixin, Base):
    """한 request_id의 처리 상태와 생성된 원본 메시지를 연결합니다."""

    __tablename__ = "chat_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_chat_requests_status",
        ),
        CheckConstraint("fence_epoch >= 0", name="ck_chat_requests_fence_epoch"),
        CheckConstraint("expired_at IS NULL OR (status = 'failed' AND fence_epoch > 0 "
            "AND assistant_message_id IS NULL AND response IS NULL)", name="ck_chat_requests_expiration"),
        CheckConstraint(
            "(fence_epoch = 0 AND lease_owner IS NULL AND lease_expires_at IS NULL) OR "
            "(fence_epoch > 0 AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="ck_chat_requests_lease_shape",
        ),
    )

    # request_id 자체가 전역 중복 방지 키이므로 별도 숫자 ID를 만들지 않습니다.
    request_id: Mapped[UUIDValue] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
    )
    conversation_id: Mapped[UUIDValue] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # 같은 request_id를 다른 본문에 재사용하는 실수를 감지하기 위한 SHA-256입니다.
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    user_message_id: Mapped[UUIDValue | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="RESTRICT"),
        nullable=True,
        unique=True,
    )
    assistant_message_id: Mapped[UUIDValue | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="RESTRICT"),
        nullable=True,
        unique=True,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="processing",
        server_default=text("'processing'"),
    )
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Epoch zero is legacy, not permission to recover or take over a request.
    lease_owner: Mapped[UUIDValue | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    fence_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Logical terminal marker; immutable delivery material remains on the original Action.
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
