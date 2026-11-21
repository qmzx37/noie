"""Daily projection provenance inside existing Memory authority sidecars, not a cache."""
from copy import deepcopy
from datetime import timedelta
from uuid import UUID
from sqlalchemy import case,or_,select
from models import DailyLifeEvent,User
from agent import daily_revision_service as revisions
from agent.daily_write_admission import validate_registration_identity
from memory_privacy import automatic_memory_allowed
from memory_use_policy_service import MemoryUseDenied,digest,purpose_bits
from resource_budget import MAX_EVIDENCE_READ_ITEMS

SCHEMA='daily-derived-v1'


def epoch(db,owner):
    with db.no_autoflush:
        value=db.execute(select(User.id,revisions.epoch_count(User.id)).where(User.id==owner,User.deleted_at.is_(None))).first()
    if value is None:raise MemoryUseDenied('daily_owner_unavailable')
    return value[1]


def empty(owner,count):
    return dict(schema=SCHEMA,user_id=str(owner),revision_count=count,records=[])


def payload(row):
    return dict(created_at=revisions._aware(row.created_at).isoformat(),summary=row.summary,category=row.category,
        basis='user_confirmed_report',independently_verified=False)


def _project(db,data,purpose):
    base,revision,actor=revisions.unpack(data)
    from agent.daily_life_event_service import _readable_record
    if not _readable_record(db,base,base.user_id):raise MemoryUseDenied('daily_projection_unavailable')
    creator=base._creator_action
    if creator.status!='completed' or creator.requires_confirmation or base.message_id is None:
        raise MemoryUseDenied('daily_projection_unverifiable')
    seal=validate_registration_identity(creator)
    if seal is None:raise MemoryUseDenied('daily_projection_unverifiable')
    view=revisions.projection(db,base,revision,actor,for_purpose=purpose)
    proof=getattr(view,'_purpose_sources',None)
    if proof is None:
        proof=[]
        revisions.sources(db,base.user_id,[],new_ids=(base.message_id,),for_purpose=purpose,purpose_grants=proof)
    original=next((g for g in proof if g['message_id']==str(base.message_id)),None)
    if original is None or original['content_sha256']!=seal['source_content_sha256']:
        raise MemoryUseDenied('daily_projection_source_changed')
    if not automatic_memory_allowed(view.summary) or (view.category is not None and not automatic_memory_allowed(view.category)):
        raise MemoryUseDenied('daily_projection_privacy_restricted')
    value=payload(view)
    binding=dict(daily_id=str(view.id),revision_id=str(view.revision_id) if view.revision_id else None,
        sequence=view.revision_sequence,projection_sha256=view.revision_digest,purpose=purpose_bits(purpose),
        view_sha256=digest(value),sources=sorted(proof,key=lambda g:g['message_id']))
    return value,binding


def snapshot(db,owner,as_of,related,purpose,*,reuse_key=None,known_epoch=None):
    """Same bounded three-row/24-hour window, current effective text before LIMIT."""
    from memory_use_policy_service import _usage
    if as_of is None or as_of.utcoffset() is None:raise MemoryUseDenied('daily_reference_time_unknown')
    state=_usage.get()
    key=(str(owner),as_of.isoformat(),purpose_bits(purpose),reuse_key) if reuse_key is not None else None
    if state is not None and state.user_id!=owner:raise MemoryUseDenied('daily_binding_owner_changed')
    if state is not None and key in state.daily_snapshots:
        values,binding=deepcopy(state.daily_snapshots[key])
        if known_epoch is not None and binding['revision_count']!=known_epoch:raise MemoryUseDenied('daily_binding_superseded')
        register(binding);return values,binding
    with db.no_autoflush:
        count=epoch(db,owner) if known_epoch is None else known_epoch
        binding=empty(owner,count)
        stmt=revisions.select_projection();cols=stmt.selected_columns
        effective=case((cols['_r_id'].is_not(None),cols['_r_summary_after']),else_=DailyLifeEvent.summary)
        stmt=stmt.where(DailyLifeEvent.user_id==owner,DailyLifeEvent.created_at<=as_of,
            DailyLifeEvent.created_at>=as_of-timedelta(hours=24),related(effective),
            or_(cols['_r_id'].is_(None),(cols['_r_operation']=='correct')&(cols['_r_created_at']<=as_of)))
        rows=db.execute(stmt.order_by(DailyLifeEvent.created_at.desc(),DailyLifeEvent.id.desc()).limit(3)).mappings().all()
        values=[]
        for data in rows:
            try:value,grant=_project(db,data,purpose)
            except (ValueError,TypeError,KeyError,MemoryUseDenied):continue
            values.append(value);binding['records'].append(grant)
        register(binding)
        if state is not None and key is not None:state.daily_snapshots[key]=deepcopy((values,binding))
        return values,binding


