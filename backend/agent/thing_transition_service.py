"""Immutable transition preparation; only the registered single-Link contract may execute."""

from uuid import UUID

from sqlalchemy import select

from account_write_guard import require_active_account_for_write
from agent.action_ownership import owned_action_context
from agent.object_identity_service import read_identity_mention_source
from agent.thing_management_service import validated_thing_target
from agent.thing_transition_schemas import PREPARE_TOOL, TransitionPlan, TransitionReceipt, digest, transition_binding
from auth_context import AuthPrincipal
from models.agent_action import AgentAction
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention_identity_link import ObjectMentionIdentityLink
from models.thing_identity_transition import ThingIdentityTransition, ThingIdentityTransitionItem


class TransitionRejected(ValueError):
    def __init__(self):
        super().__init__("transition_rejected")


def validated_plan_sources(db, user_id, plan):
    """Reuse complete A/B bundle and original Mention evidence verification."""
    identities = [(plan.source_identity_id, plan.source_revision)]
    if plan.target_identity_id is not None:
        identities.append((plan.target_identity_id, plan.target_revision))
    facts = []
    for identity_id, revision in sorted(identities, key=lambda pair: str(pair[0])):
        identity, creation, primary = validated_thing_target(db, user_id, identity_id)
        from agent.thing_correction_service import request_message
        request_message(db,user_id,creation.conversation_id,creation.message_id)
        if identity["revision"] != revision:
            raise TransitionRejected
        facts.append(dict(identity_id=str(identity_id), revision=revision,
            creation_binding=creation.metadata_["object_identity_source_binding"],
            primary_alias_id=str(primary["id"])))
    items = []
    for item in plan.items:
        model = ObjectAlias if item.record_type == "alias" else ObjectMentionIdentityLink
        row = db.get(model, item.record_id, populate_existing=True)
        if (row is None or row.user_id != user_id or row.identity_id != item.before_identity_id
                or row.status != "active" or row.deleted_at is not None
                or row.agent_action_id != item.evidence_action_id):
            raise TransitionRejected
        author = db.scalar(select(AgentAction).where(AgentAction.id == item.evidence_action_id,
            AgentAction.user_id == user_id, AgentAction.status == "completed", owned_action_context()))
        if author is None:
            raise TransitionRejected
        source = dict(record=item.model_dump(mode="json"), author_arguments=author.arguments,
                      author_confirmation=str(author.confirmation_id))
        if item.record_type == "link":
            _, _, mention_digest = read_identity_mention_source(db, user_id, row.mention_id)
            source["mention_digest"] = mention_digest
        else:
            source.update(label=row.label, naming_basis=row.naming_basis, is_primary=row.is_primary)
        items.append(source)
    return digest(dict(identities=facts, items=items))


def _approved(db, action, *, require_confirmation=True):
    if require_confirmation:
        from agent.object_dialogue import validate_approval
        validate_approval(db,action)
    if (action.tool_name != PREPARE_TOOL or action.intent != PREPARE_TOOL
            or action.action_type != "object" or action.mode != "execute"
            or action.requires_confirmation is not True or action.confirmation_id is None
            or (require_confirmation and (action.confirmation_status != "confirmed" or action.confirmed_at is None))
            or action.conversation_id is None or action.message_id is None
            or not isinstance(action.metadata_, dict)):
        raise TransitionRejected
    message = db.get(Message, action.message_id, populate_existing=True)
    if message is None or message.role != "user" or message.user_id != action.user_id or message.conversation_id!=action.conversation_id:
        raise TransitionRejected
    plan = TransitionPlan.model_validate(action.arguments)
    source_digest = validated_plan_sources(db, action.user_id, plan)
    # Approval binds both source evidence and the exact original confirmation Message.
    source_digest = digest(dict(bundle=source_digest, message=digest(message.content)))
    binding = transition_binding(plan, user_id=action.user_id, conversation_id=action.conversation_id,
                                 message_id=action.message_id, source_digest=source_digest)
    if action.metadata_.get("transition_plan_binding") != binding:
        raise TransitionRejected
    return plan, source_digest, binding


def _receipt(db, header, action, plan, source_digest, binding):
    items = list(db.scalars(select(ThingIdentityTransitionItem).where(
        ThingIdentityTransitionItem.transition_id == header.id).order_by(ThingIdentityTransitionItem.ordinal)
        .execution_options(populate_existing=True)))
    if (header.user_id != action.user_id or header.agent_action_id != action.id
            or header.status != "prepared" or header.contract_revision != 1 or header.completed_at is not None
            or header.source_identity_id != plan.source_identity_id or header.target_identity_id != plan.target_identity_id
            or header.source_revision != plan.source_revision or header.target_revision != plan.target_revision
            or header.transition_type != plan.transition_type or header.approval_digest != binding
            or header.source_digest != source_digest or header.item_count != len(plan.items)
            or len(items) != len(plan.items)):
        raise TransitionRejected
    for ordinal, (saved, requested) in enumerate(zip(items, plan.items)):
        record_id = saved.alias_id if saved.record_type == "alias" else saved.link_id
        if (saved.user_id != action.user_id or saved.ordinal != ordinal
                or saved.record_type != requested.record_type or record_id != requested.record_id
                or saved.record_key != requested.record_type + ":" + str(requested.record_id)
                or saved.before_identity_id != requested.before_identity_id
                or saved.proposed_identity_id != requested.proposed_identity_id
                or saved.evidence_action_id != requested.evidence_action_id
                or saved.reason_code != requested.reason_code):
            raise TransitionRejected
    return TransitionReceipt(transition_id=header.id, affected_records=len(items))


