"""D approval hooks without replacing the C-4 Action/Receipt guards."""
from fastapi import HTTPException
from sqlalchemy import or_
from agent.action_ownership import owned_action_context
from models.agent_action import AgentAction
from agent.object_mention_schemas import object_mention_binding, bound_object_mention_arguments
from agent.object_mention_service import object_mentions_enabled, validate_object_plan, validate_object_source, validate_object_action
from agent.object_identity_schemas import object_identity_binding, bound_object_identity_arguments
from agent.object_identity_service import TOOL_NAME, validate_identity_source, validate_identity_action
from agent.thing_management_schemas import ARGUMENTS, thing_operation_binding, bound_thing_operation_arguments
from agent.thing_management_service import validate_thing_source, validate_thing_action, request_source_binding

from agent.place_memory_schemas import TOOL as PLACE_TOOL, KEY as PLACE_KEY
from memory_use_policy_service import MemoryUseDenied
TRANSITIONS=('prepare_thing_identity_transition','apply_thing_link_correction')
REPORT_TOOLS=('record_thing_report','revise_thing_report')
TOOLS = ('save_object_mention', TOOL_NAME, *ARGUMENTS, PLACE_TOOL,*TRANSITIONS,*REPORT_TOOLS)


def owned_object_action_context():
    """Keep other Tools unchanged; hide Object Actions with unavailable parents."""
    return or_(AgentAction.tool_name.is_(None), AgentAction.tool_name.not_in(TOOLS),
               owned_action_context())


def bind_plan(db, data, plan, values):
    if plan.tool_name in REPORT_TOOLS:
        from agent.thing_report_service import bind
        bind(db,data,plan,values);return
    if plan.tool_name in TRANSITIONS:
        validate_object_plan(plan)
        from agent.thing_correction_service import bind
        bind(db,data,plan,values);return
    if plan.tool_name == PLACE_TOOL:
        from agent.place_memory_service import bind_plan as bind_place
        try:bind_place(db,data,plan,values)
        except MemoryUseDenied:raise ValueError('Place source use denied') from None
        return
    if plan.tool_name not in TOOLS:
        return
    validate_object_plan(plan)
    if not object_mentions_enabled():
        raise ValueError('Object mentions disabled')
    if plan.tool_name == 'save_object_mention':
        values['metadata']['object_mention_binding'] = object_mention_binding(
            values['arguments'], user_id=data.user_id, conversation_id=data.conversation_id, message_id=data.message_id)
        validate_object_source(db, data.user_id, plan.arguments,
            conversation_id=data.conversation_id, message_id=data.message_id)
    elif plan.tool_name == TOOL_NAME:
        values['metadata']['object_identity_binding'] = object_identity_binding(
            values['arguments'], user_id=data.user_id, conversation_id=data.conversation_id, message_id=data.message_id)
        _, source_hash = validate_identity_source(db, data.user_id, plan.arguments,
            conversation_id=data.conversation_id, message_id=data.message_id, action_id=plan.action_id)
        values['metadata']['object_identity_source_binding'] = source_hash
    else:
        values['metadata']['thing_binding'] = thing_operation_binding(plan.tool_name,
            values['arguments'], user_id=data.user_id, conversation_id=data.conversation_id, message_id=data.message_id)
        values['metadata']['thing_source_binding'] = validate_thing_source(db, data.user_id, plan.arguments,
            tool=plan.tool_name, conversation_id=data.conversation_id, message_id=data.message_id, action_id=plan.action_id)
        values['metadata']['thing_request_source_binding'] = request_source_binding(
            db, data.user_id, data.conversation_id, data.message_id)