def validate(db,owner,binding,*,known_epoch=None):
    if (not isinstance(binding,dict) or set(binding)!={'schema','user_id','revision_count','records'}
            or binding['schema']!=SCHEMA or binding['user_id']!=str(owner)
            or type(binding['revision_count']) is not int or binding['revision_count']<0
            or not isinstance(binding['records'],list) or len(binding['records'])>MAX_EVIDENCE_READ_ITEMS):
        raise MemoryUseDenied('daily_binding_invalid')
    if binding['revision_count']!=(epoch(db,owner) if known_epoch is None else known_epoch):
        raise MemoryUseDenied('daily_binding_superseded')
    records=binding['records'];ids=[]
    import re
    for r in records:
        if not isinstance(r,dict) or set(r)!={'daily_id','revision_id','sequence','projection_sha256','purpose','view_sha256','sources'}:
            raise MemoryUseDenied('daily_binding_invalid')
        try:ident=UUID(r['daily_id'])
        except (ValueError,TypeError,AttributeError):raise MemoryUseDenied('daily_binding_invalid') from None
        if str(ident)!=r['daily_id'] or type(r['purpose']) is not int or r['purpose'] not in (1,2,3):
            raise MemoryUseDenied('daily_binding_invalid')
        if (type(r['sequence']) is not int or r['sequence']<0 or (r['sequence']==0)!=(r['revision_id'] is None)
                or any(not isinstance(r[k],str) or re.fullmatch('[0-9a-f]{64}',r[k]) is None for k in ('projection_sha256','view_sha256'))
                or not isinstance(r['sources'],list) or not r['sources']):
            raise MemoryUseDenied('daily_binding_invalid')
        ids.append(ident)
    if len(set(zip(ids,(r['purpose'] for r in records))))!=len(ids):raise MemoryUseDenied('daily_binding_invalid')
    if not ids:return
    with db.no_autoflush:
        rows=db.execute(revisions.select_projection().where(DailyLifeEvent.user_id==owner,DailyLifeEvent.id.in_(ids))).mappings().all()
        by_id={r['id']:r for r in rows}
        if set(by_id)!=set(ids):raise MemoryUseDenied('daily_binding_unavailable')
        for ident,prior in zip(ids,records):
            try:_,current=_project(db,by_id[ident],prior['purpose'])
            except (ValueError,TypeError,KeyError):raise MemoryUseDenied('daily_binding_changed') from None
            if current!=prior:raise MemoryUseDenied('daily_binding_changed')


def register(binding):
    from memory_use_policy_service import _usage
    state=_usage.get()
    if state is None:return
    if state.user_id!=UUID(binding['user_id']):raise MemoryUseDenied('daily_binding_owner_changed')
    if state.daily is None:state.daily=deepcopy(binding);return
    if state.daily['revision_count']!=binding['revision_count']:raise MemoryUseDenied('daily_binding_superseded')
    records={(r['daily_id'],r['purpose']):r for r in state.daily['records']}
    for r in binding['records']:
        key=(r['daily_id'],r['purpose'])
        if key in records and records[key]!=r:raise MemoryUseDenied('daily_binding_changed')
        records[key]=deepcopy(r)
    if len(records)>MAX_EVIDENCE_READ_ITEMS:raise MemoryUseDenied('daily_binding_budget')
    state.daily={**state.daily,'records':list(records.values())}


def candidate_predicate(metadata,owner):
    # SQL admits a candidate only; actual projection/source checks remain mandatory.
    from memory_use_policy_service import SIDECAR_KEY
    from sqlalchemy import String,cast,func
    marked=metadata[SIDECAR_KEY]['daily']['schema'].as_string()==SCHEMA
    bound_owner=func.replace(metadata[SIDECAR_KEY]['daily']['user_id'].as_string(),'-','')==func.replace(cast(owner,String),'-','')
    return or_(revisions.unbound_derived_allowed(owner),marked&bound_owner)


def require_metadata(db,owner,metadata,*,known_epoch=None,request_id=None,response_hash=None):
    from memory_use_policy_service import SIDECAR_KEY,validate_sidecar
    authority=metadata.get(SIDECAR_KEY) if isinstance(metadata,dict) else None
    if isinstance(authority,dict) and 'daily' in authority:
        validate_sidecar(db,owner,authority,request_id=request_id,response_hash=response_hash,_daily_epoch=known_epoch)
        return
    if (epoch(db,owner) if known_epoch is None else known_epoch)!=0:
        raise MemoryUseDenied('daily_derived_unbound')
    if authority is not None:
        validate_sidecar(db,owner,authority,request_id=request_id,response_hash=response_hash)


def context_authority(context,identity):
    """A standalone existing context retains its pre-generation proof, never a fresh stamp."""
    from memory_use_policy_service import authority_sidecar,BINDING_SCHEMA
    authority=authority_sidecar(identity)
    bound=context.daily_revision_binding if context is not None else None
    if bound is None:return authority
    if authority is None:
        authority=dict(schema=BINDING_SCHEMA,user_id=str(identity.user_id),request_id=str(identity.request_id),
            response_sha256=None,grants=[],sources=[],legacy_history_sha=None)
    if 'daily' not in authority:authority={**authority,'daily':deepcopy(bound)}
    elif any(r not in authority['daily']['records'] for r in bound['records']) or authority['daily']['revision_count']!=bound['revision_count']:
        raise MemoryUseDenied('daily_context_authority_changed')
    return authority
