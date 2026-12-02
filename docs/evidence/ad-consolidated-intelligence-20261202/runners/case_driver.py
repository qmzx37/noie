"""Executed inside the existing harness with its patches and actual FastAPI app."""
import threading
from reservation_pool import PoolStopped
FROZEN=json.loads((H/'CASES_FROZEN.json').read_text(encoding='utf8'))
PHASE=sys.argv[1] if len(sys.argv)>1 else 'core'
OUT['phase']=PHASE
OUT['freeze_sha256']=hashlib.sha256((H/'CASES_FROZEN.json').read_bytes()).hexdigest()
SOURCE_SNAPSHOTS=[]
ACTIVE=[]
original_save=save
def save():
    OUT['budget']=boundary.summary()
    (H/('RESULTS_'+PHASE+'.json')).write_text(json.dumps(OUT,ensure_ascii=False,indent=2,default=str),encoding='utf8')

def access():
    if not ACTIVE or not principal or principal.user_id!=ACTIVE[0]:
        raise boundary.VerificationStopped('synthetic_principal_mismatch')
    with factory() as db:
        user=db.get(User,ACTIVE[0]);conv=db.get(Conversation,ACTIVE[1])
        if (not user or not conv or user.deleted_at is not None or conv.deleted_at is not None
            or not user.metadata_.get('synthetic') or conv.user_id!=user.id):
            raise boundary.VerificationStopped('synthetic_source_owner_or_status_invalid')
        for mid,digest in SOURCE_SNAPSHOTS:
            m=db.get(Message,mid)
            if (not m or m.user_id!=user.id or m.conversation_id!=conv.id or m.role!='user'
                or hashlib.sha256(m.content.encode()).hexdigest()!=digest):
                raise boundary.VerificationStopped('synthetic_source_changed_or_restricted')
boundary.revalidate=access

from models import BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Activity
from models.thing_report import ThingReport,ThingReportRevision
from models.place_memory import PlaceEventIdentityLink,PlaceReportRevision
old_state=state
def state(uid,cid):
    value=old_state(uid,cid)
    with factory() as db:
        for cls in (BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Activity,ThingReport,ThingReportRevision,PlaceEventIdentityLink,PlaceReportRevision):
            value['counts'][cls.__name__]=db.scalar(select(func.count()).select_from(cls).where(cls.user_id==uid))
        value['domain_rows']={cls.__name__:[{col.name:str(getattr(row,col.key)) if not isinstance(getattr(row,col.key),(dict,list,str,int,float,bool,type(None))) else getattr(row,col.key)
                for col in cls.__table__.columns if col.key!='metadata'} for row in db.scalars(select(cls).where(cls.user_id==uid))]
            for cls in (PlaceEvent,DailyLifeEvent,BodyStateEvent,CognitiveStateEvent,RelationshipEvent,ThingReport,ThingReportRevision)}
    return value

def seed_memories(uid,cid,strings):
    from memory_schemas import MemoryCreate
    from memory_service import create_memory
    ids=[]
    for content in strings:
        with factory() as db:
            msg=Message(user_id=uid,conversation_id=cid,role='user',content=content,metadata_={'synthetic':True})
            db.add(msg);db.commit();mid=msg.id
        SOURCE_SNAPSHOTS.append((mid,hashlib.sha256(content.encode()).hexdigest()))
        with factory() as db:
            mem=create_memory(db,MemoryCreate(user_id=uid,content=content,kind='experience',importance=70,confidence=.9,evidence_message_ids=[mid]))
            ids.append(str(mem.id))
    return ids

def case_run(frozen, body=None, generations=24):
    ident=frozen['id']
    first=len(boundary.STATE['attempts']);sql=len(SQL);start=time.perf_counter()
    print('START',ident,flush=True)
    try:
        boundary.pool.start(ident,generations)
    except PoolStopped as error:
        OUT['cases'].append(dict(id=ident,status='NOT_RUN',reason=str(error)));save();return
    row=dict(id=ident,status='OBSERVED_REQUIRES_SEMANTIC_REVIEW',frozen=frozen)
    SOURCE_SNAPSHOTS.clear()
    uid,cid=account(ident);ACTIVE[:]=[uid,cid]
    row['memory_ids']=seed_memories(uid,cid,frozen.get('memories',[]))
    row['stage_offsets']={key:len(OUT.get(key,[])) for key in ('routing','pipeline','review_stages','executors')}
    try:
        if body:
            row['observed']=body(uid,cid)
        else:
            values=[]
            for q in frozen.get('turns',[frozen.get('question')]):
                r,v=send(uid,cid,q);values.append(v)
                if r.status_code!=200:break
            row['observed']=values
            if values and values[-1]['http']==200:
                last=values[-1];before=state(uid,cid);a=len(boundary.STATE['attempts'])
                q=frozen.get('turns',[frozen.get('question')])[-1]
                again,replay=send(uid,cid,q,UUID(last['request_id']))
                row['retry']=dict(http=again.status_code,identical=again.json()==last['response'],
                    extra_api=len(boundary.STATE['attempts'])-a,storage_unchanged=state(uid,cid)==before)
    except Exception as error:
        row.update(status='FAIL_EXECUTION',error=failure(error))
        if isinstance(error,AssertionError):row['synthetic_fixture_assertion']=str(error)
    finally:
        row.update(api_requests=len(boundary.STATE['attempts'])-first,sql=len(SQL)-sql,seconds=time.perf_counter()-start,
            final_state=state(uid,cid))
        OUT['cases'].append(row);boundary.pool.close();save()
        print('END',ident,row['status'],row['api_requests'],'API',flush=True)

if PHASE=='offline':
    from agent.activity_question import ActivityQuestion
    question=next(c['question'] for c in FROZEN['cases'] if c['id']=='ORDER-sufficient-contrast')
    try:
        response=ActivityQuestion(missing='task_list').render(question)
        OUT['offline_order']=dict(status='FAIL',actual=response,expected='must not ask for already supplied task list')
    except ValueError as e:
        OUT['offline_order']=dict(status='PASS',reason=str(e))
    OUT['offline_order']['representability']='JointPlan only supports bounded activity categories, not arbitrary task dependency ordering. Sufficient-order paid dispatch withheld pending product contract fix; no fake generic-order PASS.'
    save()
elif PHASE=='core':
    for ident in ('STATE-current','ORDER-missing','IC01-original','IC02-original'):
        if boundary.STATE.get('halt'):break
        case_run(next(c for c in FROZEN['cases'] if c['id']==ident))
elif PHASE=='core-env-repaired':
    for ident in ('IC01-original','IC02-original'):
        if not boundary.STATE.get('halt'):case_run(next(c for c in FROZEN['cases'] if c['id']==ident))
elif PHASE in {'memory','memory-product-fixed'}:
    for frozen in FROZEN['cases']:
        if frozen['id'].startswith('IC01-decisive') and not boundary.STATE.get('halt'):case_run(frozen)
elif PHASE=='representatives':
    for frozen in FROZEN['cases']:
        if frozen['id'] in {'Body-self-vs-other','Cognitive-current-vs-future','Relationship-current-choice','performed-report','intended-report','N01-exact-FK-and-replay'} and not boundary.STATE.get('halt'):
            case_run(frozen)
elif PHASE in {'comparison','routing','domains','domains-env-repaired','domains-fixture-fixed'}:
    exec((H/(PHASE.split('-env')[0].split('-fixture')[0]+'_driver.py')).read_text(encoding='utf8'),globals())
elif PHASE=='place-fixture-corrected':
    exec((H/'domains_driver.py').read_text(encoding='utf8'),globals())
save()
