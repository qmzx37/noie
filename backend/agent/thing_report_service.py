"""Typed report source verification, append-only current projection, and approval admission."""
from uuid import UUID
from types import SimpleNamespace
from sqlalchemy import select,or_
from models import AgentAction,Message,ObjectIdentity,ObjectAlias,ChatRequestRecord
from models.thing_report import ThingReport as Report,ThingReportRevision as Revision
from agent.thing_report_schemas import RECORD,REVISE,TOOLS,RecordReport,ReviseReport,ReportPayload
from agent.thing_transition_schemas import digest
from agent.thing_correction_service import request_message


def identity(db,owner,ident,revision=None):
    from agent.thing_management_service import validated_thing_target
    value,author,primary=validated_thing_target(db,owner,ident)
    request_message(db,owner,author.conversation_id,author.message_id)
    if revision is not None and value['revision']!=revision:raise ValueError('thing_identity_revision_changed')
    return dict(id=str(ident),revision=value['revision'],origin=author.metadata_['object_identity_source_binding'],alias=primary['label'])


def source(db,owner,convo,mid):return request_message(db,owner,convo,mid)


def payload_source(db,owner,convo,mid,args,*,fresh=False,messages=None,aliases=None):
    from agent.thing_report_parser import verify
    message=messages[mid] if messages is not None else source(db,owner,convo,mid)
    if message.conversation_id!=convo or message.role!='user':raise ValueError('thing_report_source_context_changed')
    verify(message.content,args.payload)
    start,end=args.target_span.start,args.target_span.end
    name=message.content[start:end]
    if end>len(message.content) or not name.strip():raise ValueError('thing_target_span_invalid')
    if any(name not in message.content[f.span.start:f.span.end] for f in args.payload.facts):raise ValueError('thing_clause_target_unconfirmed')
    # Unknown actors before the target are not silently treated as the speaker.
    import re
    for fact in args.payload.facts:
        clause=message.content[fact.span.start:fact.span.end];prefix=clause[:clause.index(name)].strip()
        actor_prefix=r'(?:(?:어제|오늘|지금|현재|요즘|예전|과거|그때)(?:은|는)?\s*)*(?:(?:나는|내가|저는|제가|내)\s*)?(?:(?:목적은|용도는)[^,;]+,\s*)?'
        if fact.subject=='self' and not re.fullmatch(actor_prefix,prefix):raise ValueError('thing_report_speaker_unconfirmed')
    alias_rows=aliases if aliases is not None else list(db.execute(select(ObjectAlias.identity_id,ObjectAlias.label).where(ObjectAlias.user_id==owner,ObjectAlias.status=='active',ObjectAlias.deleted_at.is_(None)).limit(101)))
    if len(alias_rows)>100:raise ValueError('thing_alias_budget')
    matches=[ident for ident,label in alias_rows if label==name]
    if args.identity_id not in matches:raise ValueError('thing_target_not_alias')
    selection=None
    if args.selection_ref:
        prior=db.get(ChatRequestRecord,args.selection_ref)
        if prior is None or prior.conversation_id!=convo or prior.status!='completed':raise ValueError('thing_selection_unavailable')
        original=source(db,owner,convo,prior.user_message_id)
        material=(original.metadata_ or {}).get('object_dialogue_v1',{})
        selected=material.get('state',{}).get('things',[])
        assistant=db.get(Message,prior.assistant_message_id)
        if (len(selected)!=1 or selected[0]['id']!=str(args.identity_id) or assistant is None
                or assistant.content!=prior.response.get('reply') or digest(original.content)!=material.get('input')
                or digest(assistant.content)!=material.get('reply')
                or prior.response.get('object_dialogue_digest')!=digest(dict(state=material.get('state'),parent=material.get('parent')))):
            raise ValueError('thing_selection_changed')
        selection=digest(material)
        if fresh:
            from agent.object_dialogue import previous
            from auth_context import AuthPrincipal
            previous(db,AuthPrincipal(owner),SimpleNamespace(conversation_id=convo),args.selection_ref)
    elif (fresh and len(matches)!=1) or any(f.subject!='self' for f in args.payload.facts):raise ValueError('thing_target_requires_selection')
    # Other named Things in the same report cannot silently become this target.
    other=[label for ident,label in alias_rows if ident!=args.identity_id and label!=name]
    if len(other)>100 or (fresh and any(label in message.content for label in other)):raise ValueError('thing_multiple_targets')
    return dict(message=str(mid),content=digest(message.content),reported_at=utc_time(message.created_at),selection=selection)


