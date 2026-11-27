"""Approved, source-bound Place mutations and immutable effective projections."""
from datetime import datetime, timezone, timedelta
from uuid import UUID
from sqlalchemy import select, inspect
from fastapi import HTTPException
from auth_context import AuthPrincipal
from models import AgentAction, Message, Conversation, PlaceEvent, ObjectIdentity, ObjectAlias
from models.place_memory import PlaceEventIdentityLink as Link, PlaceReportRevision as Revision
from agent.place_memory_schemas import TOOL, KEY, PlaceMemoryArguments
from memory_use_policy_service import digest
from agent.place_identity_read import _permitted
from agent.place_read_scope import memo,history,primed_history,readonly


def head(db, model, row):
    values=primed_history(db,model,row)
    if values is not None:return values[-1] if values else None
    return db.scalar(select(model).where(model.user_id==row.user_id,model.place_event_id==row.id)
        .order_by(model.revision.desc()).limit(1).execution_options(populate_existing=True))


@memo('request_source',lambda db,owner,conversation,ident:(owner,conversation,ident))
def request_source(db, owner, conversation, ident):
    source=db.scalar(select(Message).join(Conversation,Conversation.id==Message.conversation_id).where(
        Message.id==ident,Message.user_id==owner,Message.role=='user',Message.conversation_id==conversation,
        Conversation.user_id==owner,Conversation.deleted_at.is_(None)).execution_options(populate_existing=True))
    if source is None:raise ValueError('place_request_unavailable')
    _permitted(db,owner,[source])
    return source


def action_args(action):
    if (action.tool_name,action.intent,action.action_type,action.mode,action.requires_confirmation)!=(TOOL,TOOL,'place','execute',True):
        raise ValueError('place_action_invalid')
    args=PlaceMemoryArguments.model_validate(action.arguments)
    bound=(action.metadata_ or {}).get(KEY)
    if not isinstance(bound,dict) or bound.get('identity')!=digest(dict(owner=action.user_id,
            conversation=action.conversation_id,message=action.message_id,arguments=args.model_dump(mode='json'))):
        raise ValueError('place_action_binding_changed')
    return args,bound


@memo('sources_unchanged',lambda db,action:action.id)
def sources_unchanged(db,action):
    args,bound=action_args(action)
    source=request_source(db,action.user_id,action.conversation_id,action.message_id)
    if digest(source.content)!=bound['request']:raise ValueError('place_request_changed')
    from agent.place_identity_read import _source
    try:_,stamp=_source(db,AuthPrincipal(action.user_id),args.place_event_id,action.message_id)
    except Exception as error:
        from agent.place_event_service import PlaceEventNotFoundError
        if isinstance(error,PlaceEventNotFoundError):raise ValueError('place_original_unavailable') from None
        raise
    if stamp!=bound['source']:raise ValueError('place_original_changed')
    return args,bound,source


@memo('validate_effect',lambda db,row,*,completed=True:(type(row),row.id,completed))
def validate_effect(db, row, *, completed=True):
    action=db.get(AgentAction,row.agent_action_id,populate_existing=True)
    if action is None or action.user_id!=row.user_id or action.confirmation_status!='confirmed' or action.confirmed_at is None:
        raise ValueError('place_effect_approval_missing')
    from agent.place_dialogue import validate_approval
    validate_approval(db,action)
    args,bound,source=sources_unchanged(db,action)
    if args.place_event_id!=row.place_event_id:raise ValueError('place_effect_target_changed')
    if isinstance(row,Link):
        if (args.operation not in {'link','create_identity'} or row.revision!=args.expected_link_revision+1
                or (args.operation=='link' and row.identity_id!=args.identity_id)):
            raise ValueError('place_link_effect_changed')
        if (str(row.previous_id) if row.previous_id else None)!=bound['heads']['link']:
            raise ValueError('place_link_parent_changed')
        if args.operation=='create_identity':
            identity=db.get(ObjectIdentity,row.identity_id,populate_existing=True)
            if identity is None or identity.agent_action_id!=action.id or identity.user_id!=row.user_id or identity.kind!='place':
                raise ValueError('place_identity_creation_changed')
    else:
        expected=args.replacement.model_dump(mode='json') if args.replacement else None
        if row.revision!=args.expected_report_revision+1 or row.operation!=args.operation or row.projection!=expected:
            raise ValueError('place_revision_effect_changed')
        if (str(row.previous_id) if row.previous_id else None)!=bound['heads']['report']:
            raise ValueError('place_revision_parent_changed')
    if completed and action.status!='completed':raise ValueError('place_effect_pending_recovery')
    expected=effect_receipt(row)
    if action.status=='completed' and action.result!=expected:raise ValueError('place_effect_receipt_changed')
    return args,bound,source


