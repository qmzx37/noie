"""Approved information is an append-only Action/receipt record, with source replay."""

import hashlib
import json
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from auth_context import AuthPrincipal
from agent.activity_recorder import analyze_activity
from agent.behavior_schemas import BehaviorContext
from agent.object_identity_service import ObjectIdentityError
from agent.object_reference_schemas import ActivityObjectReferenceRequest
from agent.object_reference_service import preview_activity_object_reference
from agent.thing_information_schemas import (
    ThingDetailReference, ThingInformationReference, ThingUsageReference,
)
from agent.thing_management_schemas import DETAIL_TOOL, EXPERIENCE_TOOL
from memory_privacy import automatic_memory_allowed
from message_ownership import message_owner_condition
from models.activity import Activity
from models.conversation import Conversation
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity


def _part(text, span):
    if span.end > len(text):
        raise ObjectIdentityError
    return text[span.start:span.end]


def information_source(db, owner, arguments, *, tool, conversation_id, message_id):
    """Every dynamic value is an exact code-point slice of an owned user Message."""
    row = db.execute(select(Message.__table__).join(Conversation,
        Message.conversation_id == Conversation.id).where(Message.id == message_id,
        Message.conversation_id == conversation_id, Message.role == "user",
        message_owner_condition(owner), Conversation.user_id == owner,
        Conversation.deleted_at.is_(None))).mappings().one_or_none()
    if row is None or not automatic_memory_allowed(row["content"]):
        raise ObjectIdentityError
    text = row["content"]
    if tool == DETAIL_TOOL:
        quote = _part(text, arguments.evidence_span)
        if not quote.strip():
            raise ObjectIdentityError
        if arguments.value is None:
            if arguments.value_span is not None:
                raise ObjectIdentityError
        elif (arguments.value_span is None
                or arguments.value_span.start < arguments.evidence_span.start
                or arguments.value_span.end > arguments.evidence_span.end
                or _part(text, arguments.value_span) != arguments.value
                or not arguments.value.strip()):
            raise ObjectIdentityError
        # The field designation is explicitly user-selected, never AI inference.
        report = None
    elif tool == EXPERIENCE_TOOL:
        label = _part(text, arguments.source_span)
        if label != arguments.label or db.scalar(select(ObjectAlias.id).where(
                ObjectAlias.identity_id == arguments.identity_id, ObjectAlias.user_id == owner,
                ObjectAlias.label == label, ObjectAlias.status == "active",
                ObjectAlias.deleted_at.is_(None))) is None:
            raise ObjectIdentityError
        # Only an unambiguous first-person instrumental prefix and one complete report.
        prefix = text[:arguments.source_span.start]
        if prefix not in ("", "나는 ", "내가 ", "저는 ", "제가 "):
            raise ObjectIdentityError
        between = text[arguments.source_span.end:arguments.behavior_span.start]
        instrument_practice = (label in ("기타", "피아노") and between == " "
                               and arguments.activity_id is not None)
        if not instrument_practice and not re.fullmatch(r"(?:으로|로)\s+", between):
            raise ObjectIdentityError
        if arguments.behavior_span.end != len(text):
            raise ObjectIdentityError
        suffix = _part(text, arguments.behavior_span)
        observed = row["created_at"]
        if observed is not None and observed.utcoffset() is None:
            observed = None
        result = analyze_activity(BehaviorContext(current_utterance=suffix,
            source_message_id=message_id, observed_at=observed))
        if len(result.activities) != 1 or result.activities[0].status != "performed":
            raise ObjectIdentityError
        report = result.activities[0]
        if report.time_issues or report.evidence.summary != suffix.rstrip(".!").strip():
            raise ObjectIdentityError
        if arguments.activity_id is not None:
            preview = preview_activity_object_reference(db, AuthPrincipal(user_id=owner),
                ActivityObjectReferenceRequest(activity_id=arguments.activity_id, kind="thing",
                    label=label, source_span=arguments.source_span))
            activity = db.execute(select(Activity.__table__).where(
                Activity.id == preview.activity_id, Activity.user_id == owner,
                Activity.message_id == message_id, Activity.conversation_id == conversation_id,
                Activity.status == "performed")).mappings().one_or_none()
            expected_action = f"{label} {report.action}" if instrument_practice else report.action
            if (activity is None or activity["action"] != expected_action
                    or instrument_practice and report.action != "연습"):
                raise ObjectIdentityError
        else:
            # Do not silently replace an existing source Activity with a Message-only record.
            if db.scalar(select(Activity.id).where(Activity.message_id == message_id,
                    Activity.user_id == owner)) is not None:
                raise ObjectIdentityError
    else:
        raise ObjectIdentityError
    digest = hashlib.sha256(json.dumps(dict(message_id=str(message_id),
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
        activity_id=str(getattr(arguments, "activity_id", None))),
        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return digest, report


def replay_information(db, owner, action, arguments, receipt, state):
    """Replay append-only records while rejecting forks and duplicate experience claims."""
    source, report = information_source(db, owner, arguments, tool=action.tool_name,
        conversation_id=action.conversation_id, message_id=action.message_id)
    if action.tool_name == DETAIL_TOOL:
        previous = state["current"].get(arguments.field)
        if (not receipt.created or receipt.record_id != action.id
                or arguments.supersedes_record_id != previous):
            raise ObjectIdentityError
        state["current"][arguments.field] = action.id
        state["details"].append((action, arguments))
    else:
        key = (action.message_id, arguments.source_span.start, arguments.source_span.end,
               arguments.behavior_span.start, arguments.behavior_span.end, arguments.activity_id)
        previous = state["usage"].get(key)
        if receipt.created:
            if previous is not None or receipt.record_id != action.id:
                raise ObjectIdentityError
            state["usage"][key] = action.id
            state["experiences"].append((action, arguments, report))
        elif previous != receipt.record_id:
            raise ObjectIdentityError
    return source


def empty_information():
    return dict(current={}, details=[], usage={}, experiences=[])


def current_experiences(db, owner, identity_id, experiences):
    """Explicitly moved Mention evidence is no longer a current experience of the old Thing.

    The receipt stays in history; no experience is inferred or copied to the new Thing.
    Only exact stored Message/span references qualify, not textual resemblance.
    """
    from models.object_mention import ObjectMention
    from models.object_mention_identity_link import ObjectMentionIdentityLink as Link
    from models.thing_transition_application import ThingTransitionApplicationItem as Item
    moved=set(db.execute(select(ObjectMention.message_id,ObjectMention.source_start,ObjectMention.source_end)
        .join(Link,Link.mention_id==ObjectMention.id).join(Item,Item.old_link_id==Link.id)
        .where(Item.user_id==owner,Item.before_identity_id==identity_id,ObjectMention.user_id==owner)))
    return [(action,args,report) for action,args,report in experiences
        if (action.message_id,args.source_span.start,args.source_span.end) not in moved]


def read_thing_information(db, principal, identity_id, *, limit=50):
    """No ORM mutations, autoflush, SDK, logging or transaction lifecycle changes."""
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, "authentication_required")
    if not isinstance(identity_id, UUID) or type(limit) is not int or not 1 <= limit <= 100:
        raise HTTPException(422, "invalid_thing_query")
    try:
        from agent.thing_management_service import validated_thing_target, information_history
        with db.no_autoflush:
            identity, _, _ = validated_thing_target(db, principal.user_id, identity_id)
            state = information_history(db, identity)
            # A committed receipt whose finalization is lost is not public personal output.
            if any(a.status != "completed" for a, _ in state["details"]) or any(
                    a.status != "completed" for a, _, _ in state["experiences"]):
                raise ObjectIdentityError
            details = [ThingDetailReference(record_id=a.id, field=args.field, value=args.value,
                knowledge_status="unknown" if args.value is None else "user_reported",
                is_current=state["current"][args.field] == a.id) for a, args in state["details"]]
            experiences = [ThingUsageReference(record_id=a.id, activity_id=args.activity_id,
                action=report.action) for a, args, report in current_experiences(db,principal.user_id,identity_id,state["experiences"])]
            if db.scalar(select(ObjectIdentity.revision).where(
                    ObjectIdentity.id == identity_id)) != identity["revision"]:
                raise ObjectIdentityError
            return ThingInformationReference(identity_id=identity_id,
                details=details[-limit:], experiences=experiences[-limit:])
    except SQLAlchemyError:
        raise HTTPException(503, "thing_information_unavailable") from None
    except (ObjectIdentityError, ValueError, KeyError, TypeError, AttributeError, HTTPException):
        raise HTTPException(404, "thing_information_unavailable") from None
