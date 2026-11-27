"""추천 이력만 저장합니다. 추천된 운동/개발/일정 Tool은 실행하지 않습니다."""

from collections.abc import Callable
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from agent.executor_registry import ExecutorContext, ExecutorResult
from agent.recommendation_schemas import RecommendationArguments
from agent.tool_policy import CONFIDENCE_THRESHOLDS
from database import SessionLocal
from chat_request_lifecycle import guard_action
from account_write_guard import require_active_account_for_write
from models.agent_action import AgentAction
from models.recommendation import Recommendation
from models.conversation import Conversation
from models.message import Message
from models.user import User


class RecommendationExecutionError(Exception):
    """원문/DB URL/내부 오류를 응답에 노출하지 않는 오류 경계입니다."""


def suggest_recommendation_executor(
    context: ExecutorContext,
    *,
    before_insert: Callable[[], None] | None = None,
    before_commit: Callable[[], None] | None = None,
) -> ExecutorResult:
    """유효 attempt를 잠깐 잠그고 기존 row를 재사용하거나 한 row만 commit합니다."""
    if SessionLocal is None:
        raise RecommendationExecutionError
    try:
        with SessionLocal() as db:
            # 삭제와 같은 User 행을 먼저 보호한 뒤 Action/domain을 잠그고 저장합니다.
            require_active_account_for_write(db, UUID(context.user_id))
            guard_action(db, UUID(context.action_id), UUID(context.user_id), context.chat_lease)
            action = db.scalar(select(AgentAction).where(
                AgentAction.action_id == UUID(context.action_id), AgentAction.user_id == UUID(context.user_id),
            ).with_for_update())
            if (action is None or context.tool_name != "suggest_recommendation"
                or action.tool_name != "suggest_recommendation" or action.intent != "suggest_recommendation"
                or action.action_type != "recommendation" or action.mode != "suggest" or action.requires_confirmation
                or action.status != "processing" or action.attempt_count != context.attempt_count
                or action.lease_expires_at is None or action.lease_expires_at <= datetime.now(timezone.utc)):
                raise RecommendationExecutionError
            if db.scalar(select(User.id).where(User.id == action.user_id, User.deleted_at.is_(None))) is None:
                raise RecommendationExecutionError
            if action.conversation_id is not None and db.scalar(select(Conversation.id).where(
                Conversation.id == action.conversation_id, Conversation.user_id == action.user_id,
                Conversation.deleted_at.is_(None),
            )) is None:
                raise RecommendationExecutionError
            if action.message_id is not None:
                message = db.scalar(select(Message).join(Conversation).where(
                    Message.id == action.message_id, Message.user_id == action.user_id, Message.role == "user",
                    Conversation.user_id == action.user_id, Conversation.deleted_at.is_(None),
                ))
                if message is None or (action.conversation_id is not None and message.conversation_id != action.conversation_id):
                    raise RecommendationExecutionError
            arguments = RecommendationArguments.model_validate(action.arguments)
            from memory_use_policy_service import SIDECAR_KEY, restore_authority, reject_unbound_reuse, verify_usage
            authority = action.metadata_.get(SIDECAR_KEY)
            if authority is not None:
                restore_authority(db, action.user_id, authority)
            else:
                reject_unbound_reuse(db, action.user_id, action.metadata_.get("recommendation_memories"))
            verify_usage(db)
            if min(action.confidence, arguments.confidence) < CONFIDENCE_THRESHOLDS["suggest"]:
                raise RecommendationExecutionError
            if before_insert is not None:
                before_insert()
            from agent.thing_suggestion import validate_saved as validate_object_suggestion
            validate_object_suggestion(db,action)
            from agent.place_suggestion import marked,PlaceSuggestionMaterial,validate_material
            decision=(action.metadata_ or {}).get('chat_delivery',{}).get('decision')
            material=PlaceSuggestionMaterial.model_validate(decision['place_suggestion']) if marked(decision) else None
            if material is not None:
                from models import PlaceEvent,ObjectIdentity
                ids=[UUID(s['record_id']) for s in material.sources]
                list(db.scalars(select(PlaceEvent).where(PlaceEvent.user_id==action.user_id,PlaceEvent.id.in_(ids))
                    .order_by(PlaceEvent.id).with_for_update(read=True)))
                db.scalar(select(ObjectIdentity).where(ObjectIdentity.user_id==action.user_id,
                    ObjectIdentity.id==material.identity_id).with_for_update(read=True))
                validate_material(db,action.user_id,message,material)
            # OpenAI reasoning은 이미 완료되었습니다. 이 lock 안에서는 API 호출이 없습니다.
            inserted_id = db.scalar(pg_insert(Recommendation).values(
                user_id=action.user_id, conversation_id=action.conversation_id, message_id=action.message_id,
                agent_action_id=action.id, **arguments.model_dump(),
                metadata={"version": "recommendation-v1", "context": action.metadata_.get("recommendation_context", {}),
                          "relevant_memories": action.metadata_.get("recommendation_memories", []),
                          "delivery": "pending_chat" if "chat_delivery" in action.metadata_ else "proposed_not_executed",
                          **({"chat_delivery": action.metadata_["chat_delivery"]} if "chat_delivery" in action.metadata_ else {}),
                          **({SIDECAR_KEY:authority} if authority is not None else {})},
            ).on_conflict_do_nothing(index_elements=[Recommendation.agent_action_id]).returning(Recommendation.id))
            item = db.get(Recommendation, inserted_id) if inserted_id else db.scalar(select(Recommendation).where(Recommendation.agent_action_id == action.id))
            if item is None:
                raise RecommendationExecutionError
            if (item.user_id!=action.user_id or item.metadata_.get(SIDECAR_KEY)!=authority
                    or RecommendationArguments.model_validate(item,from_attributes=True)!=arguments):
                raise RecommendationExecutionError
            if before_commit is not None:
                before_commit()
            if material is not None:validate_material(db,action.user_id,message,material)
            validate_object_suggestion(db,action)
            verify_usage(db)
            guard_action(db, UUID(context.action_id), UUID(context.user_id), context.chat_lease)
            db.commit()
            return ExecutorResult(outcome="recommendation_suggested", data={"recommendation_id": str(item.id), "recorded": inserted_id is not None})
    except SQLAlchemyError as error:
        # context manager는 commit하지 않은 쓰기를 rollback합니다.
        raise RecommendationExecutionError from error
