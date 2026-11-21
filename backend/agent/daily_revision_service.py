"""Daily-specific immutable revision chain; no inference, model or automatic restoration."""
from datetime import datetime,timezone,timedelta
from uuid import UUID
from sqlalchemy import select,inspect,or_,func
from sqlalchemy.orm import aliased
from models import AgentAction,DailyLifeEvent,DailyLifeEventRevision as Revision,Message,Conversation,Memory,MemoryEvidence
from auth_context import AuthPrincipal
from memory_use_policy_service import digest,source_view,purpose_bits,MemoryUseDenied
from resource_budget import MAX_EVIDENCE_READ_ITEMS
from agent.daily_revision_schemas import TOOL,KEY,DailyRevisionArguments
from agent.daily_write_admission import _columns,_admissible,needs_confirmation,CONFIRMATION_MAX_AGE,_aware

class DailyRevisionError(ValueError):pass

def clean(db):
    if db.new or db.dirty or db.deleted:raise DailyRevisionError('daily_revision_clean_session_required')

def require_principal(principal,owner):
    if not isinstance(principal,AuthPrincipal) or principal.user_id!=owner:
        raise DailyRevisionError('daily_revision_principal_required')

def unchanged_daily(model=DailyLifeEvent):
    return ~select(Revision.id).where(Revision.daily_life_event_id==model.id,Revision.user_id==model.user_id).correlate(model).exists()

def public_action_predicate():
    changed=select(Revision.id).join(DailyLifeEvent,DailyLifeEvent.id==Revision.daily_life_event_id).where(
        DailyLifeEvent.agent_action_id==AgentAction.id,Revision.user_id==AgentAction.user_id).correlate(AgentAction).exists()
    return or_(AgentAction.tool_name.is_(None),(AgentAction.tool_name!=TOOL) & or_(AgentAction.tool_name!='record_daily_trace',~changed))

def epoch_count(owner):
    return select(func.count(Revision.id)).where(Revision.user_id==owner).scalar_subquery()

def unbound_derived_allowed(owner):
    # Legacy derived outputs carry no Daily revision provenance. Never re-label them as fresh.
    return ~select(Revision.id).where(Revision.user_id==owner).exists()

def unchanged_source(owner,message_id):
    actor=aliased(AgentAction)
    from agent.daily_revision_input import SOURCE
    private_message=aliased(Message);private_conversation=aliased(Conversation)
    private=select(private_message.id).join(private_conversation,private_conversation.id==private_message.conversation_id).where(
        private_message.id==message_id,private_message.user_id==owner,or_(private_message.metadata_[SOURCE].as_string().is_not(None),
            private_conversation.metadata_[SOURCE].as_string().is_not(None))).correlate_except(private_message,private_conversation).exists()
    return ~private & ~select(Revision.id).join(DailyLifeEvent,DailyLifeEvent.id==Revision.daily_life_event_id).join(
        actor,(actor.id==Revision.agent_action_id)&(actor.user_id==Revision.user_id)).where(
        Revision.user_id==owner,DailyLifeEvent.user_id==owner,or_(DailyLifeEvent.message_id==message_id,
            actor.message_id==message_id)).correlate(Memory,MemoryEvidence,Message).exists()

def unchanged_memory():
    affected=select(MemoryEvidence.id).where(MemoryEvidence.memory_id==Memory.id,
        ~unchanged_source(Memory.user_id,MemoryEvidence.message_id)).correlate(Memory).exists()
    return ~affected