def _receipt(row,root,revision):
    return dict(report_id=str(root),revision=revision,record_id=str(row.id),recorded_at=utc_time(row.created_at),stored=True)


def utc_time(value):
    from datetime import timezone
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()


def reports(db,owner,*,report_id=None,identity_id=None,purpose=None,allow_pending=False,_identity_proofs=None):
    """Bounded bulk read. Action/Message/revision lookup is not per-report N+1."""
    query=select(Report).where(Report.user_id==owner)
    if report_id:query=query.where(Report.id==report_id)
    if identity_id:
        query=query.where(or_(Report.identity_id==identity_id,Report.id.in_(select(Revision.report_id).where(Revision.user_id==owner,Revision.identity_id==identity_id))))
    roots=list(db.scalars(query.order_by(Report.created_at,Report.id).limit(101)))
    if len(roots)>100:raise ValueError('thing_report_budget')
    if not roots:return []
    revisions=list(db.scalars(select(Revision).where(Revision.user_id==owner,Revision.report_id.in_([r.id for r in roots]))
        .order_by(Revision.revision,Revision.id).limit(501)))
    if len(revisions)>500:raise ValueError('thing_revision_budget')
    records=[*roots,*revisions];ids={r.agent_action_id for r in records}
    actions={r.id:r for r in db.scalars(select(AgentAction).where(AgentAction.user_id==owner,AgentAction.id.in_(ids)))}
    mids={a.message_id for a in actions.values()}|{r.payload_message_id for r in revisions}
    from models import Conversation,User
    messages={r.id:r for r in db.scalars(select(Message).join(Conversation,Conversation.id==Message.conversation_id).join(User,User.id==Conversation.user_id).where(
        Message.user_id==owner,Message.role=='user',Message.id.in_(mids),Conversation.user_id==owner,Conversation.deleted_at.is_(None),User.deleted_at.is_(None)))}
    if set(messages)!=mids:raise ValueError('thing_report_source_owner_changed')
    alias_rows=list(db.execute(select(ObjectAlias.identity_id,ObjectAlias.label).where(ObjectAlias.user_id==owner,ObjectAlias.status=='active',ObjectAlias.deleted_at.is_(None)).limit(101)))
    from memory_use_policy_service import source_views,MemoryUseDenied
    try:
        views=source_views(db,owner,list(messages.values()),purpose)
        # source_views returns the same view/grant pairs as source_view, keyed by UUID.
        for m in messages.values():
            value=views[m.id][0]
            if value!=m.content:raise ValueError('thing_report_use_denied')
    except MemoryUseDenied:raise ValueError('thing_report_use_denied') from None
    # Optional output collector belongs to this read only, never an input cache.
    proof_cache={};results=[]
    def proof(ident):
        if ident not in proof_cache:proof_cache[ident]=identity(db,owner,ident)
        return proof_cache[ident]
    for root in roots:
        a=actions.get(root.agent_action_id)
        if a is None:raise ValueError('thing_report_author_missing')
        args=RecordReport.model_validate(a.arguments)
        expected=record_material(db,a.user_id,a.conversation_id,a.message_id,args,fresh=False,identity_proof=proof(root.identity_id),messages=messages,aliases=alias_rows)
        check_author(db,a,RECORD,root,root.id,1,expected,allow_pending)
        if root.identity_id!=args.identity_id or root.message_id!=a.message_id or root.payload!=args.payload.model_dump(mode='json'):raise ValueError('thing_report_changed')
        payload=ReportPayload.model_validate(root.payload);mid=a.message_id;ident=root.identity_id;rev=1;parent=None;withdrawn=False
        history=[]
        for item in [r for r in revisions if r.report_id==root.id]:
            author=actions.get(item.agent_action_id)
            if author is None:raise ValueError('thing_revision_author_missing')
            arg=ReviseReport.model_validate(author.arguments)
            previous_view=make_view(db,root.id,ident,payload,messages[mid],rev,withdrawn,history,root.created_at)
            if (arg.report_id!=root.id or arg.identity_id!=ident or arg.expected_revision!=rev or arg.expected_digest!=previous_view['digest']
                    or item.revision!=rev+1 or item.previous_revision!=rev or item.previous_id!=parent or withdrawn):raise ValueError('thing_revision_chain_changed')
            if arg.operation=='correct':
                payload_source(db,owner,author.conversation_id,author.message_id,arg.replacement,messages=messages,aliases=alias_rows)
                payload=arg.replacement.payload;mid=author.message_id
            elif arg.operation=='withdraw':withdrawn=True
            else:
                if arg.target_identity_id==ident:raise ValueError('thing_rebind_same_identity')
                ident=arg.target_identity_id
            proof(ident)
            request=messages[author.message_id]
            if request.conversation_id!=author.conversation_id:raise ValueError('thing_revision_conversation_changed')
            material=dict(arguments=author.arguments,request=digest(request.content),before=previous_view['digest'])
            expected=digest(material)
            check_author(db,author,REVISE,item,root.id,item.revision,expected,allow_pending)
            if (item.identity_id!=ident or item.operation!=arg.operation or item.payload_message_id!=mid
                    or item.payload!=(None if withdrawn else payload.model_dump(mode='json'))):raise ValueError('thing_revision_projection_changed')
            history.append(str(item.id));rev=item.revision;parent=item.id
        result=make_view(db,root.id,ident,payload,messages[mid],rev,withdrawn,history,root.created_at)
        result['identity_name']=proof(ident)['alias']
        if identity_id is None or ident==identity_id:results.append(result)
    if _identity_proofs is not None:_identity_proofs.update(proof_cache)
    return results


