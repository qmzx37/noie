"""추천 이력의 읽기 전용 소유권 검증 서비스입니다."""

from uuid import UUID
from dataclasses import dataclass
from hashlib import sha256
import json
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, or_, and_, cast, String, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.orm import aliased
from models.recommendation import Recommendation
from models.user import User
from models.message import Message
from models.conversation import Conversation
from models.agent_action import AgentAction
from agent.recommendation_schemas import RecommendationArguments


CHAT_DELIVERY_CAPABILITY = object()


def chat_response_digest(response):
    return sha256(json.dumps(jsonable_encoder(response), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _same_uuid(column, value):
    return func.replace(cast(column, String), "-", "") == func.replace(value, "-", "")


def _published_chat_recommendation():
    from agent.daily_revision_service import unbound_derived_allowed
    action = aliased(AgentAction)
    committed_action = select(action.id).where(action.id == Recommendation.agent_action_id,
        action.user_id == Recommendation.user_id, action.status == "completed", action.mode == "suggest",
        action.tool_name == "suggest_recommendation", action.intent == "suggest_recommendation",
        action.confirmation_status == "not_required", action.requires_confirmation.is_(False),
        action.conversation_id == Recommendation.conversation_id, action.message_id == Recommendation.message_id,
        action.metadata_["chat_delivery"] == Recommendation.metadata_["chat_delivery"]).correlate(Recommendation)
    assistant = select(Message.id).where(Message.role == "assistant",
        Message.conversation_id == Recommendation.conversation_id,
        or_(Message.user_id.is_(None), Message.user_id == Recommendation.user_id),
        _same_uuid(Message.id, Recommendation.metadata_["assistant_message_id"].as_string()),
        _same_uuid(Recommendation.id, Message.metadata_["recommendation_id"].as_string())).correlate(Recommendation)
    return and_(unbound_derived_allowed(Recommendation.user_id), Recommendation.metadata_["delivery"].as_string() == "adopted_not_executed",
        Recommendation.metadata_["chat_delivery"]["decision"]["status"].as_string() == "ADOPTED",
        committed_action.exists(), assistant.exists())


def _visible_recommendation():
    from agent.daily_revision_service import unbound_derived_allowed
    delivery = Recommendation.metadata_["delivery"].as_string()
    action_marked = select(AgentAction.id).where(AgentAction.id == Recommendation.agent_action_id,
        or_(AgentAction.metadata_["chat_delivery"].as_string().is_not(None),
            AgentAction.metadata_["chat_recovery"].as_string().is_not(None))).correlate(Recommendation).exists()
    legacy = and_(Recommendation.metadata_["chat_delivery"].as_string().is_(None),
        Recommendation.metadata_["chat_recovery"].as_string().is_(None), ~action_marked,
        or_(delivery.is_(None), delivery == "proposed_not_executed"))
    return and_(unbound_derived_allowed(Recommendation.user_id),or_(legacy, _published_chat_recommendation()))


def public_chat_action():
    from agent.daily_revision_service import unbound_derived_allowed
    linked = select(Recommendation.id).where(Recommendation.agent_action_id == AgentAction.id).correlate(AgentAction)
    marked = or_(AgentAction.metadata_["chat_delivery"].as_string().is_not(None),
        AgentAction.metadata_["chat_recovery"].as_string().is_not(None),
        linked.where(or_(Recommendation.metadata_["chat_delivery"].as_string().is_not(None),
            Recommendation.metadata_["chat_recovery"].as_string().is_not(None),
            Recommendation.metadata_["delivery"].as_string().not_in(["proposed_not_executed"]))).exists())
    return and_(or_(AgentAction.tool_name!='suggest_recommendation',AgentAction.tool_name.is_(None),
                    unbound_derived_allowed(AgentAction.user_id)),
                or_(~marked,linked.where(_published_chat_recommendation()).exists()))


def require_public_chat_action(db, action):
    if db.scalar(select(AgentAction.id).where(AgentAction.id == action.id, public_chat_action())) is None:
        raise ValueError("chat_recommendation_not_public")


@dataclass(frozen=True)
class ChatRecommendationReceipt:
    recommendation_id: UUID
    action_id: UUID
    binding: dict


def _bound_chat_pairs(db, context):
    if context.user_message_id is None:
        return []
    return list(db.execute(select(Recommendation.id, AgentAction.action_id)
        .join(AgentAction, AgentAction.id == Recommendation.agent_action_id)
        .where(Recommendation.message_id == context.user_message_id,
            or_(AgentAction.metadata_["chat_recovery"].as_string().is_not(None),
                Recommendation.metadata_["chat_recovery_sha256"].as_string().is_not(None),
                AgentAction.metadata_["chat_delivery"].as_string().is_not(None),
                Recommendation.metadata_["chat_delivery"].as_string().is_not(None)))
        .limit(2)))


def require_sealed_chat_receipt(db, context, receipt):
    """호출 인자 누락으로 이미 봉인된 H1을 일반 채팅 완료로 낮추지 않습니다."""
    # Writer의 Seal 저장 직전 pending-chat 구간도 같은 Receipt 계약으로 보호합니다.
    pairs = _bound_chat_pairs(db, context)
    if not pairs:
        return
    if (len(pairs) != 1 or not isinstance(receipt, ChatRecommendationReceipt)
            or pairs[0] != (receipt.recommendation_id, receipt.action_id)):
        raise ValueError("sealed_recommendation_receipt_required")


def verify_completed_sealed_chat(db, context, assistant, response):
    """과거 완료 결과도 봉인·채택·Assistant 연결 없이 신뢰하지 않습니다. 재채택은 아닙니다."""
    pairs = _bound_chat_pairs(db, context)
    if not pairs:
        return
    if len(pairs) != 1:
        raise ValueError("completed_recommendation_ambiguous")
    row = db.get(Recommendation, pairs[0][0], populate_existing=True)
    action = db.scalar(select(AgentAction).where(AgentAction.action_id == pairs[0][1])
        .execution_options(populate_existing=True))
    if (row is None or action is None or row.metadata_.get("assistant_message_id") != str(assistant.id)
            or assistant.metadata_.get("recommendation_id") != str(row.id)
            or db.scalar(select(Recommendation.id).where(Recommendation.id == row.id,
                Recommendation.user_id == context.user_id, Recommendation.message_id == context.user_message_id,
                Recommendation.conversation_id == context.conversation_id, _published_chat_recommendation())) is None):
        raise ValueError("completed_recommendation_receipt_changed")
    if "chat_recovery" in action.metadata_ or row.metadata_.get("chat_recovery_sha256") is not None:
        from agent.chat_recommendation_binding import _validate_sealed_delivery
        _validate_sealed_delivery(db, context, row, action, response=response)
    elif (row.metadata_.get("chat_delivery", {}).get("response_sha256") is not None
            and row.metadata_["chat_delivery"]["response_sha256"] != chat_response_digest(response)):
        raise ValueError("completed_recommendation_response_changed")


def verify_chat_receipt(db, context, reply, source, receipt, *, lock=True, check_use=True):
    if not isinstance(receipt, ChatRecommendationReceipt):
        raise ValueError("recommendation_receipt_required")
    from agent.lv4.relationship_source import validate_semantic_audit
    validate_semantic_audit(receipt.binding.get("decision"))
    from chat_request_lifecycle import guard_context, managed, ChatLeaseLost
    if lock:
        request = guard_context(db, context)
        if managed(request) and receipt.binding.get("request_lease") != context.chat_lease.stamp():
            raise ChatLeaseLost("chat_lease_receipt_changed")
    action_query = select(AgentAction).where(AgentAction.action_id == receipt.action_id,AgentAction.user_id == context.user_id)
    row_query = select(Recommendation).where(Recommendation.id == receipt.recommendation_id,Recommendation.user_id == context.user_id)
    if lock:
        action_query, row_query = action_query.with_for_update(), row_query.with_for_update()
    action = db.scalar(action_query.execution_options(populate_existing=True))
    row = db.scalar(row_query.execution_options(populate_existing=True))
    original = db.get(Message, context.user_message_id, populate_existing=True)
    binding = receipt.binding
    from memory_use_policy_service import SIDECAR_KEY, validate_sidecar, reject_unbound_reuse, verify_usage
    authority = action.metadata_.get(SIDECAR_KEY) if action is not None else None
    if check_use and authority is not None:
        validate_sidecar(db, context.user_id, authority, request_id=context.request_id,
            response_hash=binding.get("response_sha256"))
    elif check_use and action is not None:
        reject_unbound_reuse(db, context.user_id, action.metadata_.get("recommendation_memories"))
    if check_use:
        verify_usage(db)
    if db.scalar(select(Conversation.id).where(Conversation.id == context.conversation_id,
            Conversation.user_id == context.user_id, Conversation.deleted_at.is_(None))) is None:
        raise ValueError("recommendation_source_unavailable")
    expected = dict(user_id=str(context.user_id), conversation_id=str(context.conversation_id),
        message_id=str(context.user_message_id), request_id=str(context.request_id) if context.request_id else None,
        reply_sha256=sha256(reply.encode()).hexdigest(), reply_source=source)
    if (row is None or action is None or original is None
            or any(binding.get(key) != value for key, value in expected.items())
            or original.role != "user" or original.user_id != context.user_id
            or original.conversation_id != context.conversation_id
            or sha256(original.content.encode()).hexdigest() != binding.get("source_sha256")
            or row.agent_action_id != action.id or row.message_id != original.id
            or row.conversation_id != context.conversation_id
            or action.message_id != original.id or action.conversation_id != context.conversation_id
            or action.status != "completed" or action.mode != "suggest" or action.requires_confirmation
            or action.confirmation_status != "not_required" or action.tool_name != "suggest_recommendation"
            or action.intent != "suggest_recommendation" or action.action_type != "recommendation"
            or binding.get("decision", {}).get("status") != "ADOPTED"
            or not isinstance(action.result, dict)
            or action.result.get("data", {}).get("recommendation_id") != str(row.id)
            or row.metadata_.get("delivery") != "pending_chat"
            or row.metadata_.get("chat_delivery") != binding or action.metadata_.get("chat_delivery") != binding
            or action.arguments != binding.get("arguments")
            or RecommendationArguments.model_validate(row, from_attributes=True).model_dump(mode="json") != binding.get("arguments")):
        raise ValueError("recommendation_delivery_unverified")
    return row, action


def bind_chat_recommendation(db, context, assistant, reply, source, receipt, *, response=None):
    from account_write_guard import require_active_account_for_write
    require_active_account_for_write(db, context.user_id)
    if (assistant.role != "assistant" or assistant.content != reply or assistant.conversation_id != context.conversation_id
            or assistant.user_id not in (None, context.user_id)):
        raise ValueError("recommendation_assistant_changed")
    row, action = verify_chat_receipt(db, context, reply, source, receipt)
    if "chat_recovery" in action.metadata_:
        from agent.chat_recommendation_binding import validate_recovery_binding
        if response is None:
            raise ValueError("exact_response_required")
        validate_recovery_binding(db, context, row, action, response=response)
    from chat_request_lifecycle import guard_context
    guard_context(db, context)
    _publish_verified_chat_recommendation(assistant, row)


def _publish_verified_chat_recommendation(assistant, row):
    """Internal mutation only; callers must verify and lock the receipt first."""
    row.metadata_ = {**row.metadata_, "delivery": "adopted_not_executed", "assistant_message_id": str(assistant.id)}
    assistant.metadata_ = {**assistant.metadata_, "recommendation_id": str(row.id)}


class RecommendationNotFoundError(Exception):
    """다른 사용자와 없는 이력을 같은 오류로 처리합니다."""


class RecommendationDatabaseError(Exception):
    """DB 내부 정보가 외부에 노출되지 않게 합니다."""


def get_recommendation(db: Session, event_id: UUID, user_id: UUID) -> Recommendation:
    """활성 소유자의 추천만 반환합니다. user_id 필터는 아직 인증이 아닙니다."""
    try:
        item = db.scalar(select(Recommendation).join(User).where(
            Recommendation.id == event_id, Recommendation.user_id == user_id, User.deleted_at.is_(None), _visible_recommendation(),
        ))
        if item is None:
            raise RecommendationNotFoundError
        return item
    except SQLAlchemyError as error:
        raise RecommendationDatabaseError from error


def list_recommendations(db: Session, user_id: UUID, limit: int) -> list[Recommendation]:
    """인덱스와 일치하는 최신 시각/UUID 역순으로 제한된 목록을 반환합니다."""
    try:
        if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
            raise RecommendationNotFoundError
        return list(db.scalars(select(Recommendation).where(Recommendation.user_id == user_id, _visible_recommendation())
                              .order_by(Recommendation.created_at.desc(), Recommendation.id.desc()).limit(limit)).all())
    except SQLAlchemyError as error:
        raise RecommendationDatabaseError from error