def effect_receipt(row):
    return dict(outcome='place_memory_applied',data=dict(record_id=str(row.id),
        record_type='link' if isinstance(row,Link) else 'report',revision=row.revision))


@memo('identity_view',lambda db,owner,ident,*,pending_action=None:(owner,ident,pending_action))
def identity_view(db, owner, ident, *, pending_action=None):
    from agent.object_identity_service import object_identities_enabled, validate_identity_source
    from agent.object_identity_schemas import bound_object_identity_arguments
    from models import ObjectMentionIdentityLink
    if not object_identities_enabled():raise ValueError('place_identity_disabled')
    identity=db.scalar(select(ObjectIdentity).where(ObjectIdentity.id==ident,ObjectIdentity.user_id==owner,
        ObjectIdentity.kind=='place',ObjectIdentity.status=='active',ObjectIdentity.deleted_at.is_(None))
        .execution_options(populate_existing=True))
    if identity is None:raise HTTPException(404,'Place identity unavailable')
    origin=db.get(AgentAction,identity.agent_action_id,populate_existing=True)
    if origin is None or origin.user_id!=owner or origin.status!='completed' or origin.confirmation_status!='confirmed' or origin.confirmed_at is None:
        raise ValueError('place_identity_origin_invalid')
    original=request_source(db,owner,origin.conversation_id,origin.message_id)
    if origin.tool_name==TOOL:
        args,_,_=sources_unchanged(db,origin)
        if args.operation!='create_identity':raise ValueError('place_identity_origin_invalid')
        origin_link=db.scalar(select(Link).where(Link.agent_action_id==origin.id,Link.identity_id==ident,Link.user_id==owner))
        if origin_link is None:raise ValueError('place_identity_origin_missing')
        validate_effect(db,origin_link)
        label=args.alias
    else:
        args=bound_object_identity_arguments(origin)
        mention,stamp=validate_identity_source(db,owner,args,conversation_id=origin.conversation_id,
            message_id=origin.message_id,action_id=origin.action_id)
        if mention.kind!='place' or stamp!=origin.metadata_.get('object_identity_source_binding'):
            raise ValueError('place_identity_original_changed')
        old=db.scalar(select(ObjectMentionIdentityLink).where(ObjectMentionIdentityLink.agent_action_id==origin.id,
            ObjectMentionIdentityLink.identity_id==ident,ObjectMentionIdentityLink.user_id==owner,
            ObjectMentionIdentityLink.mention_id==args.mention_id,ObjectMentionIdentityLink.status=='active',
            ObjectMentionIdentityLink.deleted_at.is_(None)))
        if old is None:raise ValueError('place_identity_original_link_changed')
        data=origin.result.get('data',{}) if isinstance(origin.result,dict) else {}
        if data.get('identity_id')!=str(ident) or data.get('link_id')!=str(old.id):
            raise ValueError('place_identity_origin_receipt_changed')
        label=args.alias
    aliases=list(db.scalars(select(ObjectAlias).where(ObjectAlias.identity_id==ident,ObjectAlias.user_id==owner,
        ObjectAlias.status=='active',ObjectAlias.deleted_at.is_(None)).order_by(ObjectAlias.id)
        .execution_options(populate_existing=True)))
    seed=[a for a in aliases if a.agent_action_id==origin.id]
    if len(seed)!=1 or seed[0].label!=label:raise ValueError('place_identity_origin_alias_changed')
    if origin.tool_name!=TOOL and origin.result['data'].get('alias_id')!=str(seed[0].id):
        raise ValueError('place_identity_origin_alias_receipt_changed')
    changes=list(db.scalars(select(AgentAction).where(AgentAction.user_id==owner,AgentAction.tool_name==TOOL,
        AgentAction.arguments['identity_id'].as_string()==str(ident),
        AgentAction.arguments['operation'].as_string().in_(('add_alias','set_primary')),
        (AgentAction.status=='completed') | (AgentAction.id==pending_action if pending_action else False))
        .order_by(AgentAction.created_at,AgentAction.id)))
    revisions={}
    for action in changes:
        args,_,_=sources_unchanged(db,action)
        if args.operation not in {'add_alias','set_primary'}:continue
        if action.confirmation_status!='confirmed' or action.confirmed_at is None:raise ValueError('place_alias_unapproved')
        if args.expected_identity_revision in revisions:raise ValueError('place_alias_history_fork')
        revisions[args.expected_identity_revision]=action
    if set(revisions)!=set(range(1,identity.revision)):raise ValueError('place_identity_history_incomplete')
    expected_primary=seed[0].id
    for rev in range(1,identity.revision):
        action=revisions[rev];args,_=action_args(action)
        if args.operation=='set_primary':expected_primary=args.alias_id
        receipt=action.result
        if action.id==pending_action and action.status in {'processing','failed'}:
            alias=next((a for a in aliases if a.agent_action_id==action.id),None) if args.operation=='add_alias' else next((a for a in aliases if a.id==args.alias_id),None)
            if alias is None:raise ValueError('place_alias_recovery_missing')
            receipt=dict(outcome='place_alias_applied',data=dict(identity_id=str(ident),alias_id=str(alias.id),revision=rev+1))
        if not isinstance(receipt,dict) or receipt.get('outcome')!='place_alias_applied' or receipt.get('data',{}).get('revision')!=rev+1:
            raise ValueError('place_alias_receipt_changed')
        if receipt['data'].get('identity_id')!=str(ident) or (args.operation=='set_primary' and receipt['data'].get('alias_id')!=str(args.alias_id)):
            raise ValueError('place_alias_receipt_target_changed')
    for alias in aliases:
        if alias.agent_action_id==origin.id:continue
        actor=db.get(AgentAction,alias.agent_action_id,populate_existing=True)
        arg,_=action_args(actor)
        if (actor not in revisions.values() or arg.operation!='add_alias' or arg.alias!=alias.label
                or (actor.id!=pending_action and actor.result['data'].get('alias_id')!=str(alias.id))):
            raise ValueError('place_alias_history_changed')
    primary=[a for a in aliases if a.is_primary]
    if len(primary)!=1 or primary[0].id!=expected_primary:raise ValueError('place_primary_changed')
    return identity,aliases,digest(dict(identity=ident,revision=identity.revision,
        aliases=[dict(id=a.id,label=a.label,primary=a.is_primary,action=a.agent_action_id) for a in aliases],
        origin=digest(original.content)))


