"""승인된 일정 변경을 기존 Common Executor의 attempt 안에서만 적용합니다."""
import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from account_write_guard import require_active_account_for_write
from agent.schedule_schemas import SCHEDULE_ARGUMENTS
from agent.schedule_service import _visible_schedules, find_schedule_conflicts, utc_time
from models.agent_action import AgentAction
from models.conversation import Conversation
from models.message import Message
from models.schedule import Schedule, ScheduleMutation
from models.user import User


class ScheduleExecutionError(Exception):
    """상세 DB/사용자 정보를 노출하지 않는 고정 오류입니다."""


class ScheduleRevisionConflict(ScheduleExecutionError):
    pass


class ScheduleOverlapConflict(ScheduleExecutionError):
    pass


def execute_schedule(context, factory, *, before_insert=None, before_commit=None, before_apply=None):
    from agent.executor_registry import ExecutorResult
    if factory is None:
        raise ScheduleExecutionError
    try:
        with factory() as db:
            uid = UUID(context.user_id)
            # Exclusive User-first lock serializes this user's short conflict-check/write.
            # It is acquired before the shared account guard, avoiding lock upgrades.
            if db.scalar(select(User.id).where(User.id == uid).with_for_update()) is None:
                raise ScheduleExecutionError
            require_active_account_for_write(db, uid)
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,uid)
            action = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(context.action_id),
                AgentAction.user_id == uid).with_for_update())
            now = datetime.now(timezone.utc)
            if (action is None or action.tool_name not in SCHEDULE_ARGUMENTS
                    or context.tool_name != action.tool_name or action.intent != action.tool_name
                    or action.action_type != "schedule" or action.mode != "execute"
                    or action.status != "processing" or action.attempt_count != context.attempt_count
                    or not action.requires_confirmation or action.confirmation_status != "confirmed"
                    or action.lease_expires_at is None or utc_time(action.lease_expires_at) <= now):
                raise ScheduleExecutionError
            if action.conversation_id is not None and db.scalar(select(Conversation.id).where(
                    Conversation.id == action.conversation_id, Conversation.user_id == uid,
                    Conversation.deleted_at.is_(None))) is None:
                raise ScheduleExecutionError
            if action.message_id is not None:
                source = db.scalar(select(Message).join(Conversation).where(Message.id == action.message_id,
                    Message.role == "user", Message.user_id == uid, Conversation.user_id == uid,
                    Conversation.deleted_at.is_(None)))
                if source is None or (action.conversation_id is not None and source.conversation_id != action.conversation_id):
                    raise ScheduleExecutionError
            args = SCHEDULE_ARGUMENTS[action.tool_name].model_validate(action.arguments)
            from agent.schedule_preview_service import validate_bound_preview
            validate_bound_preview(db,action,recheck=False)
            fingerprint = hashlib.sha256(json.dumps(args.model_dump(mode="json"),
                sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
            if action.tool_name == "create_schedule":
                existing = db.scalar(select(Schedule).where(Schedule.agent_action_id == action.id))
                if existing is not None:
                    if existing.user_id != uid:
                        raise ScheduleExecutionError
                    return ExecutorResult(outcome="schedule_created", data={"schedule_id":str(existing.id),
                        "created":False,"revision":existing.revision,"status":existing.status})
                validate_bound_preview(db,action)
                start, end = utc_time(args.start_at), utc_time(args.end_at) if args.end_at else None
                if start <= now:
                    raise ScheduleExecutionError
                if find_schedule_conflicts(db, uid, start, end):
                    raise ScheduleOverlapConflict
                if before_insert:
                    before_insert()
                schedule = Schedule(user_id=uid, conversation_id=action.conversation_id,
                    message_id=action.message_id, agent_action_id=action.id, title=args.title,
                    start_at=start, end_at=end, location=args.location,
                    source="orchestrator", status="active", revision=1,
                    metadata_={"pipeline":"orchestrator-create-schedule","version":"schedule-v1"})
                db.add(schedule)
                db.flush()
                result = ExecutorResult(outcome="schedule_created",data={"schedule_id":str(schedule.id),
                    "created":True,"revision":1,"status":"active"})
            else:
                schedule = db.scalar(_visible_schedules(uid, include_cancelled=True)
                    .where(Schedule.id == args.schedule_id).with_for_update(of=Schedule))
                if schedule is None:
                    raise ScheduleExecutionError
                applied = db.scalar(select(ScheduleMutation).where(ScheduleMutation.agent_action_id == action.id))
                if applied is not None:
                    if (applied.user_id != uid or applied.schedule_id != schedule.id
                            or applied.arguments_sha256 != fingerprint or applied.operation != action.tool_name):
                        raise ScheduleExecutionError
                    return ExecutorResult(outcome="schedule_updated" if action.tool_name == "update_schedule" else "schedule_cancelled",
                                          data={**applied.result,"applied":False})
                validate_bound_preview(db,action)
                if schedule.status != "active" or schedule.revision != args.expected_revision:
                    raise ScheduleRevisionConflict
                values = {"revision":args.expected_revision+1,"updated_at":now}
                if action.tool_name == "update_schedule":
                    start, end = utc_time(args.start_at), utc_time(args.end_at) if args.end_at else None
                    if start != utc_time(schedule.start_at) and start <= now:
                        raise ScheduleExecutionError
                    if find_schedule_conflicts(db, uid, start, end, exclude_id=schedule.id):
                        raise ScheduleOverlapConflict
                    values.update(title=args.title,start_at=start,end_at=end,location=args.location)
                    outcome, status = "schedule_updated", "active"
                else:
                    values.update(status="cancelled",cancelled_at=now)
                    outcome, status = "schedule_cancelled", "cancelled"
                if before_apply:
                    before_apply()
                changed = db.execute(update(Schedule).where(Schedule.id == schedule.id,
                    Schedule.user_id == uid, Schedule.status == "active", Schedule.revision == args.expected_revision)
                    .values(**values).execution_options(synchronize_session=False)).rowcount
                if changed != 1:
                    raise ScheduleRevisionConflict
                result = ExecutorResult(outcome=outcome,data={"schedule_id":str(schedule.id),
                    "revision":args.expected_revision+1,"status":status,"applied":True})
                db.add(ScheduleMutation(user_id=uid,schedule_id=schedule.id,agent_action_id=action.id,
                    operation=action.tool_name,expected_revision=args.expected_revision,
                    resulting_revision=args.expected_revision+1,arguments_sha256=fingerprint,
                    result=result.data))
                db.flush()
            if before_commit:
                before_commit()
            # A hook/test failure or expired attempt must roll back domain + mutation together.
            db.refresh(action)
            if (action.status != "processing" or action.attempt_count != context.attempt_count or action.lease_expires_at is None
                    or utc_time(action.lease_expires_at) <= datetime.now(timezone.utc)):
                raise ScheduleExecutionError
            guard_schedule_chat(db,uid)
            db.commit()
            return result
    except SQLAlchemyError as error:
        raise ScheduleExecutionError from error


def update_schedule_executor(context, **kwargs):
    from database import SessionLocal
    return execute_schedule(context, SessionLocal, **kwargs)


def cancel_schedule_executor(context, **kwargs):
    from database import SessionLocal
    return execute_schedule(context, SessionLocal, **kwargs)
