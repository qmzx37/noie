"""Validate existing State records and cached results against their original Action."""

from sqlalchemy import select

from agent.body_state_schemas import RecordBodyStateArguments
from agent.cognitive_state_schemas import RecordCognitiveStateArguments
from agent.emotion_schemas import EmotionRecordArguments
from agent.tool_policy import CONFIDENCE_THRESHOLDS
from models.body_state_event import BodyStateEvent
from models.cognitive_state_event import CognitiveStateEvent
from models.emotion_event import EmotionEvent
from models.conversation import Conversation
from models.message import Message

STATE_RECORDS = {
    'record_body_state': ('body_state', RecordBodyStateArguments, BodyStateEvent, 'body_state_event_id'),
    'record_cognitive_state': ('cognitive_state', RecordCognitiveStateArguments, CognitiveStateEvent, 'cognitive_state_event_id'),
    'record_emotion': ('emotion', EmotionRecordArguments, EmotionEvent, 'emotion_event_id'),
}


def is_state_record(action):
    return action.tool_name in STATE_RECORDS or action.action_type in {'body_state', 'cognitive_state', 'emotion'}


def validate_state_record(db, action, *, item=None, completed=False):
    """No repairs, inferred source hashes, or new required schema fields."""
    spec = STATE_RECORDS.get(action.tool_name)
    if spec is None or (action.action_type, action.intent, action.mode, action.requires_confirmation) != (
            spec[0], action.tool_name, 'record', False):
        raise ValueError('state_action_binding_invalid')
    arguments = spec[1].model_validate(action.arguments)
    # Emotion's original schema permits low interpretation confidence independently of routing.
    if action.tool_name != 'record_emotion' and min(action.confidence, arguments.confidence) < CONFIDENCE_THRESHOLDS['record']:
        raise ValueError('state_confidence_invalid')
    if action.conversation_id is not None and db.scalar(select(Conversation.id).where(
            Conversation.id == action.conversation_id, Conversation.user_id == action.user_id,
            Conversation.deleted_at.is_(None))) is None:
        raise ValueError('state_conversation_binding_invalid')
    if action.message_id is not None:
        message = db.scalar(select(Message).join(Conversation).where(Message.id == action.message_id,
            Message.user_id == action.user_id, Message.role == 'user', Conversation.user_id == action.user_id,
            Conversation.deleted_at.is_(None)))
        if message is None or (action.conversation_id is not None and message.conversation_id != action.conversation_id):
            raise ValueError('state_message_binding_invalid')
    if item is None:
        item = db.scalar(select(spec[2]).where(spec[2].agent_action_id == action.id))
    values = arguments.model_dump()
    if action.tool_name == 'record_emotion':
        values = {field.lower() if field in 'FADJCGTR' else field: value for field, value in values.items()}
    if (item is None or (item.user_id, item.conversation_id, item.message_id, item.agent_action_id) !=
            (action.user_id, action.conversation_id, action.message_id, action.id)
            or any(getattr(item, field) != value for field, value in values.items())):
        raise ValueError('state_record_binding_invalid')
    if action.tool_name == 'record_emotion':
        from agent.record_emotion_executor import _dominant_emotion
        if item.dominant_emotion != _dominant_emotion(arguments):
            raise ValueError('emotion_dominant_binding_invalid')
    if completed:
        result = action.result
        if (not isinstance(result, dict) or set(result) != {'outcome', 'data'}
                or result['outcome'] != spec[0] + '_recorded' or not isinstance(result['data'], dict)
                or set(result['data']) != {spec[3], 'recorded'} or type(result['data']['recorded']) is not bool
                or result['data'][spec[3]] != str(item.id)):
            raise ValueError('state_completed_binding_invalid')


def validate_state_plan_reuse(action, values):
    spec = STATE_RECORDS.get(values['tool_name'])
    if spec is None or any(getattr(action, name) != values[name] for name in (
            'action_type', 'intent', 'tool_name', 'mode', 'requires_confirmation', 'confidence',
            'execution_order', 'conversation_id', 'message_id')):
        raise ValueError('state_request_binding_changed')
    if spec[1].model_validate(action.arguments).model_dump(mode='json') != values['arguments']:
        raise ValueError('state_request_payload_changed')
