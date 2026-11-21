"""One confirmed Daily revision, existing lease/domain/finalize boundaries."""
from uuid import UUID
from datetime import datetime,timezone
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from database import SessionLocal
from account_write_guard import require_active_account_for_write
from models import AgentAction,DailyLifeEventRevision as Revision
from agent.executor_registry import ExecutorResult
from agent import daily_revision_service as service

def execute_daily_revision(context,*,before_insert=None,before_commit=None):
    if SessionLocal is None:raise service.DailyRevisionError('database_unavailable')
    try:
        with SessionLocal() as db:
            owner=UUID(context.user_id)
            # Exclusive FIRST: derived writers hold the existing shared owner guard
            # while checking provenance and committing. Never upgrade a held SHARE.
            from memory_use_policy_service import _lock_owner
            _lock_owner(db,owner);require_active_account_for_write(db,owner)
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(context.action_id),AgentAction.user_id==owner).with_for_update())
            if (action is None or action.status!='processing' or action.attempt_count!=context.attempt_count or context.tool_name!=service.TOOL
                    or action.lease_expires_at is None or service._aware(action.lease_expires_at)<=datetime.now(timezone.utc)):
                raise service.DailyRevisionError('daily_revision_lease_changed')
            args,meta=service.action_binding(action)
            if action.confirmation_status!='confirmed' or action.confirmed_at is None:raise service.DailyRevisionError('daily_confirmation_required')
            # Existing domain commit may have succeeded before finalize failed.
            prior=db.scalar(select(Revision).where(Revision.agent_action_id==action.id,Revision.user_id==owner))
            if prior is not None:
                service.validate_row(prior,action)
                return ExecutorResult(outcome='daily_revision_recorded',data=dict(revision_id=str(prior.id),sequence=prior.sequence))
            service.action_binding(action,fresh=True)
            view,_=service.target(db,owner,args.daily_life_event_id,lock=True)
            if view.revision_id!=args.expected_revision_id or view.revision_digest!=args.expected_digest:raise service.DailyRevisionError('daily_revision_stale')
            service.sources(db,owner,meta['sources'],strict=True,action_source=action)
            if before_insert:
                before_insert()
                # The production target row remains locked; this hook observes ordered RAM faults.
                current,_=service.target(db,owner,args.daily_life_event_id)
                if current.revision_digest!=args.expected_digest:raise service.DailyRevisionError('daily_revision_stale')
            row=Revision(user_id=owner,daily_life_event_id=args.daily_life_event_id,agent_action_id=action.id,
                sequence=view.revision_sequence+1,previous_revision_id=view.revision_id,operation=args.operation,
                expected_projection_sha256=args.expected_digest,summary_after=args.summary,category_after=args.category)
            db.add(row);db.flush()
            if before_commit:before_commit()
            fresh=db.execute(service._columns(AgentAction).where(AgentAction.id==action.id,AgentAction.user_id==owner)).mappings().one()
            fresh=AgentAction(**dict(fresh));new_args,new_meta=service.action_binding(fresh,fresh=True)
            if (new_args!=args or new_meta!=meta or fresh.status!='processing' or fresh.attempt_count!=context.attempt_count
                    or fresh.lease_expires_at is None or service._aware(fresh.lease_expires_at)<=datetime.now(timezone.utc)):
                raise service.DailyRevisionError('daily_revision_action_changed')
            service.sources(db,owner,meta['sources'],strict=True,action_source=fresh)
            db.commit()
            return ExecutorResult(outcome='daily_revision_recorded',data=dict(revision_id=str(row.id),sequence=row.sequence))
    except SQLAlchemyError as error:raise service.DailyRevisionError('daily_revision_database_failure') from error
