"""One approved mention -> one identity/primary alias/link; no SDK or source writes."""

import hashlib
import json
import os

from sqlalchemy import select

from agent.object_identity_schemas import bound_object_identity_arguments
from agent.object_mention_service import read_object_mentions
from auth_context import AuthPrincipal
from models.agent_action import AgentAction
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention import ObjectMention
from models.object_mention_identity_link import ObjectMentionIdentityLink
from agent.place_read_scope import memo


TOOL_NAME = "create_object_identity_from_mention"


class ObjectIdentityError(ValueError):
    """A fixed error type with no private payload."""


def object_identities_enabled():
    return os.getenv("NOIE_OBJECT_IDENTITY_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


@memo('object.mention_source', lambda db, user_id, mention_id: (user_id, mention_id))
def read_identity_mention_source(db, user_id, mention_id):
    """Shared immutable source verification; link policy remains with the caller."""
    with db.no_autoflush:
        preview = read_object_mentions(db, AuthPrincipal(user_id), mention_id=mention_id)
        row = db.execute(select(ObjectMention.__table__).where(ObjectMention.id == preview.id,
            ObjectMention.user_id == user_id)).mappings().one()
        source_action = db.execute(select(AgentAction.__table__).where(
            AgentAction.id == row["agent_action_id"], AgentAction.user_id == user_id)).mappings().one_or_none()
        if source_action is None or source_action["status"] != "completed":
            raise ObjectIdentityError
        # Source snapshots prevent a different valid report from replacing an approved source.
        content = db.scalar(select(Message.content).where(Message.id == row["message_id"]))
        snapshot = dict(preview=preview.model_dump(mode="json"), source_action=str(row["agent_action_id"]),
                        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest())
        source_hash = hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":"),
                                                ensure_ascii=False).encode("utf-8")).hexdigest()
        return preview, row, source_hash


def validate_identity_source(db, user_id, arguments, *, conversation_id, message_id, action_id):
    if not object_identities_enabled():
        raise ObjectIdentityError
    with db.no_autoflush:
        preview, row, source_hash = read_identity_mention_source(db, user_id, arguments.mention_id)
        if row["conversation_id"] != conversation_id or row["message_id"] != message_id:
            raise ObjectIdentityError
        links = db.execute(select(ObjectMentionIdentityLink.agent_action_id).where(
            ObjectMentionIdentityLink.mention_id == preview.id,
            ObjectMentionIdentityLink.status == "active", ObjectMentionIdentityLink.deleted_at.is_(None))).scalars().all()
        for linked_action in links:
            owner_action = db.scalar(select(AgentAction.action_id).where(AgentAction.id == linked_action,
                AgentAction.user_id == user_id))
            if owner_action != action_id:
                raise ObjectIdentityError
        return preview, source_hash


def validate_identity_action(db, action, *, require_result=False, require_confirmation=True):
    from agent.thing_effective_service import has_applications, replay_effective_history
    saved = db.execute(select(ObjectIdentity.__table__).where(ObjectIdentity.agent_action_id == action.id)).mappings().one_or_none()
    if saved is not None and saved["kind"] == "thing" and has_applications(db, saved["id"]):
        # Historical creation still needs its exact original proof, not today's Link.
        identity, _, alias, link = validate_identity_origin(db, action.user_id, saved["id"])
        replay_effective_history(db, action.user_id, identity["id"], require_finalized=False)
        args = bound_object_identity_arguments(action)
        preview, _, _ = read_identity_mention_source(db, action.user_id, args.mention_id)
        return args, preview, dict(identity_id=str(identity["id"]), alias_id=str(alias["id"]), link_id=str(link["id"]))
    arguments = bound_object_identity_arguments(action)
    if require_confirmation and (action.confirmation_status != "confirmed" or action.confirmed_at is None):
        raise ObjectIdentityError
    preview, source_hash = validate_identity_source(db, action.user_id, arguments,
        conversation_id=action.conversation_id, message_id=action.message_id, action_id=action.action_id)
    if action.metadata_.get("object_identity_source_binding") != source_hash:
        raise ObjectIdentityError
    bundle = _saved_bundle(db, action, arguments, preview)
    if require_result and bundle is None:
        raise ObjectIdentityError
    return arguments, preview, bundle


