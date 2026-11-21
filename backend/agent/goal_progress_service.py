"""Internal owner-approved progress. No public route, inference or automatic retry."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from uuid import UUID, uuid5
import hmac
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from auth_context import AuthPrincipal
from memory_privacy import automatic_memory_allowed
from memory_use_policy_service import MemoryUseDenied, canonical_source_predicate, source_view
from models import AgentAction, Conversation, DailyLifeEvent, DreamGoal, GoalDailyLink, Message, User
from models.goal_progress_spec import GoalProgressSpec
from models.goal_progress_event import GoalProgressEvent
from agent.chat_recommendation_binding import digest
from agent.declared_record_binding import validate_declared_record
from agent.goal_daily_link_service import lock_owner, operation_principal, require_principal
from agent.schedule_evidence_snapshot import readonly_session
from agent.goal_progress_schemas import (
    VERSION, NUMERIC_KINDS, ProgressArguments, ProgressDefinition, ProgressEffect, ProgressPreview, quantity,
)

TOOL = 'update_dream_progress'
PREVIEW_KEY = 'goal_progress_preview'
CAPABILITY = object()
MAX_EVENTS = 10000
_principal = ContextVar('internal_goal_progress_principal',default=None)


class GoalProgressError(ValueError):
    pass


def is_progress(action):
    return getattr(action,'tool_name',None) == TOOL or PREVIEW_KEY in (getattr(action,'metadata_',None) or {})


@contextmanager
def internal(principal):
    require_principal(principal)
    token = _principal.set(principal)
    try:
        with operation_principal(principal): yield
    finally: _principal.reset(token)


def identity(owner, request):
    if not isinstance(request, UUID): raise GoalProgressError('invalid_request_identifier')
    return uuid5(owner, VERSION+':'+str(request))


def _record(db, owner, model, ident):
    query=select(model).where(model.id==ident,model.user_id==owner).execution_options(populate_existing=True)
    if model is DailyLifeEvent:
        from agent.daily_revision_service import unchanged_daily
        query=query.where(unchanged_daily())
    row = db.scalar(query)
    if row is None: raise GoalProgressError('evidence_unavailable')
    if row.message_id is not None:
        message=db.get(Message,row.message_id)
        if message is None: raise GoalProgressError('evidence_unavailable')
        conversation=db.get(Conversation,message.conversation_id)
        if message.user_id!=owner or message.role!='user' or conversation is None or conversation.user_id!=owner:
            raise GoalProgressError('record_integrity_invalid')
        if conversation.deleted_at is not None: raise GoalProgressError('evidence_unavailable')
    action = db.get(AgentAction,row.agent_action_id)
    try: validate_declared_record(db,action,item=row,completed=action.status=='completed')
    except (ValueError,TypeError,AttributeError,KeyError): raise GoalProgressError('record_integrity_invalid') from None
    fields = ('statement','kind') if model is DreamGoal else ('summary','category')
    payload = {k:getattr(row,k) for k in fields}
    if any(isinstance(v,str) and not automatic_memory_allowed(v) for v in payload.values()):
        raise GoalProgressError('source_restricted')
    message_material = None
    if row.message_id is not None:
        message = db.get(Message,row.message_id)
        try:
            now=datetime.now(timezone.utc)
            allowed=db.scalar(select(model.id).where(model.id==ident,canonical_source_predicate(model,owner,now,'SELF_ANALYSIS')))
            view,_=source_view(db,owner,message,'SELF_ANALYSIS',track=False)
            if allowed is None or view != message.content or not automatic_memory_allowed(view):
                raise GoalProgressError('source_restricted')
        except (MemoryUseDenied,AttributeError): raise GoalProgressError('source_restricted') from None
        message_material=dict(id=message.id,user_id=message.user_id,conversation_id=message.conversation_id,
            role=message.role,content_sha256=digest(message.content),created_at=message.created_at.isoformat())
    # Origin validation stays strict, but normal finalize/status/result timestamps are not source edits.
    material=dict(id=row.id,user_id=row.user_id,conversation_id=row.conversation_id,message_id=row.message_id,
        source=row.source,payload=payload,updated_at=row.updated_at.isoformat(),origin_action=dict(
            id=action.id,user_id=action.user_id,tool=action.tool_name,arguments=action.arguments),message=message_material)
    return row,digest(material),'MATCHED' if message_material is not None else 'UNVERIFIABLE'


def _goal(db, owner, ident):
    if db.scalar(select(User.id).where(User.id==owner,User.deleted_at.is_(None))) is None:
        raise GoalProgressError('owner_unavailable')
    row,sha,status=_record(db,owner,DreamGoal,ident)
    if row.kind != 'goal': raise GoalProgressError('numeric_goal_required')
    return row,sha,status


def _source(db,owner,goal_id,daily_id):
    goal,gh,gs=_goal(db,owner,goal_id)
    daily,dh,ds=_record(db,owner,DailyLifeEvent,daily_id)
    return digest(dict(goal=gh,daily=dh)), 'MATCHED' if gs==ds=='MATCHED' else 'UNVERIFIABLE'


def _performance_record(db,daily_id):
    row=db.get(DailyLifeEvent,daily_id)
    if row.message_id is None: return
    message=db.get(Message,row.message_id)
    from agent.behavior_specialist import BehaviorSpecialist
    from agent.behavior_schemas import BehaviorContext
    result=BehaviorSpecialist().analyze(BehaviorContext(current_utterance=message.content,
        source_message_id=message.id,observed_at=message.created_at))
    if result.behaviors and all(b.status not in ('performed','ongoing') for b in result.behaviors):
        raise GoalProgressError('performance_record_required')


def _stream(db,owner,goal_id):
    rows=list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.user_id==owner,
        GoalProgressEvent.goal_id==goal_id).order_by(GoalProgressEvent.goal_sequence).limit(MAX_EVENTS+1)))
    if len(rows)>MAX_EVENTS: raise GoalProgressError('evaluation_incomplete')
    previous=None
    for i,row in enumerate(rows,1):
        if row.goal_sequence != i or row.previous_goal_event_id != previous: raise GoalProgressError('history_integrity_invalid')
        previous=row.id
    specs=list(db.scalars(select(GoalProgressSpec).where(GoalProgressSpec.user_id==owner,
        GoalProgressSpec.goal_id==goal_id).order_by(GoalProgressSpec.version)))
    current=specs[-1] if specs else None
    if bool(rows) != bool(specs): raise GoalProgressError('history_integrity_invalid')
    for i,spec in enumerate(specs,1):
        producer=db.get(AgentAction,spec.create_action_id)
        if producer is None: raise GoalProgressError('definition_integrity_invalid')
        approved=validate_operation(db,producer)
        definition=approved.definition
        if (definition is None or spec.version!=i or approved.spec_id!=spec.id
            or (spec.user_id,spec.goal_id)!=(owner,goal_id)
            or (quantity(str(spec.target_quantity)),spec.unit,spec.period_start,spec.period_end,spec.timezone)!=(
                definition.target_quantity,definition.unit,definition.period_start,definition.period_end,definition.timezone)
            or spec.goal_evidence_sha256!=approved.effects[0].evidence_sha256):
            raise GoalProgressError('definition_integrity_invalid')
    checked=set();state='unreported'
    for row in rows:
        if row.action_id not in checked:
            actor=db.get(AgentAction,row.action_id)
            if actor is None or validate_history(db,actor,require_result=actor.status=='completed') is None:
                raise GoalProgressError('history_integrity_invalid')
            checked.add(row.action_id)
        actor=db.get(AgentAction,row.action_id)
        expected=ProgressArguments.model_validate(actor.arguments).effects[row.effect_index]
        if row.kind=='set_state': state=expected.reported_state_after
        if row.reported_state_after!=state: raise GoalProgressError('history_state_invalid')
    latest={}
    for row in rows:
        if row.root_event_id is not None: latest[row.root_event_id]=row
    return rows,current,latest


def _amount(latest,spec_id):
    with localcontext() as ctx:
        ctx.prec=48
        return sum((r.quantity_after for r in latest.values() if r.spec_id==spec_id),Decimal(0))


def _total(value):
    # An exact sum can exceed one NUMERIC column's range; each stored amount remains bounded.
    return format(value,'.3f')


def _link(db,owner,goal_id,effect):
    if effect.link_create_action_id is not None:
        from agent.goal_progress_card_service import resolve_producer
        return resolve_producer(db,owner,goal_id,effect)
    row=db.scalar(select(GoalDailyLink).where(GoalDailyLink.id==effect.link_id,GoalDailyLink.user_id==owner,
        GoalDailyLink.goal_id==goal_id,GoalDailyLink.daily_life_event_id==effect.daily_life_event_id))
    if row is None: raise GoalProgressError('link_unavailable')
    # Validate creator and approved pair in this Session, not a caller-supplied linkage.
    from agent.goal_daily_link_service import validate_operation
    creator=db.get(AgentAction,row.create_action_id)
    args=validate_operation(db,creator)
    if (creator.confirmation_status!='confirmed' or creator.confirmed_at is None or creator.tool_name!='link_goal_daily'
        or (args.goal_id,args.daily_life_event_id,args.evidence_digest)!=(goal_id,effect.daily_life_event_id,row.approved_evidence_sha256)):
        raise GoalProgressError('link_integrity_invalid')
    return row


def _compile(db,owner,args,*,fill):
    try:
        goal,goal_sha,source_status=_goal(db,owner,args.goal_id)
    except GoalProgressError as error:
        if str(error) not in {'source_restricted','evidence_unavailable'} or not any(e.kind=='retract' for e in args.effects) or any(e.kind not in ('retract','set_state') for e in args.effects): raise
        from types import SimpleNamespace
        if db.scalar(select(User.id).where(User.id==owner,User.deleted_at.is_(None))) is None or db.scalar(select(DreamGoal.id).where(DreamGoal.id==args.goal_id,DreamGoal.user_id==owner)) is None:
            raise GoalProgressError('evidence_unavailable')
        goal=SimpleNamespace(statement='[restricted evidence]')
        goal_sha=digest(dict(owner=owner,goal=args.goal_id,restriction=str(error)))
        source_status='UNAVAILABLE'
    rows,current,latest=_stream(db,owner,args.goal_id)
    head=len(rows); state=rows[-1].reported_state_after if rows else 'unreported'
    before=_amount(latest,current.id) if current else Decimal(0)
    projection=[];projection_blocked=False;projection_changed=False;projection_unverifiable=False
    for row in latest.values():
        if current is None or row.spec_id!=current.id:continue
        try:
            current_sha,status=_source(db,owner,args.goal_id,row.daily_life_event_id)
            projection_changed=projection_changed or current_sha!=row.approved_evidence_sha256
            projection_unverifiable=projection_unverifiable or status=='UNVERIFIABLE'
            projection.append(dict(root=str(row.root_event_id),source=current_sha))
        except GoalProgressError as error:
            projection_blocked=True
            projection.append(dict(root=str(row.root_event_id),unavailable=str(error)))
    if args.expected_head!=head: raise GoalProgressError('goal_head_conflict')
    configuring=args.definition is not None
    if configuring:
        if before!=0 or (state=='completed' and args.completion_choice!='reopen_to_in_progress'):
            raise GoalProgressError('definition_change_requires_zero_balance')
        definition=args.definition
        next_version=1 if current is None else current.version+1
        reserved=uuid5(owner,VERSION+':spec:'+str(args.goal_id)+':'+str(next_version))
        if args.spec_id!=reserved: raise GoalProgressError('definition_binding_invalid')
    else:
        if current is None or current.id!=args.spec_id: raise GoalProgressError('definition_unavailable')
        definition=ProgressDefinition(target_quantity=quantity(str(current.target_quantity)),unit=current.unit,
            period_start=current.period_start,period_end=current.period_end,timezone=current.timezone)
        next_version=current.version
    planned=[]; bindings=[]; records=[]; touched=set(); after=Decimal(0) if configuring else before
    for effect in args.effects:
        e=effect.model_copy(deep=True)
        if e.kind in NUMERIC_KINDS:
            if e.unit!=definition.unit: raise GoalProgressError('unit_mismatch')
            from zoneinfo import ZoneInfo
            today=datetime.now(ZoneInfo(definition.timezone)).date()
            if not definition.period_start<=e.performed_on<=definition.period_end or e.performed_on>today:
                raise GoalProgressError('outside_period')
            bucket=(e.daily_life_event_id,e.performed_on)
            if bucket in touched: raise GoalProgressError('duplicate_effect_bucket')
            touched.add(bucket)
            old=None
            if e.kind=='apply':
                if any(r.spec_id==args.spec_id and (r.daily_life_event_id,r.performed_on)==bucket for r in latest.values()):
                    raise GoalProgressError('duplicate_performance_bucket')
                if e.previous_bucket_event_id is not None: raise GoalProgressError('new_root_required')
            else:
                old=latest.get(e.root_event_id)
                if old is None or (old.spec_id,old.daily_life_event_id,old.performed_on)!=(args.spec_id,*bucket):
                    raise GoalProgressError('bucket_unavailable')
                if not fill and e.previous_bucket_event_id!=old.id: raise GoalProgressError('bucket_revision_conflict')
                e.previous_bucket_event_id=old.id
            old_amount=old.quantity_after if old else Decimal(0)
            e.before_quantity=quantity(str(old_amount))
            value=Decimal(e.quantity_after)
            if e.intent=='increment':
                with localcontext() as ctx:
                    ctx.prec=48
                    if value!=old_amount+Decimal(e.increment): raise GoalProgressError('increment_total_mismatch')
            if e.kind=='reconfirm' and value!=old_amount: raise GoalProgressError('reconfirm_quantity_changed')
            link=_link(db,owner,args.goal_id,e)
            if (e.kind=='apply' or value>old_amount) and link.status not in ('active','pending_creation'):
                raise GoalProgressError('active_link_required')
            if old is not None and old.link_id!=link.id and value<=old_amount:
                raise GoalProgressError('bucket_link_changed')
            visible=True
            try:
                source_sha,status=_source(db,owner,args.goal_id,e.daily_life_event_id)
                if e.kind=='apply' or value>old_amount: _performance_record(db,e.daily_life_event_id)
                if status!='MATCHED': source_status=status
            except GoalProgressError as error:
                if str(error) not in {'source_restricted','evidence_unavailable'} or e.kind!='retract': raise
                source_sha=old.approved_evidence_sha256 if old else None
                source_status='UNAVAILABLE'
                visible=False
            expected_before=quantity(str(old_amount)) if visible else None
            if not fill and effect.before_quantity!=expected_before: raise GoalProgressError('bucket_quantity_conflict')
            e.before_quantity=expected_before
            if not fill and e.evidence_sha256!=source_sha: raise GoalProgressError('reconfirm_required')
            e.evidence_sha256=source_sha
            after+=value-old_amount
            daily=db.get(DailyLifeEvent,e.daily_life_event_id) if visible else None
            records.append(dict(daily_life_event_id=str(e.daily_life_event_id),summary=daily.summary if daily else None,
                category=daily.category if daily else None,redacted=not visible,performed_on=e.performed_on.isoformat(),
                before_quantity=e.before_quantity,after_quantity=e.quantity_after if visible else None,unit=e.unit if visible else None))
            if e.link_create_action_id is not None:
                bindings.append(dict(producer=str(e.link_create_action_id)))
            else:
                bindings.append(dict(link=str(link.id),status=link.status,creator=str(link.create_action_id),
                    unlinker=str(link.unlink_action_id),unlinked_at=str(link.unlinked_at)))
        else:
            if not fill and e.evidence_sha256!=goal_sha: raise GoalProgressError('reconfirm_required')
            e.evidence_sha256=goal_sha
        planned.append(e)
    target_state=planned[-1].reported_state_after if planned[-1].kind=='set_state' else state
    if state=='completed' and after<before:
        if args.completion_choice is None: raise GoalProgressError('completion_choice_required')
        required='completed' if args.completion_choice=='keep_completed' else 'in_progress'
        if target_state!=required: raise GoalProgressError('completion_choice_mismatch')
    if args.completion_choice is not None:
        required='completed' if args.completion_choice=='keep_completed' else 'in_progress'
        if target_state!=required: raise GoalProgressError('completion_choice_mismatch')
    if args.unlink_link_id is not None:
        link=db.scalar(select(GoalDailyLink).where(GoalDailyLink.id==args.unlink_link_id,GoalDailyLink.user_id==owner,
            GoalDailyLink.goal_id==args.goal_id))
        if link is None or link.status!='active': raise GoalProgressError('active_link_required')
        required={r.root_event_id for r in latest.values() if r.link_id==link.id and r.quantity_after>0}
        revoked={e.root_event_id for e in planned if e.kind=='retract' and e.link_id==link.id}
        if required!=revoked: raise GoalProgressError('complete_withdrawal_required')
        bindings.append(dict(unlink=str(link.id),status=link.status,creator=str(link.create_action_id)))
    sealed=args.model_copy(update={'effects':planned})
    material=dict(version=VERSION,owner=owner,arguments=sealed.model_dump(mode='json',exclude={'evidence_digest'}),
        goal_sha256=goal_sha,head_id=str(rows[-1].id) if rows else None,links=bindings,
        before=_total(before),after=_total(after),state=state,target_state=target_state,projection=projection)
    if projection_blocked:source_status='UNAVAILABLE'
    elif projection_changed:source_status='CHANGED'
    elif projection_unverifiable and source_status=='MATCHED':source_status='UNVERIFIABLE'
    resolved = [e.model_copy(update={'link_id':_link(db,owner,args.goal_id,e).id,
        'link_create_action_id':None}) if e.link_create_action_id is not None else e for e in planned]
    return sealed,digest(material),dict(resolved_effects=resolved,goal=goal,goal_sha=goal_sha,current=current,version=next_version,
        before=before,after=after,state=state,target_state=target_state,source_status=source_status,rows=rows,records=records)


def preview_goal_progress(factory,principal,goal_id,effects,*,definition=None,unlink_link_id=None,completion_choice=None):
    owner=require_principal(principal)
    effects=[ProgressEffect.model_validate(e) for e in effects]
    if completion_choice is not None and not any(e.kind=='set_state' for e in effects):
        effects.append(ProgressEffect(kind='set_state',reported_state_after='completed' if completion_choice=='keep_completed' else 'in_progress'))
    count=len(effects)+int(unlink_link_id is not None)
    if count>32: raise GoalProgressError('effect_limit_exceeded:'+str(count))
    with internal(principal),readonly_session(factory) as db:
        rows,current,_=_stream(db,owner,goal_id)
        configuring=definition is not None
        version=1 if current is None else current.version+1
        spec_id=uuid5(owner,VERSION+':spec:'+str(goal_id)+':'+str(version)) if configuring else (current.id if current else UUID(int=0))
        args=ProgressArguments(goal_id=goal_id,spec_id=spec_id,expected_head=len(rows),effects=effects,
            definition=None if definition is None else ProgressDefinition.model_validate(definition),
            unlink_link_id=unlink_link_id,completion_choice=completion_choice,evidence_digest='0'*64)
        args,sha,info=_compile(db,owner,args,fill=True)
        args=args.model_copy(update={'evidence_digest':sha})
        visible=info['source_status']!='UNAVAILABLE'
        return ProgressPreview(arguments=args,effect_count=count,before_quantity=_total(info['before']) if visible else None,
            after_quantity=_total(info['after']) if visible else None,before_state=info['state'] if visible else None,after_state=info['target_state'] if visible else None,
            goal_statement=info['goal'].statement,evidence_status=info['source_status'],records=info['records'])


def preview_goal_progress_unlink(factory,principal,goal_id,link_id,*,completion_choice=None):
    owner=require_principal(principal)
    with internal(principal),readonly_session(factory) as db:
        _,current,latest=_stream(db,owner,goal_id)
        if current is None: raise GoalProgressError('definition_unavailable')
        effects=[ProgressEffect(kind='retract',daily_life_event_id=r.daily_life_event_id,performed_on=r.performed_on,
            link_id=r.link_id,root_event_id=r.root_event_id,quantity_after='0',unit=current.unit)
            for r in latest.values() if r.link_id==link_id and r.quantity_after>0]
    if not effects: raise GoalProgressError('no_contributions_use_existing_unlink')
    return preview_goal_progress(factory,principal,goal_id,effects,unlink_link_id=link_id,completion_choice=completion_choice)


def validate_operation(db,action):
    owner=require_principal(_principal.get(),action.user_id)
    if (action.tool_name,action.action_type,action.intent,action.mode,action.requires_confirmation)!=(TOOL,'dream_goal',TOOL,'execute',True):
        raise GoalProgressError('operation_binding_invalid')
    args=ProgressArguments.model_validate(action.arguments)
    seal=(action.metadata_ or {}).get(PREVIEW_KEY)
    from agent.goal_progress_card_service import validate_action, seal_fields
    if (not isinstance(seal,dict) or set(seal)!=seal_fields(action,{'version','owner','request_id','arguments_sha256'})
        or any(not isinstance(value,str) for value in seal.values())
        or seal['version']!=VERSION or seal['owner']!=str(owner)
        or seal['arguments_sha256']!=digest(args.model_dump(mode='json'))
        or action.action_id!=identity(owner,UUID(seal['request_id']))
        or action.confirmation_id is None or action.conversation_id is not None or action.message_id is not None
        or any(k in action.metadata_ for k in ('goal_daily_preview','schedule_preview','chat_delivery'))):
        raise GoalProgressError('operation_binding_invalid')
    validate_action(db,action)
    if any(e.link_create_action_id is not None for e in args.effects) and 'goal_progress_card' not in action.metadata_:
        raise GoalProgressError('card_binding_required')
    return args


def validate_history(db,action,*,require_result=True):
    args=validate_operation(db,action)
    if action.confirmation_status!='confirmed' or action.confirmed_at is None: raise GoalProgressError('approval_required')
    rows=list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.action_id==action.id).order_by(GoalProgressEvent.effect_index)))
    if not rows: return None
    if len(rows)!=len(args.effects): raise GoalProgressError('history_integrity_invalid')
    for i,(row,e) in enumerate(zip(rows,args.effects)):
        expected_root=row.id if e.kind=='apply' else e.root_event_id
        expected_link=_link(db,action.user_id,args.goal_id,e).id if e.link_create_action_id is not None else e.link_id
        if (row.user_id,row.goal_id,row.spec_id,row.effect_index,row.kind,row.daily_life_event_id,row.performed_on,
            row.link_id,row.root_event_id,row.previous_bucket_event_id,row.approved_evidence_sha256,row.snapshot_version)!=(
            action.user_id,args.goal_id,args.spec_id,i,e.kind,e.daily_life_event_id,e.performed_on,expected_link,
            expected_root,e.previous_bucket_event_id,e.evidence_sha256,VERSION): raise GoalProgressError('history_integrity_invalid')
        if (None if row.quantity_after is None else quantity(str(row.quantity_after)))!=e.quantity_after:
            raise GoalProgressError('history_quantity_invalid')
        if e.kind=='set_state' and row.reported_state_after!=e.reported_state_after: raise GoalProgressError('history_state_invalid')
    if args.unlink_link_id is not None:
        link=db.get(GoalDailyLink,args.unlink_link_id)
        if link is None or link.user_id!=action.user_id or link.unlink_action_id!=action.id or link.status!='unlinked':
            raise GoalProgressError('history_unlink_invalid')
    receipt={'outcome':'goal_progress_applied','data':{'event_ids':[str(r.id) for r in rows],'spec_id':str(args.spec_id)}}
    if require_result and action.result!=receipt: raise GoalProgressError('completed_progress_result_invalid')
    return receipt


def validate_plan_reuse(db,action,values):
    validate_operation(db,action)
    if any(getattr(action,k)!=values[k] for k in ('tool_name','action_type','intent','mode','requires_confirmation','arguments','conversation_id','message_id','confidence','execution_order')):
        raise GoalProgressError('operation_request_changed')
    if action.status=='completed': validate_history(db,action)


def prepare_goal_progress(db,principal,request_id,arguments):
    owner=require_principal(principal)
    args=ProgressArguments.model_validate(arguments)
    if any(e.link_create_action_id is not None for e in args.effects):
        from agent.goal_progress_card_service import _preparing, CardError
        if _preparing.get() is None: raise CardError('card_preparation_required')
    try:
        with internal(principal):
            lock_owner(db,owner)
            ident=identity(owner,request_id)
            existing=db.scalar(select(AgentAction).where(AgentAction.action_id==ident))
            if existing is not None:
                old=validate_operation(db,existing)
                if old!=args: raise GoalProgressError('operation_request_changed')
                if existing.status=='completed': validate_history(db,existing)
                return existing
            _,sha,_=_compile(db,owner,args,fill=False)
            if not hmac.compare_digest(sha,args.evidence_digest): raise GoalProgressError('reconfirm_required')
            from agent.tool_schemas import GatewayAction,ToolPlanRequest
            from agent.tool_gateway import create_tool_plan
            from agent.action_schemas import PersistActionPlanRequest
            from agent.action_service import persist_action_plan
            plan=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=ident,type='dream_goal',intent=TOOL,
                mode='execute',confidence=1,requires_confirmation=True,execution_order=1,
                reason='Explicit owner-reviewed progress',arguments=args)])).plans[0]
            if plan.status!='pending_confirmation' or not plan.implemented: raise GoalProgressError('operation_policy_rejected')
            seal=dict(version=VERSION,owner=str(owner),request_id=str(request_id),arguments_sha256=digest(args.model_dump(mode='json')))
            return persist_action_plan(db,PersistActionPlanRequest(user_id=owner,plans=[plan]),
                _goal_progress_capability=CAPABILITY,_goal_progress_preview=seal)[0]
    except Exception:
        db.rollback()
        raise


def confirm_goal_progress(db,principal,action_id,confirmation_id,preview_digest):
    owner=require_principal(principal)
    from agent.action_service import confirm_action
    from agent.action_schemas import ConfirmationRequest
    with internal(principal):
        return confirm_action(db,action_id,ConfirmationRequest(user_id=owner,confirmation_id=confirmation_id,preview_digest=preview_digest))


def execute_goal_progress(principal,action_id):
    require_principal(principal)
    from agent.executor_service import execute_action
    with internal(principal): return execute_action(action_id,principal.user_id)


def get_goal_progress(factory,principal,goal_id):
    owner=require_principal(principal)
    with internal(principal),readonly_session(factory) as db:
        if db.scalar(select(User.id).where(User.id==owner,User.deleted_at.is_(None))) is None: raise GoalProgressError('owner_unavailable')
        if db.scalar(select(DreamGoal.id).where(DreamGoal.id==goal_id,DreamGoal.user_id==owner)) is None: raise GoalProgressError('evidence_unavailable')
        rows,spec,latest=_stream(db,owner,goal_id)
        if spec is None: return dict(status='not_configured',quantity_progress=None,reported_state='unreported',consistency=None)
        total=_amount(latest,spec.id); status='MATCHED'; pending=False; details=[]
        try:
            _,current_goal_sha,gs=_goal(db,owner,goal_id)
            definitions=[r for r in rows if r.spec_id==spec.id and r.kind in ('configure','review_definition')]
            if not definitions or definitions[-1].approved_evidence_sha256!=current_goal_sha: pending=True
            if gs!='MATCHED': status=gs
        except GoalProgressError as error:
            return dict(status='evaluation_blocked',evidence_status='RESTRICTED' if str(error)=='source_restricted' else 'UNAVAILABLE',
                reported_total=None,quantity_progress=None,contributions=[],reported_state=None,consistency=None,needs_review=True)
        for row in latest.values():
            if row.spec_id!=spec.id: continue
            try:
                sha,source_status=_source(db,owner,goal_id,row.daily_life_event_id)
                if sha!=row.approved_evidence_sha256: pending=True
                if source_status!='MATCHED': status=source_status
            except GoalProgressError as error:
                return dict(status='evaluation_blocked',evidence_status='RESTRICTED' if str(error)=='source_restricted' else 'UNAVAILABLE',
                    reported_total=None,quantity_progress=None,contributions=[],reported_state=None,consistency=None,needs_review=True)
            details.append(dict(root_event_id=str(row.root_event_id),event_id=str(row.id),daily_life_event_id=str(row.daily_life_event_id),
                performed_on=row.performed_on.isoformat(),quantity=quantity(str(row.quantity_after)),link_id=str(row.link_id)))
        with localcontext() as ctx:
            ctx.prec=48
            raw=total/spec.target_quantity*100
            percent=format(min(Decimal(100),raw).quantize(Decimal('.1'),rounding=ROUND_HALF_UP),'.1f')
            overage=_total(max(Decimal(0),total-spec.target_quantity))
        actions={r.action_id for r in rows}
        delivery=[dict(action_id=str(a.action_id),status=a.status,domain_applied=True) for a in
                  db.scalars(select(AgentAction).where(AgentAction.id.in_(actions),AgentAction.user_id==owner))]
        return dict(status='needs_review' if pending else 'evaluated',spec_id=str(spec.id),version=spec.version,
            target_quantity=quantity(str(spec.target_quantity)),unit=spec.unit,reported_total=_total(total),
            quantity_progress=dict(percent=None if pending else percent,raw_percent=None if pending else format(raw,'f'),overage=overage),
            last_approved_percent=_last_approved_percent(db,rows,spec) if pending else percent,
            reported_state=rows[-1].reported_state_after,consistency=None,evidence_status='CHANGED' if pending else status,
            independently_verified=False,basis='user_confirmed_report',needs_review=pending,head=len(rows),
            contributions=details,delivery=delivery)


def _last_approved_percent(db,rows,spec):
    latest={r.root_event_id:r for r in rows if r.root_event_id is not None}
    value=_amount(latest,spec.id)
    with localcontext() as ctx:
        ctx.prec=48
        return format(min(Decimal(100),value/spec.target_quantity*100).quantize(Decimal('.1'),rounding=ROUND_HALF_UP),'.1f')


def get_goal_progress_history(factory,principal,goal_id):
    """Owner-only revision/definition history; restricted evidence is never copied out."""
    owner=require_principal(principal)
    with internal(principal),readonly_session(factory) as db:
        if db.scalar(select(User.id).where(User.id==owner,User.deleted_at.is_(None))) is None:
            raise GoalProgressError('owner_unavailable')
        if db.scalar(select(DreamGoal.id).where(DreamGoal.id==goal_id,DreamGoal.user_id==owner)) is None:
            raise GoalProgressError('evidence_unavailable')
        rows,_,_=_stream(db,owner,goal_id)
        try: _,goal_sha,_=_goal(db,owner,goal_id)
        except GoalProgressError:
            return dict(status='evaluation_blocked',events=[],definitions=[],head=len(rows))
        result=[]
        for row in rows:
            status='MATCHED';sha=goal_sha
            if row.root_event_id is not None:
                try: sha,status=_source(db,owner,goal_id,row.daily_life_event_id)
                except GoalProgressError as error:
                    result.append(dict(event_id=str(row.id),kind=row.kind,redacted=True,quantity_after=None,
                        evidence_status='RESTRICTED' if str(error)=='source_restricted' else 'UNAVAILABLE'))
                    continue
            if sha!=row.approved_evidence_sha256:status='CHANGED'
            actor=db.get(AgentAction,row.action_id)
            result.append(dict(event_id=str(row.id),spec_id=str(row.spec_id),sequence=row.goal_sequence,kind=row.kind,
                root_event_id=None if row.root_event_id is None else str(row.root_event_id),
                previous_bucket_event_id=None if row.previous_bucket_event_id is None else str(row.previous_bucket_event_id),
                quantity_after=None if row.quantity_after is None else quantity(str(row.quantity_after)),
                reported_state_after=row.reported_state_after,action_id=str(actor.action_id),action_status=actor.status,
                domain_applied=True,redacted=False,evidence_status=status,recorded_at=row.created_at.isoformat()))
        definitions=[dict(spec_id=str(s.id),version=s.version,target_quantity=quantity(str(s.target_quantity)),unit=s.unit,
            period_start=s.period_start.isoformat(),period_end=s.period_end.isoformat(),timezone=s.timezone)
            for s in db.scalars(select(GoalProgressSpec).where(GoalProgressSpec.user_id==owner,
                GoalProgressSpec.goal_id==goal_id).order_by(GoalProgressSpec.version))]
        return dict(status='history',head=len(rows),events=result,definitions=definitions,independently_verified=False)