@memo('state',lambda db,owner,event_id:(owner,event_id))
def state(db,owner,event_id):
    from agent.place_event_service import get_place_event
    row=get_place_event(db,event_id,owner)
    link=head(db,Link,row);revision=head(db,Revision,row)
    # A revisioned target is readable only after its complete approval chain is verified.
    for model,current in ((Link,link),(Revision,revision)):
        expected=1
        for item in history(db,model,row):
            if item.revision!=expected:raise ValueError('place_history_gap')
            if model is Link and item.status!=('active' if item.id==current.id else 'superseded'):
                raise ValueError('place_link_head_changed')
            validate_effect(db,item);expected+=1
    return row,link,revision


def snapshot(db,owner,conversation,message,args):
    from agent.place_identity_read import _source
    try:_,source_stamp=_source(db,AuthPrincipal(owner),args.place_event_id,message)
    except Exception as error:
        from agent.place_event_service import PlaceEventNotFoundError
        if isinstance(error,PlaceEventNotFoundError):raise ValueError('place_target_unavailable') from None
        raise
    row,link,revision=state(db,owner,args.place_event_id)
    if (args.expected_link_revision,args.expected_report_revision)!=(link.revision if link else 0,revision.revision if revision else 0):
        raise ValueError('place_stale_revision')
    if revision and revision.operation=='withdraw':raise ValueError('place_withdrawn')
    source=request_source(db,owner,conversation,message)
    target=None
    if args.identity_id:
        identity,aliases,target=identity_view(db,owner,args.identity_id)
        if identity.revision!=args.expected_identity_revision:raise ValueError('place_stale_identity')
        if args.operation in {'add_alias','set_primary'} and (link is None or link.identity_id!=identity.id):
            raise ValueError('place_alias_requires_current_link')
        if args.operation=='set_primary' and args.alias_id not in {a.id for a in aliases}:raise ValueError('place_alias_unavailable')
    if args.alias is not None and args.alias not in source.content:raise ValueError('place_alias_not_reported')
    if args.replacement:
        from agent.place_experience_service import report_metadata
        from agent.place_schemas import explicit_context_statement
        report_metadata(args.replacement,source)
        if args.replacement.report_spans is None:
            if args.replacement.kind!='context' or explicit_context_statement(source.content) is None or explicit_context_statement(source.content)['place']!=args.replacement.place_name:
                raise ValueError('place_revision_source_unconfirmed')
        if args.replacement.kind!=row.kind:raise ValueError('place_revision_kind_changed')
        if args.operation=='change_preference' and row.kind!='preference':raise ValueError('place_preference_target_required')
    return dict(identity=digest(dict(owner=owner,conversation=conversation,message=message,arguments=args.model_dump(mode='json'))),
        source=source_stamp,request=digest(source.content),target=target,
        heads=dict(link=str(link.id) if link else None,report=str(revision.id) if revision else None))