def sources(db,owner,expected,*,new_ids=(),strict=False,fact_ids=(),for_purpose=None,purpose_grants=None,action_source=None,private_authority=None):
    # Fresh column mappings never flush or overwrite caller-owned ORM edits.
    import re
    if not isinstance(expected,list) or any(not isinstance(g,dict) or set(g)!={'message_id','content_sha256','view_sha256','purpose','policy_sha256'}
            or g.get('purpose')!=2 or any(not isinstance(g.get(k),str) or re.fullmatch('[0-9a-f]{64}',g[k]) is None for k in ('content_sha256','view_sha256','policy_sha256')) for g in expected):
        raise DailyRevisionError('daily_source_binding_invalid')
    wanted={UUID(g['message_id']):g for g in expected}
    for ident in new_ids:
        if ident is not None:wanted.setdefault(ident,None)
    if not wanted:return []
    if len(wanted)>MAX_EVIDENCE_READ_ITEMS:raise DailyRevisionError('daily_source_budget')
    with db.no_autoflush:
        query=_columns(Message).join(Conversation,Conversation.id==Message.conversation_id).where(
            Message.id.in_(wanted),Message.user_id==owner,Message.role=='user',Conversation.user_id==owner,
            Conversation.deleted_at.is_(None))
        if strict:query=query.with_for_update(read=True,of=Message)
        rows=db.execute(query).mappings().all()
        if len(rows)!=len(wanted):raise DailyRevisionError('daily_source_unavailable')
        bits=purpose_bits(for_purpose) if for_purpose is not None else 2
        policy=db.execute(_columns(Memory).add_columns(MemoryEvidence.message_id.label('_source_id')).join(
            MemoryEvidence,MemoryEvidence.memory_id==Memory.id).where(MemoryEvidence.message_id.in_(wanted),
            Memory.user_id==owner,Memory.effective_use_deny_mask.op('&')(bits|2)!=0)
            .limit(MAX_EVIDENCE_READ_ITEMS+1)).mappings().all()
        if len(policy)>MAX_EVIDENCE_READ_ITEMS:raise DailyRevisionError('daily_source_budget')
        grants=[]
        for raw in rows:
            msg=Message(**dict(raw));p=[Memory(**{k:v for k,v in r.items() if k!='_source_id'}) for r in policy if r['_source_id']==msg.id]
            from agent.daily_revision_input import SOURCE,KEY as INPUT_KEY
            marker=msg.metadata_.get(SOURCE)
            if marker is not None and for_purpose is not None and for_purpose!='PERSONALIZATION_MAINTENANCE':
                raise DailyRevisionError('daily_input_source_private')
            if msg.id in fact_ids and marker is not None and marker!=private_authority:
                raise DailyRevisionError('daily_input_source_reuse_denied')
            if action_source is not None and msg.id==action_source.message_id and (marker is not None or INPUT_KEY in action_source.metadata_):
                if INPUT_KEY not in action_source.metadata_ or marker!=dict(action_id=str(action_source.action_id),
                        daily_id=str(action_source.arguments['daily_life_event_id']),user_id=str(owner)):
                    raise DailyRevisionError('daily_input_source_binding_invalid')
            if msg.id in fact_ids:_admissible(msg.content,sensitive_approved=True)
            try:view,grant=source_view(db,owner,msg,'PERSONALIZATION_MAINTENANCE',track=False,
                _rows=[r for r in p if r.effective_use_deny_mask & 2])
            except MemoryUseDenied:raise DailyRevisionError('daily_source_restricted') from None
            old=wanted[msg.id]
            if view!=msg.content or (old is not None and (old['content_sha256']!=grant['content_sha256']
                    or (strict and old['policy_sha256']!=grant['policy_sha256']))):
                raise DailyRevisionError('daily_source_changed_or_restricted')
            if for_purpose is not None:
                # Only an already validated projection may bypass raw-source supersession.
                try:allowed,proof=source_view(db,owner,msg,for_purpose,track=False,
                    _rows=[r for r in p if r.effective_use_deny_mask & bits],_daily_checked=True)
                except MemoryUseDenied:raise DailyRevisionError('daily_source_restricted') from None
                if allowed!=msg.content:raise DailyRevisionError('daily_source_restricted')
                if purpose_grants is not None:purpose_grants.append(proof)
            grants.append(grant)
        return sorted(grants,key=lambda g:g['message_id'])

def select_projection():
    latest=aliased(Revision);actor=aliased(AgentAction)
    head=select(Revision.id).where(Revision.daily_life_event_id==DailyLifeEvent.id,Revision.user_id==DailyLifeEvent.user_id).order_by(
        Revision.sequence.desc()).limit(1).correlate(DailyLifeEvent).scalar_subquery()
    return select(*(getattr(DailyLifeEvent,c.key).label(c.key) for c in inspect(DailyLifeEvent).column_attrs),
        *(getattr(latest,c.key).label('_r_'+c.key) for c in inspect(Revision).column_attrs),
        *(getattr(actor,c.key).label('_a_'+c.key) for c in inspect(AgentAction).column_attrs)).select_from(DailyLifeEvent).outerjoin(
        latest,latest.id==head).outerjoin(actor,(actor.id==latest.agent_action_id)&(actor.user_id==latest.user_id))

def unpack(row):
    row=dict(row);r={k[3:]:v for k,v in row.items() if k.startswith('_r_')};a={k[3:]:v for k,v in row.items() if k.startswith('_a_')}
    base=DailyLifeEvent(**{k:v for k,v in row.items() if not k.startswith(('_r_','_a_'))})
    return base,Revision(**r) if r.get('id') else None,AgentAction(**a) if a.get('id') else None

