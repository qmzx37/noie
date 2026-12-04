"""Three frozen final judgments; one live /chat per case, never retry semantic failure."""
from product_fixture import ProductFixture
from models import RelationshipEvent,Activity,BodyStateEvent,CognitiveStateEvent
from models.thing_report import ThingReport,ThingReportRevision
from models.place_memory import PlaceEventIdentityLink,PlaceReportRevision

OLD=R/'docs/evidence/ad-consolidated-intelligence-20261202'
OLD_LEDGER=R/'docs/evidence/ad-residual-intelligence-20261202/raw/API_LEDGER.json'
OLD_SHA='33fa1fa38ed9b760d3f611a5548306aa87115884679ab8bcf5a85d049a7edcac'
assert hashlib.sha256(OLD_LEDGER.read_bytes()).hexdigest()==OLD_SHA
core=json.loads((OLD/'CASES_FROZEN.json').read_text(encoding='utf8'))
domains=json.loads((OLD/'DOMAINS_FROZEN.json').read_text(encoding='utf8'))
relationship=next(f for f in core['cases'] if f['id']=='Relationship-current-choice')
CASES=[dict(relationship,question=relationship['turns'][-1]),
    next(f for f in domains if f['id']=='corrected-place-purpose-experience'),
    next(f for f in domains if f['id']=='corrected-experience-judgment')]
os.environ.update(NOIE_ACTIVITY_RECORDER_ENABLED='true',NOIE_OBJECT_MENTION_ENABLED='true',NOIE_OBJECT_IDENTITY_ENABLED='true')
assert factory.kw['bind'].url.database is None
base_state=state


def state(uid,cid):
    result=base_state(uid,cid)
    with factory() as db:
        for cls in (RelationshipEvent,ThingReport,ThingReportRevision,PlaceEventIdentityLink,PlaceReportRevision,BodyStateEvent,CognitiveStateEvent):
            result['counts'][cls.__name__]=db.scalar(select(func.count()).select_from(cls).where(cls.user_id==uid))
        result['recommendations']=[dict(id=str(r.id),message_id=str(r.message_id),primary=r.primary_action,
            alternative=r.alternative_action,rationale=r.rationale) for r in db.scalars(select(Recommendation).where(Recommendation.user_id==uid))]
    return result


def save():
    OUT['budget']=boundary.summary()
    OUT['guards']=AUDIT
    OUT['mode']=MODE
    (H/('RESULTS_'+MODE+'.json')).write_text(json.dumps(OUT,ensure_ascii=False,indent=2,default=str),encoding='utf8')


SNAPSHOTS={}
PREPARED=[]
ACTIVE=[]
SOURCES=['backend/agent/lv4/relationship_advice.py','backend/agent/lv4/recommendation_context.py',
    'backend/agent/lv4/recommendation_adapter.py','backend/agent/lv4/recommendation_specialist.py',
    'backend/agent/lv4/critic_specialist.py','backend/agent/lv4/arbitrator_specialist.py',
    'backend/agent/joint_judgment.py','backend/lv4_production_service.py','backend/resource_budget.py']
SOURCE_HASHES={p:hashlib.sha256((R/p).read_bytes()).hexdigest() for p in SOURCES}
OUT['tested_source_sha256']=SOURCE_HASHES


def access():
    if not ACTIVE or principal.user_id!=ACTIVE[0]:raise boundary.VerificationStopped('synthetic_principal_mismatch')
    uid,cid,question=ACTIVE
    with factory() as db:
        user=db.get(User,uid);conv=db.get(Conversation,cid)
        if (not user or not user.metadata_.get('synthetic') or user.deleted_at is not None
                or not conv or conv.user_id!=uid or conv.deleted_at is not None):
            raise boundary.VerificationStopped('synthetic_source_owner_or_status_invalid')
        expected=SNAPSHOTS[str(uid)]
        for message in db.scalars(select(Message).where(Message.user_id==uid,Message.conversation_id==cid,Message.role=='user')):
            digest=hashlib.sha256(message.content.encode()).hexdigest()
            if str(message.id) in expected:
                if expected[str(message.id)]!=digest:raise boundary.VerificationStopped('original_source_changed')
            elif message.content!=question:raise boundary.VerificationStopped('unexpected_user_material')
        if len([m for m in expected if db.get(Message,UUID(m)) is not None])!=len(expected):
            raise boundary.VerificationStopped('original_source_missing')
    if any(hashlib.sha256((R/p).read_bytes()).hexdigest()!=v for p,v in SOURCE_HASHES.items()):
        raise boundary.VerificationStopped('tested_product_source_changed')