def make_view(db,rid,ident,payload,message,revision,withdrawn,history,recorded_at):
    from agent.thing_report_parser import verify
    verify(message.content,payload)
    facts=[]
    for f in payload.facts:
        data=f.model_dump(mode='json');data['quote']=message.content[f.span.start:f.span.end]
        data['reason_text']=message.content[f.reason.start:f.reason.end] if f.reason else None
        data['purpose_text']=message.content[f.purpose.start:f.purpose.end] if f.purpose else None
        facts.append(data)
    view=dict(id=str(rid),identity_id=str(ident),revision=revision,withdrawn=withdrawn,facts=[] if withdrawn else facts,
        message_id=str(message.id),reported_at=utc_time(message.created_at),recorded_at=utc_time(recorded_at),history=list(history),source_hash=digest(message.content))
    return {**view,'digest':digest(view)}


def check_author(db,a,tool,row,root,revision,binding,pending):
    if (a.tool_name!=tool or a.intent!=tool or a.action_type!='object' or a.metadata_.get('thing_report_binding')!=binding
            or row.source_digest!=binding or a.metadata_.get('thing_report_receipt')!=_receipt(row,root,revision)
            or a.status not in ({'completed','processing','failed'} if pending else {'completed'})):
        raise ValueError('thing_report_receipt_invalid')
    if tool==REVISE:
        from agent.object_dialogue import validate_approval
        validate_approval(db,a)
        if a.mode!='execute' or not a.requires_confirmation or a.confirmation_status!='confirmed' or a.confirmed_at is None:raise ValueError('thing_revision_approval_missing')
    elif a.mode!='record' or a.requires_confirmation:raise ValueError('thing_record_authority_invalid')
    if a.status=='completed' and a.result.get('data')!=_receipt(row,root,revision):raise ValueError('thing_report_result_changed')


def current(db,owner,rid,**opts):
    values=reports(db,owner,report_id=rid,**opts)
    if len(values)!=1:raise ValueError('thing_report_unavailable')
    return values[0]


def record_material(db,owner,convo,mid,args,*,fresh=False,identity_proof=None,messages=None,aliases=None):
    proof=identity_proof or identity(db,owner,args.identity_id,args.identity_revision)
    # Identity revision is a capture fence, not rewritten by later report-only changes.
    source_data=payload_source(db,owner,convo,mid,args,fresh=fresh,messages=messages,aliases=aliases)
    return digest(dict(arguments=args.model_dump(mode='json'),source=source_data,identity_origin=proof['origin']))


def material(db,a,*,fresh=False):
    if a.tool_name==RECORD:return record_material(db,a.user_id,a.conversation_id,a.message_id,RecordReport.model_validate(a.arguments),fresh=fresh)
    args=ReviseReport.model_validate(a.arguments);view=current(db,a.user_id,args.report_id)
    if view['withdrawn'] or view['identity_id']!=str(args.identity_id) or view['revision']!=args.expected_revision or view['digest']!=args.expected_digest:
        raise ValueError('thing_report_revision_stale')
    if args.operation=='correct':record_material(db,a.user_id,a.conversation_id,a.message_id,args.replacement,fresh=fresh)
    if args.operation=='rebind':identity(db,a.user_id,args.target_identity_id,args.target_identity_revision)
    return digest(dict(arguments=a.arguments,request=digest(source(db,a.user_id,a.conversation_id,a.message_id).content),before=view['digest']))


