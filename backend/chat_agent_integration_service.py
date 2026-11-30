"""저장 완료된 채팅 원문을 기존 Agent 파이프라인에 안전하게 연결합니다."""

from __future__ import annotations

from uuid import UUID, uuid5
from hashlib import sha256
from types import SimpleNamespace

from sqlalchemy import select

from agent.action_schemas import PersistActionPlanRequest
from agent.action_service import persist_action_plan
from agent.executor_service import execute_action
from agent.orchestrator import orchestrate_with_openai
from agent.schemas import OrchestratorMemoryContext, OrchestratorResult
from agent.recommendation_context import load_recommendation_context, recommendation_needed, related_memories
from agent.recommendation_schemas import RecommendationContext, RecommendationArguments, PreparedChatRecommendation
from agent.recommendation_service import get_recommendation
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest
from database import SessionLocal
from account_write_guard import require_active_account_for_write
from memory_retriever import retrieve_relevant_memories_safe
from models.conversation import Conversation
from models.message import Message
from models.user import User
from models.agent_action import AgentAction


AUTO_EXECUTE_TOOLS = {
    # Relationship 실패도 다른 domain 및 기본 reply를 rollback하지 않습니다.
    "record_relationship_event",
    # 명시적 장소 기록만 자동 실행하며 기존 place 관심 planning은 제외합니다.
    "record_place_event",
    # 신체 상태 실패도 다른 Record transaction이나 채팅 응답을 취소하지 않습니다.
    "record_body_state",
    # 인지 실패도 채팅 응답과 다른 도메인 저장을 취소하지 않습니다.
    "record_cognitive_state",
    "record_emotion",
    "record_daily_trace",
    "record_dream_goal",
}


def _load_user_message(message_id: UUID, *, expected_user_id=None) -> tuple[Message, UUID, UUID]:
    """Agent evidence로 사용할 활성 사용자의 정확한 user Message를 다시 확인합니다."""

    if SessionLocal is None:
        raise RuntimeError("database_not_configured")
    with SessionLocal() as db:
        row = db.execute(
            select(Message, Conversation)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .join(User, Conversation.user_id == User.id)
            .where(
                Message.id == message_id,
                Message.role == "user",
                Conversation.deleted_at.is_(None),
                User.deleted_at.is_(None),
            )
        ).one_or_none()
        if row is None:
            raise LookupError("active_user_message_not_found")
        message, conversation = row
        if message.user_id != conversation.user_id or (expected_user_id is not None and conversation.user_id != expected_user_id):
            raise LookupError("active_user_message_not_found")
        return message, conversation.user_id, conversation.id


def _deterministic_action_id(
    request_id: UUID | None,
    message_id: UUID,
    action: GatewayAction,
) -> UUID:
    """같은 채팅 Message의 같은 routing action에 항상 같은 UUID를 부여합니다."""

    namespace = request_id or message_id
    # 같은 요청의 여러 관계는 records 묶음 하나이며 routing 순서가 바뀌어도 재사용합니다.
    if action.intent == "record_relationship_event":
        return uuid5(namespace, "chat-relationship-v1")
    # Record 순서 변화와 관계없이 한 채팅 요청은 한 추천 Action만 가집니다.
    if action.intent == "suggest_recommendation":
        return uuid5(namespace, "chat-recommendation-v1")
    name = f"chat-agent-v1:{action.execution_order}:{action.type}:{action.intent}"
    return uuid5(namespace, name)


