"""Validate public Relationship reuse without repairing stored Actions or Events."""

from sqlalchemy import select

from agent.relationship_event_service import validate_relationship_evidence
from agent.relationship_schemas import RecordRelationshipArguments
from agent.tool_policy import CONFIDENCE_THRESHOLDS
from models.conversation import Conversation
from models.message import Message
from models.relationship_event import RelationshipEvent
from models.user import User


def validate_relationship_plan_reuse(action, values):
    if any(getattr(action, name) != values[name] for name in (
            'action_type', 'intent', 'tool_name', 'mode', 'requires_confirmation', 'confidence',
            'execution_order', 'conversation_id', 'message_id')):
        raise ValueError('relationship_request_binding_changed')
    if RecordRelationshipArguments.model_validate(action.arguments).model_dump(mode='json') != values['arguments']:
        raise ValueError('relationship_request_payload_changed')


def validate_completed_relationship(db, action):
    if (action.action_type, action.intent, action.tool_name, action.mode, action.requires_confirmation) != (
            'relationship', 'record_relationship_event', 'record_relationship_event', 'record', False):
        raise ValueError('relationship_action_binding_invalid')
    arguments = RecordRelationshipArguments.model_validate(action.arguments)
    if min(action.confidence, *(record.confidence for record in arguments.records)) < CONFIDENCE_THRESHOLDS['record']:
        raise ValueError('relationship_confidence_invalid')
    message = db.scalar(select(Message).join(Conversation).join(User, Conversation.user_id == User.id).where(
        Message.id == action.message_id, Message.user_id == action.user_id, Message.role == 'user',
        Message.conversation_id == action.conversation_id, Conversation.user_id == action.user_id,
        Conversation.deleted_at.is_(None), User.deleted_at.is_(None),
    ))
    if message is None:
        raise ValueError('relationship_source_binding_invalid')
    validate_relationship_evidence(arguments, message.content)
    items = list(db.scalars(select(RelationshipEvent).where(
        RelationshipEvent.agent_action_id == action.id,
    ).order_by(RelationshipEvent.record_index)).all())
    if len(items) != len(arguments.records) or [item.record_index for item in items] != list(range(len(items))):
        raise ValueError('relationship_batch_binding_invalid')
    for item, record in zip(items, arguments.records):
        if ((item.user_id, item.conversation_id, item.message_id) !=
                (action.user_id, action.conversation_id, action.message_id)
                or any(getattr(item, field) != value for field, value in record.model_dump().items())):
            raise ValueError('relationship_record_binding_invalid')
    result = action.result
    if (not isinstance(result, dict) or set(result) != {'outcome', 'data'}
            or result['outcome'] != 'relationship_recorded' or not isinstance(result['data'], dict)
            or set(result['data']) != {'relationship_event_ids', 'recorded'}
            or type(result['data']['recorded']) is not bool
            or result['data']['relationship_event_ids'] != [str(item.id) for item in items]):
        raise ValueError('relationship_completed_binding_invalid')
