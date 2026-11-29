"""추천 이력의 읽기 전용 소유권 검증 서비스입니다."""

from uuid import UUID
from dataclasses import dataclass
from hashlib import sha256
import json
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, or_, and_, cast, String, func,inspect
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
    from agent.daily_derived_binding import candidate_predicate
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
    return and_(candidate_predicate(Recommendation.metadata_,Recommendation.user_id), Recommendation.metadata_["delivery"].as_string() == "adopted_not_executed",
        Recommendation.metadata_["chat_delivery"]["decision"]["status"].as_string() == "ADOPTED",
        committed_action.exists(), assistant.exists())


def _visible_recommendation():
    from agent.daily_derived_binding import candidate_predicate
    from memory_use_policy_service import SIDECAR_KEY
    delivery = Recommendation.metadata_["delivery"].as_string()
    action_marked = select(AgentAction.id).where(AgentAction.id == Recommendation.agent_action_id,
        or_(AgentAction.metadata_["chat_delivery"].as_string().is_not(None),
            AgentAction.metadata_["chat_recovery"].as_string().is_not(None))).correlate(Recommendation).exists()
    legacy = and_(Recommendation.metadata_["chat_delivery"].as_string().is_(None),
        Recommendation.metadata_["chat_recovery"].as_string().is_(None), ~action_marked,
        or_(delivery.is_(None), delivery == "proposed_not_executed"))
    marked_daily=select(AgentAction.id).where(AgentAction.id==Recommendation.agent_action_id,
        AgentAction.metadata_[SIDECAR_KEY]['daily'].as_string().is_not(None)).correlate(Recommendation).exists()
    same_authority=select(AgentAction.id).where(AgentAction.id==Recommendation.agent_action_id,
        AgentAction.user_id==Recommendation.user_id,AgentAction.metadata_[SIDECAR_KEY]==Recommendation.metadata_[SIDECAR_KEY]).correlate(Recommendation).exists()
    return and_(candidate_predicate(Recommendation.metadata_,Recommendation.user_id),or_(~marked_daily,same_authority),
        or_(legacy, _published_chat_recommendation()))


def public_chat_action():
    from agent.daily_derived_binding import candidate_predicate
    linked = select(Recommendation.id).where(Recommendation.agent_action_id == AgentAction.id).correlate(AgentAction)
    marked = or_(AgentAction.metadata_["chat_delivery"].as_string().is_not(None),
        AgentAction.metadata_["chat_recovery"].as_string().is_not(None),
        linked.where(or_(Recommendation.metadata_["chat_delivery"].as_string().is_not(None),
            Recommendation.metadata_["chat_recovery"].as_string().is_not(None),
            Recommendation.metadata_["delivery"].as_string().not_in(["proposed_not_executed"]))).exists())
    return and_(or_(AgentAction.tool_name!='suggest_recommendation',AgentAction.tool_name.is_(None),
                    candidate_predicate(AgentAction.metadata_,AgentAction.user_id)),
                or_(~marked,linked.where(_published_chat_recommendation()).exists()))


def require_public_chat_action(db, action,*,_use_checked=False):
    if db.scalar(select(AgentAction.id).where(AgentAction.id == action.id, public_chat_action())) is None:
        raise ValueError("chat_recommendation_not_public")
    if action.tool_name=='suggest_recommendation' and not _use_checked:
        from agent.daily_derived_binding import require_metadata
        from memory_use_policy_service import MemoryUseDenied
        try:require_metadata(db,action.user_id,action.metadata_)
        except MemoryUseDenied:raise ValueError('daily_recommendation_unavailable') from None


@dataclass(frozen=True)
class ChatRecommendationReceipt:
    recommendation_id: UUID
    action_id: UUID
    binding: dict


def _bound_chat_pairs(db, context, *, _material=False):
    if context.user_message_id is None:
        return []
    # Evaluate the unchanged publication predicate in the same fresh statement
    # as the bound rows, rather than issuing a second eligibility lookup.
    if _material:
        columns = (Recommendation, AgentAction, and_(Recommendation.user_id == context.user_id,
            Recommendation.conversation_id == context.conversation_id, _published_chat_recommendation()))
    else:
        columns = (Recommendation.id, AgentAction.action_id)
    return list(db.execute(select(*columns)
        .join(AgentAction, AgentAction.id == Recommendation.agent_action_id)
        .where(Recommendation.message_id == context.user_message_id,
            or_(AgentAction.metadata_["chat_recovery"].as_string().is_not(None),
                Recommendation.metadata_["chat_recovery_sha256"].as_string().is_not(None),
                AgentAction.metadata_["chat_delivery"].as_string().is_not(None),
                Recommendation.metadata_["chat_delivery"].as_string().is_not(None)))
        .limit(2).execution_options(populate_existing=True)))