def bind_plan(db,data,plan,values):
    if (values['action_type'],values['tool_name'],values['intent'],values['mode'],values['requires_confirmation'])!=('place',TOOL,TOOL,'execute',True):
        raise ValueError('place_explicit_approval_plan_required')
    args=PlaceMemoryArguments.model_validate(values['arguments'])
    existing=db.scalar(select(AgentAction).where(AgentAction.action_id==values['action_id']))
    if existing is not None:
        old,bound=action_args(existing)
        if existing.user_id!=data.user_id or old!=args or existing.message_id!=data.message_id or existing.conversation_id!=data.conversation_id:
            raise ValueError('place_reused_request_changed')
        values['metadata'][KEY]=bound
        return
    values['metadata'][KEY]=snapshot(db,data.user_id,data.conversation_id,data.message_id,args)


def validate_action(db,action,*,confirm=False):
    if not confirm:
        from agent.place_dialogue import validate_approval
        validate_approval(db,action)
    args,bound,_=sources_unchanged(db,action)
    if not confirm and (action.confirmation_status!='confirmed' or action.confirmed_at is None):
        raise ValueError('place_approval_required')
    if args.operation in {'add_alias','set_primary'}:
        identity=db.get(ObjectIdentity,args.identity_id,populate_existing=True)
        alias=db.scalar(select(ObjectAlias).where(ObjectAlias.agent_action_id==action.id,ObjectAlias.user_id==action.user_id)) if args.operation=='add_alias' else db.get(ObjectAlias,args.alias_id,populate_existing=True)
        if identity is not None and identity.revision==args.expected_identity_revision+1 and alias is not None and (args.operation=='add_alias' or alias.is_primary):
            identity_view(db,action.user_id,args.identity_id,pending_action=action.id)
            # This already-committed Identity effect does not re-apply or revive its report.
            # A later report correction must not permanently strand completion recovery.
            return dict(outcome='place_alias_applied',data=dict(identity_id=str(identity.id),alias_id=str(alias.id),revision=identity.revision))
    applied=db.scalar(select(Link).where(Link.agent_action_id==action.id)) or db.scalar(select(Revision).where(Revision.agent_action_id==action.id))
    if applied is not None:
        validate_effect(db,applied,completed=action.status=='completed')
        _,link,revision=state_for_recovery(db,action.user_id,args.place_event_id)
        if (isinstance(applied,Link) and (link is None or link.id!=applied.id)) or (isinstance(applied,Revision) and (revision is None or revision.id!=applied.id)):
            raise ValueError('place_effect_superseded')
        if (isinstance(applied,Link) and args.expected_report_revision!=(revision.revision if revision else 0)) or (isinstance(applied,Revision) and args.expected_link_revision!=(link.revision if link else 0)):
            raise ValueError('place_effect_context_superseded')
        return applied
    if action.status=='completed' and args.operation not in {'add_alias','set_primary'}:raise ValueError('place_effect_missing')
    if args.operation in {'add_alias','set_primary'} and action.status=='completed':
        raise ValueError('place_alias_effect_superseded')
    created=action.created_at.replace(tzinfo=timezone.utc) if action.created_at.tzinfo is None else action.created_at
    if not timedelta(0)<=datetime.now(timezone.utc)-created<=timedelta(minutes=15):raise ValueError('place_approval_expired')
    if snapshot(db,action.user_id,action.conversation_id,action.message_id,args)!=bound:raise ValueError('place_approval_snapshot_changed')
    return None