@memo('object.identity_origin', lambda db, owner, identity_id: (owner, identity_id, object_identities_enabled()))
def validate_identity_origin(db, owner, identity_id):
    """Immutable creation proof; replay, not this helper, validates current state."""
    from agent.action_ownership import owned_action_context
    from types import SimpleNamespace
    if not object_identities_enabled():
        raise ObjectIdentityError
    identity = db.execute(select(ObjectIdentity.__table__).where(ObjectIdentity.id == identity_id,
        ObjectIdentity.user_id == owner, ObjectIdentity.kind == "thing",
        ObjectIdentity.status == "active", ObjectIdentity.deleted_at.is_(None))).mappings().one_or_none()
    if identity is None:
        raise ObjectIdentityError
    row = db.execute(select(AgentAction.__table__).where(AgentAction.id == identity["agent_action_id"],
        AgentAction.user_id == owner, AgentAction.status == "completed", owned_action_context())).mappings().one_or_none()
    if row is None:
        raise ObjectIdentityError
    action = SimpleNamespace(**dict(row), metadata_=row["metadata"])
    args = bound_object_identity_arguments(action)
    preview, mention, source = read_identity_mention_source(db, owner, args.mention_id)
    if (action.confirmation_status != "confirmed" or action.confirmed_at is None
            or mention["message_id"] != action.message_id or mention["conversation_id"] != action.conversation_id
            or preview.kind != "thing" or action.metadata_.get("object_identity_source_binding") != source):
        raise ObjectIdentityError
    aliases = list(db.execute(select(ObjectAlias.__table__).where(ObjectAlias.agent_action_id == action.id)).mappings())
    links = list(db.execute(select(ObjectMentionIdentityLink.__table__).where(ObjectMentionIdentityLink.agent_action_id == action.id)).mappings())
    if len(aliases) != 1 or len(links) != 1:
        raise ObjectIdentityError
    alias, link = aliases[0], links[0]
    if (identity["revision"] < 1 or any(r["user_id"] != owner or r["identity_id"] != identity_id
            or r["deleted_at"] is not None for r in (alias, link))
            or alias["label"] != args.alias or alias["naming_basis"] != args.naming_basis
            or alias["supersedes_alias_id"] is not None or alias["status"] != "active"
            or link["mention_id"] != args.mention_id or link["basis"] != "user_confirmed"
            or link["supersedes_link_id"] is not None or link["status"] not in {"active", "superseded"}):
        raise ObjectIdentityError
    return identity, action, alias, link


def _saved_bundle(db, action, arguments, preview):
    rows = [db.execute(select(model.__table__).where(model.agent_action_id == action.id))
            .mappings().one_or_none() for model in (ObjectIdentity, ObjectAlias, ObjectMentionIdentityLink)]
    if all(row is None for row in rows):
        return None
    if any(row is None for row in rows):
        raise ObjectIdentityError
    identity, alias, link = rows
    if (any(row["user_id"] != action.user_id or row["deleted_at"] is not None or row["status"] != "active" for row in rows)
            or identity["kind"] != preview.kind
            or (identity["kind"] not in {"thing","place"} and identity["revision"] != 1)
            or alias["identity_id"] != identity["id"] or link["identity_id"] != identity["id"]
            or alias["label"] != arguments.alias or alias["naming_basis"] != arguments.naming_basis
            or alias["supersedes_alias_id"] is not None
            or link["mention_id"] != preview.id or link["basis"] != "user_confirmed"
            or link["supersedes_link_id"] is not None):
        raise ObjectIdentityError
    if identity["kind"] == "thing":
        from agent.thing_management_service import validate_thing_history
        validate_thing_history(db, identity, alias, link, action)
    elif identity["kind"] == "place" and identity["revision"] > 1:
        from agent.place_memory_service import identity_view
        identity_view(db,action.user_id,identity['id'])
    elif alias["is_primary"] is not True:
        raise ObjectIdentityError
    return {"identity_id": str(identity["id"]), "alias_id": str(alias["id"]), "link_id": str(link["id"])}


def persist_object_identity(db, action, *, attempt_count):
    """Caller holds User/Action/Mention/source locks and owns commit/rollback."""
    if action.status != "processing" or action.attempt_count != attempt_count:
        raise ObjectIdentityError
    arguments, preview, bundle = validate_identity_action(db, action)
    if bundle is not None:
        return dict(bundle, reused=True)
    identity = ObjectIdentity(user_id=action.user_id, agent_action_id=action.id, kind=preview.kind)
    db.add(identity)
    db.flush()
    alias = ObjectAlias(user_id=action.user_id, identity_id=identity.id, agent_action_id=action.id,
                        label=arguments.alias, naming_basis=arguments.naming_basis)
    link = ObjectMentionIdentityLink(user_id=action.user_id, identity_id=identity.id,
                                    mention_id=preview.id, agent_action_id=action.id)
    db.add_all([alias, link])
    db.flush()
    return dict(_saved_bundle(db, action, arguments, preview), reused=False)