def prepare_chat_recommendation(
    message_id: UUID,
    request_id: UUID | None = None,
    relevant_memories=None,
    *, defer_delivery=False,
) -> tuple[OrchestratorResult | None, str | None]:
    """기존 Record routing을 유지하고 필요할 때만 추천 전용 판단과 저장을 추가합니다."""
    routing = None
    try:
        message, user_id, conversation_id = _load_user_message(message_id)
        selected = relevant_memories if relevant_memories is not None else retrieve_relevant_memories_safe(user_id, message.content)
        from memory_use_policy_service import routing_memory_projection, require_source_use, authority_sidecar
        with SessionLocal() as db:
            require_source_use(db, user_id, message, "MIXED")
            selected = routing_memory_projection(db, user_id, selected)
        memories = [OrchestratorMemoryContext(content=item.content, relevance=item.relevance) for item in selected]
        # 추가 개인 상태 없이 판단한 Record 결과를 유지하며 추천 필요성부터 확인합니다.
        routing = orchestrate_with_openai(message.content, memories, reference_time=message.created_at)
        routing._memory_use_authority = authority_sidecar(SimpleNamespace(user_id=user_id, request_id=request_id))
        if routing.task_plan is not None:
            from agent.task_plan import TaskRuntime
            runtime = TaskRuntime(routing.task_plan, user_id, message.id, message.content,reported_at=message.created_at).validate(routing.actions)
            routing._task_runtime = runtime
            runtime.prerequisites(lambda orders: run_chat_agent_integration(message.id, request_id, routing,
                only_orders=orders))
            # The existing Lv4 consumer owns judgment; avoid a second Lv3 judgment path.
            return routing, None
        candidates = [item for item in routing.actions if item.intent == "suggest_recommendation"]
        if not candidates or not recommendation_needed(message.content):
            return routing, None
        initial_plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction.model_validate(candidates[0].model_dump())])).plans[0]
        if initial_plan.status != "ready" or not initial_plan.implemented:
            return routing, None
        context = RecommendationContext(as_of=message.created_at)
        try:
            context = load_recommendation_context(user_id, message.created_at, message.content)
        except Exception as error:
            # 보조 context 실패는 기존 routing이나 답변 실패로 이어지지 않습니다.
            print(f"[noie] recommendation context unavailable: {type(error).__name__}")
        # 개인 context를 사용하는 두 번째 호출은 추천 전용이며 첫 Record 결과를 덮어쓰지 않습니다.
        memories = related_memories(memories, message.content)
        recommendation = orchestrate_with_openai(message.content, memories, reference_time=message.created_at, recommendation_context=context)
        candidates = [item for item in recommendation.actions if item.intent == "suggest_recommendation"]
        if not candidates:
            return routing, None
        action = GatewayAction.model_validate(candidates[0].model_dump())
        action.action_id = _deterministic_action_id(request_id, message_id, action)
        plan = create_tool_plan(ToolPlanRequest(actions=[action])).plans[0]
        if plan.status != "ready" or not plan.implemented:
            return routing, None
        if defer_delivery:
            from agent.daily_derived_binding import context_authority
            arguments = RecommendationArguments.model_validate(plan.arguments.model_dump())
            routing._prepared_chat_recommendation = PreparedChatRecommendation(
                user_id=user_id, conversation_id=conversation_id, message_id=message_id, request_id=request_id,
                source_sha256=sha256(message.content.encode()).hexdigest(), arguments=arguments,
                confidence=min(action.confidence, arguments.confidence), context=context,
                memories=[item.model_dump(mode="json") for item in memories][:4],
                use_authority=context_authority(context,SimpleNamespace(user_id=user_id,request_id=request_id)))
            return routing, "\n".join(part for part in (arguments.primary_action, arguments.alternative_action, arguments.rationale) if part)
        with SessionLocal() as db:
            saved = persist_action_plan(db, PersistActionPlanRequest(
                user_id=user_id, conversation_id=conversation_id, message_id=message_id, plans=[plan],
            ))[0]
            # 생성에 실제 사용한 스냅샷을 한 번만 기록합니다. 재시도는 최초 인자/근거를 보존합니다.
            # persist_action_plan은 이미 commit했으므로 context 저장 transaction에서 다시 보호합니다.
            require_active_account_for_write(db, user_id)
            locked = db.scalar(select(AgentAction).where(AgentAction.id == saved.id).with_for_update())
            if "recommendation_context" not in locked.metadata_:
                locked.metadata_ = {**locked.metadata_, "recommendation_context": context.model_dump(mode="json") if context else {},
                                    "recommendation_memories": [item.model_dump(mode="json") for item in memories]}
                from agent.daily_derived_binding import context_authority
                from memory_use_policy_service import SIDECAR_KEY,validate_sidecar
                authority=context_authority(context,SimpleNamespace(user_id=user_id,request_id=request_id))
                if authority is not None:
                    validate_sidecar(db,user_id,authority)
                    locked.metadata_={**locked.metadata_,SIDECAR_KEY:authority}
                db.commit()
        outcome = execute_action(action.action_id, user_id)
        if outcome.action.status != "completed" or outcome.fenced or not outcome.action.result:
            return routing, None
        event_id = UUID(outcome.action.result["data"]["recommendation_id"])
        with SessionLocal() as db:
            item = get_recommendation(db, event_id, user_id)
            # 사용자에게 보이는 문자열은 저장된 추천과 동일합니다. 주 추천+대안+근거만 표시합니다.
            parts = [item.primary_action]
            if item.alternative_action is not None:
                parts.append(item.alternative_action)
            parts.append(item.rationale)
            return routing, "\n".join(parts)
    except Exception as error:
        print(f"[noie] chat recommendation failed: {type(error).__name__}")
        # routing까지 성공했다면 다른 도메인 후보를 background에서 계속 기록합니다.
        return routing, None


