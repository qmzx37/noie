"""Exact per-Identity replay of legacy receipts and two-Identity applications."""

from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from auth_context import AuthPrincipal
from agent.action_ownership import owned_action_context
from agent.object_identity_service import ObjectIdentityError, read_identity_mention_source
from agent.thing_apply_schemas import APPLY_TOOL, ApplyReceipt, ApplyTransitionArguments, apply_binding
from agent.thing_management_schemas import ARGUMENTS, ThingOperationReceipt
from agent.thing_transition_schemas import TransitionPlan, digest, transition_binding
from agent.place_read_scope import memo
from models.agent_action import AgentAction
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention_identity_link import ObjectMentionIdentityLink as Link
from models.thing_identity_transition import ThingIdentityTransition as Plan, ThingIdentityTransitionItem as PlanItem
from models.thing_transition_application import ThingTransitionApplication as Application, ThingTransitionApplicationItem as Item


class EffectiveThingLink(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    mention_id: UUID
    identity_id: UUID
    link_id: UUID
    original_link_id: UUID


def _rows(db, model, predicate):
    return list(db.execute(select(model.__table__).where(predicate)).mappings())


def _action(db, identifier, owner):
    row = db.execute(select(AgentAction.__table__).where(AgentAction.id == identifier,
        AgentAction.user_id == owner, owned_action_context())).mappings().one_or_none()
    if row is None:
        raise ObjectIdentityError
    return SimpleNamespace(**dict(row), metadata_=row["metadata"])


def application_receipt(header):
    return ApplyReceipt(application_id=header["id"], transition_id=header["transition_id"],
        source_identity_id=header["source_identity_id"], target_identity_id=header["target_identity_id"],
        source_before_revision=header["source_before_revision"], source_after_revision=header["source_after_revision"],
        target_before_revision=header["target_before_revision"], target_after_revision=header["target_after_revision"])


def has_applications(db, identity_id):
    return db.scalar(select(Application.id).where(or_(Application.source_identity_id == identity_id,
        Application.target_identity_id == identity_id)).limit(1)) is not None


def _component(db, identity_id):
    ids, applications = {identity_id}, {}
    while True:
        rows = _rows(db, Application, or_(Application.source_identity_id.in_(ids), Application.target_identity_id.in_(ids)))
        next_ids = ids | {v for h in rows for v in (h["source_identity_id"], h["target_identity_id"])}
        applications.update({h["id"]: h for h in rows})
        if len(next_ids) > 100 or len(applications) > 500:
            raise ObjectIdentityError
        if next_ids == ids:
            return ids, applications
        ids = next_ids


@memo('object.effective_history', lambda db, owner, identity_id, *, require_finalized=True:
      (owner, identity_id, require_finalized))
def replay_effective_history(db, owner, identity_id, *, require_finalized=True):
    """No mutation: unexplained rows, revision forks, lost proof and cycles reject."""
    from agent.object_identity_service import validate_identity_origin
    from agent.thing_management_service import replay_thing_operation
    from agent.thing_information_service import empty_information
    ids, applications = _component(db, identity_id)
    states, identities, events = {}, {}, []
    for ident in ids:
        identity, creation, alias, link = validate_identity_origin(db, owner, ident)
        identities[ident] = identity
        states[ident] = dict(revision=1, creation=creation, aliases={alias["id"]:
            (alias["label"], alias["naming_basis"], creation.id)}, primary=alias["id"],
            links={link["id"]: dict(mention=link["mention_id"], author=creation.id,
                predecessor=None, status="active", root=link["id"], visited={ident})},
            information=empty_information())
        for row in _rows(db, AgentAction, (AgentAction.tool_name.in_(tuple(ARGUMENTS))) &
                (AgentAction.arguments["identity_id"].as_string() == str(ident))):
            metadata = row["metadata"]
            if not isinstance(metadata, dict):
                raise ObjectIdentityError
            if "thing_receipt" in metadata:
                receipt = ThingOperationReceipt.model_validate(metadata["thing_receipt"])
                if receipt.identity_id != ident:
                    raise ObjectIdentityError
                events.append(("legacy", (ident,), receipt, _action(db, row["id"], owner)))
    events.extend(("apply", (h["source_identity_id"], h["target_identity_id"]), h, None) for h in applications.values())
    # Revision dependencies, never timestamps, determine the global replay order.
    while events:
        ready = []
        for event in events:
            kind, pair, payload, _ = event
            before = (payload.revision - 1,) if kind == "legacy" else (
                payload["source_before_revision"], payload["target_before_revision"])
            if all(states[i]["revision"] == rev for i, rev in zip(pair, before)):
                ready.append(event)
        if not ready or len({i for ev in ready for i in ev[1]}) != sum(len(ev[1]) for ev in ready):
            raise ObjectIdentityError
        for event in ready:
            kind, pair, payload, action = event
            if kind == "legacy":
                state = states[pair[0]]
                replay_thing_operation(db, owner, pair[0], state, payload, action)
                state["revision"] += 1
            else:
                _replay_application(db, owner, payload, states, require_finalized=require_finalized)
            events.remove(event)
    for ident, state in states.items():
        if state["revision"] != identities[ident]["revision"]:
            raise ObjectIdentityError
        aliases = {a["id"]: a for a in _rows(db, ObjectAlias, ObjectAlias.identity_id == ident)}
        links = {l["id"]: l for l in _rows(db, Link, Link.identity_id == ident)}
        if set(aliases) != set(state["aliases"]) or set(links) != set(state["links"]):
            raise ObjectIdentityError
        for key, (label, basis, author) in state["aliases"].items():
            row = aliases[key]
            if (row["user_id"] != owner or row["agent_action_id"] != author or row["label"] != label
                    or row["naming_basis"] != basis or row["status"] != "active" or row["deleted_at"] is not None
                    or row["supersedes_alias_id"] is not None or row["is_primary"] is not (key == state["primary"])):
                raise ObjectIdentityError
        for key, expected in state["links"].items():
            row = links[key]
            if (row["user_id"] != owner or row["mention_id"] != expected["mention"]
                    or row["agent_action_id"] != expected["author"] or row["status"] != expected["status"]
                    or row["deleted_at"] is not None or row["basis"] != "user_confirmed"
                    or row["supersedes_link_id"] != expected["predecessor"]):
                raise ObjectIdentityError
            preview, _, _ = read_identity_mention_source(db, owner, row["mention_id"])
            if preview.kind != "thing":
                raise ObjectIdentityError
            active = _rows(db, Link, (Link.mention_id == row["mention_id"]) &
                (Link.status == "active") & Link.deleted_at.is_(None))
            expected_active = [(k, i) for i, s in states.items() for k, v in s["links"].items()
                if v["mention"] == row["mention_id"] and v["status"] == "active"]
            if sorted((a["id"], a["identity_id"]) for a in active) != sorted(expected_active):
                raise ObjectIdentityError
        if db.scalar(select(ObjectIdentity.revision).where(ObjectIdentity.id == ident)) != state["revision"]:
            raise ObjectIdentityError
        state["primary_row"] = aliases[state["primary"]]
    return states


def _replay_application(db, owner, header, states, *, require_finalized):
    source, target = header["source_identity_id"], header["target_identity_id"]
    from agent.thing_correction_service import request_message
    for identity_id in (source,target):
        origin=states[identity_id]['creation']
        request_message(db,owner,origin.conversation_id,origin.message_id)
    left, right = states[source], states[target]
    action = _action(db, header["agent_action_id"], owner)
    from agent.object_dialogue import validate_approval
    validate_approval(db,action)
    args = ApplyTransitionArguments.model_validate(action.arguments)
    receipt = application_receipt(header)
    if (header["user_id"] != owner or header["status"] != "applied" or header["contract_revision"] != 1
            or header["transition_type"] != "correct_link" or header["completed_at"] is None or header["item_count"] != 1
            or action.tool_name != APPLY_TOOL or action.intent != APPLY_TOOL or action.action_type != "object"
            or action.mode != "execute" or action.requires_confirmation is not True or action.confirmation_id is None
            or action.confirmation_status != "confirmed" or action.confirmed_at is None
            or action.status not in {"processing", "failed", "completed"}
            or (action.status == "completed" and action.completed_at is None)
            or (require_finalized and action.status != "completed") or action.attempt_count < 1
            or args.transition_id != header["transition_id"] or args.plan_digest != header["plan_digest"]
            or args.source_revision != left["revision"] or args.target_revision != right["revision"]
            or action.metadata_.get("thing_apply_receipt") != receipt.model_dump(mode="json")
            or action.metadata_.get("thing_apply_binding") != header["approval_digest"]
            or header["approval_digest"] != apply_binding(args, user_id=owner,
                conversation_id=action.conversation_id, message_id=action.message_id)):
        raise ObjectIdentityError
    if action.status == "completed":
        from agent.executor_registry import ExecutorResult
        result = ExecutorResult.model_validate(action.result)
        if (result.outcome != "thing_link_corrected" or type(result.data.get("reused")) is not bool
                or {k: v for k, v in result.data.items() if k != "reused"} != receipt.model_dump(mode="json")):
            raise ObjectIdentityError
    plan = db.execute(select(Plan.__table__).where(Plan.id == header["transition_id"])).mappings().one()
    author = _action(db, plan["agent_action_id"], owner)
    validate_approval(db,author)
    requested = TransitionPlan.model_validate(author.arguments)
    from agent.thing_transition_service import _receipt, PREPARE_TOOL
    if (author.tool_name != PREPARE_TOOL or author.intent != PREPARE_TOOL or author.action_type != "object"
            or author.mode != "execute" or author.requires_confirmation is not True or author.confirmation_id is None
            or author.confirmation_status != "confirmed" or author.confirmed_at is None or author.status != "completed"
            or requested.transition_type != "correct_link" or len(requested.items) != 1
            or requested.source_identity_id != source or requested.target_identity_id != target
            or requested.source_revision != left["revision"] or requested.target_revision != right["revision"]):
        raise ObjectIdentityError
    record = requested.items[0]
    old = left["links"].get(record.record_id)
    if (record.record_type != "link" or record.reason_code != "user_correction" or old is None
            or old["status"] != "active" or record.evidence_action_id != old["author"]
            or record.before_identity_id != source or record.proposed_identity_id != target
            or target in old["visited"]):
        raise ObjectIdentityError
    evidence_author = _action(db, old["author"], owner)
    if evidence_author.status != "completed":
        raise ObjectIdentityError
    _, _, mention_digest = read_identity_mention_source(db, owner, old["mention"])
    facts = [dict(identity_id=str(i), revision=states[i]["revision"],
        creation_binding=states[i]["creation"].metadata_["object_identity_source_binding"],
        primary_alias_id=str(states[i]["primary"])) for i in sorted((source, target), key=str)]
    proof = dict(record=record.model_dump(mode="json"), author_arguments=evidence_author.arguments,
        author_confirmation=str(evidence_author.confirmation_id), mention_digest=mention_digest)
    prepare_message = db.get(Message, author.message_id, populate_existing=True)
    apply_message = db.get(Message, action.message_id, populate_existing=True)
    if (prepare_message is None or apply_message is None or any(m.role != "user" or m.user_id != owner
            for m in (prepare_message, apply_message)) or prepare_message.conversation_id!=author.conversation_id
            or apply_message.conversation_id!=action.conversation_id):
        raise ObjectIdentityError
    source_digest = digest(dict(bundle=digest(dict(identities=facts, items=[proof])), message=digest(prepare_message.content)))
    binding = transition_binding(requested, user_id=owner, conversation_id=author.conversation_id,
        message_id=author.message_id, source_digest=source_digest)
    if author.metadata_.get("transition_plan_binding") != binding:
        raise ObjectIdentityError
    _receipt(db, SimpleNamespace(**dict(plan)), author, requested, source_digest, binding)
    expected_plan = digest(dict(transition_id=str(plan["id"]), approval_digest=binding,
        source_digest=source_digest, arguments=author.arguments))
    expected_source = digest(dict(plan_digest=expected_plan, requesting_message=digest(apply_message.content)))
    if (header["plan_digest"] != expected_plan or header["source_digest"] != expected_source
            or action.metadata_.get("thing_apply_source_binding") != expected_source):
        raise ObjectIdentityError
    items = _rows(db, Item, Item.application_id == header["id"])
    plan_items = _rows(db, PlanItem, PlanItem.transition_id == plan["id"])
    if len(items) != 1 or len(plan_items) != 1:
        raise ObjectIdentityError
    item = items[0]
    if (item["user_id"] != owner or item["ordinal"] != 0 or item["transition_item_id"] != plan_items[0]["id"]
            or item["old_link_id"] != record.record_id or item["before_identity_id"] != source
            or item["after_identity_id"] != target or item["new_link_id"] in right["links"]
            or any(v["mention"] == old["mention"] and v["status"] == "active" for v in right["links"].values())):
        raise ObjectIdentityError
    old["status"] = "superseded"
    right["links"][item["new_link_id"]] = dict(mention=old["mention"], author=action.id,
        predecessor=record.record_id, status="active", root=old["root"], visited=old["visited"] | {target})
    left["revision"] += 1
    right["revision"] += 1


def read_effective_thing_links(db, principal, *, identity_id):
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, "authentication_required")
    if not isinstance(identity_id, UUID):
        raise HTTPException(422, "invalid_thing_query")
    try:
        if db.new or db.dirty or db.deleted:
            raise ObjectIdentityError
        with db.no_autoflush:
            states = replay_effective_history(db, principal.user_id, identity_id)
            state = states[identity_id]
            return tuple(EffectiveThingLink(mention_id=v["mention"], identity_id=identity_id,
                link_id=k, original_link_id=v["root"]) for k, v in sorted(state["links"].items(), key=lambda p: str(p[0]))
                if v["status"] == "active")
    except SQLAlchemyError:
        raise HTTPException(503, "effective_thing_unavailable") from None
    except (ValueError, KeyError, TypeError, AttributeError, HTTPException):
        raise HTTPException(404, "effective_thing_unavailable") from None
