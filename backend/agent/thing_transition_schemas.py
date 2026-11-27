"""Dormant plan contract, deliberately separate from single-Identity A/B receipts."""

import hashlib
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

PREPARE_TOOL = "prepare_thing_identity_transition"
REASONS = dict(correct_link="user_correction", merge="user_grouping", split="user_separation",
               archive="user_archive", restore="user_restore")


class AffectedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    record_type: Literal["alias", "link"]
    record_id: UUID
    before_identity_id: UUID
    proposed_identity_id: UUID
    evidence_action_id: UUID
    reason_code: Literal["user_correction", "user_grouping", "user_separation", "user_archive", "user_restore"]


class TransitionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    transition_type: Literal["correct_link", "merge", "split", "archive", "restore"]
    source_identity_id: UUID
    source_revision: int = Field(strict=True, ge=1)
    target_identity_id: UUID | None = None
    target_revision: int | None = Field(default=None, strict=True, ge=1)
    items: tuple[AffectedRecord, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def complete_plan(self):
        ids = {self.source_identity_id}
        if (self.target_identity_id is None) != (self.target_revision is None):
            raise ValueError("invalid_transition_plan")
        if self.target_identity_id is not None:
            if self.target_identity_id in ids:
                raise ValueError("invalid_transition_plan")
            ids.add(self.target_identity_id)
        if self.transition_type in {"merge", "split", "correct_link"} and len(ids) != 2:
            raise ValueError("invalid_transition_plan")
        if self.transition_type in {"archive", "restore"} and len(ids) != 1:
            raise ValueError("invalid_transition_plan")
        keys = {(i.record_type, i.record_id) for i in self.items}
        if len(keys) != len(self.items) or any(i.before_identity_id not in ids
                or i.proposed_identity_id not in ids or i.reason_code != REASONS[self.transition_type]
                for i in self.items):
            raise ValueError("invalid_transition_plan")
        return self


class TransitionReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    transition_id: UUID
    status: Literal["prepared"] = "prepared"
    contract_revision: Literal[1] = 1
    affected_records: int = Field(strict=True, ge=1, le=100)
    domain_applied: Literal[False] = False


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def transition_binding(plan, *, user_id, conversation_id, message_id, source_digest):
    checked = TransitionPlan.model_validate(plan)
    return digest(dict(tool=PREPARE_TOOL, arguments=checked.model_dump(mode="json"),
        user_id=str(user_id), conversation_id=str(conversation_id), message_id=str(message_id),
        source_digest=source_digest))
