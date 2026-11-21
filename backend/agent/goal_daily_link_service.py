"""Internal explicit approval preparation and no-write relationship reads."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import hmac
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.exc import SQLAlchemyError
from account_write_guard import bound_lifecycle_lock_wait, require_active_account_for_write
from auth_context import AuthPrincipal
from memory_privacy import automatic_memory_allowed
from memory_use_policy_service import MemoryUseDenied, canonical_source_predicate, source_view
from models import AgentAction, DailyLifeEvent, DreamGoal, GoalDailyLink, Message, User
from agent.chat_recommendation_binding import digest
from agent.declared_record_binding import validate_declared_record
from agent.goal_daily_link_schemas import LINK_ARGUMENTS, GoalDailyLinkPreview, GoalDailyLinkView
from agent.schedule_evidence_snapshot import readonly_session
from datetime import datetime, timezone

VERSION = 'goal-daily-link-v1'
PREVIEW_KEY = 'goal_daily_preview'
PREVIEW_CAPABILITY = object()
_principal = ContextVar('goal_daily_operation_principal', default=None)


class GoalDailyLinkError(ValueError):
    pass


@contextmanager
def _safe_reader(factory):
    try:
        with readonly_session(factory) as db:
            yield db
    except SQLAlchemyError:
        raise GoalDailyLinkError('database_unavailable') from None


def require_principal(principal, owner=None):
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, 'Authentication required')
    if owner is not None and principal.user_id != owner:
        raise HTTPException(403, 'Owner mismatch')
    return principal.user_id


@contextmanager
def operation_principal(principal):
    token = _principal.set(principal)
    try:
        yield
    finally:
        _principal.reset(token)


def is_link_operation(action):
    return action.tool_name in LINK_ARGUMENTS or PREVIEW_KEY in (getattr(action, 'metadata_', None) or {})


def action_identity(owner, request_id):
    if not isinstance(request_id, UUID):
        raise GoalDailyLinkError('invalid_request_identifier')
    return uuid5(owner, VERSION + ':' + str(request_id))


def lock_owner(db, owner):
    # Exclusive FIRST; upgrading the existing FOR SHARE account guard can deadlock.
    bound_lifecycle_lock_wait(db)
    if db.scalar(select(User.id).where(User.id == owner, User.deleted_at.is_(None)).with_for_update()) is None:
        raise GoalDailyLinkError('owner_unavailable')
    require_active_account_for_write(db, owner)


def _active(db, owner):
    if db.scalar(select(User.id).where(User.id == owner, User.deleted_at.is_(None))) is None:
        raise GoalDailyLinkError('owner_unavailable')


def _pair(db, owner, goal_id, daily_id, *, lock=False):
    _active(db, owner)
    if not isinstance(goal_id, UUID) or not isinstance(daily_id, UUID):
        raise GoalDailyLinkError('invalid_evidence_identifier')
    material, rows, available = [], [], True
    now = datetime.now(timezone.utc)
    for model, ident, fields in ((DreamGoal, goal_id, ('statement', 'kind')),
                                (DailyLifeEvent, daily_id, ('summary', 'category'))):
        query = select(model).where(model.id == ident, model.user_id == owner).execution_options(populate_existing=True)
        if model is DailyLifeEvent:
            from agent.daily_revision_service import unchanged_daily
            query=query.where(unchanged_daily())
        row = db.scalar(query.with_for_update() if lock else query)
        if row is None:
            raise GoalDailyLinkError('evidence_unavailable')
        query = select(AgentAction).where(AgentAction.id == row.agent_action_id,
                                         AgentAction.user_id == owner).execution_options(populate_existing=True)
        action = db.scalar(query.with_for_update() if lock else query)
        if action is None:
            raise GoalDailyLinkError('evidence_unavailable')
        try:
            validate_declared_record(db, action, item=row, completed=action.status == 'completed')
        except (ValueError, TypeError):
            raise GoalDailyLinkError('evidence_changed') from None
        payload = {field: getattr(row, field) for field in fields}
        if any(isinstance(value, str) and not automatic_memory_allowed(value) for value in payload.values()):
            raise GoalDailyLinkError('evidence_restricted')
        message_material = None
        if row.message_id is not None:
            query = select(Message).where(Message.id == row.message_id).execution_options(populate_existing=True)
            message = db.scalar(query.with_for_update() if lock else query)
            try:
                allowed = db.scalar(select(model.id).where(model.id == row.id,
                    canonical_source_predicate(model, owner, now, 'SELF_ANALYSIS')))
                view, _ = source_view(db, owner, message, 'SELF_ANALYSIS', track=False)
                if allowed is None or view != message.content or not automatic_memory_allowed(message.content):
                    raise GoalDailyLinkError('evidence_restricted')
            except MemoryUseDenied:
                raise GoalDailyLinkError('evidence_restricted') from None
            message_material = dict(id=message.id, user_id=message.user_id, conversation_id=message.conversation_id,
                role=message.role, content_sha256=hashlib.sha256(message.content.encode()).hexdigest(),
                created_at=message.created_at.isoformat())
        available = available and message_material is not None and action.status == 'completed'
        material.append(dict(id=row.id, owner=row.user_id, conversation_id=row.conversation_id,
            message_id=row.message_id, origin_action_id=row.agent_action_id, payload=payload,
            source=row.source, updated_at=row.updated_at.isoformat(), message=message_material,
            action=dict(tool=action.tool_name, status=action.status, arguments=action.arguments,
                        result=action.result, updated_at=action.updated_at.isoformat())))
        rows.append(row)
    return rows, digest(dict(version=VERSION, operation='link', owner=owner, records=material)), available


def _owned_link(db, owner, link_id, *, lock=False):
    _active(db, owner)
    if not isinstance(link_id, UUID):
        raise GoalDailyLinkError('invalid_link_identifier')
    query = select(GoalDailyLink).where(GoalDailyLink.id == link_id,
        GoalDailyLink.user_id == owner).execution_options(populate_existing=True)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise GoalDailyLinkError('link_unavailable')
    return row


def _pair_generation(db, owner, goal_id, daily_id):
    # Unlink retains every generation; total and terminal counts cannot ABA through
    # any supported create/unlink operation. No global relationship limit is added.
    total, terminal = db.execute(select(func.count(GoalDailyLink.id),
        func.coalesce(func.sum(case((GoalDailyLink.status == 'unlinked', 1), else_=0)), 0)).where(
            GoalDailyLink.user_id == owner, GoalDailyLink.goal_id == goal_id,
            GoalDailyLink.daily_life_event_id == daily_id)).one()
    return digest(dict(owner=owner, goal_id=goal_id, daily_id=daily_id, total=total, unlinked=terminal))


def _approval_digest(source, generation):
    return digest(dict(version=VERSION, source_sha256=source, pair_generation_sha256=generation))


def _unlink_digest(row):
    return digest(dict(version=VERSION, operation='unlink', owner=row.user_id, link_id=row.id,
        goal_id=row.goal_id, daily_id=row.daily_life_event_id, create_action_id=row.create_action_id, status=row.status))


def preview_goal_daily_link(factory, principal, goal_id, daily_id):
    owner = require_principal(principal)
    with _safe_reader(factory) as db:
        rows, source, available = _pair(db, owner, goal_id, daily_id)
        evidence = _approval_digest(source, _pair_generation(db, owner, goal_id, daily_id))
        goal, daily = rows
        return GoalDailyLinkPreview(operation='link', goal_id=goal.id, daily_life_event_id=daily.id,
            goal_statement=goal.statement, goal_kind=goal.kind, daily_summary=daily.summary,
            daily_category=daily.category, evidence_digest=evidence,
            source_status='available' if available else 'unverifiable')


def preview_goal_daily_unlink(factory, principal, link_id):
    owner = require_principal(principal)
    with _safe_reader(factory) as db:
        row = _owned_link(db, owner, link_id)
        return GoalDailyLinkPreview(operation='unlink', link_id=row.id, goal_id=row.goal_id,
            daily_life_event_id=row.daily_life_event_id, evidence_digest=_unlink_digest(row), source_status='not_disclosed')


def validate_operation(db, action, *, fresh=False, lock=False):
    require_principal(_principal.get(), action.user_id)
    schema = LINK_ARGUMENTS.get(action.tool_name)
    if (schema is None or (action.action_type, action.intent, action.mode, action.requires_confirmation) !=
            ('dream_goal', action.tool_name, 'execute', True) or action.confirmation_id is None
            or action.conversation_id is not None or action.message_id is not None):
        raise GoalDailyLinkError('operation_binding_invalid')
    args = schema.model_validate(action.arguments)
    seal = action.metadata_.get(PREVIEW_KEY)
    from agent.goal_progress_card_service import validate_action, seal_fields
    if (not isinstance(seal, dict) or set(seal) != seal_fields(action,{'version', 'owner', 'request_id', 'tool', 'arguments_sha256',
                                                 'source_sha256', 'pair_generation_sha256'})
            or any(not isinstance(value, str) for value in seal.values())
            or seal['version'] != VERSION or seal['owner'] != str(action.user_id)
            or seal['tool'] != action.tool_name or seal['arguments_sha256'] != digest(args.model_dump(mode='json'))
            or action.action_id != action_identity(action.user_id, UUID(seal['request_id']))
            or 'schedule_preview' in action.metadata_):
        raise GoalDailyLinkError('operation_binding_invalid')
    validate_action(db,action)
    for key in ('source_sha256', 'pair_generation_sha256'):
        if len(seal[key]) != 64 or any(c not in '0123456789abcdef' for c in seal[key]):
            raise GoalDailyLinkError('operation_binding_invalid')
    if action.tool_name == 'link_goal_daily':
        if _approval_digest(seal['source_sha256'], seal['pair_generation_sha256']) != args.evidence_digest:
            raise GoalDailyLinkError('operation_binding_invalid')
    elif seal['source_sha256'] != digest(None) or seal['pair_generation_sha256'] != digest(None):
        raise GoalDailyLinkError('operation_binding_invalid')
    if fresh:
        if action.tool_name == 'link_goal_daily':
            _, source, _ = _pair(db, action.user_id, args.goal_id, args.daily_life_event_id, lock=lock)
            current = _approval_digest(source, _pair_generation(db, action.user_id, args.goal_id, args.daily_life_event_id))
        else:
            current = _unlink_digest(_owned_link(db, action.user_id, args.link_id, lock=lock))
        if not hmac.compare_digest(current, args.evidence_digest):
            raise GoalDailyLinkError('reconfirm_required')
    return args


def validate_plan_reuse(db, action, values):
    args = validate_operation(db, action)
    if any(getattr(action, key) != values[key] for key in ('action_type', 'intent', 'tool_name', 'mode',
            'requires_confirmation', 'confidence', 'execution_order', 'conversation_id', 'message_id')):
        raise GoalDailyLinkError('operation_request_changed')
    if args.model_dump(mode='json') != values['arguments']:
        raise GoalDailyLinkError('operation_request_changed')
    if action.status == 'completed':
        validate_history(db, action)


def validate_history(db, action):
    args = validate_operation(db, action)
    if action.confirmation_status != 'confirmed' or action.confirmed_at is None:
        raise GoalDailyLinkError('approval_required')
    if action.tool_name == 'link_goal_daily':
        row = db.scalar(select(GoalDailyLink).where(GoalDailyLink.create_action_id == action.id,
                                                  GoalDailyLink.user_id == action.user_id))
        if (row is None or (row.goal_id, row.daily_life_event_id, row.approved_evidence_sha256, row.snapshot_version) !=
                (args.goal_id, args.daily_life_event_id, args.evidence_digest, VERSION)):
            raise GoalDailyLinkError('completed_link_binding_invalid')
        outcome = 'goal_daily_linked'
    else:
        row = _owned_link(db, action.user_id, args.link_id)
        if row.status != 'unlinked':
            raise GoalDailyLinkError('completed_unlink_binding_invalid')
        outcome = 'goal_daily_unlinked'
    if action.result != {'outcome': outcome, 'data': {'link_id': str(row.id)}}:
        raise GoalDailyLinkError('completed_operation_result_invalid')
    return row


def _prepare(db, principal, request_id, tool, args):
    owner = require_principal(principal)
    try:
        with operation_principal(principal):
            lock_owner(db, owner)
            ident = action_identity(owner, request_id)
            existing = db.scalar(select(AgentAction).where(AgentAction.action_id == ident))
            if existing is not None:
                old = validate_operation(db, existing)
                if existing.tool_name != tool or old.model_dump(mode='json') != args.model_dump(mode='json'):
                    raise GoalDailyLinkError('operation_request_changed')
                if existing.status == 'completed':
                    validate_history(db, existing)
                return existing
            source, generation = digest(None), digest(None)
            if tool == 'link_goal_daily':
                _, source, _ = _pair(db, owner, args.goal_id, args.daily_life_event_id, lock=True)
                generation = _pair_generation(db, owner, args.goal_id, args.daily_life_event_id)
                current = _approval_digest(source, generation)
            else:
                current = _unlink_digest(_owned_link(db, owner, args.link_id, lock=True))
            if not hmac.compare_digest(current, args.evidence_digest):
                raise GoalDailyLinkError('reconfirm_required')
            from agent.tool_gateway import create_tool_plan
            from agent.tool_schemas import GatewayAction, ToolPlanRequest
            from agent.action_schemas import PersistActionPlanRequest
            from agent.action_service import persist_action_plan
            plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=ident, type='dream_goal',
                intent=tool, mode='execute', reason='Explicit owner-reviewed relationship', confidence=1.0,
                requires_confirmation=True, execution_order=1, arguments=args)])).plans[0]
            if plan.status != 'pending_confirmation' or not plan.implemented:
                raise GoalDailyLinkError('operation_policy_rejected')
            seal = dict(version=VERSION, owner=str(owner), request_id=str(request_id), tool=tool,
                        arguments_sha256=digest(args.model_dump(mode='json')),
                        source_sha256=source, pair_generation_sha256=generation)
            return persist_action_plan(db, PersistActionPlanRequest(user_id=owner, plans=[plan]),
                _goal_daily_preview=seal, _goal_daily_capability=PREVIEW_CAPABILITY)[0]
    except SQLAlchemyError:
        db.rollback()
        raise GoalDailyLinkError('database_unavailable') from None
    except Exception:
        db.rollback()
        raise


def prepare_goal_daily_link(db, principal, request_id, goal_id, daily_id, evidence_digest):
    require_principal(principal)
    return _prepare(db, principal, request_id, 'link_goal_daily',
        LINK_ARGUMENTS['link_goal_daily'](goal_id=goal_id, daily_life_event_id=daily_id, evidence_digest=evidence_digest))


def prepare_goal_daily_unlink(db, principal, request_id, link_id, evidence_digest):
    require_principal(principal)
    return _prepare(db, principal, request_id, 'unlink_goal_daily',
        LINK_ARGUMENTS['unlink_goal_daily'](link_id=link_id, evidence_digest=evidence_digest))


def confirm_goal_daily_operation(db, principal, action_id, confirmation_id, evidence_digest):
    owner = require_principal(principal)
    from agent.action_service import confirm_action, ActionConflictError
    from agent.action_schemas import ConfirmationRequest
    with operation_principal(principal):
        action = db.scalar(select(AgentAction).where(AgentAction.action_id == action_id, AgentAction.user_id == owner))
        if action is None:
            raise GoalDailyLinkError('operation_unavailable')
        try:
            validate_operation(db, action)
        except (ValueError, TypeError, KeyError):
            raise ActionConflictError('goal_daily_binding_invalid') from None
        return confirm_action(db, action_id, ConfirmationRequest(user_id=owner,
            confirmation_id=confirmation_id, preview_digest=evidence_digest))


def execute_goal_daily_operation(principal, action_id):
    owner = require_principal(principal)
    from agent import executor_service
    with operation_principal(principal):
        if executor_service.SessionLocal is None:
            raise GoalDailyLinkError('database_unavailable')
        with executor_service.SessionLocal() as db:
            action = db.scalar(select(AgentAction).where(AgentAction.action_id == action_id, AgentAction.user_id == owner))
            if action is None:
                raise GoalDailyLinkError('operation_unavailable')
            try:
                validate_operation(db, action)
            except (ValueError, TypeError, KeyError):
                raise executor_service.ExecutorConflictError('goal_daily_binding_invalid') from None
        return executor_service.execute_action(action_id, owner)


def get_goal_daily_link(factory, principal, link_id):
    owner = require_principal(principal)
    with operation_principal(principal), _safe_reader(factory) as db:
        row = _owned_link(db, owner, link_id)
        creator = db.get(AgentAction, row.create_action_id)
        if creator is None or creator.user_id != owner:
            raise GoalDailyLinkError('link_unavailable')
        args = validate_operation(db, creator)
        if (creator.tool_name != 'link_goal_daily' or creator.confirmation_status != 'confirmed'
                or creator.confirmed_at is None or (row.goal_id, row.daily_life_event_id,
                row.approved_evidence_sha256, row.snapshot_version) !=
                (args.goal_id, args.daily_life_event_id, args.evidence_digest, VERSION)):
            raise GoalDailyLinkError('link_provenance_invalid')
        try:
            _, source, available = _pair(db, owner, row.goal_id, row.daily_life_event_id)
            current = _approval_digest(source, creator.metadata_[PREVIEW_KEY]['pair_generation_sha256'])
            state = 'CHANGED' if current != row.approved_evidence_sha256 else ('MATCHED' if available else 'UNVERIFIABLE')
        except GoalDailyLinkError as error:
            state = {'evidence_changed': 'CHANGED', 'evidence_restricted': 'RESTRICTED'}.get(str(error), 'UNAVAILABLE')
        return GoalDailyLinkView(link_id=row.id, goal_id=row.goal_id,
            daily_life_event_id=row.daily_life_event_id, status=row.status, evidence_status=state)
