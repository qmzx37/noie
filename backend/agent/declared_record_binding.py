"""Existing Goal/Daily Action, record and cache bindings; no repair or new schema."""
from sqlalchemy import select

from agent.dream_goal_schemas import DreamGoalArguments
from agent.daily_life_schemas import DailyTraceArguments
from models.dream_goal import DreamGoal
from models.daily_life_event import DailyLifeEvent
from models.conversation import Conversation
from models.message import Message

DECLARED_RECORDS = {
    'record_dream_goal': ('dream_goal', DreamGoalArguments, DreamGoal, 'dream_goal_id', 'dream_goal_recorded'),
    'record_daily_trace': ('daily_life', DailyTraceArguments, DailyLifeEvent, 'daily_event_id', 'daily_trace_recorded'),
}


def is_declared_record(action):
    return action.tool_name in DECLARED_RECORDS or action.action_type in {'dream_goal', 'daily_life'}


def validate_declared_plan_reuse(action, values):
    spec = DECLARED_RECORDS.get(values['tool_name'])
    if spec is None or any(getattr(action, name) != values[name] for name in (
            'action_type', 'intent', 'tool_name', 'mode', 'requires_confirmation', 'confidence',
            'execution_order', 'conversation_id', 'message_id')):
        raise ValueError('declared_request_binding_changed')
    if spec[1].model_validate(action.arguments).model_dump(mode='json') != values['arguments']:
        raise ValueError('declared_request_payload_changed')


def validate_declared_record(db, action, *, item=None, completed=False):
    spec = DECLARED_RECORDS.get(action.tool_name)
    if spec is None or (action.action_type, action.intent, action.mode) != (
            spec[0], action.tool_name, 'record'):
        raise ValueError('declared_action_binding_invalid')
    if action.tool_name == 'record_daily_trace':
        from agent.daily_write_admission import validate_confirmation
        validate_confirmation(action,historical=True)
    elif action.requires_confirmation:
        raise ValueError('declared_action_binding_invalid')
    arguments = spec[1].model_validate(action.arguments)
    if action.conversation_id is not None and db.scalar(select(Conversation.id).where(
            Conversation.id == action.conversation_id, Conversation.user_id == action.user_id,
            Conversation.deleted_at.is_(None))) is None:
        raise ValueError('declared_conversation_binding_invalid')
    if action.message_id is not None:
        message = db.scalar(select(Message).join(Conversation).where(Message.id == action.message_id,
            Message.user_id == action.user_id, Message.role == 'user', Conversation.user_id == action.user_id,
            Conversation.deleted_at.is_(None)))
        if message is None or (action.conversation_id is not None and message.conversation_id != action.conversation_id):
            raise ValueError('declared_message_binding_invalid')
    if item is None:
        query=select(spec[2]).where(spec[2].agent_action_id == action.id)
        if action.tool_name=='record_daily_trace' and completed:
            from agent.daily_revision_service import unchanged_daily
            query=query.where(unchanged_daily())
        item = db.scalar(query)
    if (item is None or (item.user_id, item.conversation_id, item.message_id, item.agent_action_id) !=
            (action.user_id, action.conversation_id, action.message_id, action.id)
            or any(getattr(item, field) != value for field, value in arguments.model_dump().items())):
        raise ValueError('declared_record_binding_invalid')
    if completed:
        result = action.result
        if (not isinstance(result, dict) or set(result) != {'outcome', 'data'}
                or result['outcome'] != spec[4] or not isinstance(result['data'], dict)
                or set(result['data']) != {spec[3], 'recorded'} or type(result['data']['recorded']) is not bool
                or result['data'][spec[3]] != str(item.id)):
            raise ValueError('declared_completed_binding_invalid')
    return item
