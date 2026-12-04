"""Action 계획 저장, 조회, 승인과 거절의 transaction을 관리합니다."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from account_write_guard import AccountWriteRejected, require_active_account_for_write

from agent.action_schemas import ConfirmationRequest, PersistActionPlanRequest
from models.agent_action import AgentAction
from models.conversation import Conversation
from models.message import Message
from models.user import User


INITIAL_STATUSES = {
    "planned",
    "pending_confirmation",
    "ready",
    "needs_review",
    "not_implemented",
    "rejected",
}
SAFE_POLICY_MESSAGES = {
    "unsupported_intent",
    "mode_not_allowed",
    "confirmation_forced_by_gateway",
    "unnecessary_confirmation_removed",
    "confidence_below_policy_threshold",
    "tool_not_implemented",
    "executor_not_connected",
    "duplicate_execution_order",
}


class ActionNotFoundError(Exception):
    """요청 사용자에게 노출할 수 있는 action이 없을 때 사용합니다."""


class ActionConflictError(Exception):
    """idempotency 충돌이나 허용되지 않은 상태 전이일 때 사용합니다."""


class ActionConfirmationError(Exception):
    """confirmation ID가 action과 일치하지 않을 때 사용합니다."""


class ActionValidationError(Exception):
    """활성 사용자/대화/메시지 또는 초기 상태가 올바르지 않을 때 사용합니다."""


class ActionDatabaseError(Exception):
    """DB 내부 정보를 외부에 노출하지 않기 위한 예외입니다."""


def _validate_owner_context(db: Session, data: PersistActionPlanRequest) -> Message | None:
    # LLM 호출 후의 계획/인자 저장도 개인정보 쓰기이므로 User 잠금을 commit까지 유지합니다.
    try:
        require_active_account_for_write(db, data.user_id)
    except AccountWriteRejected as error:
        raise ActionValidationError("활성 사용자를 찾을 수 없습니다.") from error
    from agent.schedule_chat_guard import guard_schedule_chat
    guard_schedule_chat(db,data.user_id)

    if data.conversation_id is not None:
        conversation = db.scalar(
            select(Conversation).where(
                Conversation.id == data.conversation_id,
                Conversation.user_id == data.user_id,
                Conversation.deleted_at.is_(None),
            )
        )
        if conversation is None:
            raise ActionValidationError("사용자의 활성 conversation을 찾을 수 없습니다.")

    if data.message_id is not None:
        if any(plan.tool_name == 'record_daily_trace' for plan in data.plans):
            # Reuse this source query for registration; column mappings cannot return stale ORM text.
            from agent.daily_write_admission import _columns
            with db.no_autoflush:
                values = db.execute(_columns(Message).join(Conversation, Message.conversation_id == Conversation.id)
                    .where(Message.id == data.message_id, Message.user_id == data.user_id, Message.role == 'user',
                        Conversation.user_id == data.user_id, Conversation.deleted_at.is_(None))
                    .with_for_update(read=True)).mappings().one_or_none()
            if values is None:
                raise ActionValidationError('daily_registration_source_unavailable')
            message = Message(**dict(values))
            if data.conversation_id is not None and message.conversation_id != data.conversation_id:
                raise ActionValidationError('daily_registration_source_mismatch')
            return message
        row = db.execute(
            select(Message, Conversation)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Message.id == data.message_id,
                Conversation.user_id == data.user_id,
                Conversation.deleted_at.is_(None),
            )
        ).one_or_none()
        if row is None:
            raise ActionValidationError("사용자의 message를 찾을 수 없습니다.")
        message, conversation = row
        if data.conversation_id is not None and message.conversation_id != data.conversation_id:
            raise ActionValidationError("message와 conversation이 일치하지 않습니다.")


def _action_values(data: PersistActionPlanRequest, plan) -> dict:
    if plan.status not in INITIAL_STATUSES:
        raise ActionValidationError("실행 이후 상태는 plan API로 저장할 수 없습니다.")
    if plan.can_execute:
        raise ActionValidationError("Persistence 단계에서는 Tool 실행을 활성화할 수 없습니다.")
    if plan.status == "pending_confirmation" and not plan.requires_confirmation:
        raise ActionValidationError("승인 대기 action에는 confirmation이 필요합니다.")
    if plan.status == "ready" and plan.requires_confirmation:
        raise ActionValidationError("승인 전 execute action을 ready로 저장할 수 없습니다.")
    confirmation_pending = plan.status == "pending_confirmation"
    confirmation_id = uuid4() if confirmation_pending else None
    confirmation_status = "pending" if confirmation_pending else "not_required"
    rejected_at = datetime.now(timezone.utc) if plan.status == "rejected" else None
    return {
        "user_id": data.user_id,
        "conversation_id": data.conversation_id,
        "message_id": data.message_id,
        "action_id": plan.action_id,
        "tool_name": plan.tool_name,
        "action_type": plan.action_type,
        "intent": plan.intent,
        "mode": plan.mode,
        "status": plan.status,
        "confidence": plan.confidence,
        "requires_confirmation": plan.requires_confirmation,
        "execution_order": plan.execution_order,
        "idempotency_key": plan.idempotency_key,
        "confirmation_status": confirmation_status,
        "confirmation_id": confirmation_id,
        "rejected_at": rejected_at,
        "attempt_count": 0,
        "arguments": plan.arguments.model_dump(mode="json") if plan.arguments else None,
        "metadata": {
            "gateway_implemented": plan.implemented,
            "policy_messages": [
                message for message in plan.policy_messages if message in SAFE_POLICY_MESSAGES
            ],
        },
    }


def persist_action_plan(db: Session, data: PersistActionPlanRequest, *, _chat_capability=None, _chat_binding=None, _chat_lease=None,
                       _schedule_preview=None, _schedule_preview_capability=None,
                       _goal_daily_preview=None, _goal_daily_capability=None,
                       _goal_progress_preview=None, _goal_progress_capability=None, _daily_principal=None,
                       _place_ui=False) -> list[AgentAction]:
    """한 Orchestrator 결과의 계획들을 한 transaction으로 저장하거나 재사용합니다."""

    from agent import daily_revision_service as revisions
    if data.daily_revision_input is not None and (len(data.plans)!=1 or data.plans[0].tool_name!=revisions.TOOL):
        raise ActionValidationError('daily_input_correction_only')
    if any(p.tool_name==revisions.TOOL for p in data.plans):
        if len(data.plans)!=1:raise ActionValidationError('single_daily_revision_required')
        try:revisions.clean(db);revisions.require_principal(_daily_principal,data.user_id)
        except ValueError as error:raise ActionConflictError(str(error)) from None
    try:
        daily_source = _validate_owner_context(db, data)
        from chat_request_lifecycle import guard_request, managed
        from agent.recommendation_service import CHAT_DELIVERY_CAPABILITY
        def chat_write_guard():
            from agent.schedule_chat_guard import guard_schedule_chat
            guard_schedule_chat(db,data.user_id)
            if _chat_capability is CHAT_DELIVERY_CAPABILITY:
                request = (_chat_binding or {}).get("request_id")
                row = guard_request(db, data.user_id, data.conversation_id, data.message_id,
                    UUID(request) if request else None, _chat_lease)
                if managed(row) and (_chat_binding or {}).get("request_lease") != _chat_lease.stamp():
                    raise ActionValidationError("Chat lease binding required")
            elif any(plan.tool_name == "suggest_recommendation" for plan in data.plans):
                from models.chat_request import ChatRequestRecord
                request = db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.user_message_id == data.message_id))
                if managed(request):
                    raise ActionConflictError("Chat request lease required")
        chat_write_guard()
        saved: list[AgentAction] = []
        for plan in sorted(data.plans, key=lambda item: item.execution_order):
            values = _action_values(data, plan)
            if plan.action_type=='schedule' and data.message_id is not None:
                from hashlib import sha256
                source=db.scalar(select(Message).where(Message.id==data.message_id,Message.user_id==data.user_id,Message.role=='user')
                    .execution_options(populate_existing=True))
                if source is not None:values['metadata']['schedule_source_sha256']=sha256(source.content.encode('utf8')).hexdigest()
            if _place_ui:
                from agent.place_review import UI_REQUIRED
                if plan.tool_name!='manage_place_memory':raise ActionValidationError('place_tool_required')
                values['metadata'][UI_REQUIRED]=True
            from agent.object_action_admission import bind_plan
            from fastapi import HTTPException
            try:
                bind_plan(db, data, plan, values)
            except (ValueError, HTTPException):
                raise ActionValidationError('Object approval/source unavailable') from None
            if plan.tool_name==revisions.TOOL:
                try:revisions.bind_values(db,values,_daily_principal,input_text=data.daily_revision_input)
                except (ValueError,TypeError,KeyError) as error:
                    code='daily_sensitive_source_required' if isinstance(error,revisions.DailyRevisionError) and str(error)=='daily_sensitive_source_required' else 'daily_revision_review_required'
                    raise ActionConflictError(code) from None
            if plan.tool_name == 'record_daily_trace':
                from agent.daily_write_admission import REGISTRATION_KEY, registration_binding
                try:
                    binding = registration_binding(values, daily_source)
                except (ValueError, TypeError) as error:
                    raise ActionValidationError('daily_registration_source_invalid') from error
                if binding is not None:
                    values['metadata'][REGISTRATION_KEY] = binding
                from agent.daily_write_admission import needs_confirmation
                args=values['arguments'] or {}
                if any(needs_confirmation(text) for text in (daily_source.content if daily_source else '',
                        args.get('summary',''),args.get('category') or '')):
                    if binding is None:
                        raise ActionValidationError('daily_sensitive_source_required')
                    if values['status'] == 'ready':
                        values.update(status='pending_confirmation',requires_confirmation=True,
                            confirmation_status='pending',confirmation_id=uuid4())
            from agent import goal_progress_service as progress
            if plan.tool_name == progress.TOOL:
                if (_goal_progress_capability is not progress.CAPABILITY or _goal_progress_preview is None
                    or len(data.plans)!=1 or any(v is not None for v in (_goal_daily_preview,_schedule_preview,_chat_binding))):
                    raise ActionValidationError('goal_progress_preparation_required')
                values['metadata'][progress.PREVIEW_KEY]=_goal_progress_preview
            elif _goal_progress_preview is not None:
                raise ActionValidationError('goal_progress_tool_required')
            from agent.goal_daily_link_service import LINK_ARGUMENTS, PREVIEW_KEY, PREVIEW_CAPABILITY as LINK_CAPABILITY, is_link_operation
            if plan.tool_name in LINK_ARGUMENTS:
                if (_goal_daily_capability is not LINK_CAPABILITY or _goal_daily_preview is None
                        or len(data.plans) != 1 or _schedule_preview is not None or _chat_binding is not None):
                    raise ActionValidationError('goal_daily_preparation_required')
                values['metadata'][PREVIEW_KEY] = _goal_daily_preview
            elif _goal_daily_preview is not None:
                raise ActionValidationError('goal_daily_tool_required')
            from agent.goal_progress_card_service import bind_values
            bind_values(values)
            if _schedule_preview is not None:
                from agent.schedule_preview_service import PREVIEW_CAPABILITY
                from agent.schedule_contract import SCHEDULE_ARGUMENTS
                if (_schedule_preview_capability is not PREVIEW_CAPABILITY or len(data.plans)!=1
                        or plan.tool_name not in SCHEDULE_ARGUMENTS or not plan.requires_confirmation):
                    raise ActionValidationError('schedule_preview_capability_required')
                values['metadata']['schedule_preview']=_schedule_preview
            if _chat_binding is not None:
                from agent.recommendation_service import CHAT_DELIVERY_CAPABILITY
                if (_chat_capability is not CHAT_DELIVERY_CAPABILITY or plan.tool_name != "suggest_recommendation"
                        or plan.mode != "suggest" or plan.requires_confirmation):
                    raise ActionValidationError("chat_delivery_capability_required")
                values["metadata"]["chat_delivery"] = _chat_binding
            inserted_id = db.scalar(
                pg_insert(AgentAction)
                .values(**values)
                .on_conflict_do_nothing()
                .returning(AgentAction.id)
            )
            if inserted_id is not None:
                row = db.get(AgentAction, inserted_id)
            else:
                row = db.scalar(
                    select(AgentAction).where(
                        or_(
                            AgentAction.action_id == plan.action_id,
                            AgentAction.idempotency_key == plan.idempotency_key,
                        )
                    )
                )
                if (
                    row is None
                    or row.action_id != plan.action_id
                    or row.idempotency_key != plan.idempotency_key
                    or row.user_id != data.user_id
                ):
                    raise ActionConflictError("action_id 또는 idempotency_key가 충돌합니다.")
            saved.append(row)
            from agent.object_action_admission import check_reuse
            try:
                check_reuse(row, values)
            except (ValueError, KeyError, TypeError):
                raise ActionConflictError('Object source changed; new confirmation required') from None
            if plan.tool_name == 'record_daily_trace':
                from agent.daily_write_admission import REGISTRATION_KEY
                metadata = row.metadata_
                if not isinstance(metadata, dict):
                    raise ActionConflictError('daily_registration_binding_invalid')
                expected_binding = values['metadata'].get(REGISTRATION_KEY)
                # Never backfill an old source-based Action. Completed legacy receipts stay historical.
                legacy_completed = row.status == 'completed' and REGISTRATION_KEY not in metadata
                if not legacy_completed and (metadata.get(REGISTRATION_KEY) != expected_binding
                        or (expected_binding is None and REGISTRATION_KEY in metadata)):
                    raise ActionConflictError('daily_registration_review_required')
            if _schedule_preview is not None and row.metadata_.get('schedule_preview')!=_schedule_preview:
                raise ActionConflictError('schedule_preview_binding_changed')
            if ('schedule_source_sha256' in row.metadata_ and row.metadata_['schedule_source_sha256']!=values['metadata'].get('schedule_source_sha256')):
                raise ActionConflictError('schedule_source_changed')
            if _chat_binding is not None and (row.metadata_.get("chat_delivery") != _chat_binding
                    or row.arguments != values["arguments"] or row.conversation_id != data.conversation_id
                    or row.message_id != data.message_id):
                raise ActionConflictError("chat_delivery_binding_changed")
            from agent.schedule_contract import SCHEDULE_ARGUMENTS
            from agent.declared_record_binding import is_declared_record, validate_declared_plan_reuse, validate_declared_record
            if progress.is_progress(plan) or progress.is_progress(row):
                try:
                    if row.metadata_.get(progress.PREVIEW_KEY)!=_goal_progress_preview: raise ValueError('progress_preview_changed')
                    progress.validate_plan_reuse(db,row,values)
                except (ValueError,TypeError,KeyError): raise ActionConflictError('goal_progress_request_changed') from None
            elif is_link_operation(plan) or is_link_operation(row):
                from agent.goal_daily_link_service import validate_plan_reuse
                try:
                    if row.metadata_.get(PREVIEW_KEY) != _goal_daily_preview:
                        raise ValueError('goal_daily_binding_changed')
                    validate_plan_reuse(db, row, values)
                except (ValueError, TypeError, KeyError):
                    raise ActionConflictError('goal_daily_request_binding_changed') from None
            elif plan.tool_name==revisions.TOOL or row.tool_name==revisions.TOOL:
                if (plan.tool_name!=row.tool_name or row.arguments!=values['arguments'] or row.user_id!=data.user_id
                        or row.message_id!=values['message_id'] or row.conversation_id!=values['conversation_id']
                        or row.metadata_.get(revisions.KEY)!=values['metadata'].get(revisions.KEY)):
                    raise ActionConflictError('daily_revision_request_changed')
            elif is_declared_record(plan) or is_declared_record(row):
                try:
                    validate_declared_plan_reuse(row, values)
                    if row.status == 'completed':
                        validate_declared_record(db, row, completed=True)
                except (ValueError, TypeError):
                    raise ActionConflictError('declared_request_binding_changed') from None
            if (plan.tool_name == 'record_relationship_event' or plan.action_type == 'relationship'
                    or row.tool_name == 'record_relationship_event' or row.action_type == 'relationship'):
                from agent.relationship_action_binding import validate_relationship_plan_reuse, validate_completed_relationship
                try:
                    validate_relationship_plan_reuse(row, values)
                    if row.status == 'completed':
                        validate_completed_relationship(db, row)
                except (ValueError, TypeError):
                    raise ActionConflictError('relationship_request_binding_changed') from None
            from agent.state_record_binding import STATE_RECORDS, validate_state_plan_reuse
            if plan.tool_name in STATE_RECORDS:
                try:
                    validate_state_plan_reuse(row, values)
                except (ValueError, TypeError):
                    raise ActionConflictError("state_request_payload_changed") from None
            if plan.tool_name in SCHEDULE_ARGUMENTS:
                try:
                    existing_arguments = SCHEDULE_ARGUMENTS[plan.tool_name].model_validate(row.arguments).model_dump(mode="json")
                except ValueError:
                    raise ActionConflictError("schedule_request_payload_changed") from None
                if (existing_arguments != values["arguments"] or row.tool_name != plan.tool_name
                        or row.mode != "execute" or not row.requires_confirmation
                        or row.conversation_id != data.conversation_id or row.message_id != data.message_id):
                    raise ActionConflictError("schedule_request_payload_changed")
        chat_write_guard()
        db.commit()
        for row in saved:
            db.refresh(row)
            if row.tool_name==revisions.TOOL and row.status=='pending_confirmation':
                row._daily_revision_review=revisions.preview(row)
            if row.tool_name == 'record_daily_trace' and row.requires_confirmation and daily_source is not None:
                # Response-only review text; never duplicate the source in persisted metadata.
                row._daily_review_source=daily_source.content
        return saved
    except (ActionValidationError, ActionConflictError):
        db.rollback()
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise ActionDatabaseError from error


def get_action(db: Session, action_id: UUID, user_id: UUID) -> AgentAction:
    from agent.daily_revision_service import public_action_predicate
    from agent.object_action_admission import owned_object_action_context
    try:
        row = db.scalar(
            select(AgentAction).where(
                AgentAction.action_id == action_id,
                AgentAction.user_id == user_id,
                owned_object_action_context(),
                # Revised creator payloads are not current facts; operation receipts are redacted by the DTO.
                or_(AgentAction.tool_name=='revise_daily_life_event',public_action_predicate()),
            )
        )
        if row is None:
            raise ActionNotFoundError
        from agent.recommendation_service import require_public_chat_action
        try:
            require_public_chat_action(db, row)
            if row.tool_name == 'suggest_recommendation':
                from agent.recommendation_service import require_suggest_read_authority
                require_suggest_read_authority(row.arguments, row.metadata_)
        except ValueError:
            raise ActionNotFoundError from None
        return row
    except ActionNotFoundError:
        raise
    except SQLAlchemyError as error:
        raise ActionDatabaseError from error


def list_user_actions(db: Session, user_id: UUID) -> list[AgentAction]:
    from agent.daily_revision_service import public_action_predicate
    from agent.object_action_admission import owned_object_action_context
    try:
        active_user = db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None)))
        if active_user is None:
            raise ActionNotFoundError
        from agent.recommendation_service import public_chat_action
        rows = list(
            db.scalars(
                select(AgentAction)
                .where(AgentAction.user_id == user_id, owned_object_action_context(), public_chat_action(),
                    public_action_predicate())
                .order_by(AgentAction.created_at.desc(), AgentAction.execution_order.asc())
            ).all()
        )
        from agent.recommendation_service import require_suggest_read_authority
        visible = []
        for row in rows:
            if row.tool_name == 'suggest_recommendation':
                try:require_suggest_read_authority(row.arguments, row.metadata_)
                except ValueError:continue
            visible.append(row)
        return visible
    except ActionNotFoundError:
        raise
    except SQLAlchemyError as error:
        raise ActionDatabaseError from error


def _transition_confirmation(
    db: Session,
    action_id: UUID,
    data: ConfirmationRequest,
    *,
    reject: bool,
    principal=None,
) -> AgentAction:
    if db.new or db.dirty or db.deleted:
        with db.no_autoflush:
            tool=db.scalar(select(AgentAction.tool_name).where(AgentAction.action_id==action_id,AgentAction.user_id==data.user_id))
        if tool=='revise_daily_life_event':raise ActionConflictError('daily_revision_clean_session_required')
    try:
        # 승인/거절도 User -> Action 순서를 지켜 purge와 잠금 순서가 뒤집히지 않습니다.
        require_active_account_for_write(db, data.user_id)
        from agent.schedule_chat_guard import guard_schedule_chat
        guard_schedule_chat(db,data.user_id)
        from agent.object_action_admission import owned_object_action_context
        row = db.scalar(
            select(AgentAction)
            .where(AgentAction.action_id == action_id, AgentAction.user_id == data.user_id,
                   owned_object_action_context())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise ActionNotFoundError
        if row.confirmation_id != data.confirmation_id:
            raise ActionConfirmationError
        if row.status != "pending_confirmation" or row.confirmation_status != "pending":
            raise ActionConflictError("현재 상태에서는 승인 또는 거절할 수 없습니다.")
        if not reject:
            from agent.object_action_admission import confirm_source
            from fastapi import HTTPException
            try:
                confirm_source(db, row)
            except (ValueError, HTTPException):
                raise ActionConflictError('Object source changed; new confirmation required') from None
        daily_confirmation = row.tool_name == 'record_daily_trace'
        revision_confirmation = row.tool_name == 'revise_daily_life_event'
        place_confirmation = row.tool_name == 'manage_place_memory'
        object_confirmation = row.tool_name in ('prepare_thing_identity_transition','apply_thing_link_correction','revise_thing_report') or bool((row.metadata_ or {}).get('object_chat_required_v1'))
        if row.tool_name in ('prepare_thing_identity_transition','apply_thing_link_correction'):
            from agent.thing_correction_service import confirm
            try:confirm(db,row,principal,data.preview_digest)
            except (ValueError,KeyError,TypeError):raise ActionConflictError('thing_correction_review_required') from None
        elif object_confirmation:
            from agent.object_dialogue import validate_approval,stamp
            try:
                if principal is None or principal.user_id!=row.user_id or data.preview_digest!=stamp(row):raise ValueError('object_review_required')
                validate_approval(db,row)
            except (ValueError,KeyError,TypeError):raise ActionConflictError('object_dialogue_approval_required') from None
        if place_confirmation:
            from agent.place_dialogue import validate_approval
            try:validate_approval(db,row)
            except (ValueError,KeyError,TypeError):raise ActionConflictError('place_dialogue_approval_required') from None
        if place_confirmation and not reject:
            from agent.place_review import action_review,UI_REQUIRED
            import hmac
            review=action_review(db,row)
            if ((row.metadata_ or {}).get(UI_REQUIRED) or data.preview_digest is not None) and (
                    principal is None or principal.user_id!=row.user_id or review['state']!='pending_confirmation'
                    or data.preview_digest is None or not hmac.compare_digest(data.preview_digest,review['preview_digest'])):
                raise ActionConflictError('place_review_changed')
        if revision_confirmation:
            from agent import daily_revision_service as revisions
            try:
                revisions.require_principal(principal,row.user_id)
                if not reject:revisions.confirm(db,row,principal,data.preview_digest)
            except (ValueError,TypeError,KeyError):raise ActionConflictError('daily_revision_review_required') from None
        if daily_confirmation:
            if principal is None or principal.user_id != row.user_id:
                raise ActionConfirmationError('authenticated_daily_confirmation_required')
            if not reject:
                from agent.daily_write_admission import confirmation_preview, review_confirmation
                import hmac
                try:
                    if data.preview_digest is None or not hmac.compare_digest(
                            data.preview_digest,confirmation_preview(row)['preview_digest']):
                        raise ValueError('daily_confirmation_changed')
                    review_confirmation(db,row)
                except (ValueError,TypeError,KeyError):
                    raise ActionConflictError('daily_reconfirmation_required') from None
        from agent.goal_progress_card_service import validate_action as validate_card, require_access, CardError
        card = validate_card(db,row)
        if card is not None:
            try: require_access(card)
            except CardError: raise ActionNotFoundError from None
        if not reject:
            if card is not None and row.metadata_['goal_progress_card']['state'] != 'ready':
                raise ActionConflictError('goal_progress_card_not_ready')
            from agent import goal_progress_service as progress
            if progress.is_progress(row):
                import hmac
                try:
                    args=progress.validate_operation(db,row)
                    from agent.goal_progress_card_service import review_action
                    with review_action(db,row):
                        _,sha,_=progress._compile(db,row.user_id,args,fill=False)
                    if data.preview_digest is None or not hmac.compare_digest(data.preview_digest,args.evidence_digest) or sha!=args.evidence_digest:
                        raise ValueError('progress_reconfirm_required')
                except (ValueError,TypeError,KeyError): raise ActionConflictError('goal_progress_reconfirm_required') from None
            from agent.goal_daily_link_service import is_link_operation, validate_operation
            if is_link_operation(row):
                import hmac
                try:
                    args = validate_operation(db, row, fresh=True)
                    if data.preview_digest is None or not hmac.compare_digest(data.preview_digest, args.evidence_digest):
                        raise ActionConfirmationError('Goal/Daily preview approval required')
                except (ValueError, TypeError, KeyError):
                    raise ActionConflictError('goal_daily_reconfirm_required') from None
            binding=row.metadata_.get('schedule_preview')
            if binding is not None:
                import hmac
                if (data.preview_digest is None or not isinstance(binding,dict)
                        or not isinstance(binding.get('preview_digest'),str) or not hmac.compare_digest(
                        data.preview_digest,binding['preview_digest'])):
                    raise ActionConfirmationError('Schedule preview approval required')
                from agent.schedule_preview_service import validate_bound_preview
                try:validate_bound_preview(db,row)
                except ValueError:raise ActionConflictError('schedule_preview_stale_or_invalid') from None
            elif data.preview_digest is not None and not is_link_operation(row) and not progress.is_progress(row) and not daily_confirmation and not revision_confirmation and not place_confirmation and not object_confirmation:
                raise ActionConfirmationError('Action has no bound schedule preview')

        from agent.goal_daily_link_service import is_link_operation, validate_operation
        if is_link_operation(row):
            try:
                validate_operation(db, row)
            except (ValueError, TypeError, KeyError):
                raise ActionConflictError('goal_daily_binding_invalid') from None

        now = datetime.now(timezone.utc)
        from agent import goal_progress_service as progress
        if progress.is_progress(row):
            try: progress.validate_operation(db,row)
            except (ValueError,TypeError,KeyError): raise ActionConflictError('goal_progress_binding_invalid') from None
        if reject:
            row.status = "rejected"
            row.confirmation_status = "rejected"
            row.rejected_at = now
        else:
            row.status = "ready"
            row.confirmation_status = "confirmed"
            row.confirmed_at = now
        guard_schedule_chat(db,data.user_id)
        db.commit()
        db.refresh(row)
        return row
    except (ActionNotFoundError, ActionConfirmationError, ActionConflictError):
        db.rollback()
        raise
    except SQLAlchemyError as error:
        db.rollback()
        raise ActionDatabaseError from error


def confirm_action(db: Session, action_id: UUID, data: ConfirmationRequest, *, principal=None) -> AgentAction:
    return _transition_confirmation(db, action_id, data, reject=False,principal=principal)


def reject_action(db: Session, action_id: UUID, data: ConfirmationRequest, *, principal=None) -> AgentAction:
    return _transition_confirmation(db, action_id, data, reject=True,principal=principal)
