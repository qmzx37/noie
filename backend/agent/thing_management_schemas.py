"""Explicit Thing operations; revisions bind approval to a precise prior state."""

import hashlib
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from agent.object_reference_schemas import SourceSpan


LINK_TOOL = "link_thing_identity_mention"
ADD_ALIAS_TOOL = "add_thing_identity_alias"
PRIMARY_TOOL = "set_thing_primary_alias"
DETAIL_TOOL = "record_thing_detail"
EXPERIENCE_TOOL = "link_thing_usage_experience"


class ThingOperationArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identity_id: UUID
    expected_revision: int = Field(strict=True, ge=1)


class LinkThingMentionArguments(ThingOperationArguments):
    mention_id: UUID


class AddThingAliasArguments(ThingOperationArguments):
    alias: str = Field(min_length=1, max_length=500)
    naming_basis: Literal["user_label", "temporary"]

    @field_validator("alias")
    @classmethod
    def nonblank_alias(cls, value):
        from agent.object_identity_schemas import CreateObjectIdentityArguments
        return CreateObjectIdentityArguments.nonblank_alias(value)


class SetThingPrimaryAliasArguments(ThingOperationArguments):
    alias_id: UUID


class RecordThingDetailArguments(ThingOperationArguments):
    field: Literal["product_name", "model", "purchase_time", "feature"]
    value: str | None = Field(default=None, min_length=1, max_length=500)
    evidence_span: SourceSpan
    value_span: SourceSpan | None = None
    supersedes_record_id: UUID | None = None


class LinkThingUsageArguments(ThingOperationArguments):
    label: str = Field(min_length=1, max_length=500)
    source_span: SourceSpan
    behavior_span: SourceSpan
    activity_id: UUID | None = None


ARGUMENTS = {LINK_TOOL: LinkThingMentionArguments, ADD_ALIAS_TOOL: AddThingAliasArguments,
             PRIMARY_TOOL: SetThingPrimaryAliasArguments, DETAIL_TOOL: RecordThingDetailArguments,
             EXPERIENCE_TOOL: LinkThingUsageArguments}


class ThingOperationReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identity_id: UUID
    revision: StrictInt = Field(ge=2)
    record_id: UUID
    created: StrictBool


def thing_operation_binding(tool, arguments, *, user_id, conversation_id, message_id):
    checked = ARGUMENTS[tool].model_validate(arguments)
    if any(value is None for value in (user_id, conversation_id, message_id)):
        raise ValueError("invalid_thing_approval")
    snapshot = dict(tool=tool, arguments=checked.model_dump(mode="json"), user_id=str(user_id),
                    conversation_id=str(conversation_id), message_id=str(message_id))
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bound_thing_operation_arguments(action):
    if action.tool_name not in ARGUMENTS:
        raise ValueError("invalid_thing_approval")
    checked = ARGUMENTS[action.tool_name].model_validate(action.arguments)
    expected = thing_operation_binding(action.tool_name, action.arguments, user_id=action.user_id,
        conversation_id=action.conversation_id, message_id=action.message_id)
    if (action.intent != action.tool_name or action.action_type != "object" or action.mode != "execute"
            or action.requires_confirmation is not True or action.confirmation_id is None
            or not isinstance(action.metadata_, dict) or action.metadata_.get("thing_binding") != expected):
        raise ValueError("invalid_thing_approval")
    return checked
