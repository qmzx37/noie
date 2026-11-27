"""Authenticated app intents, never public internal execution parameters."""

from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field
from agent.object_identity_schemas import CreateObjectIdentityArguments
from agent.thing_reference_schemas import ThingIdentityReference


class AppInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ThingSearch(AppInput):
    query: str = Field(default="", max_length=500)


class ThingRead(AppInput):
    identity_id: UUID


class ThingCreate(CreateObjectIdentityArguments):
    request_id: UUID


class ThingCorrection(AppInput):
    chat_request_id: UUID
    request_id: UUID
    source_identity_id: UUID
    target_identity_id: UUID
    link_id: UUID
    source_revision: int = Field(strict=True, ge=1)
    target_revision: int = Field(strict=True, ge=1)


class ThingDecision(AppInput):
    action_id: UUID
    confirmation_id: UUID
    phase: Literal["create", "prepare", "apply"]
    decision: Literal["approve", "cancel"]


class MentionChoice(AppInput):
    mention_id: UUID
    label: str


class LinkChoice(AppInput):
    link_id: UUID
    label: str


class DetailDisplay(AppInput):
    field: Literal["product_name", "model", "purchase_time", "feature"]
    value: str | None
    knowledge_status: Literal["user_reported", "unknown"]
    is_current: bool


class UsageDisplay(AppInput):
    action: str
    basis: Literal["user_reported"]


class InformationDisplay(AppInput):
    details: list[DetailDisplay]
    experiences: list[UsageDisplay]


class ThingView(AppInput):
    report_state: dict = Field(default_factory=dict)
    reports: list[dict] = Field(default_factory=list,max_length=100)
    reference: ThingIdentityReference
    revision: int
    information: InformationDisplay
    links: list[LinkChoice]
    links_truncated: bool = False


class ThingApproval(AppInput):
    action_id: UUID
    confirmation_id: UUID
    phase: Literal["create", "prepare", "apply"]
    status: str
    subject_label: str
    before: str | None = None
    after: str
    source_revision: int | None = None
    target_revision: int | None = None
    result_verified: bool = False


class ThingCatalog(AppInput):
    identities: list[ThingIdentityReference]
    mentions: list[MentionChoice]
    pending: list[ThingApproval]
    truncated: bool = False
