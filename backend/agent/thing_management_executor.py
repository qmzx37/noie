"""Thing changes only through the existing fenced Executor and a short transaction."""

from uuid import UUID

from sqlalchemy import select

from account_write_guard import require_active_account_for_write
from agent.action_ownership import owned_action_context
from agent.executor_registry import ExecutorResult
from agent.object_identity_service import ObjectIdentityError, object_identities_enabled
from agent.thing_management_schemas import ARGUMENTS, LINK_TOOL, bound_thing_operation_arguments
from agent.thing_management_service import persist_thing_operation
from database import SessionLocal
from models.activity import Activity
from models.agent_action import AgentAction
from models.conversation import Conversation
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention import ObjectMention
from models.object_mention_identity_link import ObjectMentionIdentityLink


def thing_management_executor(context, *, before_commit=None):
    if SessionLocal is None or not object_identities_enabled():
        raise ObjectIdentityError
    with SessionLocal() as db:
        try:
            user_id = UUID(context.user_id)
            require_active_account_for_write(db, user_id)
            action = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(context.action_id),
                AgentAction.user_id == user_id, owned_action_context()).with_for_update()
                .execution_options(populate_existing=True))
            if (action is None or context.tool_name not in ARGUMENTS or action.tool_name != context.tool_name
                    or action.status != "processing" or action.attempt_count != context.attempt_count):
                raise ObjectIdentityError
            arguments = bound_thing_operation_arguments(action)
            identity = db.scalar(select(ObjectIdentity).where(ObjectIdentity.id == arguments.identity_id,
                ObjectIdentity.user_id == user_id, ObjectIdentity.kind == "thing").with_for_update()
                .execution_options(populate_existing=True))
            if identity is None:
                raise ObjectIdentityError
            mention_ids = set(db.scalars(select(ObjectMentionIdentityLink.mention_id).where(
                ObjectMentionIdentityLink.identity_id == identity.id)))
            if action.tool_name == LINK_TOOL:
                mention_ids.add(arguments.mention_id)
            mentions = list(db.scalars(select(ObjectMention).where(ObjectMention.id.in_(mention_ids),
                ObjectMention.user_id == user_id).order_by(ObjectMention.id).with_for_update()
                .execution_options(populate_existing=True)))
            if len(mentions) != len(mention_ids):
                raise ObjectIdentityError
            # User serializes same-account writes; all remaining row sets have a stable order.
            activity_ids = {m.activity_id for m in mentions}
            if getattr(arguments, "activity_id", None) is not None:
                activity_ids.add(arguments.activity_id)
            for model, ids in ((Activity, activity_ids),
                               (Conversation, {m.conversation_id for m in mentions} | {action.conversation_id}),
                               (Message, {m.message_id for m in mentions} | {action.message_id})):
                rows = db.scalars(select(model.id).where(model.id.in_(ids), model.user_id == user_id)
                                  .order_by(model.id).with_for_update()).all()
                if len(rows) != len(ids):
                    raise ObjectIdentityError
            for model in (ObjectAlias, ObjectMentionIdentityLink):
                db.scalars(select(model).where(model.identity_id == identity.id).order_by(model.id)
                           .with_for_update().execution_options(populate_existing=True)).all()
            data = persist_thing_operation(db, action, attempt_count=context.attempt_count)
            if before_commit is not None:
                before_commit()
            db.commit()
            return ExecutorResult(outcome="thing_operation_completed", data=data)
        except Exception:
            db.rollback()
            raise ObjectIdentityError from None