def stage_final_chat_recommendation(context, arguments, reply, source, decision, prepared=None, *,
        response=None, evidence_links=(), evidence_complete=False,
        assistant_grounding=None, grounding_complete=False):
    """Existing Suggest execution, with publication deferred to assistant commit."""
    from agent.recommendation_service import ChatRecommendationReceipt, CHAT_DELIVERY_CAPABILITY
    arguments = RecommendationArguments.model_validate(arguments.model_dump())
    from lv4_production_service import validate_suggest_reply
    validate_suggest_reply(reply, arguments, source, decision=decision,
        relationship_bound=source == 'lv4' and evidence_complete
            and any(link.domain == 'relationship' for link in evidence_links))
    message, owner, conversation = _load_user_message(context.user_message_id, expected_user_id=context.user_id)
    if conversation != context.conversation_id:
        raise ValueError("recommendation_source_changed")
    from agent.future_work_suggest import require_source
    require_source(message, decision)
    if prepared is not None and (prepared.user_id != owner or prepared.conversation_id != conversation
            or prepared.message_id != message.id or prepared.request_id != context.request_id
            or prepared.source_sha256 != sha256(message.content.encode()).hexdigest()):
        raise ValueError("recommendation_candidate_owner_changed")
    action = GatewayAction(type="recommendation", intent="suggest_recommendation", mode="suggest",
        reason="final_chat_recommendation", confidence=arguments.confidence if source in {"lv4","object"} else
        min(arguments.confidence, prepared.confidence), requires_confirmation=False, execution_order=1, arguments=arguments)
    action.action_id = _deterministic_action_id(context.request_id, message.id, action)
    plan = create_tool_plan(ToolPlanRequest(actions=[action])).plans[0]
    if plan.status != "ready" or not plan.implemented:
        raise ValueError("final_recommendation_policy_rejected")
    binding = dict(version="chat-recommendation-v1", user_id=str(owner), conversation_id=str(conversation),
        message_id=str(message.id), request_id=str(context.request_id) if context.request_id else None,
        source_sha256=sha256(message.content.encode()).hexdigest(), reply_sha256=sha256(reply.encode()).hexdigest(),
        reply_source=source, arguments=arguments.model_dump(mode="json"), decision=decision,
        candidate_context=prepared.context.model_dump(mode="json") if prepared else {},
        candidate_memories=prepared.memories if prepared else [], confidence_basis="recommendation_candidate_not_arbitrator")
    if source == "lv4" and any(link.domain == "body" for link in evidence_links):
        binding["body_source_bound"] = True
    if source == "lv4" and any(link.domain == "emotion" for link in evidence_links):
        binding["emotion_source_bound"] = True
    if source == "lv4" and any(link.domain == "cognitive" for link in evidence_links):
        binding["cognitive_source_bound"] = True
    if source == 'lv4' and any(link.domain=='relationship' for link in evidence_links):
        if not evidence_complete:raise ValueError('relationship_evidence_incomplete')
        binding['relationship_source_bound'] = True
    schedule_links=[link for link in evidence_links if link.domain=='schedule']
    goal_links=[link for link in evidence_links if link.domain=='goal']
    if isinstance(decision,dict) and 'reported_goal' in decision and not goal_links:raise ValueError('goal_evidence_missing')
    if goal_links:
        if source!='lv4' or not evidence_complete or any(link.validity!='VERIFIED_SOURCE' for link in goal_links):
            raise ValueError('goal_evidence_incomplete')
        binding['goal_source_bound']=True
    if schedule_links:
        from datetime import datetime,timezone
        from agent.lv4.schedule_source import require_time_window
        if source!='lv4' or not evidence_complete or any(link.validity!='VERIFIED_SOURCE' for link in schedule_links):
            raise ValueError('schedule_evidence_incomplete')
        from agent.joint_judgment import marked as joint_marked
        # Joint schedule choices explicitly defer activity; they never promise a duration before the event.
        if not joint_marked(decision):require_time_window([link.snapshot for link in schedule_links],arguments,datetime.now(timezone.utc))
        binding['schedule_source_bound']=True
    lease = getattr(context, "chat_lease", None)
    if lease is not None:
        binding["request_lease"] = lease.stamp()
    if response is not None:
        from agent.recommendation_service import chat_response_digest
        from resource_budget import check_response_budget
        if response.get("reply") != reply:
            raise ValueError("recommendation_response_changed")
        check_response_budget(response)
        binding["response_sha256"] = chat_response_digest(response)
    with SessionLocal() as db:
        from memory_use_policy_service import (restore_authority, reject_unbound_reuse, verify_usage,
            authority_sidecar, SIDECAR_KEY)
        if prepared is not None and prepared.use_authority is not None:
            restore_authority(db, owner, prepared.use_authority)
        elif prepared is not None:
            reject_unbound_reuse(db, owner, prepared.memories)
        verify_usage(db)
        from chat_request_lifecycle import guard_context
        guard_context(db, context)
        saved = persist_action_plan(db, PersistActionPlanRequest(user_id=owner, conversation_id=conversation,
            message_id=message.id, plans=[plan]), _chat_capability=CHAT_DELIVERY_CAPABILITY,
            _chat_binding=binding, _chat_lease=lease)[0]
        require_active_account_for_write(db, owner)
        guard_context(db, context)
        row = db.scalar(select(AgentAction).where(AgentAction.id == saved.id).with_for_update())
        if row.metadata_.get("chat_delivery") != binding or row.arguments != arguments.model_dump(mode="json"):
            raise ValueError("recommendation_plan_changed")
        row.metadata_ = {**row.metadata_, "recommendation_context": prepared.context.model_dump(mode="json") if prepared and source != "lv4" else {},
            "recommendation_memories": prepared.memories if prepared and source != "lv4" else []}
        authority = authority_sidecar(context, binding.get("response_sha256"))
        if authority is None and prepared is not None and prepared.use_authority is not None:
            from copy import deepcopy
            from memory_use_policy_service import validate_sidecar
            authority={**deepcopy(prepared.use_authority),'response_sha256':binding.get('response_sha256')}
            validate_sidecar(db,owner,authority,request_id=context.request_id,response_hash=binding.get('response_sha256'))
        if authority is not None:
            row.metadata_ = {**row.metadata_, SIDECAR_KEY: authority}
        verify_usage(db)
        guard_context(db, context)
        db.commit()
    outcome = execute_action(action.action_id, owner, _chat_capability=CHAT_DELIVERY_CAPABILITY, _chat_lease=lease)
    if outcome.fenced or outcome.action.status != "completed" or not outcome.action.result:
        raise ValueError("recommendation_not_staged")
    receipt = ChatRecommendationReceipt(UUID(outcome.action.result["data"]["recommendation_id"]), action.action_id, binding)
    if response is not None:
        from agent.chat_recommendation_binding import persist_recovery_binding
        if source not in {"lv4","object"}:
            evidence_links = ()
            evidence_complete = prepared is not None and not prepared.memories and not any(
                getattr(prepared.context, name) for name in
                ("recent_states", "schedules", "dream_goals", "daily_life", "places"))
        with SessionLocal() as db:
            persist_recovery_binding(db, context, receipt, response,
                evidence_links=evidence_links, evidence_complete=evidence_complete,
                assistant_grounding=assistant_grounding,grounding_complete=grounding_complete)
    return receipt


