"""Atomic progress domain writes; Action finalization remains a separate commit."""
from datetime import datetime, timezone
from uuid import UUID, uuid4
from sqlalchemy import select
from database import SessionLocal
from models import AgentAction, GoalDailyLink
from models.goal_progress_spec import GoalProgressSpec
from models.goal_progress_event import GoalProgressEvent
from agent.executor_registry import ExecutorResult
from agent import goal_progress_service as service


def execute_goal_progress(context,*,before_commit=None):
    if SessionLocal is None: raise service.GoalProgressError('database_unavailable')
    owner,action_id=UUID(context.user_id),UUID(context.action_id)
    with SessionLocal() as db:
        try:
            service.lock_owner(db,owner)
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,owner)
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==action_id,AgentAction.user_id==owner).with_for_update())
            if (action is None or context.tool_name!=service.TOOL or action.tool_name!=context.tool_name
                or action.status!='processing' or action.attempt_count!=context.attempt_count
                or action.confirmation_status!='confirmed' or action.confirmed_at is None):
                raise service.GoalProgressError('approved_lease_required')
            args=service.validate_operation(db,action)
            from agent.goal_progress_card_service import guard_execution
            guard_execution(db,action)
            receipt=service.validate_history(db,action,require_result=False)
            if receipt is not None: return ExecutorResult(**receipt)
            _,sha,info=service._compile(db,owner,args,fill=False)
            if sha!=args.evidence_digest: raise service.GoalProgressError('reconfirm_required')
            if args.definition is not None:
                d=args.definition
                db.add(GoalProgressSpec(id=args.spec_id,user_id=owner,goal_id=args.goal_id,version=info['version'],
                    target_quantity=d.target_quantity,unit=d.unit,period_start=d.period_start,period_end=d.period_end,
                    timezone=d.timezone,goal_evidence_sha256=info['goal_sha'],create_action_id=action.id))
                db.flush()
            previous=info['rows'][-1].id if info['rows'] else None
            state=info['state']; identifiers=[]
            for i,e in enumerate(info['resolved_effects']):
                ident=uuid4()
                if e.kind=='set_state': state=e.reported_state_after
                db.add(GoalProgressEvent(id=ident,user_id=owner,goal_id=args.goal_id,spec_id=args.spec_id,
                    goal_sequence=args.expected_head+i+1,previous_goal_event_id=previous,action_id=action.id,
                    effect_index=i,kind=e.kind,daily_life_event_id=e.daily_life_event_id,performed_on=e.performed_on,
                    link_id=e.link_id,root_event_id=ident if e.kind=='apply' else e.root_event_id,
                    previous_bucket_event_id=e.previous_bucket_event_id,quantity_after=e.quantity_after,
                    reported_state_after=state,approved_evidence_sha256=e.evidence_sha256,snapshot_version=service.VERSION))
                db.flush()
                identifiers.append(str(ident));previous=ident
            if args.unlink_link_id is not None:
                link=db.scalar(select(GoalDailyLink).where(GoalDailyLink.id==args.unlink_link_id,
                    GoalDailyLink.user_id==owner).with_for_update())
                link.status='unlinked';link.unlink_action_id=action.id;link.unlinked_at=datetime.now(timezone.utc)
            db.flush()
            if before_commit is not None: before_commit()
            guard_schedule_chat(db,owner)
            db.commit()
            return ExecutorResult(outcome='goal_progress_applied',data={'event_ids':identifiers,'spec_id':str(args.spec_id)})
        except Exception:
            db.rollback()
            raise
