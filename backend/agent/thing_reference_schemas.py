"""Minimal internal Thing reference, not a source-text or Action response."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ThingIdentityReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    identity_id: UUID
    kind: Literal["thing"] = "thing"
    primary_alias: str = Field(min_length=1, max_length=500)
    naming_basis: Literal["user_label", "temporary"]
