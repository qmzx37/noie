"""Inactive Apply approval contract; these types do not enable a Gateway Tool."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.thing_transition_schemas import digest

APPLY_TOOL = "apply_thing_link_correction"


class ApplyTransitionArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    transition_id: UUID
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_revision: int = Field(strict=True, ge=1)
    target_revision: int = Field(strict=True, ge=1)


class LinkCorrectionPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    transition_id: UUID
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_identity_id: UUID
    target_identity_id: UUID
    old_link_id: UUID
    mention_id: UUID
    source_revision: int = Field(strict=True, ge=1)
    target_revision: int = Field(strict=True, ge=1)
    domain_applied: Literal[False] = False


class ApplyReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    application_id: UUID
    transition_id: UUID
    source_identity_id: UUID
    target_identity_id: UUID
    source_before_revision: int = Field(strict=True, ge=1)
    source_after_revision: int = Field(strict=True, ge=2)
    target_before_revision: int = Field(strict=True, ge=1)
    target_after_revision: int = Field(strict=True, ge=2)
    affected_records: Literal[1] = 1
    contract_revision: Literal[1] = 1
    domain_applied: Literal[True] = True

    @model_validator(mode="after")
    def exact_revision_steps(self):
        if (self.source_identity_id == self.target_identity_id
                or self.source_after_revision != self.source_before_revision + 1
                or self.target_after_revision != self.target_before_revision + 1):
            raise ValueError("invalid_apply_receipt")
        return self


def apply_binding(arguments, *, user_id, conversation_id, message_id):
    args = ApplyTransitionArguments.model_validate(arguments)
    return digest(dict(tool=APPLY_TOOL, arguments=args.model_dump(mode="json"),
        user_id=str(user_id), conversation_id=str(conversation_id), message_id=str(message_id)))
