"""Atomic relationship writes; existing Action finalization remains a separate step."""
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select
from database import SessionLocal
from models import AgentAction, GoalDailyLink
from agent.executor_registry import ExecutorResult
from agent.goal_daily_link_service import (
    VERSION, GoalDailyLinkError, _owned_link, lock_owner, validate_operation,
)


def execute_goal_daily_link(context, *, before_commit=None):
    if SessionLocal is None:
        raise GoalDailyLinkError('database_unavailable')
    owner, ident = UUID(context.user_id), UUID(context.action_id)
    with SessionLocal() as db:
        try:
            lock_owner(db, owner)
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db, owner)
            action = db.scalar(select(AgentAction).where(AgentAction.action_id == ident,
                AgentAction.user_id == owner).with_for_update())
            if (action is None or action.tool_name != context.tool_name or action.status != 'processing'
                    or action.attempt_count != context.attempt_count or action.confirmation_status != 'confirmed'
                    or action.confirmed_at is None):
                raise GoalDailyLinkError('approved_lease_required')
            args = validate_operation(db, action)
            from agent.goal_progress_card_service import guard_execution
            guard_execution(db,action)
            if action.tool_name == 'link_goal_daily':
                row = db.scalar(select(GoalDailyLink).where(GoalDailyLink.create_action_id == action.id))
                if row is not None:
                    if (row.user_id, row.goal_id, row.daily_life_event_id, row.snapshot_version, row.approved_evidence_sha256) != (
                            owner, args.goal_id, args.daily_life_event_id, VERSION, args.evidence_digest):
                        raise GoalDailyLinkError('existing_link_binding_invalid')
                    # Domain commit may precede finalize; even UNLINKED history is terminal.
                    return ExecutorResult(outcome='goal_daily_linked', data={'link_id': str(row.id)})
                validate_operation(db, action, fresh=True, lock=True)
                if db.scalar(select(GoalDailyLink.id).where(GoalDailyLink.user_id == owner,
                    GoalDailyLink.goal_id == args.goal_id, GoalDailyLink.daily_life_event_id == args.daily_life_event_id,
                    GoalDailyLink.status == 'active')) is not None:
                    raise GoalDailyLinkError('pair_already_active')
                row = GoalDailyLink(user_id=owner, goal_id=args.goal_id, daily_life_event_id=args.daily_life_event_id,
                    create_action_id=action.id, basis='user_confirmed', status='active',
                    snapshot_version=VERSION, approved_evidence_sha256=args.evidence_digest)
                db.add(row)
                outcome = 'goal_daily_linked'
            else:
                row = _owned_link(db, owner, args.link_id, lock=True)
                if row.status == 'unlinked':
                    return ExecutorResult(outcome='goal_daily_unlinked', data={'link_id': str(row.id)})
                validate_operation(db, action, fresh=True, lock=True)
                row.status = 'unlinked'
                row.unlink_action_id = action.id
                row.unlinked_at = datetime.now(timezone.utc)
                outcome = 'goal_daily_unlinked'
            db.flush()
            if before_commit is not None:
                before_commit()
            guard_schedule_chat(db, owner)
            db.commit()
            return ExecutorResult(outcome=outcome, data={'link_id': str(row.id)})
        except Exception:
            db.rollback()
            raise