def require_sealed_chat_receipt(db, context, receipt):
    """호출 인자 누락으로 이미 봉인된 H1을 일반 채팅 완료로 낮추지 않습니다."""
    # Writer의 Seal 저장 직전 pending-chat 구간도 같은 Receipt 계약으로 보호합니다.
    pairs = _bound_chat_pairs(db, context)
    if not pairs:
        return
    if (len(pairs) != 1 or not isinstance(receipt, ChatRecommendationReceipt)
            or pairs[0] != (receipt.recommendation_id, receipt.action_id)):
        raise ValueError("sealed_recommendation_receipt_required")


def verify_completed_sealed_chat(db, context, assistant, response, *, _daily_epoch=None):
    """과거 완료 결과도 봉인·채택·Assistant 연결 없이 신뢰하지 않습니다. 재채택은 아닙니다."""
    from agent.place_memory_service import reject_superseded_response
    reject_superseded_response(db,context.user_id,context.user_message_id)
    from agent.place_question_binding import verify_question
    verify_question(db,context,assistant,response)
    from agent.object_question_binding import verify_question as verify_object_question
    verify_object_question(db,context,assistant,response)
    from agent.task_response_binding import verify as verify_tasks
    verify_tasks(db,context,assistant,response)
    from agent.place_dialogue import verify_dialogue
    verify_dialogue(db,context,assistant,response)
    from agent.object_dialogue import verify as verify_object_dialogue
    verify_object_dialogue(db,context,assistant,response)
    from agent.lv4.object_context import verify_response
    verify_response(db,context,assistant,response)
    from agent.daily_derived_binding import require_metadata
    require_metadata(db,context.user_id,assistant.metadata_,known_epoch=_daily_epoch,
        request_id=context.request_id,response_hash=chat_response_digest(response))
    pairs = _bound_chat_pairs(db, context, _material=True)
    if not pairs:
        if assistant.metadata_.get("recommendation_id") is not None:
            raise ValueError("completed_recommendation_receipt_missing")
        return
    if len(pairs) != 1:
        raise ValueError("completed_recommendation_ambiguous")
    row, action, published = pairs[0]
    if (row is None or action is None or row.metadata_.get("assistant_message_id") != str(assistant.id)
            or assistant.metadata_.get("recommendation_id") != str(row.id)
            or not published):
        raise ValueError("completed_recommendation_receipt_changed")
    binding = row.metadata_.get("chat_delivery")
    from agent.place_memory_service import validate_recommendation_sources
    validate_recommendation_sources(db,action)
    result = action.result.get("data") if isinstance(action.result, dict) else None
    if (not isinstance(binding, dict) or not isinstance(result, dict)
            or result.get("recommendation_id") != str(row.id)
            or action.arguments != binding.get("arguments")
            or RecommendationArguments.model_validate(row, from_attributes=True).model_dump(mode="json") != binding.get("arguments")):
        raise ValueError("completed_recommendation_effect_changed")
    if "chat_recovery" not in action.metadata_ and row.metadata_.get("chat_recovery_sha256") is None:
        from lv4_production_service import validate_suggest_reply
        validate_suggest_reply(response.get("reply"), binding["arguments"], binding.get("reply_source"),
            relationship_bound=binding.get("relationship_source_bound") is True, decision=binding.get("decision"))
    if "chat_recovery" in action.metadata_ or row.metadata_.get("chat_recovery_sha256") is not None:
        from agent.chat_recommendation_binding import _validate_sealed_delivery
        envelope=_validate_sealed_delivery(db, context, row, action, response=response)
        if (any(source.domain in {'schedule','goal'} for source in envelope.evidence)
                or isinstance(binding.get('decision'),dict) and 'joint_judgment' in binding['decision']):
            from agent.chat_recommendation_binding import validate_recovery_binding
            validate_recovery_binding(db,context,row,action,response=response)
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
    if check_use and action is not None:
        from agent.daily_derived_binding import require_metadata
        require_metadata(db,context.user_id,action.metadata_,request_id=context.request_id,response_hash=binding.get('response_sha256'))
    if check_use and authority is None and action is not None:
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
    from lv4_production_service import validate_suggest_reply
    validate_suggest_reply(reply, binding["arguments"], source,
        relationship_bound=binding.get("relationship_source_bound") is True, decision=binding.get("decision"))
    from agent.future_work_suggest import require_source
    require_source(original, binding.get("decision"))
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
        with db.no_autoflush:
            data=db.execute(_record_snapshot(Recommendation).join(User).where(
                Recommendation.id == event_id, Recommendation.user_id == user_id, User.deleted_at.is_(None), _visible_recommendation(),
            )).mappings().first()
            if data is None:raise RecommendationNotFoundError
            item=Recommendation(**dict(data));_require_daily_result(db,item)
            return item
    except SQLAlchemyError as error:
        raise RecommendationDatabaseError from error


