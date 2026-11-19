"""Owner-selected inspection is neither a saved association nor goal progress."""
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from agent.behavior_schemas import BehaviorAnalysis
from agent.lv4.schemas import ContractModel
from agent.tool_schemas import PlanStatus


class RecordSource(ContractModel):
    action_id: UUID
    action_status: PlanStatus
    conversation_id: UUID | None
    message_id: UUID | None
    observed_at: AwareDatetime | None
    recorded_at: AwareDatetime | None


class GoalEvidence(ContractModel):
    id: UUID
    statement: str = Field(min_length=1, max_length=300)
    kind: Literal['dream', 'goal']
    source: RecordSource


class DailyEvidence(ContractModel):
    id: UUID
    summary: str = Field(min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=50)
    source: RecordSource


class GoalDailyInspection(ContractModel):
    goal_id: UUID
    daily_life_event_id: UUID
    status: Literal['verified_read_only', 'unverifiable', 'no_explicit_behavior', 'privacy_restricted']
    goal: GoalEvidence | None = None
    daily: DailyEvidence | None = None
    behaviors: BehaviorAnalysis | None = None
    association_basis: Literal['caller_selected_not_confirmed_or_saved'] = 'caller_selected_not_confirmed_or_saved'
    progress_status: Literal['not_evaluated'] = 'not_evaluated'
    progress_value: None = None
    completion_claim: None = None
    writes: Literal[False] = False
    model_allowed: Literal[False] = False
    execution_allowed: Literal[False] = False
