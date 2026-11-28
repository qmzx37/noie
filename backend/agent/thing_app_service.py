"""Read/selection slice of cadac1c; no correction or execution app commands."""
from uuid import UUID
from fastapi import HTTPException
from sqlalchemy import select
from auth_context import AuthPrincipal
from agent.action_ownership import owned_action_context
from agent.object_identity_service import TOOL_NAME, object_identities_enabled, read_identity_mention_source, validate_identity_action
from agent.object_mention_service import read_object_mentions
from agent.thing_reference_service import read_thing_identity_reference
from agent.thing_information_service import read_thing_information
from agent.thing_effective_service import read_effective_thing_links
from agent.thing_management_service import validated_thing_target
from agent.thing_app_schemas import ThingApproval, ThingView, ThingCatalog, MentionChoice, LinkChoice
from models.agent_action import AgentAction
from models.object_identity import ObjectIdentity
from models.object_alias import ObjectAlias
from models.user import User
from agent.place_read_scope import readonly


def require_app_account(db, principal):
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, 'Authentication required')
    if not object_identities_enabled():
        raise HTTPException(503, 'Thing unavailable')
    if db.new or db.dirty or db.deleted:
        raise HTTPException(409, 'Thing unavailable')
    if db.scalar(select(User.id).where(User.id == principal.user_id, User.deleted_at.is_(None))) is None:
        raise HTTPException(404, 'Thing unavailable')


@readonly
def read_thing(db, principal, identity_id):
    require_app_account(db, principal)
    reference = read_thing_identity_reference(db, principal, identity_id=identity_id)
    identity, _, _ = validated_thing_target(db, principal.user_id, identity_id)
    links = read_effective_thing_links(db, principal, identity_id=identity_id)
    choices = []
    for link in links[:25]:
        preview, _, _ = read_identity_mention_source(db, principal.user_id, link.mention_id)
        choices.append(LinkChoice(link_id=link.link_id, label=preview.label))
    information = read_thing_information(db, principal, identity_id, limit=25)
    from agent.thing_report_service import reports,temporal_state
    report_values=reports(db,principal.user_id,identity_id=identity_id)
    return ThingView(reference=reference, revision=identity['revision'], links=choices,report_state=temporal_state(report_values),reports=[{k:v for k,v in r.items() if k not in ('history','source_hash','digest')} for r in report_values],
        links_truncated=len(links) > 25, information=dict(
            details=[v.model_dump(exclude={'record_id'}) for v in information.details],
            experiences=[v.model_dump(exclude={'record_id', 'activity_id'}) for v in information.experiences]))


def approval_view(db, principal, row):
    require_app_account(db, principal)
    if row.tool_name != TOOL_NAME or row.user_id != principal.user_id:
        raise HTTPException(404, 'Thing unavailable')
    args, preview, bundle = validate_identity_action(db, row, require_confirmation=False,
        require_result=row.status == 'completed')
    if preview.kind != 'thing':
        raise ValueError('invalid_thing')
    verified = row.status == 'completed'
    if verified:
        read_thing(db, principal, UUID(bundle['identity_id']))
    return ThingApproval(action_id=row.action_id, confirmation_id=row.confirmation_id,
        phase='create', status=row.status, subject_label=preview.label, before=None,
        after=args.alias, source_revision=None, target_revision=None, result_verified=verified)


@readonly
def catalog(db, principal, query):
    require_app_account(db, principal)
    statement = select(ObjectIdentity.id).where(ObjectIdentity.user_id == principal.user_id,
        ObjectIdentity.kind == 'thing', ObjectIdentity.status == 'active', ObjectIdentity.deleted_at.is_(None))
    if query:
        statement = statement.where(ObjectIdentity.id.in_(select(ObjectAlias.identity_id).where(
            ObjectAlias.user_id == principal.user_id, ObjectAlias.label == query,
            ObjectAlias.status == 'active', ObjectAlias.deleted_at.is_(None))))
    ids = list(db.scalars(statement.order_by(ObjectIdentity.created_at.desc(), ObjectIdentity.id).limit(26)))
    references = []
    for identity_id in ids[:25]:
        try:
            references.append(read_thing(db, principal, identity_id).reference)
        except HTTPException as error:
            if error.status_code != 404:
                raise
    mentions = [MentionChoice(mention_id=p.id, label=p.label)
        for p in read_object_mentions(db, principal, limit=25) if p.kind == 'thing']
    rows = db.scalars(select(AgentAction).where(AgentAction.user_id == principal.user_id,
        AgentAction.tool_name == TOOL_NAME, owned_action_context(),
        AgentAction.status.in_(('pending_confirmation', 'ready', 'processing', 'failed', 'completed')))
        .order_by(AgentAction.created_at.desc(), AgentAction.id).limit(25)).all()
    pending = []
    for row in rows:
        try:
            pending.append(approval_view(db, principal, row))
        except (ValueError, HTTPException):
            continue
    return ThingCatalog(identities=references, mentions=mentions, pending=pending, truncated=len(ids) > 25)
