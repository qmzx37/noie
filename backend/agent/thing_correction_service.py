"""기존 correct_link prepare/apply를 활성화합니다. 병합/분할은 허용하지 않습니다."""
from datetime import datetime,timedelta,timezone
from uuid import UUID
from sqlalchemy import select
from auth_context import AuthPrincipal
from models import AgentAction,Message,ObjectIdentity,ObjectMentionIdentityLink
from models.thing_identity_transition import ThingIdentityTransition as Plan
from models.thing_transition_application import ThingTransitionApplication as Application
from agent.thing_transition_schemas import PREPARE_TOOL,TransitionPlan,transition_binding,digest
from agent.thing_apply_schemas import APPLY_TOOL,ApplyTransitionArguments,apply_binding
from agent.thing_transition_service import validated_plan_sources,_approved,read_transition_receipt
from agent.thing_management_service import request_source_binding

TOOLS=(PREPARE_TOOL,APPLY_TOOL)


def exact_plan(plan):
    plan=TransitionPlan.model_validate(plan)
    if (plan.transition_type!='correct_link' or len(plan.items)!=1 or plan.items[0].record_type!='link'
            or plan.items[0].before_identity_id!=plan.source_identity_id
            or plan.items[0].proposed_identity_id!=plan.target_identity_id):raise ValueError('single_thing_link_required')
    return plan


def request_message(db,owner,conversation,message):
    request_source_binding(db,owner,conversation,message)
    row=db.get(Message,message,populate_existing=True)
    from memory_use_policy_service import require_source_use,MemoryUseDenied
    try:require_source_use(db,owner,row,None)
    except MemoryUseDenied:raise ValueError('thing_source_use_denied') from None
    return row


def prepare_material(db,owner,conversation,message,plan):
    plan=exact_plan(plan);source=request_message(db,owner,conversation,message)
    stamp=digest(dict(bundle=validated_plan_sources(db,owner,plan),message=digest(source.content)))
    return dict(transition_plan_binding=transition_binding(plan,user_id=owner,conversation_id=conversation,
        message_id=message,source_digest=stamp))


def apply_material(db,owner,conversation,message,args):
    args=ApplyTransitionArguments.model_validate(args)
    header=db.scalar(select(Plan).where(Plan.id==args.transition_id,Plan.user_id==owner))
    if header is None:raise ValueError('thing_plan_unavailable')
    author=db.get(AgentAction,header.agent_action_id,populate_existing=True)
    if author is None or author.user_id!=owner or author.status!='completed':raise ValueError('thing_plan_incomplete')
    plan,source,binding=_approved(db,author)
    exact_plan(plan)
    from agent.thing_transition_service import _receipt
    _receipt(db,header,author,plan,source,binding)
    if (args.source_revision,args.target_revision)!=(plan.source_revision,plan.target_revision):raise ValueError('thing_revision_changed')
    stamp=digest(dict(transition_id=str(header.id),approval_digest=binding,source_digest=source,arguments=author.arguments))
    if stamp!=args.plan_digest:raise ValueError('thing_plan_changed')
    requesting=request_message(db,owner,conversation,message)
    return dict(thing_apply_binding=apply_binding(args,user_id=owner,conversation_id=conversation,message_id=message),
        thing_apply_source_binding=digest(dict(plan_digest=stamp,requesting_message=digest(requesting.content))))


def material(db,owner,conversation,message,tool,args):
    return prepare_material(db,owner,conversation,message,args) if tool==PREPARE_TOOL else apply_material(db,owner,conversation,message,args)


def validate_action(db,action,*,require_confirmation=True):
    from agent.object_identity_service import object_identities_enabled
    from agent.object_mention_service import object_mentions_enabled
    from agent.action_ownership import owned_action_context
    if not object_identities_enabled() or not object_mentions_enabled() or db.scalar(select(AgentAction.id).where(
            AgentAction.id==action.id,AgentAction.user_id==action.user_id,owned_action_context())) is None:
        raise ValueError('thing_correction_unavailable')
    if (action.tool_name not in TOOLS or action.intent!=action.tool_name or action.action_type!='object'
            or action.mode!='execute' or not action.requires_confirmation or action.confirmation_id is None):raise ValueError('thing_correction_action_invalid')
    if require_confirmation and (action.confirmation_status!='confirmed' or action.confirmed_at is None):raise ValueError('thing_correction_approval_missing')
    from agent.object_dialogue import validate_approval
    if require_confirmation:validate_approval(db,action)
    header=db.scalar(select(Plan).where(Plan.agent_action_id==action.id)) if action.tool_name==PREPARE_TOOL else None
    application=db.scalar(select(Application).where(Application.user_id==action.user_id,
        Application.transition_id==header.id if header else Application.agent_action_id==action.id))
    if application:
        from agent.thing_effective_service import replay_effective_history
        replay_effective_history(db,action.user_id,application.source_identity_id,
            require_finalized=action.status=='completed')
        return
    created=action.created_at.replace(tzinfo=timezone.utc) if action.created_at.tzinfo is None else action.created_at
    if not timedelta(0)<=datetime.now(timezone.utc)-created<=timedelta(minutes=15):raise ValueError('thing_approval_expired')
    current=material(db,action.user_id,action.conversation_id,action.message_id,action.tool_name,action.arguments)
    if any(action.metadata_.get(k)!=v for k,v in current.items()):raise ValueError('thing_correction_source_changed')
    if action.tool_name==PREPARE_TOOL and header:
        read_transition_receipt(db,AuthPrincipal(action.user_id),header.id)


def bind(db,data,plan,values):
    previous=db.scalar(select(AgentAction).where(AgentAction.action_id==values['action_id']))
    if previous is not None:
        if any(getattr(previous,k)!=values[k] for k in ('tool_name','user_id','conversation_id','message_id','arguments')):raise ValueError('thing_correction_reused_request')
        validate_action(db,previous,require_confirmation=previous.status!='pending_confirmation')
        keys=('transition_plan_binding',) if previous.tool_name==PREPARE_TOOL else ('thing_apply_binding','thing_apply_source_binding')
        values['metadata'].update({k:previous.metadata_[k] for k in keys});return
    values['metadata'].update(material(db,data.user_id,data.conversation_id,data.message_id,plan.tool_name,values['arguments']))


def review_digest(action):
    return digest(dict(action=str(action.action_id),confirmation=str(action.confirmation_id),tool=action.tool_name,
        arguments=action.arguments,material={k:action.metadata_.get(k) for k in
            ('transition_plan_binding','thing_apply_binding','thing_apply_source_binding')},
        **({'report_binding':action.metadata_['thing_report_binding']} if 'thing_report_binding' in action.metadata_ else {})))


def confirm(db,action,principal,preview_digest):
    if not isinstance(principal,AuthPrincipal) or principal.user_id!=action.user_id:raise ValueError('thing_correction_owner_required')
    validate_action(db,action,require_confirmation=False)
    if preview_digest!=review_digest(action):raise ValueError('thing_correction_review_changed')
    from agent.object_dialogue import validate_approval
    validate_approval(db,action)