def action_binding(action,*,fresh=False):
    if (action.tool_name,action.action_type,action.intent,action.mode,action.requires_confirmation)!=(TOOL,'daily_life',TOOL,'execute',True):
        raise DailyRevisionError('daily_revision_identity_invalid')
    args=DailyRevisionArguments.model_validate(action.arguments)
    meta=action.metadata_.get(KEY) if isinstance(action.metadata_,dict) else None
    if not isinstance(meta,dict) or set(meta)!={'schema','user_id','arguments_sha256','sources','expected_sequence'} or (
        meta['schema']!='daily-revision-v1' or meta['user_id']!=str(action.user_id)
        or meta['arguments_sha256']!=digest(args.model_dump(mode='json')) or not isinstance(meta['sources'],list)
        or type(meta['expected_sequence']) is not int or meta['expected_sequence']<0):
        raise DailyRevisionError('daily_revision_binding_invalid')
    if fresh and (action.created_at is None or not timedelta(0)<=datetime.now(timezone.utc)-_aware(action.created_at)<=CONFIRMATION_MAX_AGE):
        raise DailyRevisionError('daily_revision_review_expired')
    if action.confirmation_status=='confirmed' and (action.confirmed_at is None or action.created_at is None
            or not _aware(action.created_at)<=_aware(action.confirmed_at)<=datetime.now(timezone.utc)):
        raise DailyRevisionError('daily_revision_confirmation_invalid')
    from agent.daily_revision_input import validate
    typed=validate(action,args,meta)
    if args.operation=='correct' and action.message_id is None and typed is None and any(needs_confirmation(t) for t in (args.summary,args.category or '')):
        raise DailyRevisionError('daily_sensitive_source_required')
    return args,meta

def validate_row(row,action):
    if action is None:raise DailyRevisionError('daily_revision_actor_missing')
    args,meta=action_binding(action)
    if (action.confirmation_status!='confirmed' or action.confirmed_at is None or action.status not in ('processing','failed','completed')
            or row.sequence!=meta['expected_sequence']+1
            or (row.user_id,row.daily_life_event_id,row.operation,row.previous_revision_id,row.expected_projection_sha256,row.summary_after,row.category_after)!=
            (action.user_id,args.daily_life_event_id,args.operation,args.expected_revision_id,args.expected_digest,args.summary,args.category)):
        raise DailyRevisionError('daily_revision_record_changed')
    return meta

def projection(db,base,row,actor,*,include_withdrawn=False,for_purpose=None):
    original=dict(summary=base.summary,category=base.category)
    if row:
        meta=validate_row(row,actor)
        if row.operation=='withdraw' and not include_withdrawn:raise DailyRevisionError('daily_withdrawn')
        required={str(x) for x in (base.message_id,actor.message_id) if x is not None}
        if not required.issubset({g.get('message_id') for g in meta['sources'] if isinstance(g,dict)}):
            raise DailyRevisionError('daily_source_binding_missing')
        base._purpose_sources=[]
        base._revision_sources=sources(db,base.user_id,meta['sources'],for_purpose=for_purpose,purpose_grants=base._purpose_sources,action_source=actor)
        if row.operation=='correct':base.summary=row.summary_after;base.category=row.category_after
    base.revision_id=row.id if row else None;base.revision_sequence=row.sequence if row else 0
    base.revision_state='withdrawn' if row and row.operation=='withdraw' else 'active'
    base.revision_digest=digest(dict(schema='daily-projection-v1',id=base.id,owner=base.user_id,
        creator=base.agent_action_id,conversation=base.conversation_id,message=base.message_id,
        original=original,summary=base.summary,category=base.category,revision=base.revision_id,sequence=base.revision_sequence))
    return base

def target(db,owner,ident,*,lock=False,include_withdrawn=False):
    if lock and db.scalar(select(DailyLifeEvent.id).where(DailyLifeEvent.id==ident,DailyLifeEvent.user_id==owner).with_for_update()) is None:
        raise DailyRevisionError('daily_target_unavailable')
    data=db.execute(select_projection().where(DailyLifeEvent.id==ident,DailyLifeEvent.user_id==owner)).mappings().one_or_none()
    if data is None:raise DailyRevisionError('daily_target_unavailable')
    base,row,actor=unpack(data)
    from agent.daily_life_event_service import _readable_record
    if not _readable_record(db,base,owner):raise DailyRevisionError('daily_target_unavailable')
    view=projection(db,base,row,actor,include_withdrawn=include_withdrawn)
    grants=view._revision_sources if row else sources(db,owner,[],new_ids=(view.message_id,))
    return view,grants