def validate(db,a,*,confirm=False):
    if (a.tool_name not in TOOLS or a.intent!=a.tool_name or a.action_type!='object'
            or a.mode!=('record' if a.tool_name==RECORD else 'execute') or a.requires_confirmation!=(a.tool_name==REVISE)):
        raise ValueError('thing_report_action_shape')
    from agent.action_ownership import owned_action_context
    if db.scalar(select(AgentAction.id).where(AgentAction.id==a.id,AgentAction.user_id==a.user_id,owned_action_context())) is None:raise ValueError('thing_report_owner_invalid')
    committed=db.scalar(select(Report.id).where(Report.agent_action_id==a.id)) if a.tool_name==RECORD else db.scalar(select(Revision.report_id).where(Revision.agent_action_id==a.id))
    if committed:
        current(db,a.user_id,committed,allow_pending=a.status!='completed');return
    if a.tool_name==REVISE:
        from datetime import datetime,timedelta,timezone
        created=a.created_at.replace(tzinfo=timezone.utc) if a.created_at.tzinfo is None else a.created_at
        if not timedelta(0)<=datetime.now(timezone.utc)-created<=timedelta(minutes=15):raise ValueError('thing_report_review_expired')
    if a.tool_name==REVISE and not confirm:
        from agent.object_dialogue import validate_approval
        validate_approval(db,a)
        if a.confirmation_status!='confirmed' or a.confirmed_at is None:raise ValueError('thing_report_not_approved')
    if material(db,a,fresh=True)!=a.metadata_.get('thing_report_binding'):raise ValueError('thing_report_binding_changed')


def bind(db,data,plan,values):
    from agent.tool_gateway import create_tool_plan
    from agent.tool_schemas import GatewayAction,ToolPlanRequest
    checked=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=plan.action_id,type=plan.action_type,intent=plan.intent,
        mode=plan.mode,reason='Source bound Thing report',confidence=plan.confidence,requires_confirmation=plan.requires_confirmation,
        execution_order=plan.execution_order,arguments=plan.arguments)])).plans[0]
    if (checked.status,checked.idempotency_key,checked.requires_confirmation,checked.tool_name)!=(plan.status,plan.idempotency_key,plan.requires_confirmation,plan.tool_name):raise ValueError('thing_report_plan_invalid')
    row=SimpleNamespace(**values,metadata_=values['metadata'])
    previous=db.scalar(select(AgentAction).where(AgentAction.action_id==values['action_id']))
    if previous:
        if any(getattr(previous,k)!=values[k] for k in ('arguments','user_id','message_id','conversation_id','tool_name')):raise ValueError('thing_report_request_reused')
        validate(db,previous,confirm=previous.status=='pending_confirmation');stamp=previous.metadata_['thing_report_binding']
    else:
        if plan.tool_name==RECORD and db.scalar(select(Report.id).where(Report.user_id==data.user_id,Report.identity_id==plan.arguments.identity_id,Report.message_id==data.message_id)):
            raise ValueError('thing_report_source_already_recorded')
        stamp=material(db,row,fresh=True)
    values['metadata']['thing_report_binding']=stamp


def temporal_state(values):
    """Only explicit current self reports compete; event history is not a legal state."""
    candidates={}
    for row in values:
        if row['withdrawn']:continue
        for f in row['facts']:
            if f['subject']=='self' and f['basis']=='direct' and f['temporal']=='current':
                candidates.setdefault(f['facet'],[]).append((row['recorded_at'],f['value']))
    result={}
    for facet,items in candidates.items():
        newest=max(at for at,_ in items);current={value for at,value in items if at==newest}
        result[facet]=next(iter(current)) if len(current)==1 else None
    for invalidates,event in [('ownership','disposition'),('condition','repair')]:
        newer=[r['recorded_at'] for r in values for f in r['facts'] if not r['withdrawn'] and f['subject']=='self' and f['basis']=='direct' and f['facet']==event]
        if invalidates in candidates and newer and max(newer)>max(at for at,_ in candidates[invalidates]):result[invalidates]=None
    return result


def current_use_unavailable(values, current):
    """Existing replacement-advice exclusion, shared without inferring ownership from use."""
    facts=[(r,f) for r in values for f in r['facts'] if not r['withdrawn'] and f['subject']=='self' and f['basis']=='direct']
    disposed=[r['recorded_at'] for r,f in facts if f['facet']=='disposition']
    current_use=[r['recorded_at'] for r,f in facts if f['temporal']=='current' and f['facet'] in {'usage','ownership'}]
    return bool(current.get('ownership')=='not_owns' or (disposed and (not current_use or max(disposed)>max(current_use))))