def state_for_recovery(db,owner,event_id):
    from agent.place_event_service import get_place_event
    row=get_place_event(db,event_id,owner)
    return row,head(db,Link,row),head(db,Revision,row)


def persist(db,action):
    args,bound,_=sources_unchanged(db,action)
    applied=validate_action(db,action)
    if isinstance(applied,dict):return applied
    if applied:return effect_receipt(applied)
    row,link,revision=state_for_recovery(db,action.user_id,args.place_event_id)
    if args.operation in {'create_identity','link'}:
        if args.operation=='create_identity':
            identity=ObjectIdentity(user_id=action.user_id,agent_action_id=action.id,kind='place')
            db.add(identity);db.flush()
            db.add(ObjectAlias(user_id=action.user_id,identity_id=identity.id,agent_action_id=action.id,
                label=args.alias,naming_basis='user_label'))
        else:identity=db.get(ObjectIdentity,args.identity_id)
        if link:link.status='superseded';db.flush()
        applied=Link(user_id=action.user_id,place_event_id=row.id,identity_id=identity.id,agent_action_id=action.id,
            revision=args.expected_link_revision+1,previous_id=link.id if link else None,previous_revision=args.expected_link_revision)
    elif args.operation in {'add_alias','set_primary'}:
        identity,aliases,_=identity_view(db,action.user_id,args.identity_id)
        if args.operation=='add_alias':
            alias=ObjectAlias(user_id=action.user_id,identity_id=identity.id,agent_action_id=action.id,
                label=args.alias,naming_basis='user_label',is_primary=False);db.add(alias)
        else:
            for current in aliases:current.is_primary=False
            db.flush();alias=next(a for a in aliases if a.id==args.alias_id);alias.is_primary=True
        identity.revision+=1;db.flush()
        return dict(outcome='place_alias_applied',data=dict(identity_id=str(identity.id),alias_id=str(alias.id),revision=identity.revision))
    else:
        applied=Revision(user_id=action.user_id,place_event_id=row.id,agent_action_id=action.id,
            revision=args.expected_report_revision+1,previous_id=revision.id if revision else None,
            previous_revision=args.expected_report_revision,operation=args.operation,
            projection=args.replacement.model_dump(mode='json') if args.replacement else None)
    db.add(applied);db.flush()
    return effect_receipt(applied)


