"""Confirmed Thing writes with an atomic revision/Action receipt history."""

import hashlib
import json
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import select

from agent.action_ownership import owned_action_context
from agent.object_identity_service import (
    ObjectIdentityError, object_identities_enabled, read_identity_mention_source, validate_identity_action,
)
from agent.thing_management_schemas import (
    ARGUMENTS, ADD_ALIAS_TOOL, LINK_TOOL, PRIMARY_TOOL, DETAIL_TOOL, EXPERIENCE_TOOL, ThingOperationReceipt,
    bound_thing_operation_arguments,
)
from models.agent_action import AgentAction
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention_identity_link import ObjectMentionIdentityLink
from models.conversation import Conversation
from models.message import Message
from agent.place_read_scope import memo


def _snapshot(row):
    return SimpleNamespace(**dict(row), metadata_=row["metadata"])


def _source_binding(identity_id, original_hash, mention_hash=None):
    data = dict(identity_id=str(identity_id), identity_source=original_hash, mention_source=mention_hash)
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _rows(db, model, identity_id):
    return db.execute(select(model.__table__).where(model.identity_id == identity_id)).mappings().all()


def request_source_binding(db, owner, conversation_id, message_id):
    """선택 요청의 원문도 Identity 생성 원문과 별도로 결속합니다."""
    content = db.scalar(select(Message.content).join(Conversation, Conversation.id == Message.conversation_id).where(
        Message.id == message_id, Message.user_id == owner, Message.role == 'user',
        Message.conversation_id == conversation_id, Conversation.user_id == owner,
        Conversation.deleted_at.is_(None)))
    if content is None:
        raise ObjectIdentityError
    return hashlib.sha256(json.dumps(dict(owner=str(owner), conversation_id=str(conversation_id),
        message_id=str(message_id), content=content), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def validate_request_source(db, action):
    if (action.metadata_.get('thing_request_source_binding') != request_source_binding(
            db, action.user_id, action.conversation_id, action.message_id)):
        raise ObjectIdentityError
    from memory_use_policy_service import require_source_use,MemoryUseDenied
    source=db.get(Message,action.message_id,populate_existing=True)
    try:require_source_use(db,action.user_id,source,None)
    except MemoryUseDenied:raise ObjectIdentityError from None


@memo('object.thing_history', lambda db, identity, original_alias, original_link, creation:
      (identity['user_id'], identity['id'], identity['revision'], original_alias['id'], original_link['id'], creation.id))
def validate_thing_history(db, identity, original_alias, original_link, creation):
    """Replay exact approved receipts; missing history or unexplained rows fail closed."""
    from agent.thing_effective_service import has_applications, replay_effective_history
    if has_applications(db, identity["id"]):
        states = replay_effective_history(db, identity["user_id"], identity["id"], require_finalized=False)
        return states[identity["id"]]["primary_row"]
    identity_id, owner = identity["id"], identity["user_id"]
    if identity["kind"] != "thing" or identity["revision"] < 1:
        raise ObjectIdentityError
    aliases = {row["id"]: row for row in _rows(db, ObjectAlias, identity_id)}
    links = {row["id"]: row for row in _rows(db, ObjectMentionIdentityLink, identity_id)}
    expected_aliases = {original_alias["id"]: (original_alias["label"], original_alias["naming_basis"], creation.id)}
    expected_links = {original_link["id"]: (original_link["mention_id"], creation.id)}
    primary = original_alias["id"]
    from agent.thing_information_service import empty_information, replay_information
    information = empty_information()
    operations = []
    candidates = db.execute(select(AgentAction.__table__).where(
        AgentAction.tool_name.in_(tuple(ARGUMENTS)),
        AgentAction.arguments["identity_id"].as_string() == str(identity_id))).mappings().all()
    for row in candidates:
        metadata = row["metadata"]
        if not isinstance(metadata, dict):
            raise ObjectIdentityError
        if "thing_receipt" not in metadata:
            continue
        receipt = ThingOperationReceipt.model_validate(metadata["thing_receipt"])
        if receipt.identity_id != identity_id:
            raise ObjectIdentityError
        operations.append((receipt, _snapshot(row)))
    operations.sort(key=lambda item: item[0].revision)
    if len(operations) != identity["revision"] - 1:
        raise ObjectIdentityError
    for version, (receipt, action) in enumerate(operations, 2):
        arguments = bound_thing_operation_arguments(action)
        validate_request_source(db, action)
        from agent.object_dialogue import validate_approval
        validate_approval(db,action)
        if (receipt.revision != version or arguments.expected_revision != version - 1
                or action.user_id != owner or action.confirmation_status != "confirmed"
                or action.confirmed_at is None or action.status not in {"processing", "failed", "completed"}
                or db.scalar(select(AgentAction.id).where(AgentAction.id == action.id, owned_action_context())) is None):
            raise ObjectIdentityError
        mention_hash = None
        if action.tool_name == LINK_TOOL:
            preview, source, mention_hash = read_identity_mention_source(db, owner, arguments.mention_id)
            if (preview.kind != "thing" or source["message_id"] != action.message_id
                    or source["conversation_id"] != action.conversation_id):
                raise ObjectIdentityError
            if receipt.created:
                if receipt.record_id in expected_links or any(m == preview.id for m, _ in expected_links.values()):
                    raise ObjectIdentityError
                expected_links[receipt.record_id] = (preview.id, action.id)
            elif expected_links.get(receipt.record_id, (None, None))[0] != preview.id:
                raise ObjectIdentityError
        elif action.tool_name == ADD_ALIAS_TOOL:
            if receipt.created:
                if receipt.record_id in expected_aliases or any(a == arguments.alias for a, _, _ in expected_aliases.values()):
                    raise ObjectIdentityError
                expected_aliases[receipt.record_id] = (arguments.alias, arguments.naming_basis, action.id)
            elif expected_aliases.get(receipt.record_id, (None, None, None))[:2] != (arguments.alias, arguments.naming_basis):
                raise ObjectIdentityError
        elif action.tool_name == PRIMARY_TOOL:
            if receipt.created or receipt.record_id != arguments.alias_id or receipt.record_id not in expected_aliases:
                raise ObjectIdentityError
            primary = receipt.record_id
        else:
            mention_hash = replay_information(db, owner, action, arguments, receipt, information)
        if action.metadata_.get("thing_source_binding") != _source_binding(
                identity_id, creation.metadata_["object_identity_source_binding"], mention_hash):
            raise ObjectIdentityError
    if set(aliases) != set(expected_aliases) or set(links) != set(expected_links):
        raise ObjectIdentityError
    for alias_id, (label, basis, author) in expected_aliases.items():
        row = aliases[alias_id]
        if (row["user_id"] != owner or row["agent_action_id"] != author or row["label"] != label
                or row["naming_basis"] != basis or row["status"] != "active" or row["deleted_at"] is not None
                or row["supersedes_alias_id"] is not None or row["is_primary"] is not (alias_id == primary)):
            raise ObjectIdentityError
    for link_id, (mention_id, author) in expected_links.items():
        row = links[link_id]
        if (row["user_id"] != owner or row["agent_action_id"] != author or row["mention_id"] != mention_id
                or row["status"] != "active" or row["deleted_at"] is not None
                or row["supersedes_link_id"] is not None or row["basis"] != "user_confirmed"):
            raise ObjectIdentityError
    # Reads must not return a bundle validated at a different revision.
    if db.scalar(select(ObjectIdentity.revision).where(ObjectIdentity.id == identity_id)) != identity["revision"]:
        raise ObjectIdentityError
    return aliases[primary]


def information_history(db, identity):
    from agent.thing_information_service import empty_information, replay_information
    state = empty_information()
    rows = db.execute(select(AgentAction.__table__).where(
        AgentAction.tool_name.in_((DETAIL_TOOL, EXPERIENCE_TOOL)),
        AgentAction.arguments["identity_id"].as_string() == str(identity["id"]))).mappings().all()
    operations = []
    for row in rows:
        metadata = row["metadata"]
        if isinstance(metadata, dict) and "thing_receipt" in metadata:
            operations.append((ThingOperationReceipt.model_validate(metadata["thing_receipt"]), _snapshot(row)))
    for receipt, action in sorted(operations, key=lambda item: item[0].revision):
        replay_information(db, identity["user_id"], action, bound_thing_operation_arguments(action), receipt, state)
    return state


@memo('object.thing_target', lambda db, user_id, identity_id: (user_id, identity_id, object_identities_enabled()))
def validated_thing_target(db, user_id, identity_id):
    with db.no_autoflush:
        identity = db.execute(select(ObjectIdentity.__table__).where(ObjectIdentity.id == identity_id,
            ObjectIdentity.user_id == user_id, ObjectIdentity.kind == "thing",
            ObjectIdentity.status == "active", ObjectIdentity.deleted_at.is_(None))).mappings().one_or_none()
        if identity is None:
            raise ObjectIdentityError
        creation = db.execute(select(AgentAction.__table__).where(AgentAction.id == identity["agent_action_id"],
            AgentAction.user_id == user_id, AgentAction.status == "completed", owned_action_context())).mappings().one_or_none()
        if creation is None:
            raise ObjectIdentityError
        creation = _snapshot(creation)
        _, _, bundle = validate_identity_action(db, creation, require_result=True)
        if bundle["identity_id"] != str(identity_id):
            raise ObjectIdentityError
        original_alias = db.execute(select(ObjectAlias.__table__).where(
            ObjectAlias.id == UUID(bundle["alias_id"]))).mappings().one()
        original_link = db.execute(select(ObjectMentionIdentityLink.__table__).where(
            ObjectMentionIdentityLink.id == UUID(bundle["link_id"]))).mappings().one()
        primary = validate_thing_history(db, identity, original_alias, original_link, creation)
        from agent.thing_effective_service import has_applications, replay_effective_history
        if has_applications(db, identity_id):
            replay_effective_history(db, user_id, identity_id, require_finalized=True)
        return identity, creation, primary


def replay_thing_operation(db, owner, identity_id, state, receipt, action):
    """Same A/B assertions applied to a historical effective state, never a moved FK."""
    arguments = bound_thing_operation_arguments(action)
    validate_request_source(db,action)
    from agent.object_dialogue import validate_approval
    validate_approval(db,action)
    if (receipt.revision != state["revision"] + 1 or arguments.expected_revision != state["revision"]
            or action.user_id != owner or arguments.identity_id != identity_id
            or action.confirmation_status != "confirmed" or action.confirmed_at is None
            or action.status not in {"processing", "failed", "completed"}
            or db.scalar(select(AgentAction.id).where(AgentAction.id == action.id, owned_action_context())) is None):
        raise ObjectIdentityError
    mention_hash = None
    if action.tool_name == LINK_TOOL:
        preview, source, mention_hash = read_identity_mention_source(db, owner, arguments.mention_id)
        if (preview.kind != "thing" or source["message_id"] != action.message_id
                or source["conversation_id"] != action.conversation_id):
            raise ObjectIdentityError
        links = state["links"]
        if receipt.created:
            if receipt.record_id in links or any(v["mention"] == preview.id and v["status"] == "active" for v in links.values()):
                raise ObjectIdentityError
            links[receipt.record_id] = dict(mention=preview.id, author=action.id, predecessor=None,
                status="active", root=receipt.record_id, visited={identity_id})
        elif receipt.record_id not in links or links[receipt.record_id]["mention"] != preview.id or links[receipt.record_id]["status"] != "active":
            raise ObjectIdentityError
    elif action.tool_name == ADD_ALIAS_TOOL:
        if receipt.created:
            if receipt.record_id in state["aliases"] or any(a == arguments.alias for a, _, _ in state["aliases"].values()):
                raise ObjectIdentityError
            state["aliases"][receipt.record_id] = (arguments.alias, arguments.naming_basis, action.id)
        elif state["aliases"].get(receipt.record_id, (None, None, None))[:2] != (arguments.alias, arguments.naming_basis):
            raise ObjectIdentityError
    elif action.tool_name == PRIMARY_TOOL:
        if receipt.created or receipt.record_id != arguments.alias_id or receipt.record_id not in state["aliases"]:
            raise ObjectIdentityError
        state["primary"] = receipt.record_id
    else:
        from agent.thing_information_service import replay_information
        mention_hash = replay_information(db, owner, action, arguments, receipt, state["information"])
    if action.metadata_.get("thing_source_binding") != _source_binding(
            identity_id, state["creation"].metadata_["object_identity_source_binding"], mention_hash):
        raise ObjectIdentityError


def validate_thing_source(db, user_id, arguments, *, tool, conversation_id, message_id, action_id):
    if not object_identities_enabled() or tool not in ARGUMENTS:
        raise ObjectIdentityError
    identity, creation, _ = validated_thing_target(db, user_id, arguments.identity_id)
    existing = db.execute(select(AgentAction.__table__).where(AgentAction.action_id == action_id,
        AgentAction.user_id == user_id)).mappings().one_or_none()
    receipt = existing["metadata"].get("thing_receipt") if existing and isinstance(existing["metadata"], dict) else None
    if receipt is None and identity["revision"] != arguments.expected_revision:
        raise ObjectIdentityError
    mention_hash = None
    if tool == LINK_TOOL:
        preview, source, mention_hash = read_identity_mention_source(db, user_id, arguments.mention_id)
        if (preview.kind != "thing" or source["conversation_id"] != conversation_id or source["message_id"] != message_id):
            raise ObjectIdentityError
        linked = db.execute(select(ObjectMentionIdentityLink.__table__).where(
            ObjectMentionIdentityLink.mention_id == preview.id, ObjectMentionIdentityLink.status == "active",
            ObjectMentionIdentityLink.deleted_at.is_(None))).mappings().all()
        if any(row["user_id"] != user_id or row["identity_id"] != identity["id"] for row in linked):
            raise ObjectIdentityError
    elif tool == ADD_ALIAS_TOOL:
        alias = db.execute(select(ObjectAlias.__table__).where(ObjectAlias.identity_id == identity["id"],
            ObjectAlias.label == arguments.alias, ObjectAlias.status == "active",
            ObjectAlias.deleted_at.is_(None))).mappings().one_or_none()
        if alias is not None and alias["naming_basis"] != arguments.naming_basis:
            raise ObjectIdentityError
    elif tool == PRIMARY_TOOL:
        if db.scalar(select(ObjectAlias.id).where(ObjectAlias.id == arguments.alias_id,
                ObjectAlias.identity_id == identity["id"], ObjectAlias.user_id == user_id,
                ObjectAlias.status == "active", ObjectAlias.deleted_at.is_(None))) is None:
            raise ObjectIdentityError
    else:
        from agent.thing_information_service import information_source
        mention_hash, _ = information_source(db, user_id, arguments, tool=tool,
            conversation_id=conversation_id, message_id=message_id)
        if tool == DETAIL_TOOL and receipt is None:
            state = information_history(db, identity)
            if arguments.supersedes_record_id != state["current"].get(arguments.field):
                raise ObjectIdentityError
    return _source_binding(identity["id"], creation.metadata_["object_identity_source_binding"], mention_hash)


def validate_thing_action(db, action, *, require_result=False, require_confirmation=True):
    arguments = bound_thing_operation_arguments(action)
    validate_request_source(db, action)
    if require_confirmation and (action.confirmation_status != "confirmed" or action.confirmed_at is None):
        raise ObjectIdentityError
    source = validate_thing_source(db, action.user_id, arguments, tool=action.tool_name,
        conversation_id=action.conversation_id, message_id=action.message_id, action_id=action.action_id)
    if action.metadata_.get("thing_source_binding") != source:
        raise ObjectIdentityError
    receipt = action.metadata_.get("thing_receipt")
    if require_result and receipt is None:
        raise ObjectIdentityError
    if receipt is not None:
        receipt = ThingOperationReceipt.model_validate(receipt)
        if receipt.identity_id != arguments.identity_id or receipt.revision != arguments.expected_revision + 1:
            raise ObjectIdentityError
    return arguments, receipt


def persist_thing_operation(db, action, *, attempt_count):
    if action.status != "processing" or action.attempt_count != attempt_count:
        raise ObjectIdentityError
    arguments, receipt = validate_thing_action(db, action)
    if receipt is not None:
        return dict(receipt.model_dump(mode="json"), reused=True)
    identity = db.get(ObjectIdentity, arguments.identity_id)
    created = False
    if action.tool_name == LINK_TOOL:
        record = db.scalar(select(ObjectMentionIdentityLink).where(
            ObjectMentionIdentityLink.mention_id == arguments.mention_id,
            ObjectMentionIdentityLink.status == "active", ObjectMentionIdentityLink.deleted_at.is_(None)))
        if record is None:
            record = ObjectMentionIdentityLink(user_id=action.user_id, identity_id=identity.id,
                mention_id=arguments.mention_id, agent_action_id=action.id)
            db.add(record)
            created = True
    elif action.tool_name == ADD_ALIAS_TOOL:
        record = db.scalar(select(ObjectAlias).where(ObjectAlias.identity_id == identity.id,
            ObjectAlias.label == arguments.alias, ObjectAlias.status == "active", ObjectAlias.deleted_at.is_(None)))
        if record is None:
            record = ObjectAlias(user_id=action.user_id, identity_id=identity.id, agent_action_id=action.id,
                label=arguments.alias, naming_basis=arguments.naming_basis, is_primary=False)
            db.add(record)
            created = True
    elif action.tool_name == PRIMARY_TOOL:
        record = db.get(ObjectAlias, arguments.alias_id)
        previous = db.scalar(select(ObjectAlias).where(ObjectAlias.identity_id == identity.id,
            ObjectAlias.status == "active", ObjectAlias.deleted_at.is_(None), ObjectAlias.is_primary.is_(True)))
        if previous.id != record.id:
            previous.is_primary = False
            db.flush()
            record.is_primary = True
    else:
        state = information_history(db, dict(id=identity.id, user_id=identity.user_id))
        record = action
        created = True
        if action.tool_name == EXPERIENCE_TOOL:
            key = (action.message_id, arguments.source_span.start, arguments.source_span.end,
                   arguments.behavior_span.start, arguments.behavior_span.end, arguments.activity_id)
            previous = state["usage"].get(key)
            if previous is not None:
                record = db.get(AgentAction, previous)
                created = False
    identity.revision += 1
    db.flush()
    receipt = ThingOperationReceipt(identity_id=identity.id, revision=identity.revision,
                                    record_id=record.id, created=created)
    action.metadata_ = {**action.metadata_, "thing_receipt": receipt.model_dump(mode="json")}
    db.flush()
    validate_thing_action(db, action, require_result=True)
    return dict(receipt.model_dump(mode="json"), reused=False)