def persist_transition_plan(db, *, user_id, action_id, attempt_count, before_commit=None):
    """Own a short transaction; preparation is never domain application."""
    try:
        if db.new or db.dirty or db.deleted or type(attempt_count) is not int or attempt_count < 1:
            raise TransitionRejected
        require_active_account_for_write(db, user_id)
        action = db.scalar(select(AgentAction).where(AgentAction.action_id == action_id,
            AgentAction.user_id == user_id, owned_action_context()).with_for_update()
            .execution_options(populate_existing=True))
        if action is None or action.status != "processing" or action.attempt_count != attempt_count:
            raise TransitionRejected
        plan = TransitionPlan.model_validate(action.arguments)
        ids = {plan.source_identity_id, plan.target_identity_id} - {None}
        # User -> Action -> sorted Identities -> sorted Alias/Link: no reverse lock order.
        locked = db.scalars(select(ObjectIdentity.id).where(ObjectIdentity.id.in_(ids),
            ObjectIdentity.user_id == user_id).order_by(ObjectIdentity.id).with_for_update()).all()
        if len(locked) != len(ids):
            raise TransitionRejected
        for model in (ObjectAlias, ObjectMentionIdentityLink):
            db.scalars(select(model.id).where(model.identity_id.in_(ids))
                       .order_by(model.id).with_for_update()).all()
        plan, source_digest, binding = _approved(db, action)
        header = db.scalar(select(ThingIdentityTransition).where(
            ThingIdentityTransition.agent_action_id == action.id).execution_options(populate_existing=True))
        if header is None:
            header = ThingIdentityTransition(user_id=user_id, agent_action_id=action.id,
                source_identity_id=plan.source_identity_id, target_identity_id=plan.target_identity_id,
                transition_type=plan.transition_type, source_revision=plan.source_revision,
                target_revision=plan.target_revision, item_count=len(plan.items),
                approval_digest=binding, source_digest=source_digest)
            db.add(header)
            db.flush()
            for ordinal, item in enumerate(plan.items):
                db.add(ThingIdentityTransitionItem(transition_id=header.id, user_id=user_id,
                    ordinal=ordinal, record_key=item.record_type + ":" + str(item.record_id),
                    record_type=item.record_type, alias_id=item.record_id if item.record_type == "alias" else None,
                    link_id=item.record_id if item.record_type == "link" else None,
                    before_identity_id=item.before_identity_id, proposed_identity_id=item.proposed_identity_id,
                    evidence_action_id=item.evidence_action_id, reason_code=item.reason_code))
            db.flush()
        result = _receipt(db, header, action, plan, source_digest, binding)
        if before_commit is not None:
            before_commit()
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise TransitionRejected from None


def read_transition_receipt(db, principal, transition_id):
    """Minimal internal receipt; never exposes raw evidence, labels or Action metadata."""
    try:
        if not isinstance(principal, AuthPrincipal) or db.new or db.dirty or db.deleted:
            raise TransitionRejected
        with db.no_autoflush:
            header = db.scalar(select(ThingIdentityTransition).where(
                ThingIdentityTransition.id == transition_id, ThingIdentityTransition.user_id == principal.user_id)
                .execution_options(populate_existing=True))
            if header is None:
                raise TransitionRejected
            action = db.scalar(select(AgentAction).where(AgentAction.id == header.agent_action_id,
                AgentAction.user_id == principal.user_id, owned_action_context()).execution_options(populate_existing=True))
            if action is None or action.status not in {"processing", "failed", "completed"}:
                raise TransitionRejected
            from models.thing_transition_application import ThingTransitionApplication
            applied=db.scalar(select(ThingTransitionApplication.id).where(ThingTransitionApplication.transition_id==header.id,
                ThingTransitionApplication.user_id==principal.user_id))
            if applied:
                from agent.thing_effective_service import replay_effective_history
                replay_effective_history(db,principal.user_id,header.source_identity_id)
                return TransitionReceipt(transition_id=header.id,affected_records=header.item_count)
            plan, source_digest, binding = _approved(db, action)
            return _receipt(db, header, action, plan, source_digest, binding)
    except Exception:
        raise TransitionRejected from None
