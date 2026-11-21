from typing import Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,model_validator

TOOL='revise_daily_life_event'
KEY='daily_revision_preview_v1'

class DailyRevisionArguments(BaseModel):
    model_config=ConfigDict(extra='forbid')
    daily_life_event_id: UUID
    operation: Literal['correct','withdraw']
    expected_revision_id: UUID | None=None
    expected_digest: str=Field(pattern=r'^[0-9a-f]{64}$')
    summary: str | None=Field(default=None,min_length=1,max_length=200)
    category: str | None=Field(default=None,max_length=50)

    @model_validator(mode='after')
    def shape(self):
        if (self.operation=='correct' and (self.summary is None or not self.summary.strip())) or (
                self.operation=='withdraw' and (self.summary is not None or self.category is not None)):
            raise ValueError('daily_revision_shape_invalid')
        return self
