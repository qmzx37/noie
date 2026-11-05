"""Approved recurring writes using the existing Action lease and User-first locks."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import UUID
from sqlalchemy import select, update, func
from sqlalchemy.exc import SQLAlchemyError
from account_write_guard import require_active_account_for_write
from agent.schedule_executor import ScheduleExecutionError, ScheduleRevisionConflict, ScheduleOverlapConflict
from agent.schedule_recurrence_schemas import SERIES_ARGUMENTS, SeriesSpec
from agent.schedule_recurrence import (Budget, MAX_SERIES, MAX_SEGMENTS, MAX_EXCEPTIONS, base_occurrence, occurrence_id,
    expand, load_state, overlaps, tombstoned, visible_series)
from agent.schedule_service import find_schedule_conflicts, utc_time
from models import User, AgentAction, Conversation, Message
from models.schedule_series import ScheduleSeries, ScheduleSegment, ScheduleException, ScheduleSeriesMutation


def _source_and_lease(db,context,uid):
    if db.scalar(select(User.id).where(User.id==uid).with_for_update()) is None:raise ScheduleExecutionError
    require_active_account_for_write(db,uid)
    from agent.schedule_chat_guard import guard_schedule_chat
    guard_schedule_chat(db,uid)
    action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(context.action_id),
        AgentAction.user_id==uid).with_for_update())
    if (action is None or action.tool_name!=context.tool_name or action.intent!=context.tool_name
            or action.tool_name not in SERIES_ARGUMENTS or action.action_type!='schedule' or action.mode!='execute'
            or action.status!='processing' or action.attempt_count!=context.attempt_count
            or not action.requires_confirmation or action.confirmation_status!='confirmed'
            or action.lease_expires_at is None or utc_time(action.lease_expires_at)<=datetime.now(timezone.utc)):
        raise ScheduleExecutionError
    if action.conversation_id is not None and db.scalar(select(Conversation.id).where(
            Conversation.id==action.conversation_id,Conversation.user_id==uid,Conversation.deleted_at.is_(None))) is None:
        raise ScheduleExecutionError
    if action.message_id is not None:
        source=db.scalar(select(Message).join(Conversation).where(Message.id==action.message_id,
            Message.user_id==uid,Message.role=='user',Conversation.user_id==uid,Conversation.deleted_at.is_(None)))
        if source is None or (action.conversation_id and source.conversation_id!=action.conversation_id):raise ScheduleExecutionError
    return action


def _check_window(db,uid,root,segments,exceptions,start,until):
    from agent.schedule_recurrence import list_occurrences
    start,until=utc_time(start),utc_time(until)
    if not timedelta(0)<until-start<=timedelta(days=366):
        raise ValueError('Explicit conflict-review window must be 1 second..366 days')
    rows=expand(root,segments,exceptions,start,until)
    if not rows:raise ValueError('Conflict-review window must contain an active occurrence')
    other_series=list_occurrences(db,uid,start,until,exclude_id=root.id)
    for index,row in enumerate(rows):
        if find_schedule_conflicts(db,uid,row['start_at'],row['end_at'],include_series=False):raise ScheduleOverlapConflict
        if any(overlaps(row['start_at'],row['end_at'],other['start_at'],other['end_at']) for other in other_series):raise ScheduleOverlapConflict
        for previous in rows[:index]:
            if overlaps(row['start_at'],row['end_at'],previous['start_at'],previous['end_at']):raise ScheduleOverlapConflict


def execute_series(context,factory,*,before_apply=None,before_commit=None):
    from agent.executor_registry import ExecutorResult
    try:
        with factory() as db:
            uid=UUID(context.user_id)
            action=_source_and_lease(db,context,uid)
            args=SERIES_ARGUMENTS[action.tool_name].model_validate(action.arguments)
            from agent.schedule_preview_service import validate_bound_preview
            validate_bound_preview(db,action,recheck=False)
            digest=hashlib.sha256(json.dumps({'tool':action.tool_name,'args':args.model_dump(mode='json')},
                sort_keys=True,separators=(',',':')).encode()).hexdigest()
            prior=db.scalar(select(ScheduleSeriesMutation).where(ScheduleSeriesMutation.agent_action_id==action.id))
            if prior:
                root=db.scalar(visible_series(uid).where(ScheduleSeries.id==prior.series_id))
                if root is None or prior.arguments_sha256!=digest:raise ScheduleExecutionError
                return ExecutorResult(outcome='schedule_series_applied',data={**prior.result,'applied':False})
            validate_bound_preview(db,action)
            now=datetime.now(timezone.utc)
            if action.tool_name=='create_schedule_series':
                if args.start_at<=now:raise ValueError('Series must start in the future')
                if db.scalar(select(func.count()).select_from(ScheduleSeries).where(ScheduleSeries.user_id==uid))>=MAX_SERIES:
                    raise ValueError('Series capacity reached')
                root=ScheduleSeries(user_id=uid,conversation_id=action.conversation_id,message_id=action.message_id,
                    agent_action_id=action.id,revision=1,status='active',conflict_checked_until=args.conflict_check_until)
                db.add(root);db.flush()
                segment=ScheduleSegment(series_id=root.id,agent_action_id=action.id,revision=1,first_index=1,cancelled=False,
                    spec=SeriesSpec.model_validate(args.model_dump(exclude={'conflict_check_until'})).model_dump(mode='json'))
                db.add(segment);db.flush()
                segments,exceptions=[segment],[]
                _check_window(db,uid,root,segments,exceptions,args.start_at,args.conflict_check_until)
                scope,index,exception_revision='CREATE',None,None
                before={}
            else:
                root=db.scalar(visible_series(uid).where(ScheduleSeries.id==args.series_id).with_for_update(of=ScheduleSeries))
                if root is None or root.status!='active' or root.revision!=args.expected_revision:raise ScheduleRevisionConflict
                segments,exceptions=load_state(db,root)
                scope,index=args.scope,args.occurrence_index
                exception=next((e for e in exceptions if e.occurrence_index==index),None)
                exception_revision=exception.revision if exception else 0
                before={'series_revision':root.revision,'status':root.status,
                        'exception':{'revision':exception.revision,'cancelled':exception.cancelled,
                          'replacement':exception.replacement,'original_start_at':utc_time(exception.original_start_at).isoformat()} if exception else None}
                if index is not None:
                    base=base_occurrence(segments,index,Budget())
                    if tombstoned(root,segments,index) or (exception and exception.cancelled):raise ScheduleRevisionConflict
                else:base=None
                if scope=='THIS_OCCURRENCE' and exception_revision!=args.expected_exception_revision:raise ScheduleRevisionConflict
                cancel=action.tool_name=='cancel_schedule_series'
                if before_apply:before_apply()
                values={'revision':args.expected_revision+1,'updated_at':now}
                if cancel and scope=='ENTIRE_SERIES':values['status']='cancelled'
                if not cancel:values['conflict_checked_until']=args.conflict_check_until
                changed=db.execute(update(ScheduleSeries).where(ScheduleSeries.id==root.id,
                    ScheduleSeries.user_id==uid,ScheduleSeries.revision==args.expected_revision,ScheduleSeries.status=='active')
                    .values(**values).execution_options(synchronize_session=False)).rowcount
                if changed!=1:raise ScheduleRevisionConflict
                root.revision=args.expected_revision+1
                if not cancel:root.conflict_checked_until=args.conflict_check_until
                if cancel and scope=='ENTIRE_SERIES':root.status='cancelled'
                if scope=='THIS_OCCURRENCE':
                    if not cancel:
                        if args.replacement.start_at<=now:raise ValueError('Moved occurrence must be in the future')
                        if args.replacement.end_at and args.replacement.end_at-args.replacement.start_at>timedelta(days=7):
                            raise ValueError('Maximum occurrence duration is 7 days')
                    replacement=None if cancel else args.replacement.model_dump(mode='json')
                    if exception is None:
                        if len(exceptions)>=MAX_EXCEPTIONS:raise ValueError('Exception capacity reached')
                        exception=ScheduleException(series_id=root.id,occurrence_index=index,
                            original_start_at=base['start_at'],revision=1,cancelled=cancel,replacement=replacement,agent_action_id=action.id)
                        db.add(exception);exceptions.append(exception)
                    else:
                        changed=db.execute(update(ScheduleException).where(ScheduleException.id==exception.id,
                            ScheduleException.revision==args.expected_exception_revision,ScheduleException.cancelled.is_(False))
                            .values(revision=exception_revision+1,cancelled=cancel,replacement=replacement,
                                    agent_action_id=action.id,updated_at=now).execution_options(synchronize_session=False)).rowcount
                        if changed!=1:raise ScheduleRevisionConflict
                        db.refresh(exception)
                    exception_revision+=1
                else:
                    if len(segments)>=MAX_SEGMENTS:raise ValueError('Segment history capacity reached')
                    if not cancel and args.replacement.start_at<=now:raise ValueError('New range anchor must be in the future')
                    if not cancel and index and index>1:
                        previous=base_occurrence(segments,index-1,Budget())
                        previous_exception=next((e for e in exceptions if e.occurrence_index==index-1),None)
                        previous_start=previous['start_at']
                        if previous_exception and previous_exception.replacement:
                            from agent.schedule_schemas import CreateScheduleArguments
                            previous_start=utc_time(CreateScheduleArguments.model_validate(previous_exception.replacement).start_at)
                        if args.replacement.start_at<=previous_start:
                            raise ValueError('Following range must remain after the preceding occurrence')
                    segment=ScheduleSegment(series_id=root.id,agent_action_id=action.id,revision=root.revision,
                        first_index=index or 1,cancelled=cancel,spec=None if cancel else args.replacement.model_dump(mode='json'))
                    db.add(segment);segments.append(segment)
                    if not cancel:
                        # Existing moved exceptions retain IDs, values and audit history, even after rule changes.
                        budget=Budget()
                        for old in exceptions:
                            if not old.cancelled and not tombstoned(root,segments,old.occurrence_index):
                                base_occurrence(segments,old.occurrence_index,budget)
                db.flush()
                if not cancel:_check_window(db,uid,root,segments,exceptions,args.replacement.start_at,args.conflict_check_until)
            result={'series_id':str(root.id),'revision':root.revision,'status':root.status,
                    'scope':scope,'occurrence_index':index,'exception_revision':exception_revision,
                    'occurrence_id':str(occurrence_id(root.id,index)) if index is not None else None,
                    'conflict_checked_until':utc_time(root.conflict_checked_until).isoformat(),
                    'conflict_scope':'BOUNDED_WINDOW','all_future_conflicts_verified':False,'applied':True}
            db.add(ScheduleSeriesMutation(series_id=root.id,agent_action_id=action.id,scope=scope,
                occurrence_index=index,arguments_sha256=digest,before=before,result=result))
            db.flush()
            if before_commit:before_commit()
            db.refresh(action)
            if action.status!='processing' or action.attempt_count!=context.attempt_count or action.lease_expires_at is None or utc_time(action.lease_expires_at)<=datetime.now(timezone.utc):
                raise ScheduleExecutionError
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,uid)
            db.commit()
            return ExecutorResult(outcome='schedule_series_applied',data=result)
    except SQLAlchemyError as error:
        raise ScheduleExecutionError from error


def schedule_series_executor(context,**kwargs):
    from database import SessionLocal
    return execute_series(context,SessionLocal,**kwargs)
