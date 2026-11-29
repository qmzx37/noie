"""Second Memory increment: original A18/A19 preserved; models are synthetic."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_memory_tests import cases as original
    captured={}
    def capture(h):captured.update(h);return {}
    original(previous,{**env,'a2_memory_extension':capture})
    h=captured
    from unittest.mock import patch
    from uuid import UUID,uuid4
    from hashlib import sha256
    import memory_retriever as retrieval
    from models import Memory,MemoryEvidence,Message,ObjectAlias,Recommendation,DailyLifeEvent,GoalProgressEvent

    def create(c,text,mids,kind='fact'):
        return c.request('/memories',dict(user_id=str(c.uid),content=text,kind=kind,importance=60,confidence=.9,
            evidence_message_ids=[str(mid) for mid in mids]),201)['id']

    def seed(c):
        source=c.message('나는 조용한 카페를 좋아해. 나는 산책을 좋아해.')
        other=c.message('나는 도서관에서 독서하는 시간을 즐겨.')
        root=create(c,'나는 조용한 카페를 좋아해.',[source],kind='preference')
        generalized=create(c,'사용자는 조용한 공간에서 독서하는 것을 선호한다.',[source,other])
        independent=create(c,'나는 산책을 좋아해.',[source],kind='preference')
        return UUID(root),UUID(generalized),UUID(independent)

    def read(c):
        def select(query,options):return [dict(memory_id=str(row.memory_id),relevance=.9,reason='Synthetic selection of every offered candidate') for row in options[:4]]
        with patch.object(retrieval,'select_relevant_memories',side_effect=select):return h['send'](c,'내가 기억해 달라고 한 장소 선택 경험을 알려줘.')

    def revise(c,root):
        text='카페의 조용함만으로 장소 선호를 정한다는 기억은 잘못됐어.';source=c.message(text)
        target=c.call('GET',f'/memories/{root}/correction-target');c.assertEqual(target.status_code,200)
        return c.request(f'/memories/{root}/corrections',dict(source_message_id=str(source),source_text_sha256=sha256(text.encode()).hexdigest(),
            target_version=target.json()['version'],replacement_content=text,scope='long_term'))

    def restrict(c,root):
        from memory_use_policy_service import content_hash
        row=next(r for r in c.rows(Memory) if r.id==root)
        response=c.call('PUT',f'/memories/{root}/use-policy',dict(operation_id=str(uuid4()),expected_use_policy_revision=row.use_policy_revision,
            content_version=content_hash(row.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        c.assertEqual(response.status_code,200)

    def generalized(c,correction=True):
        root,summary,independent=seed(c)
        before,data=read(c);c.assertIn(str(summary),data['selected'])
        originals={r.id:r.content for r in c.rows(Message)}
        if correction:revise(c,root)
        else:restrict(c,root)
        _,data=read(c)
        c.observations.append(dict(policy_rows=[dict(id=str(r.id),content=r.content,mask=r.effective_use_deny_mask,rules=r.use_policy_rules) for r in c.rows(Memory)]))
        c.assertNotIn(str(summary),data['selected']);c.assertIn(str(independent),data['selected'])
        c.assertTrue(all(row.content==originals[row.id] for row in c.rows(Message) if row.id in originals))
        c.assertEqual(next(r for r in c.rows(Memory) if r.id==summary).status,'active')
        if correction:
            view=c.call('GET',f'/memories/{summary}/time-context')
            c.assertEqual(view.status_code,200)
            c.assertEqual((view.json()['revision_status'],view.json()['current_eligible']),('REVISED_SOURCE',False))
        c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        fingerprint=c.fingerprint()
        replay=c.call('POST','/chat',dict(text=data['request'],conversation_id=str(c.cid),request_id=before['request_id']))
        c.observations.append(dict(generalized_cache_http=replay.status_code,body=replay.json(),kind='correction' if correction else 'use_restriction'))
        c.assertEqual(replay.status_code,409);c.assertEqual(c.fingerprint(),fingerprint)

    def primary_change(c):
        target,row=h['object_source'](c)
        q='노트북 사용 경험과 불편 이유를 고려해 구매나 교체를 추천해줘.'
        old,_=h['send'](c,q,joint=True,expect_selected=[target]);c.expected_recommendations=1
        alias=next(a for a in c.rows(ObjectAlias) if a.identity_id==row.identity_id and a.label=='노트북')
        mid=c.message('노트북을 대표 이름으로 써줘.')
        c.approved('set_thing_primary_alias',dict(identity_id=str(row.identity_id),expected_revision=2,alias_id=str(alias.id)),str(mid))
        fingerprint=c.fingerprint()
        replay=c.call('POST','/chat',dict(text=q,conversation_id=str(c.cid),request_id=old['request_id']))
        c.assertEqual(replay.status_code,409);c.assertEqual(c.fingerprint(),fingerprint)
        value,_=h['send'](c,q,joint=True,expect_selected=[target]);c.expected_recommendations=2
        c.assertIn('발열',value['reply']);c.assertIn('노트북',value['reply'])

    def rebind(c):
        from sqlalchemy import select
        from models import AgentAction
        from agent.thing_report_service import current
        from agent.object_dialogue import stamp
        target,row=h['object_source'](c)
        q='노트북 사용 경험과 불편 이유를 고려해 구매나 교체를 추천해줘.'
        old,_=h['send'](c,q,joint=True,expect_selected=[target]);c.expected_recommendations=1
        _,other,_=c.identity('다른 기기')
        with c.factory() as db:view=current(db,c.uid,row.id)
        mid=c.chat('이 경험은 다른 기기에 대한 보고로 정정할게.')
        pending=c.plan('revise_thing_report',dict(report_id=str(row.id),identity_id=view['identity_id'],expected_revision=view['revision'],
            expected_digest=view['digest'],operation='rebind',target_identity_id=other['identity_id'],target_identity_revision=1),mid)
        before=c.fingerprint();c.request(f'/agent/actions/{pending["action_id"]}/execute',dict(user_id=str(c.uid)),409);c.assertEqual(before,c.fingerprint())
        with c.factory() as db:preview=stamp(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(pending['action_id']))))
        approved=c.request(f'/agent/actions/{pending["action_id"]}/confirm',dict(user_id=str(c.uid),confirmation_id=pending['confirmation_id'],preview_digest=preview))
        c.execute(approved)
        before=c.fingerprint();r=c.call('POST','/chat',dict(text=q,conversation_id=str(c.cid),request_id=old['request_id']))
        c.assertEqual(r.status_code,409);c.assertEqual(before,c.fingerprint())
        value,_=h['send'](c,'다른 기기 사용 경험과 불편 이유를 고려해 구매나 교체를 추천해줘.',joint=True,expect_selected=[target]);c.expected_recommendations=2
        c.assertIn('다른 기기',value['reply']);c.assertIn('발열',value['reply'])

    def proof_scope(c):
        from agent.lv4.object_context import ObjectContext,question_scope,question_reference
        item=ObjectContext(label='업무기기',summary='Unverified projection')
        with question_scope([item]):c.assertIsNone(question_reference(item,'노트북 사용 경험은?'))
        c.assertIsNone(question_reference(item,'업무기기 사용 경험은?'))

    def independent_source(c):
        root,summary,independent=seed(c)
        source=next(m for m in c.rows(Message) if m.content=='나는 도서관에서 독서하는 시간을 즐겨.')
        extra=create(c,source.content,[source.id])
        restrict(c,root);_,data=read(c)
        c.assertIn(extra,data['selected']);c.assertIn(str(independent),data['selected']);c.assertNotIn(str(summary),data['selected'])

    def normal_change(c):
        old=create(c,'예전에는 조용한 카페를 좋아했어.',[c.message('예전에는 조용한 카페를 좋아했어.')],kind='preference')
        new=create(c,'나는 도서관을 좋아해.',[c.message('나는 도서관을 좋아해.')],kind='preference')
        for ident in (old,new):
            view=c.call('GET',f'/memories/{ident}/time-context')
            c.assertEqual(view.status_code,200);c.assertEqual(view.json()['revision_status'],'UNCHANGED')
        c.assertTrue(all(m.status=='active' for m in c.rows(Memory)))

    def corrupted_dependency(c):
        root,summary,_=seed(c);restrict(c,root)
        from models.memory_use_policy import MemoryUseDependency
        with c.factory() as db:
            edge=db.query(MemoryUseDependency).filter_by(child_memory_id=summary).one()
            edge.parent_content_sha256='0'*64;db.commit()
        _,data=read(c)
        c.assertEqual(data['selected'],[])

    def summary_only_cache(c):
        root,summary,_=seed(c)
        with c.factory() as db:
            db.get(Memory,root).importance=0;db.get(Memory,summary).importance=100;db.commit()
        for i in range(25):h['memory'](c,f'목적과 무관한 독립 Fixture 항목 {i}.',importance=99)
        value,data=read(c)
        c.assertIn(str(summary),data['selected'])
        c.assertTrue(all(str(root) not in {r['memory_id'] for r in offered} for offered in data['offered']))
        revise(c,root);before=c.fingerprint()
        replay=c.call('POST','/chat',dict(text=data['request'],conversation_id=str(c.cid),request_id=value['request_id']))
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
        c.assertEqual(replay.status_code,409);c.assertEqual(display.json()['state'],'restricted')
        c.assertEqual(c.fingerprint(),before)
        c.observations.append(dict(root_not_offered=True,replay_http=replay.status_code,display=display.json(),writes_on_replay=0))

    def same_source_replacement(c):
        text='나는 카페를 좋아해.';source=c.message(text)
        root=create(c,'나는 카페를 싫어해.',[source],kind='preference')
        version=c.call('GET',f'/memories/{root}/correction-target').json()['version']
        value=c.request(f'/memories/{root}/corrections',dict(source_message_id=str(source),source_text_sha256=sha256(text.encode()).hexdigest(),
            target_version=version,replacement_content=text,scope='long_term'))
        view=c.call('GET',f'/memories/{value["id"]}/time-context')
        c.assertEqual(view.status_code,200);c.assertEqual(view.json()['revision_status'],'UNCHANGED')
        c.assertEqual(len(c.rows(Memory)),2)

    def scoped_restriction(c):
        from memory_use_policy_service import content_hash
        text='나는 조용한 카페를 좋아해. 나는 산책을 좋아해.';source=c.message(text)
        root=create(c,text,[source])
        summary=create(c,'사용자는 조용한 환경에서 활동하는 것을 선호한다.',[source])
        independent=create(c,'나는 산책을 좋아해.',[source],kind='preference')
        row=next(r for r in c.rows(Memory) if str(r.id)==root)
        response=c.call('PUT',f'/memories/{root}/use-policy',dict(operation_id=str(uuid4()),expected_use_policy_revision=row.use_policy_revision,
            content_version=content_hash(row.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED',
            scope=dict(message_id=str(source),source_sha256=sha256(text.encode()).hexdigest(),start=0,end=len('나는 조용한 카페를 좋아해.'))))
        c.assertEqual(response.status_code,200)
        _,data=read(c);c.assertIn(independent,data['selected']);c.assertNotIn(summary,data['selected'])
        c.assertTrue(all('카페' not in row['content'] for group in data['offered'] for row in group))

    def release_after_correction(c):
        from memory_use_policy_service import content_hash
        root,summary,_=seed(c);restrict(c,root);revise(c,root)
        row=next(r for r in c.rows(Memory) if r.id==root)
        response=c.call('PUT',f'/memories/{root}/use-policy',dict(operation_id=str(uuid4()),expected_use_policy_revision=row.use_policy_revision,
            content_version=content_hash(row.content),action='RELEASE'))
        c.assertEqual(response.status_code,200)
        _,data=read(c);c.assertNotIn(str(summary),data['selected'])

    def independent_conflict(c):
        _,_,independent=seed(c)
        create(c,'나는 조용한 카페를 싫어해.',[c.message('나는 조용한 카페를 싫어해.')],kind='preference')
        _,data=read(c);c.assertIn(str(independent),data['selected'])

    def frozen_current_question(c):
        from memory_schemas import SelectedMemory
        import agent.record_relationship_event_executor as executor
        text='나는 그 친구와 대화하기 전에 문자 초안을 작성하는 것을 선호해.'
        record=dict(person_label='그 친구',identity_kind='temporary',record_kind='observation',relationship_type=None,
            meaning_relation_type=None,relationship_statement=text,temporal_scope='current',confidence=.95)
        with patch.object(executor,'SessionLocal',c.factory):mid=h['h']['h']['create_action'](c,'relationship','record_relationship_event',dict(records=[record]),text,False)
        raw=c.engine.raw_connection()
        try:frozen=raw.driver_connection.serialize()
        finally:raw.close()
        question='지금은 연락하고 싶어. 그 친구에게 연락할지 내 대화 선호도 고려해서 추천해줘.';results=[]
        def candidate(payload):
            refs=[e['evidence_ref'] for e in payload['recommendation_evidence']]
            target=next(ref for ref in refs if ref.startswith('relationship_'))
            return dict(profile='relationship-semantic-v1',status='recommend',choices=[dict(candidate_id=i,kind=k,target_ref=target,channel='message',brief=True,
                low_burden=True,first=False,defer_now=False,review_condition='none') for i,k in [('primary','greeting'),('alternative','draft')]],
                used_evidence_refs=refs,rationale=None if any(e['source_type'] in {'memory','state'} for e in payload['recommendation_evidence'])
                    else '현재 원하는 선택을 비교하는 후보입니다.',confidence=.95,clarification=None)
        for mode in ('none','related_and_current_conflict','unrelated','corrected'):
            raw=c.engine.raw_connection()
            try:raw.driver_connection.deserialize(frozen)
            finally:raw.close()
            selected=[]
            if mode!='none':
                content=text;source=mid
                if mode=='unrelated':content='나는 아버지와 대화하기 전에 문자 초안을 작성하는 것을 선호해.';source=c.message(content)
                ident=h['memory'](c,content,mid=source,kind='preference')
                if mode=='corrected':
                    content='나는 그 친구와 대화하기 전에 연락하지 않고 경계를 유지하는 것을 선호해.';source=c.message(content)
                    version=c.call('GET',f'/memories/{ident}/correction-target').json()['version']
                    ident=UUID(c.request(f'/memories/{ident}/corrections',dict(source_message_id=str(source),source_text_sha256=sha256(content.encode()).hexdigest(),
                        target_version=version,replacement_content=content,scope='long_term'))['id'])
                selected=[SelectedMemory(memory_id=ident,content=content,relevance=.95,confidence=.95,reason='Synthetic controlled Memory condition',evidence_message_ids=frozenset({source}))]
            value=h['h']['h']['structured'](c,question,candidate,memories=selected)
            c.assertEqual(len(c.rows(Recommendation)),1)
            primary=c.rows(Recommendation)[0].primary_action;c.assertIn('안부',primary)
            results.append(dict(condition=mode,question=question,primary=primary,reply=value['reply']))
        c.expected_recommendations=1
        c.observations.append(dict(frozen_question_results=results,scope='Same RAM snapshot/question and synthetic candidate choices; related draft preference also covers current-conflict E, not a fifth independent run'))

    def cost(c,count):
        from sqlalchemy import event
        from collections import Counter
        trace=[]
        def observe(conn,cursor,statement,*args):
            frame=sys._getframe();names=[]
            while frame:
                names.append(frame.f_code.co_name);frame=frame.f_back
            trace.append(dict(sql=statement,frames=[n for n in names if n in {'read_associations','fetch_memory_candidates','validate_grants',
                'validate_source_grants','read_evidence_links','_source_snapshot','_insert_chat_assistant','_validate_saved'}]))
        # Reuse exact existing recall Fixture. Setup SQL is separated by the request observer below.
        request=c.request
        def measured(path,body,expected=200):
            if path!='/chat' or not body['text'].startswith('노트북을 교체할지'):return request(path,body,expected)
            event.listen(c.engine,'before_cursor_execute',observe)
            try:return request(path,body,expected)
            finally:event.remove(c.engine,'before_cursor_execute',observe)
        with patch.object(c,'request',side_effect=measured):h['recall'](c,count)
        groups=Counter('/'.join(row['frames']) or 'common' for row in trace)
        c.observations.append(dict(cost_trace=dict(groups),statements=trace,memory_rows=count+1))

    if env.get('memory_second_extension'):return env['memory_second_extension'](locals())
    return dict(G01=generalized,G02=lambda c:generalized(c,False),G03=independent_source,G04=normal_change,G05=corrupted_dependency,G06=summary_only_cache,G07=same_source_replacement,G08=scoped_restriction,G09=release_after_correction,G10=independent_conflict,AL01=primary_change,AL02=proof_scope,AL03=rebind,
        MC01=lambda c:cost(c,0),MC25=lambda c:cost(c,25),MC100=lambda c:cost(c,100),
        CF01=frozen_current_question,
        DA=lambda c:h['h']['relation_memory'](c,'none'),DB=lambda c:h['h']['relation_memory'](c,'present'),
        DC=lambda c:h['h']['relation_memory'](c,'unrelated'),DD=lambda c:h['h']['relation_memory'](c,'corrected'),DE=lambda c:h['h']['relation_memory'](c,'current'))


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
