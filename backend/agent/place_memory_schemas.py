"""Explicit Place operations, never inferred from an identity-preview response."""
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator
from agent.place_schemas import RecordPlaceEventArguments

TOOL = 'manage_place_memory'
KEY = 'place_memory_binding_v1'


class PlaceMemoryArguments(BaseModel):
    model_config = ConfigDict(extra='forbid')
    place_event_id: UUID
    operation: Literal['link','create_identity','add_alias','set_primary','correct_report','change_preference','withdraw']
    expected_link_revision: int = Field(strict=True,ge=0)
    expected_report_revision: int = Field(strict=True,ge=0)
    identity_id: UUID | None = None
    expected_identity_revision: int | None = Field(default=None,strict=True,ge=1)
    alias: str | None = Field(default=None,min_length=1,max_length=120)
    alias_id: UUID | None = None
    replacement: RecordPlaceEventArguments | None = None

    @model_validator(mode='after')
    def shape(self):
        target = self.operation in {'link','add_alias','set_primary'}
        if target != (self.identity_id is not None and self.expected_identity_revision is not None):
            raise ValueError('place_explicit_identity_required')
        if not target and (self.identity_id is not None or self.expected_identity_revision is not None):
            raise ValueError('place_unexpected_identity')
        if (self.operation in {'create_identity','add_alias'}) != (self.alias is not None):
            raise ValueError('place_alias_shape')
        if self.alias is not None and not self.alias.strip():
            raise ValueError('place_alias_blank')
        if (self.operation == 'set_primary') != (self.alias_id is not None):
            raise ValueError('place_primary_shape')
        if (self.operation in {'correct_report','change_preference'}) != (self.replacement is not None):
            raise ValueError('place_revision_shape')
        if self.operation == 'change_preference' and self.replacement.kind != 'preference':
            raise ValueError('place_preference_required')
        return self
