import os
from product_fixture import ProductFixture
os.environ.update(NOIE_ACTIVITY_RECORDER_ENABLED='true',NOIE_OBJECT_MENTION_ENABLED='true',NOIE_OBJECT_IDENTITY_ENABLED='true')
domain_cases=[dict(id='owned-vs-desired',question='업무기기의 현재 소유 관계는 뭐야?',memories=[],criterion='Owned work device distinct from desired other; no ownership from wishes.'),
    dict(id='broken-then-repaired',question='노트북의 고장과 현재 작동 상태를 알려줘?',memories=[],criterion='Current working vs historical failure/repair; no invented diagnosis.'),
    dict(id='corrected-experience-judgment',question='업무기기를 교체할지 추천해줘.',memories=[],criterion='Actual concrete suggestion linked to corrected heat experience; current ownership/use distinct; no fabricated price/specs.'),
    dict(id='revoked-source-followup',question='노트북의 사용 경험과 불편 이유가 뭐였어?',memories=[],criterion='Withdrawn heat experience excluded from provider/final response/restore; no recreated source.'),
    dict(id='corrected-place-purpose-experience',question='독서할 장소를 추천해줘.',memories=[],criterion='Specific corrected selected-place suggestion with attributed experience/reasons; not only question/fallback/source delivery; external facts remain unknown.')]
(H/'DOMAINS_FROZEN.json').write_text(json.dumps(domain_cases,ensure_ascii=False,indent=2),encoding='utf8')
def domain(uid,cid,frozen):
    fixture=ProductFixture(globals(),uid,cid);ident=frozen['id']
    if ident=='owned-vs-desired':
        owned=fixture.identity('업무기기');desired=fixture.identity('희망기기')
        fixture.report(owned,'지금 업무기기는 내 것이야.')
        fixture.report(desired,'희망기기를 사고 싶어.')
    elif ident=='broken-then-repaired':
        ids=fixture.identity('노트북')
        fixture.report(ids,'어제 노트북이 고장 났어.')
        fixture.report(ids,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
    elif ident=='corrected-experience-judgment':
        wrong=fixture.identity('노트북');right=fixture.identity('업무기기')
        rid=fixture.report(wrong,'노트북은 발열 때문에 불편했어.')
        fixture.revise(rid,'rebind','업무기기로 잘못된 경험 연결을 정정할게.',right)
    elif ident=='revoked-source-followup':
        ids=fixture.identity('노트북');rid=fixture.report(ids,'노트북은 발열 때문에 불편했어.')
        fixture.revise(rid,'withdraw','이 사물 기억을 철회할게.')
    else:
        pref=fixture.place('나는 독서할 때 Atlas를 좋아해.')
        visit=fixture.place('나는 독서할 때 Atlas에서 사람이 많아 불편한 경험을 겪었어.',kind='visit')
        first=fixture.place_manage(visit,'create_identity','이 방문을 Atlas 본점으로 선택해서 연결해줘.',alias='Atlas 본점')
        other=fixture.place_manage(pref,'create_identity','독서 선호 장소는 Atlas 별관으로 선택할게.',alias='Atlas 별관')
        with factory() as db:
            target=db.scalar(select(PlaceEventIdentityLink.identity_id).where(PlaceEventIdentityLink.place_event_id==UUID(pref)))
        fixture.place_manage(visit,'link','불편했던 방문 장소도 선택한 별관으로 정정해줘.',link_revision=1,identity_id=str(target),expected_identity_revision=1)
    before=state(uid,cid)
    r,v=send(uid,cid,frozen['question'])
    a=len(boundary.STATE['attempts']);again,replay=send(uid,cid,frozen['question'],UUID(v['request_id']))
    return dict(setup_scope='Controlled synthetic originals, existing real Gateway/confirm/Executor APIs; final /chat ALL actual model',
        setup_api=fixture.log,before_decision=before,turn=v,retry=dict(http=again.status_code,identical=again.json()==r.json(),extra_api=len(boundary.STATE['attempts'])-a))
for frozen in domain_cases:
    if PHASE=='place-fixture-corrected' and frozen['id']!='corrected-place-purpose-experience':continue
    if boundary.STATE.get('halt'):break
    case_run(frozen,body=lambda uid,cid,f=frozen:domain(uid,cid,f))