def project(db,row,*,include_withdrawn=False):
    """Return a detached display copy; NEVER mutate or flush the original event."""
    from agent.place_experience_service import record_report,report_metadata,KEY as REPORT_KEY
    metadata,source=record_report(db,row)
    original_source=source
    _,link,revision=state(db,row.user_id,row.id)
    values={a.key:getattr(row,a.key) for a in inspect(PlaceEvent).column_attrs}
    view=PlaceEvent(**values)
    view.report_revision=revision.revision if revision else 0
    view.identity_link_revision=link.revision if link else 0
    view.identity_id=None;view.identity_label=None;view.revision_state='active'
    if revision:
        _,_,source=validate_effect(db,revision)
        if revision.operation=='withdraw':
            if not include_withdrawn:raise ValueError('place_withdrawn')
            view.revision_state='withdrawn';view.place_name='';view.preference=None;view.metadata_={}
        else:
            from agent.place_schemas import RecordPlaceEventArguments
            args=RecordPlaceEventArguments.model_validate(revision.projection)
            for name in ('place_name','kind','preference','occurred_at'):setattr(view,name,getattr(args,name))
            metadata=report_metadata(args,source);view.metadata_={REPORT_KEY:metadata}
            view.updated_at=revision.created_at
    identity_stamp=None
    linked_revision=action_args(db.get(AgentAction,link.agent_action_id))[0].expected_report_revision if link else None
    if link and linked_revision==view.report_revision and view.revision_state=='active':
        identity,aliases,identity_stamp=identity_view(db,row.user_id,link.identity_id)
        view.identity_id=identity.id;view.identity_label=next(a.label for a in aliases if a.is_primary)
    view._effective_source=source
    view._effective_metadata=metadata
    view._place_epoch=digest(dict(report=str(revision.id) if revision else None,
        link=str(link.id) if link else None,identity=identity_stamp,original=digest(original_source.content),
        request=digest(source.content)))
    return view


def reject_superseded_response(db,owner,message_id):
    """A sealed original report reply is not rewritten into a correction receipt."""
    changed=select(PlaceEvent.id).where(PlaceEvent.user_id==owner,PlaceEvent.message_id==message_id,
        (select(Link.id).where(Link.place_event_id==PlaceEvent.id,Link.user_id==owner).exists()) |
        (select(Revision.id).where(Revision.place_event_id==PlaceEvent.id,Revision.user_id==owner).exists()))
    if db.scalar(changed.limit(1)) is not None:raise ValueError('place_report_response_superseded')


@readonly
def validate_recommendation_sources(db,action):
    from agent.place_suggestion import validate_saved
    validate_saved(db,action)
    from agent.chat_recommendation_binding import KEY as REC_KEY,_read_binding,_source_snapshot,digest as source_digest
    if REC_KEY not in (action.metadata_ or {}):return
    envelope=_read_binding(action)
    if not any(source.domain=='place' for source in envelope.evidence):return
    original=request_source(db,action.user_id,action.conversation_id,action.message_id)
    now=datetime.now(timezone.utc)
    for source in envelope.evidence:
        if source.domain!='place':continue
        try:
            current=_source_snapshot(db,source,now,question=original.content)
        except PermissionError:raise ValueError('place_recommendation_source_superseded') from None
        if source.owner_id!=action.user_id or source_digest(current)!=source.snapshot_sha256:
            raise ValueError('place_recommendation_source_superseded')