def list_recommendations(db: Session, user_id: UUID, limit: int) -> list[Recommendation]:
    """인덱스와 일치하는 최신 시각/UUID 역순으로 제한된 목록을 반환합니다."""
    try:
        with db.no_autoflush:
            active=db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None)))
        if active is None:
            raise RecommendationNotFoundError
        with db.no_autoflush:
            candidates=db.execute(_record_snapshot(Recommendation).where(Recommendation.user_id == user_id, _visible_recommendation())
                .order_by(Recommendation.created_at.desc(), Recommendation.id.desc()).limit(limit)).mappings().all()
            result=[]
            for data in candidates:
                item=Recommendation(**dict(data))
                try:_require_daily_result(db,item)
                except RecommendationNotFoundError:continue
                result.append(item)
            return result
    except SQLAlchemyError as error:
        raise RecommendationDatabaseError from error


def read_source_display(db: Session, user_id: UUID, conversation_id: UUID, message_id: UUID):
    """원문 단위 복원 조회. 복수 후보는 선택하지 않고 기존 공개/봉인 정책을 재사용합니다."""
    from types import SimpleNamespace
    from models.chat_request import ChatRequestRecord
    from memory_use_policy_service import MemoryUseDenied, SIDECAR_KEY
    with db.no_autoflush:
        owned = db.scalar(select(Message).join(Conversation, Conversation.id == Message.conversation_id)
            .join(User, User.id == Conversation.user_id).where(
            Message.id == message_id, Message.conversation_id == conversation_id,
            Message.role == 'user', Message.user_id == user_id,
            Conversation.user_id == user_id, Conversation.deleted_at.is_(None), User.deleted_at.is_(None)))
        if owned is None:
            raise RecommendationNotFoundError
        ids = list(db.scalars(select(Recommendation.id).where(
            Recommendation.user_id == user_id, Recommendation.conversation_id == conversation_id,
            Recommendation.message_id == message_id).limit(2)))
        requests = list(db.scalars(select(ChatRequestRecord).where(
            ChatRequestRecord.user_message_id == message_id,
            ChatRequestRecord.conversation_id == conversation_id).limit(2)))
        if len(ids) > 1 or len(requests) != 1:
            raise ValueError('suggest_display_ambiguous')
        request = requests[0]
        assistant = db.get(Message, request.assistant_message_id) if request.assistant_message_id else None
        if (request.status != 'completed' or not isinstance(request.response, dict) or assistant is None
                or assistant.role != 'assistant' or assistant.conversation_id != conversation_id
                or assistant.user_id not in (None, user_id) or not isinstance(assistant.metadata_, dict)
                or assistant.metadata_.get('request_id') != str(request.request_id)
                or request.response.get('request_id') != str(request.request_id)
                or request.response.get('conversation_id') != str(conversation_id)
                or request.response.get('user_message_id') != str(message_id)
                or sha256(owned.content.encode()).hexdigest() != request.request_hash
                or assistant.content != request.response.get('reply')):
            raise ValueError('suggest_display_unavailable')
        decision = assistant.metadata_.get('recommendation_decision')
        if not isinstance(decision, dict):
            raise ValueError('source_display_decision_missing')
        role = 'proposal' if decision.get('status') == 'ADOPTED' else 'response'
        if role == 'proposal':
            if len(ids) != 1 or assistant.metadata_.get('recommendation_id') != str(ids[0]):
                raise ValueError('suggest_display_unavailable')
        else:
            # 후보 0건은 일반 대화의 증거가 아닙니다. 서버가 저장한 비추천 판단도 필요합니다.
            ordinary = ((decision.get('source') == 'lv3' and decision.get('status') == 'NONE')
                or (decision.get('source') == 'lv4' and decision.get('status') in
                    {'NO_RECOMMENDATION', 'NEEDS_INPUT', 'VALIDATION_REJECTED', 'TECHNICAL_FAILURE'}))
            if (not ordinary or ids or assistant.metadata_.get('recommendation_id') is not None
                    or not isinstance(assistant.metadata_.get(SIDECAR_KEY), dict)
                    or request.response.get('proposal_view') is not None):
                raise ValueError('source_display_decision_unavailable')
        result = dict(conversation_id=conversation_id, message_id=message_id,
                      content_role=role, state='restricted', reply=None)
        try:
            from agent.lv4.relationship_source import validate_semantic_audit
            validate_semantic_audit(decision)
            from agent.place_question_binding import require_marker
            require_marker(owned.metadata_,assistant.metadata_)
            from agent.object_question_binding import require_marker as require_object_question
            require_object_question(owned.metadata_,assistant.metadata_)
            from agent.task_response_binding import require_marker as require_tasks
            require_tasks(owned.metadata_,assistant.metadata_)
            if role == 'proposal':
                get_recommendation(db, ids[0], user_id)
            else:
                from memory_use_policy_service import require_source_use, chat_purpose
                require_source_use(db, user_id, owned, chat_purpose(owned.content))
            context = SimpleNamespace(user_id=user_id, conversation_id=conversation_id,
                                      user_message_id=message_id, request_id=request.request_id)
            verify_completed_sealed_chat(db, context, assistant, request.response)
        except (RecommendationNotFoundError, ValueError, MemoryUseDenied):
            return result
        return {**result, 'state': 'allowed', 'reply': assistant.content}


