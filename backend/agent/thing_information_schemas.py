"""Bounded user reports, not inferred product facts or raw source records."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ThingDetailReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: UUID
    field: Literal["product_name", "model", "purchase_time", "feature"]
    value: str | None
    knowledge_status: Literal["user_reported", "unknown"]
    is_current: bool


class ThingUsageReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: UUID
    activity_id: UUID | None
    action: str
    basis: Literal["user_reported"] = "user_reported"


class ThingInformationReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identity_id: UUID
    kind: Literal["thing"] = "thing"
    details: list[ThingDetailReference]
    experiences: list[ThingUsageReference]
