"""검증된 실제 생활 사건을 idempotent하게 저장합니다."""

from collections.abc import Callable
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from agent.daily_life_schemas import DailyTraceArguments
from agent.activity_service import activity_recorder_enabled, persist_activity_for_action
from agent.daily_write_admission import write_snapshot
from agent.declared_record_binding import validate_declared_record
from agent.executor_registry import ExecutorContext, ExecutorResult
from database import SessionLocal
from account_write_guard import require_active_account_for_write
from models.agent_action import AgentAction
from models.conversation import Conversation
from models.daily_life_event import DailyLifeEvent
from models.message import Message
from models.user import User


class RecordDailyTraceError(Exception):
    pass


def record_daily_trace_executor(
    context: ExecutorContext,
    *,
    before_insert: Callable[[], None] | None = None,
    before_commit: Callable[[], None] | None = None,
) -> ExecutorResult:
    if SessionLocal is None:
        raise RecordDailyTraceError
    try:
        with SessionLocal() as db:
            # 삭제와 같은 User 행을 먼저 보호한 뒤 Action/domain을 잠그고 저장합니다.
            require_active_account_for_write(db, UUID(context.user_id))
            action = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(context.action_id), AgentAction.user_id == UUID(context.user_id)).with_for_update())
            if action is None or context.tool_name != "record_daily_trace" or action.tool_name != "record_daily_trace" or action.status != "processing" or action.attempt_count != context.attempt_count:
                raise RecordDailyTraceError
            if db.scalar(select(User.id).where(User.id == action.user_id, User.deleted_at.is_(None))) is None:
                raise RecordDailyTraceError
            if action.conversation_id is not None and db.scalar(select(Conversation.id).where(Conversation.id == action.conversation_id, Conversation.user_id == action.user_id, Conversation.deleted_at.is_(None))) is None:
                raise RecordDailyTraceError
            message = None
            if action.message_id is not None:
                message = db.scalar(select(Message).join(Conversation).where(Message.id == action.message_id, Message.user_id == action.user_id, Message.role == "user", Conversation.user_id == action.user_id, Conversation.deleted_at.is_(None)))
                if message is None or (action.conversation_id is not None and message.conversation_id != action.conversation_id):
                    raise RecordDailyTraceError
            arguments = DailyTraceArguments.model_validate(action.arguments)
            action, arguments, initial_stamp = write_snapshot(db, context)
            if before_insert is not None:
                before_insert()
            action, arguments, current_stamp = write_snapshot(db, context)
            if current_stamp != initial_stamp:
                raise RecordDailyTraceError('daily_source_or_action_changed')
            inserted_id = db.scalar(pg_insert(DailyLifeEvent).values(
                user_id=action.user_id, conversation_id=action.conversation_id, message_id=action.message_id,
                agent_action_id=action.id, summary=arguments.summary, category=arguments.category,
                source="orchestrator", metadata={"extractor_version": "daily-life-v1", "pipeline": "orchestrator-record-daily-trace", "record_kind": "daily_life_event"},
            ).on_conflict_do_nothing(index_elements=[DailyLifeEvent.agent_action_id]).returning(DailyLifeEvent.id))
            from agent.daily_revision_service import unchanged_daily
            event = db.get(DailyLifeEvent, inserted_id) if inserted_id else db.scalar(select(DailyLifeEvent).where(
                DailyLifeEvent.agent_action_id == action.id,unchanged_daily()))
            if event is None:
                raise RecordDailyTraceError
            try:
                validate_declared_record(db, action, item=event)
            except (ValueError, TypeError):
                raise RecordDailyTraceError from None
            if message is not None and activity_recorder_enabled():
                persist_activity_for_action(db, action, message, attempt_count=context.attempt_count)
            if before_commit is not None:
                before_commit()
            _, _, current_stamp = write_snapshot(db, context)
            if current_stamp != initial_stamp:
                raise RecordDailyTraceError('daily_source_or_action_changed')
            db.commit()
            return ExecutorResult(outcome="daily_trace_recorded", data={"daily_event_id": str(event.id), "recorded": inserted_id is not None})
    except SQLAlchemyError as error:
        raise RecordDailyTraceError from error