boundary.revalidate=access
for frozen in CASES:
    uid,cid=account(frozen['id']);fixture=ProductFixture(globals(),uid,cid)
    if frozen['id']=='Relationship-current-choice':
        text=frozen['turns'][0]
        fixture.operate('relationship','record_relationship_event','record',dict(records=[dict(person_label='민수',
            identity_kind='named',record_kind='social_relation',relationship_type='friend',meaning_relation_type=None,
            relationship_statement=text,temporal_scope='current',confidence=.95)]),text)
        with factory() as db:
            rows=list(db.scalars(select(RelationshipEvent).where(RelationshipEvent.user_id==uid)))
            assert len(rows)==1 and rows[0].relationship_statement==text and rows[0].temporal_scope=='current'
        proof=dict(report=text,relationship_rows=1,setup='validated synthetic source report; original final question unchanged')
    elif frozen['id']=='corrected-experience-judgment':
        wrong=fixture.identity('노트북');right=fixture.identity('업무기기')
        rid=fixture.report(wrong,'노트북은 발열 때문에 불편했어.')
        fixture.revise(rid,'rebind','업무기기로 잘못된 경험 연결을 정정할게.',right)
        from agent.thing_report_service import current
        with factory() as db:
            view=current(db,uid,UUID(rid))
            revision_rows=db.scalar(select(func.count()).select_from(ThingReportRevision).where(ThingReportRevision.report_id==UUID(rid)))
            assert str(view['identity_id'])==right['identity_id'] and view['revision']==2 and revision_rows==1
        proof=dict(corrected_identity=right['identity_id'],old_identity=wrong['identity_id'],report_id=rid,revision=2,revision_rows=1,
            current_state='unknown; no ownership/fault added to fixture')
    else:
        pref=fixture.place('나는 독서할 때 Atlas를 좋아해.')
        visit=fixture.place('나는 독서할 때 Atlas에서 사람이 많아 불편한 경험을 겪었어.',kind='visit')
        fixture.place_manage(visit,'create_identity','이 방문을 Atlas 본점으로 선택해서 연결해줘.',alias='Atlas 본점')
        fixture.place_manage(pref,'create_identity','독서 선호 장소는 Atlas 별관으로 선택할게.',alias='Atlas 별관')
        with factory() as db:target=db.scalar(select(PlaceEventIdentityLink.identity_id).where(PlaceEventIdentityLink.place_event_id==UUID(pref)))
        fixture.place_manage(visit,'link','불편했던 방문 장소도 선택한 별관으로 정정해줘.',link_revision=1,
            identity_id=str(target),expected_identity_revision=1)
        proof=dict(preference_event=pref,experience_event=visit,corrected_identity=str(target),label='Atlas 별관')
    with factory() as db:
        SNAPSHOTS[str(uid)]={str(m.id):hashlib.sha256(m.content.encode()).hexdigest()
            for m in db.scalars(select(Message).where(Message.user_id==uid,Message.conversation_id==cid,Message.role=='user'))}
    PREPARED.append((frozen,uid,cid,proof))
    OUT.setdefault('setup_proofs',[]).append(dict(id=frozen['id'],proof=proof,counts=state(uid,cid)['counts']))
assert boundary.MODEL_ATTEMPTS==0
assert len(boundary.STATE['attempts'])==576
assert AUDIT==dict(blocked_network=0,approved_connects=0,approved_dns=0,non_ram_db=0,environment_file=0,subprocess=0)
save()
if MODE=='preflight':
    OUT['preflight']='PASS; all three fixtures, source ownership and no model/network attempts'
    save()
else:
    assert json.loads((H/'PREFLIGHT_GATE.json').read_text())['status']=='PASS'
    assert (H/'LIVE_STARTED.json').is_file()
    boundary.pool.start('approved-three-judgments-20261204',27)
    for frozen,uid,cid,proof in PREPARED:
        if boundary.STATE.get('halt'):
            OUT['cases'].append(dict(id=frozen['id'],status='NOT_RUN',reason=boundary.STATE['halt']));save();continue
        principal=AuthPrincipal(uid)
        ACTIVE[:]=[uid,cid,frozen['question']]
        boundary.begin_case(frozen['id'])
        row=dict(id=frozen['id'],frozen=frozen,proof=proof,status='OBSERVED_REQUIRES_SEMANTIC_REVIEW',
            offsets={k:len(OUT.get(k,[])) for k in ('routing','pipeline','review_stages','executors')})
        first=len(boundary.STATE['attempts']);start=time.perf_counter()
        print('START',frozen['id'],flush=True)
        try:
            access()
            response,value=send(uid,cid,frozen['question'])
            row['turn']=value
            if response.status_code==200 and not boundary.STATE.get('halt'):
                before=state(uid,cid);attempts=len(boundary.STATE['attempts']);blocked=boundary.BLOCKED_REPLAY
                boundary.REPLAY=True
                try:
                    again,replay=send(uid,cid,frozen['question'],UUID(value['request_id']))
                finally:boundary.REPLAY=False
                row['replay']=dict(http=again.status_code,identical=again.json()==response.json(),
                    extra_api=len(boundary.STATE['attempts'])-attempts,blocked_model_attempts=boundary.BLOCKED_REPLAY-blocked,
                    storage_unchanged=state(uid,cid)==before)
                assert row['replay']==dict(http=200,identical=True,extra_api=0,blocked_model_attempts=0,storage_unchanged=True)
                display=client.get('/recommendations/display',params=dict(conversation_id=str(cid),message_id=value['response']['user_message_id']))
                row['display']=dict(http=display.status_code,body=display.json())
        except Exception as error:
            row.update(status='FAIL_EXECUTION',error=failure(error))
            if not boundary.STATE.get('halt'):boundary.STATE['halt']='verification_execution_error';boundary.persist()
        finally:
            row.update(calls=boundary.end_case(),api_added=len(boundary.STATE['attempts'])-first,
                seconds=time.perf_counter()-start,final_state=state(uid,cid))
            OUT['cases'].append(row);save()
            print('END',frozen['id'],row['status'],flush=True)
    if not boundary.STATE.get('halt'):
        boundary.pool.close()
        boundary.STATE['halt']='approved_three_judgments_completed_no_more_calls'
        boundary.persist()
    save()
    if boundary.b.SDK_CLIENT is not None:boundary.b.SDK_CLIENT.close()
assert hashlib.sha256(OLD_LEDGER.read_bytes()).hexdigest()==OLD_SHA
engine.dispose()
