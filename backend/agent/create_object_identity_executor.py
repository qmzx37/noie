"""User-first, fenced, atomic creation without model calls or private logs."""

from uuid import UUID

from sqlalchemy import select

from account_write_guard import require_active_account_for_write
from agent.action_ownership import owned_action_context
from agent.executor_registry import ExecutorResult
from agent.object_identity_schemas import bound_object_identity_arguments
from agent.object_identity_service import ObjectIdentityError, TOOL_NAME, object_identities_enabled, persist_object_identity
from database import SessionLocal
from models.activity import Activity
from models.agent_action import AgentAction
from models.conversation import Conversation
from models.message import Message
from models.object_mention import ObjectMention


def create_object_identity_executor(context, *, before_commit=None):
    if SessionLocal is None or not object_identities_enabled():
        raise ObjectIdentityError
    with SessionLocal() as db:
        try:
            user_id = UUID(context.user_id)
            require_active_account_for_write(db, user_id)
            action = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(context.action_id),
                AgentAction.user_id == user_id, owned_action_context()).with_for_update()
                .execution_options(populate_existing=True))
            if (action is None or context.tool_name != TOOL_NAME or action.status != "processing"
                    or action.attempt_count != context.attempt_count):
                raise ObjectIdentityError
            arguments = bound_object_identity_arguments(action)
            mention = db.scalar(select(ObjectMention).where(ObjectMention.id == arguments.mention_id,
                ObjectMention.user_id == user_id).with_for_update().execution_options(populate_existing=True))
            if mention is None:
                raise ObjectIdentityError
            # User -> Action -> Mention -> Activity -> Conversation -> Message.
            for model, record_id in ((Activity, mention.activity_id),
                                     (Conversation, mention.conversation_id), (Message, mention.message_id)):
                if db.scalar(select(model.id).where(model.id == record_id, model.user_id == user_id)
                             .with_for_update()) is None:
                    raise ObjectIdentityError
            result = persist_object_identity(db, action, attempt_count=context.attempt_count)
            if before_commit is not None:
                before_commit()
            db.commit()
            return ExecutorResult(outcome="object_identity_created", data=result)
        except Exception:
            db.rollback()
            raise ObjectIdentityError from None