def run_chat_agent_integration(
    message_id: UUID,
    request_id: UUID | None = None,
    prepared_routing: OrchestratorResult | None = None,
    *, only_orders=None,
) -> dict[int, str] | None:
    from memory_use_policy_service import usage_scope, chat_purpose, require_source_use, worker_write_scope
    try:
        source, owner, _ = _load_user_message(message_id)
        with usage_scope(owner, chat_purpose(source.content), SessionLocal):
            with SessionLocal() as db:
                require_source_use(db, owner, source, "MIXED")
            with worker_write_scope():
                return _run_chat_agent_with_memory_policy(message_id, request_id, prepared_routing, only_orders=only_orders)
    except Exception as error:
        print(f"[noie] chat agent integration failed: error={type(error).__name__}")


def _run_chat_agent_with_memory_policy(message_id, request_id=None, prepared_routing=None, *, only_orders=None):
    """Agent 실패를 chat 응답과 격리하고 허용된 record Tool만 자동 실행합니다."""

    try:
        message, user_id, conversation_id = _load_user_message(message_id)
        routing = prepared_routing
        from memory_use_policy_service import restore_authority, reject_unbound_reuse, routing_memory_projection, verify_usage
        with SessionLocal() as db:
            if routing is not None and getattr(routing, "_memory_use_authority", None) is not None:
                restore_authority(db, user_id, routing._memory_use_authority)
            elif routing is not None:
                reject_unbound_reuse(db, user_id, routing.actions)
        if routing is None:
            selected_memories = retrieve_relevant_memories_safe(user_id, message.content)
            with SessionLocal() as db:
                selected_memories = routing_memory_projection(db, user_id, selected_memories)
            memory_context = [OrchestratorMemoryContext(content=memory.content, relevance=memory.relevance) for memory in selected_memories]
            # 이미 응답 전 판단한 경우에는 추가 OpenAI 호출 없이 같은 후보를 재사용합니다.
            routing = orchestrate_with_openai(message.content, memory_context, reference_time=message.created_at)
        allowed_actions: list[GatewayAction] = []
        runtime = getattr(routing, '_task_runtime', None)
        if runtime is not None and runtime.error:
            return {}
        for action in routing.actions:
            if only_orders is not None and action.execution_order not in only_orders:
                continue
            if runtime is not None and only_orders is None and action.execution_order in runtime.attempted_orders:
                continue
            if runtime is not None and any(t.action_order == action.execution_order
                    and any(runtime.tasks[d] != 'completed' for d in t.depends_on) for t in runtime.plan.tasks):
                continue
            verify_usage(session_factory=SessionLocal)
            if action.type=='schedule':
                continue  # Schedule chat mutations must use the bound Preview/Approval path.
            gateway_action = GatewayAction.model_validate(action.model_dump())
            gateway_action.action_id = _deterministic_action_id(
                request_id,
                message_id,
                gateway_action,
            )
            allowed_actions.append(gateway_action)

        if not allowed_actions:
            return

        gateway_result = create_tool_plan(ToolPlanRequest(actions=allowed_actions))
        executable_plans = [
            plan
            for plan in gateway_result.plans
            if plan.tool_name in AUTO_EXECUTE_TOOLS
            and plan.mode == "record"
            and plan.status == "ready"
            and plan.implemented
            and not plan.requires_confirmation
        ]
        # Place mutations may be proposed here, but only the existing explicit
        # confirmation/Executor API can apply them. Never add them to AUTO_EXECUTE_TOOLS.
        place_review_plans=[plan for plan in gateway_result.plans
            if plan.tool_name=='manage_place_memory' and plan.mode=='execute'
            and plan.status=='pending_confirmation' and plan.implemented and plan.requires_confirmation]
        if not executable_plans and not place_review_plans:
            return

        if SessionLocal is None:
            raise RuntimeError("database_not_configured")
        saved_actions=[]
        if executable_plans:
            with SessionLocal() as db:
                saved_actions = persist_action_plan(
                    db,
                    PersistActionPlanRequest(
                        user_id=user_id,
                        conversation_id=conversation_id,
                        message_id=message_id,
                        plans=sorted(executable_plans, key=lambda plan: plan.execution_order),
                    ),
                )

        # 각 Tool은 독립 transaction이므로 하나의 실패가 다른 성공을 되돌리지 않습니다.
        outcomes = {}
        for action in saved_actions:
            if action.tool_name not in AUTO_EXECUTE_TOOLS or action.mode != "record" or action.requires_confirmation:
                continue
            try:
                outcome = execute_action(action.action_id, user_id)
                outcomes[action.execution_order] = outcome.action.status
            except Exception as error:
                print(
                    "[noie] chat agent executor failed: "
                    f"tool={action.tool_name} error={type(error).__name__}"
                )
        # An invalid optional Place proposal cannot roll back unrelated valid Record actions.
        for plan in place_review_plans:
            try:
                with SessionLocal() as db:
                    persist_action_plan(db,PersistActionPlanRequest(user_id=user_id,conversation_id=conversation_id,
                        message_id=message_id,plans=[plan]))
            except Exception as error:
                print(f'[noie] Place review proposal unavailable: error={type(error).__name__}')
        return outcomes
    except Exception as error:
        # 내부 메시지, API key, DB URL은 로그에 포함하지 않고 오류 종류만 남깁니다.
        print(
            "[noie] chat agent integration failed: "
            f"message_id={message_id} error={type(error).__name__}"
        )
