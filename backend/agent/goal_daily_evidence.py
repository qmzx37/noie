"""Internal, owner-only, read-only Goal/Daily/Behavior inspection. No public route."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from auth_context import AuthPrincipal
from memory_privacy import automatic_memory_allowed
from memory_use_policy_service import MemoryUseDenied, canonical_source_predicate, source_view
from models.agent_action import AgentAction
from models.daily_life_event import DailyLifeEvent
from models.dream_goal import DreamGoal
from models.message import Message
from models.user import User
from agent.behavior_service import analyze_owned_behavior
from agent.declared_record_binding import validate_declared_record
from agent.goal_daily_evidence_schemas import DailyEvidence, GoalDailyInspection, GoalEvidence, RecordSource
from agent.schedule_evidence_snapshot import ScheduleReadUnavailable, readonly_session


def _aware(value):
    return value if value is not None and value.utcoffset() is not None else None


def _source(row, action, message):
    return RecordSource(action_id=action.action_id, action_status=action.status,
        conversation_id=row.conversation_id, message_id=row.message_id,
        observed_at=_aware(message.created_at), recorded_at=_aware(row.created_at))


def inspect_goal_daily_evidence(factory, principal, goal_id, daily_life_event_id):
    """IDs select evidence to inspect, not consent to persist a causal/goal link.

    Existing SELF_ANALYSIS restrictions apply to this owner-only inspection.
    No Recommendation transmission grant or tracked usage sidecar is created.
    """
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, 'Authentication required')
    if not isinstance(goal_id, UUID) or not isinstance(daily_life_event_id, UUID):
        raise HTTPException(422, 'Invalid evidence identifier')
    result = dict(goal_id=goal_id, daily_life_event_id=daily_life_event_id)
    try:
        with readonly_session(factory) as db:
            if db.scalar(select(User.id).where(User.id == principal.user_id, User.deleted_at.is_(None))) is None:
                raise HTTPException(404, 'Evidence not found')
            checked = []
            for model, ident in ((DreamGoal, goal_id), (DailyLifeEvent, daily_life_event_id)):
                row = db.scalar(select(model).where(model.id == ident, model.user_id == principal.user_id))
                if row is None:
                    raise HTTPException(404, 'Evidence not found')
                action = db.get(AgentAction, row.agent_action_id)
                if action is None or action.user_id != principal.user_id:
                    raise HTTPException(404, 'Evidence not found')
                try:
                    validate_declared_record(db, action, item=row, completed=action.status == 'completed')
                except (ValueError, TypeError):
                    raise HTTPException(404, 'Evidence not found') from None
                checked.append((model, row, action))
            if any(row.message_id is None or action.status != 'completed' for _, row, action in checked):
                return GoalDailyInspection(status='unverifiable', **result)
            messages = []
            as_of = datetime.now(timezone.utc)  # Policy read cutoff, never the reported action's time.
            for model, row, action in checked:
                allowed = db.scalar(select(model.id).where(model.id == row.id,
                    canonical_source_predicate(model, principal.user_id, as_of, 'SELF_ANALYSIS')))
                if allowed is None:
                    raise HTTPException(403, 'Evidence use is not permitted')
                message = db.get(Message, row.message_id)
                view, _ = source_view(db, principal.user_id, message, 'SELF_ANALYSIS', track=False)
                if view != message.content:
                    raise HTTPException(403, 'Evidence use is not permitted')
                if not automatic_memory_allowed(message.content):
                    return GoalDailyInspection(status='privacy_restricted', **result)
                messages.append(message)
            goal, daily = checked[0][1], checked[1][1]
            if not automatic_memory_allowed(goal.statement) or not automatic_memory_allowed(daily.summary):
                return GoalDailyInspection(status='privacy_restricted', **result)
            behavior = analyze_owned_behavior(db, daily.message_id, principal, expected_text=messages[1].content.strip())
            if behavior.reason == 'privacy_restricted':
                return GoalDailyInspection(status='privacy_restricted', **result)
            return GoalDailyInspection(**result,
                status='verified_read_only' if behavior.reason == 'recognized' else 'no_explicit_behavior',
                goal=GoalEvidence(id=goal.id, statement=goal.statement, kind=goal.kind,
                    source=_source(goal, checked[0][2], messages[0])),
                daily=DailyEvidence(id=daily.id, summary=daily.summary, category=daily.category,
                    source=_source(daily, checked[1][2], messages[1])), behaviors=behavior)
    except MemoryUseDenied:
        raise HTTPException(403, 'Evidence use is not permitted') from None
    except (SQLAlchemyError, ScheduleReadUnavailable, ValueError, TypeError, KeyError):
        raise HTTPException(503, 'Evidence is unavailable') from None
