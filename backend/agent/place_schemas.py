"""Place의 방문, 현재 장소, 선호와 읽기 응답 계약입니다."""

from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class CurrentSituation(BaseModel):
    """A bounded user report, not a sensor observation or a permanent Memory."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    place: str | None = Field(default=None, max_length=60)
    activity: str | None = Field(default=None, max_length=60)
    last_reported_activity: str | None = Field(default=None, max_length=60)
    temporal_status: Literal["current", "unknown"] = "unknown"
    reason: Literal["reported", "departed", "expired", "pending", "ambiguous_order", "incomplete"]
    reported_at: AwareDatetime | None = None
    basis: Literal["explicit_user_report"] = "explicit_user_report"
    place_event_id: UUID | None = Field(default=None, exclude=True, repr=False)


def explicit_context_statement(source: str) -> dict | None:
    """Only complete self-report forms; labels remain literal source data."""
    from memory_privacy import automatic_memory_allowed

    if not automatic_memory_allowed(source):
        return None
    label = r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9 _-]{0,59}?"
    speaker = r"(?:(?:나는|나|저는) +)?"
    forms = (
        ("present", speaker + rf"지금 +(?P<place>{label})에서 +(?P<activity>{label}) +중이야[.!]?"),
        ("left", speaker + rf"이제 +(?P<place>{label})에서 +나왔어(?:요)?[.!]?"),
        ("present", speaker + rf"지금 +(?P<place>{label})(?:에 있어(?:요)?|이야|야)[.!]?"),
    )
    for change, pattern in forms:
        match = re.fullmatch(pattern, source.strip())
        if match is None:
            continue
        values = {key: value.strip() if value else None for key, value in match.groupdict().items()}
        # An embedded subject, negation or reported speech is not an implicit self-report.
        if any(re.search(r"(?:^|\s)(?:안|못|친구|엄마|아빠|그|그녀)(?:\s|$)|(?:이|가|는|은|만|도|의|라고|라는)\s|아니|않|가정|만약", value)
               for value in values.values() if value):
            return None
        return dict(version="context-v1", change=change, place=values["place"], activity=values.get("activity"))
    return None


class RecordPlaceEventArguments(BaseModel):
    """좌표나 주소 추정 없이 현재 발화에 있는 장소 표현만 받습니다."""

    model_config = ConfigDict(extra="forbid")
    place_name: str = Field(min_length=1, max_length=120)
    kind: Literal["visit", "context", "preference"]
    preference: Literal["like", "dislike"] | None = None
    occurred_at: AwareDatetime | None = None

    @field_validator("place_name")
    @classmethod
    def validate_place_name(cls, value: str) -> str:
        """공백이나 지시어만 있는 장소를 거부하고 원래 표현은 유지합니다."""
        if not value.strip() or value.strip() in {"거기", "저기", "여기", "그 장소", "이곳", "그곳", "저곳"}:
            raise ValueError("현재 발화에서 식별 가능한 장소가 필요합니다.")
        return value

    @model_validator(mode="after")
    def validate_preference(self) -> "RecordPlaceEventArguments":
        """선호에만 방향을 요구하고 방문/현재 장소에 선호를 섞지 않습니다."""
        if (self.kind == "preference") != (self.preference is not None):
            raise ValueError("preference는 kind=preference일 때만 반드시 지정합니다.")
        return self


class PlaceEventResponse(BaseModel):
    """원문 대신 Message 근거와 구조화된 결과를 반환합니다."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    message_id: UUID | None
    agent_action_id: UUID
    place_name: str
    kind: Literal["visit", "context", "preference"]
    preference: Literal["like", "dislike"] | None
    occurred_at: datetime | None
    source: str
    metadata: dict[str, Any] = Field(validation_alias="metadata_")
    created_at: datetime
    updated_at: datetime