def require_suggest_read_authority(arguments, metadata):
    from lv4_production_service import validate_suggest_arguments
    binding = metadata.get('chat_delivery', {}) if isinstance(metadata, dict) else {}
    validate_suggest_arguments(arguments,
        relationship_bound=isinstance(binding, dict) and binding.get('reply_source') == 'lv4'
            and binding.get('relationship_source_bound') is True,
        decision=binding.get('decision'))


def _require_daily_result(db,item):
    from agent.thing_suggestion import validate_saved as validate_object_suggestion,marked as object_marked
    if object_marked((item.metadata_ or {}).get('chat_delivery',{}).get('decision')):
        try:
            actor=db.scalar(select(AgentAction).where(AgentAction.id==item.agent_action_id,AgentAction.user_id==item.user_id))
            if actor is None:raise ValueError('thing_suggestion_author_missing')
            validate_object_suggestion(db,actor)
        except (ValueError,KeyError,TypeError):raise RecommendationNotFoundError from None
    from memory_use_policy_service import SIDECAR_KEY,MemoryUseDenied
    from agent.daily_derived_binding import require_metadata
    try:
        if not isinstance(item.metadata_,dict):raise RecommendationNotFoundError
        require_suggest_read_authority(RecommendationArguments.model_validate(item, from_attributes=True), item.metadata_)
        from agent import future_work_suggest
        binding = item.metadata_.get('chat_delivery', {})
        if future_work_suggest.marked(binding.get('decision')):
            original = db.scalar(select(Message).join(Conversation).where(Message.id == item.message_id,
                Message.user_id == item.user_id, Message.role == 'user',
                Message.conversation_id == item.conversation_id, Conversation.user_id == item.user_id,
                Conversation.deleted_at.is_(None)).execution_options(populate_existing=True))
            future_work_suggest.require_source(original, binding['decision'])
            if sha256(original.content.encode()).hexdigest() != binding.get('source_sha256'):
                raise RecommendationNotFoundError
            from memory_use_policy_service import require_source_use
            require_source_use(db, item.user_id, original, 'RECOMMENDATION')
        require_metadata(db,item.user_id,item.metadata_)
        if item.metadata_.get('chat_recovery_sha256') is not None:
            from agent.place_memory_service import validate_recommendation_sources
            actor=db.scalar(select(AgentAction).where(AgentAction.id==item.agent_action_id,AgentAction.user_id==item.user_id))
            if actor is None:raise RecommendationNotFoundError
            validate_recommendation_sources(db,actor)
        authority=item.metadata_.get(SIDECAR_KEY)
        if isinstance(authority,dict) and 'daily' in authority:
            data=db.execute(_record_snapshot(AgentAction).where(AgentAction.id==item.agent_action_id,AgentAction.user_id==item.user_id)).mappings().first()
            action=AgentAction(**dict(data)) if data else None
            if (action is None or action.metadata_.get(SIDECAR_KEY)!=authority or action.status!='completed'
                    or action.tool_name!='suggest_recommendation' or action.message_id!=item.message_id
                    or action.conversation_id!=item.conversation_id
                    or RecommendationArguments.model_validate(item,from_attributes=True).model_dump(mode='json')!=action.arguments):
                raise RecommendationNotFoundError
    except (ValueError,TypeError,KeyError,MemoryUseDenied):raise RecommendationNotFoundError from None


def _record_snapshot(model):
    return select(*(getattr(model,c.key).label(c.key) for c in inspect(model).column_attrs))
