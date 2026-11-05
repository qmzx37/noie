"""일정 생성 입력과 읽기 전용 응답 계약입니다."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class CreateScheduleArguments(BaseModel):
    """시간대 추정 없이 명시적인 일정 시각만 허용합니다."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    start_at: AwareDatetime
    end_at: AwareDatetime | None = None
    location: str | None = Field(default=None, max_length=240)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        """공백뿐인 제목은 저장하지 않습니다."""
        if not value.strip():
            raise ValueError("일정 제목은 공백일 수 없습니다.")
        return value

    @model_validator(mode="after")
    def validate_end(self) -> "CreateScheduleArguments":
        """종료 시각은 시작 시각보다 뒤여야 합니다."""
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("end_at은 start_at 이후여야 합니다.")
        return self


class UpdateScheduleArguments(CreateScheduleArguments):
    """승인할 최종 필드 전체와 조회했던 Revision을 전달합니다."""

    schedule_id: UUID
    expected_revision: int = Field(ge=1)


class CancelScheduleArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule_id: UUID
    expected_revision: int = Field(ge=1)


SCHEDULE_ARGUMENTS = {"create_schedule": CreateScheduleArguments,
                      "update_schedule": UpdateScheduleArguments,
                      "delete_schedule": CancelScheduleArguments}


def validate_schedule_action(action_type, intent, mode, arguments, *, allow_unknown=False):
    from agent.schedule_contract import SCHEDULE_ARGUMENTS as all_arguments
    if intent in all_arguments:
        if action_type != "schedule" or mode != "execute":
            raise ValueError("Schedule changes require an execute plan")
        if allow_unknown and arguments is None:
            return
        if type(arguments) is not all_arguments[intent]:
            raise ValueError("Schedule target, revision or arguments are missing")
    elif isinstance(arguments, tuple(all_arguments.values())):
        raise ValueError("Schedule arguments require a Schedule Tool")


class ScheduleResponse(BaseModel):
    """원문 대신 Message FK와 구조화된 일정을 반환합니다."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    message_id: UUID | None
    agent_action_id: UUID
    title: str
    start_at: datetime
    end_at: datetime | None
    location: str | None
    status: str
    revision: int
    cancelled_at: datetime | None
    source: str
    metadata: dict[str, Any] = Field(validation_alias="metadata_")
    created_at: datetime
    updated_at: datetime

    @field_validator("start_at", "end_at", "cancelled_at", "created_at", "updated_at", mode="before")
    @classmethod
    def utc_storage(cls, value):
        # SQLite drops the offset; Schedule writers normalize all new values to UTC.
        return value.replace(tzinfo=timezone.utc) if isinstance(value, datetime) and value.tzinfo is None else value
