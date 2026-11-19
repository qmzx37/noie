"""Explicit pair approvals do not imply verified performance or goal progress."""
from typing import Literal
from uuid import UUID
from pydantic import Field
from agent.lv4.schemas import ContractModel


class LinkGoalDailyArguments(ContractModel):
    goal_id: UUID
    daily_life_event_id: UUID
    evidence_digest: str = Field(pattern=r'^[0-9a-f]{64}$')


class UnlinkGoalDailyArguments(ContractModel):
    link_id: UUID
    evidence_digest: str = Field(pattern=r'^[0-9a-f]{64}$')


LINK_ARGUMENTS = {'link_goal_daily': LinkGoalDailyArguments, 'unlink_goal_daily': UnlinkGoalDailyArguments}


class GoalDailyLinkPreview(ContractModel):
    operation: Literal['link', 'unlink']
    goal_id: UUID
    daily_life_event_id: UUID
    link_id: UUID | None = None
    goal_statement: str | None = None
    goal_kind: Literal['goal', 'dream'] | None = None
    daily_summary: str | None = None
    daily_category: str | None = None
    evidence_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    source_status: Literal['available', 'unverifiable', 'not_disclosed']
    confirmation_required: Literal[True] = True
    performance_verification: Literal['not_independently_verified'] = 'not_independently_verified'
    progress_status: Literal['not_evaluated'] = 'not_evaluated'
    progress_value: None = None
    completion_claim: None = None


class GoalDailyLinkView(ContractModel):
    link_id: UUID
    goal_id: UUID
    daily_life_event_id: UUID
    status: Literal['active', 'unlinked']
    evidence_status: Literal['MATCHED', 'CHANGED', 'UNVERIFIABLE', 'RESTRICTED', 'UNAVAILABLE']
    basis: Literal['user_confirmed'] = 'user_confirmed'
    performance_verification: Literal['not_independently_verified'] = 'not_independently_verified'
    progress_status: Literal['not_evaluated'] = 'not_evaluated'
    progress_value: None = None
    completion_claim: None = None
