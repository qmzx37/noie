"""Explicit, user-supplied identity naming; no automatic resolution."""

import hashlib
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateObjectIdentityArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mention_id: UUID
    alias: str = Field(min_length=1, max_length=500)
    naming_basis: Literal["user_label", "temporary"]

    @field_validator("alias")
    @classmethod
    def nonblank_alias(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("invalid_object_alias")
        return value


def object_identity_binding(arguments, *, user_id, conversation_id, message_id):
    checked = CreateObjectIdentityArguments.model_validate(arguments)
    if user_id is None or conversation_id is None or message_id is None:
        raise ValueError("invalid_object_identity_source")
    data = dict(arguments=checked.model_dump(mode="json"), user_id=str(user_id),
                conversation_id=str(conversation_id), message_id=str(message_id))
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False).encode("utf-8")).hexdigest()


def bound_object_identity_arguments(action):
    checked = CreateObjectIdentityArguments.model_validate(action.arguments)
    expected = object_identity_binding(checked.model_dump(mode="json"), user_id=action.user_id,
        conversation_id=action.conversation_id, message_id=action.message_id)
    if (action.tool_name != "create_object_identity_from_mention"
            or action.intent != action.tool_name or action.action_type != "object"
            or action.mode != "execute" or action.requires_confirmation is not True
            or action.confirmation_id is None or not isinstance(action.metadata_, dict)
            or action.metadata_.get("object_identity_binding") != expected):
        raise ValueError("invalid_object_identity_approval")
    return checked