def bind_values(db,values,principal,*,input_text=None):
    require_principal(principal,values['user_id']);clean(db)
    if (values['action_type'],values['intent'],values['mode'],values['requires_confirmation'],values['status'])!=('daily_life',TOOL,'execute',True,'pending_confirmation'):
        raise DailyRevisionError('daily_revision_preparation_required')
    args=DailyRevisionArguments.model_validate(values['arguments'])
    existing=db.execute(_columns(AgentAction).where(AgentAction.action_id==values['action_id'])).mappings().first()
    if existing is not None:
        existing=AgentAction(**dict(existing));old,_=action_binding(existing)
        from agent.daily_revision_input import bind
        bind(values,args,input_text,existing)
        if existing.user_id!=values['user_id'] or old!=args or any(getattr(existing,k)!=values[k] for k in ('tool_name','intent','mode','confidence','execution_order','conversation_id','message_id','idempotency_key')):
            raise DailyRevisionError('daily_revision_request_changed')
        values['metadata'][KEY]=existing.metadata_[KEY]
        if existing.status=='pending_confirmation':
            old_args,meta=action_binding(existing,fresh=True)
            view,_=target(db,existing.user_id,old_args.daily_life_event_id)
            if view.revision_id!=old_args.expected_revision_id or view.revision_digest!=old_args.expected_digest:
                raise DailyRevisionError('daily_revision_stale')
            sources(db,existing.user_id,meta['sources'],strict=True)
        return
    view,grants=target(db,values['user_id'],args.daily_life_event_id)
    if view.revision_id!=args.expected_revision_id or view.revision_digest!=args.expected_digest:
        raise DailyRevisionError('daily_revision_stale')
    if args.operation=='correct':
        _admissible(args.summary,sensitive_approved=True)
        if args.category is not None:_admissible(args.category,sensitive_approved=True)
        from agent.daily_revision_input import bind
        inline=bind(values,args,input_text)
        if any(needs_confirmation(text) for text in (args.summary,args.category or '')) and values['message_id'] is None and not inline:
            raise DailyRevisionError('daily_sensitive_source_required')
    elif input_text is not None:raise DailyRevisionError('daily_input_correction_only')
    grants=sources(db,values['user_id'],grants,new_ids=(values['message_id'],),
        fact_ids=(values['message_id'],) if args.operation=='correct' else ())
    values['metadata'][KEY]=dict(schema='daily-revision-v1',user_id=str(values['user_id']),
        arguments_sha256=digest(args.model_dump(mode='json')),sources=grants,expected_sequence=view.revision_sequence)
    return dict(operation=args.operation,daily_life_event_id=str(args.daily_life_event_id),
        expected_revision_id=str(view.revision_id) if view.revision_id else None,summary=args.summary,category=args.category)

def preview(action):
    args,meta=action_binding(action)
    from agent.daily_revision_input import KEY as INPUT_KEY
    signed=dict(binding=meta,confirmation_id=action.confirmation_id,created_at=_aware(action.created_at).isoformat())
    if INPUT_KEY in action.metadata_:signed['user_input']=action.metadata_[INPUT_KEY]
    return dict(operation=args.operation,daily_life_event_id=str(args.daily_life_event_id),summary=args.summary,category=args.category,
        expires_at=(_aware(action.created_at)+CONFIRMATION_MAX_AGE).isoformat(),
        preview_digest=digest(signed),**({'user_input_source':True} if INPUT_KEY in action.metadata_ else {}))

def confirm(db,action,principal,provided):
    require_principal(principal,action.user_id);args,meta=action_binding(action,fresh=True)
    import hmac
    if provided is None or not hmac.compare_digest(provided,preview(action)['preview_digest']):raise DailyRevisionError('daily_review_changed')
    view,_=target(db,action.user_id,args.daily_life_event_id)
    if view.revision_id!=args.expected_revision_id or view.revision_digest!=args.expected_digest:raise DailyRevisionError('daily_revision_stale')
    sources(db,action.user_id,meta['sources'],strict=True,action_source=action)
    from agent.daily_revision_input import validate,materialize
    materialize(db,action,args,meta,validate(action,args,meta))

def receipt(db,action):
    args,_=action_binding(action)
    row=db.scalar(select(Revision).where(Revision.agent_action_id==action.id,Revision.user_id==action.user_id))
    if row is None:raise DailyRevisionError('daily_revision_receipt_missing')
    validate_row(row,action)
    expected=dict(outcome='daily_revision_recorded',data=dict(revision_id=str(row.id),sequence=row.sequence))
    if action.status=='completed' and action.result!=expected:raise DailyRevisionError('daily_revision_receipt_changed')
    return row
