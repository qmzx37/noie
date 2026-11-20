"""Internal GP24 review data, not a public API or a new approval token."""
from typing import Literal
from uuid import UUID
from pydantic import Field
from agent.goal_progress_schemas import Contract, ProgressPreview


class CardReview(Contract):
    version: Literal['goal-progress-card-v1'] = 'goal-progress-card-v1'
    owner: UUID
    request_id: UUID
    goal_id: UUID
    daily_id: UUID
    link_action_id: UUID | None
    existing_link_id: UUID | None
    link_digest: str | None = Field(pattern='^[a-f0-9]{64}$')
    progress: ProgressPreview
    card_digest: str = Field(pattern='^[a-f0-9]{64}$')
