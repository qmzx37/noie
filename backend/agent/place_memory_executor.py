"""Place mutations share User -> Action -> Place -> Identity lock and attempt fencing."""
from uuid import UUID
from sqlalchemy import select
from database import SessionLocal
from models import AgentAction,PlaceEvent,ObjectIdentity,Message,Conversation
from account_write_guard import require_active_account_for_write
from agent.action_ownership import owned_action_context
from agent.executor_registry import ExecutorResult
from agent.place_memory_schemas import TOOL,PlaceMemoryArguments
from agent.place_memory_service import persist


def execute_place_memory(context,*,before_commit=None):
    with SessionLocal() as db:
        try:
            owner=UUID(context.user_id)
            require_active_account_for_write(db,owner)
            action=db.scalar(select(AgentAction).where(AgentAction.user_id==owner,
                AgentAction.action_id==UUID(context.action_id),owned_action_context()).with_for_update()
                .execution_options(populate_existing=True))
            if action is None or (action.tool_name,context.tool_name,action.status,action.attempt_count)!=(TOOL,TOOL,'processing',context.attempt_count):
                raise ValueError('place_attempt_fenced')
            args=PlaceMemoryArguments.model_validate(action.arguments)
            row=db.scalar(select(PlaceEvent).where(PlaceEvent.user_id==owner,PlaceEvent.id==args.place_event_id).with_for_update())
            if row is None:raise ValueError('place_owner_unavailable')
            if args.identity_id:
                db.scalar(select(ObjectIdentity).where(ObjectIdentity.id==args.identity_id,ObjectIdentity.user_id==owner).with_for_update())
            for model,ids in ((Conversation,{row.conversation_id,action.conversation_id}),(Message,{row.message_id,action.message_id})):
                list(db.scalars(select(model).where(model.id.in_(ids),model.user_id==owner).order_by(model.id).with_for_update()))
            result=persist(db,action)
            if before_commit:before_commit(db,action)
            db.commit()
            return ExecutorResult.model_validate(result)
        except Exception:
            db.rollback()
            raise ValueError('place_memory_execution_rejected') from None