def check_reuse(row, values):
    if row.tool_name in REPORT_TOOLS or values['tool_name'] in REPORT_TOOLS:
        if any(getattr(row,k)!=values[k] for k in ('arguments','user_id','message_id','conversation_id','tool_name')) or row.metadata_.get('thing_report_binding')!=values['metadata'].get('thing_report_binding'):raise ValueError('Thing report request changed')
        return
    if row.tool_name in TRANSITIONS or values['tool_name'] in TRANSITIONS:
        if any(getattr(row,k)!=values[k] for k in ('tool_name','action_type','intent','mode','user_id','conversation_id','message_id','arguments')):raise ValueError('Correction request changed')
        for key in ('transition_plan_binding','thing_apply_binding','thing_apply_source_binding'):
            if row.metadata_.get(key)!=values['metadata'].get(key):raise ValueError('Correction binding changed')
        return
    if row.tool_name == PLACE_TOOL or values['tool_name'] == PLACE_TOOL:
        if any(getattr(row,key)!=values[key] for key in ('tool_name','action_type','intent','mode','user_id','conversation_id','message_id','arguments')) or row.metadata_.get(PLACE_KEY)!=values['metadata'].get(PLACE_KEY):
            raise ValueError('Place request changed')
        return
    if row.tool_name not in TOOLS and values['tool_name'] not in TOOLS:
        return
    if any(getattr(row, key) != values[key] for key in
           ('tool_name', 'action_type', 'intent', 'mode', 'user_id', 'conversation_id', 'message_id', 'arguments')):
        raise ValueError('Object request changed')
    if row.tool_name == 'save_object_mention':
        bound_object_mention_arguments(row)
        keys = ('object_mention_binding',)
    elif row.tool_name == TOOL_NAME:
        bound_object_identity_arguments(row)
        keys = ('object_identity_binding', 'object_identity_source_binding')
    else:
        bound_thing_operation_arguments(row)
        keys = ('thing_binding', 'thing_source_binding', 'thing_request_source_binding')
    if any(row.metadata_.get(key) != values['metadata'].get(key) for key in keys):
        raise ValueError('Object approval changed')


def confirm_source(db, row):
    if row.tool_name in REPORT_TOOLS:
        from agent.thing_report_service import validate
        validate(db,row,confirm=True);return
    if row.tool_name in TRANSITIONS:
        from agent.thing_correction_service import validate_action
        validate_action(db,row,require_confirmation=False);return
    if row.tool_name == PLACE_TOOL:
        from agent.place_memory_service import validate_action
        try:validate_action(db,row,confirm=True)
        except MemoryUseDenied:raise ValueError('Place source use denied') from None
        return
    if row.tool_name == 'save_object_mention':
        if not object_mentions_enabled():
            raise ValueError('Object mentions disabled')
        args = bound_object_mention_arguments(row)
        validate_object_source(db, row.user_id, args, conversation_id=row.conversation_id, message_id=row.message_id)
    elif row.tool_name == TOOL_NAME:
        validate_identity_action(db, row, require_confirmation=False)
    elif row.tool_name in ARGUMENTS:
        validate_thing_action(db, row, require_confirmation=False)


def validate_execution(db, action):
    if action.tool_name in REPORT_TOOLS:
        from agent.thing_report_service import validate
        validate(db,action);return
    if action.tool_name in ARGUMENTS:
        from agent.object_dialogue import validate_approval
        validate_approval(db,action)
    if action.tool_name in TRANSITIONS:
        from agent.thing_correction_service import validate_action
        validate_action(db,action);return
    if action.tool_name == PLACE_TOOL:
        from agent.place_memory_service import validate_action
        try:validate_action(db,action)
        except MemoryUseDenied:raise ValueError('Place source use denied') from None
        return
    if action.tool_name == 'save_object_mention':
        if not object_mentions_enabled():
            raise ValueError('Object mentions disabled')
        validate_object_action(db, action, require_mention=action.status == 'completed')
    elif action.tool_name == TOOL_NAME:
        validate_identity_action(db, action, require_result=action.status == 'completed')
    elif action.tool_name in ARGUMENTS:
        validate_thing_action(db, action, require_result=action.status == 'completed')
