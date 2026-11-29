"""A2 Memory: guarded RAM/ASGI, real retrieval, synthetic selection/output only."""
import sys
from pathlib import Path


def cases(previous, env):
    from d3_joint_tests import object_cases

    def extend(h):
        import json, os
        from contextlib import ExitStack
        from hashlib import sha256
        from types import SimpleNamespace
        from unittest.mock import patch
        from uuid import UUID, uuid4
        from sqlalchemy import event
        import main, database, memory_retriever as retrieval
        import chat_agent_integration_service as integration
        from agent.schemas import OrchestratorResult
        from models import Memory, MemoryEvidence, Message, Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent
        from memory_use_policy_service import bind_provenance, usage_scope

        def memory(c, text, *, mid=None, importance=1, kind='fact'):
            mid=UUID(str(mid)) if mid else c.message(text)
            with c.factory() as db:
                row=Memory(user_id=c.uid,kind=kind,content=text,importance=importance,confidence=.9,metadata_={})
                db.add(row);db.flush();db.add(MemoryEvidence(memory_id=row.id,message_id=mid))
                db.flush();bind_provenance(db,row);db.commit();return row.id

        def send(c, text, *, mutate=None, selection_mutate=None, body=None, expect_selected=None,expected=200,joint=False):
            calls=[];offered=[];selected=[];inputs=[];queries=[];judgment=[];pipelines=[]
            def recommend(**kw):
                payload=json.loads(kw['input'][1]['content']);judgment.append(payload)
                refs=[r['evidence_ref'] for r in payload['recommendation_evidence']]
                output=dict(needs_action=True,actions=[],used_evidence_refs=refs,needs_user_input=False,input_question=None,future_work=None,
                    joint=dict(version='joint-judgment-v1',choices=[dict(operation='check_use',place=None,object_ref='object_0',
                        context_refs=[ref for ref in refs if ref not in {'current','object_0'}])]))
                return SimpleNamespace(status='completed',output_text=json.dumps(output,ensure_ascii=False))
            def select(**kw):
                payload=json.loads(kw['input'][1]['content']);calls.append(payload)
                options=[r for r in payload['memory_candidates'] if r.get('source_associations')]
                if selection_mutate:selection_mutate()
                return SimpleNamespace(output_text=json.dumps(dict(selected_memories=[dict(memory_id=r['memory_id'],
                    relevance=.95,reason='Same verified report source and requested subject') for r in options[:4]])))
            def retrieve(owner, question):
                values=retrieval.retrieve_relevant_memories_safe(owner,question);selected.extend(values);return values
            fetch=retrieval.fetch_memory_candidates
            def observed(owner):
                rows=fetch(owner);offered.append([r.model_dump(mode='json') for r in rows]);return rows
            def reply(*args,**kw):
                inputs.append(kw['relevant_memories'])
                if mutate:mutate()
                return '지금 말씀하신 내용을 확인했어요.'
            view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='Synthetic')
            analysis=dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
            def sql(conn,cursor,statement,*args):queries.append(statement)
            event.listen(c.engine,'before_cursor_execute',sql)
            try:
                with ExitStack() as stack:
                    stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_CORE_ENABLED='true',NOIE_LV4_PRODUCTION_ENABLED='true' if joint else 'false',NOIE_LV4_SHADOW_ENABLED='0',OPENAI_API_KEY='synthetic-not-network'))
                    for module in (database,retrieval):stack.enter_context(patch.object(module,'SessionLocal',c.factory))
                    stack.enter_context(patch.object(retrieval,'fetch_memory_candidates',side_effect=observed))
                    stack.enter_context(patch.object(retrieval,'OpenAI',return_value=SimpleNamespace(responses=SimpleNamespace(create=select))))
                    stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
                    stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',side_effect=reply))
                    for module in (main,integration):stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',side_effect=retrieve))
                    stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=OrchestratorResult(needs_action=False,actions=[])))
                    stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
                    stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
                    stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
                    stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
                    if joint:
                        import lv4_production_service as production
                        from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
                        project=production.project_lv4_decision
                        def inspect(result,*args,**kw):
                            pipelines.append(result.model_dump(mode='json'));return project(result,*args,**kw)
                        stack.enter_context(patch.object(production,'project_lv4_decision',side_effect=inspect))
                        from agent import joint_judgment
                        compile_material=joint_judgment.compile_material
                        def material(*args,**kw):
                            try:return compile_material(*args,**kw)
                            except Exception as error:
                                c.observations.append(dict(material_error=str(error)));raise
                        stack.enter_context(patch.object(joint_judgment,'compile_material',side_effect=material))
                        stack.enter_context(patch.object(production,'OpenAIRecommendationAdapter',return_value=OpenAIRecommendationAdapter(
                            client=SimpleNamespace(responses=SimpleNamespace(create=recommend)))))
                    value=c.request('/chat',body or dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4())),expected)
            finally:event.remove(c.engine,'before_cursor_execute',sql)
            result=dict(request=text,response=value,selector_calls=len(calls),selector_inputs=calls,selected=[str(r.memory_id) for r in selected],
                offered=offered,reply_inputs=inputs,SQL=len(queries),SELECT=sum(q.lstrip().upper().startswith('SELECT') for q in queries),
                selector_input_bytes=[len(json.dumps(p,ensure_ascii=False).encode()) for p in calls],actual_model='NOT_RUN',judgment=judgment,pipeline=pipelines)
            c.observations.append(result)
            if expect_selected is not None:c.assertEqual(set(result['selected']),{str(i) for i in expect_selected})
            return value,result

        def object_source(c):
            _,ids,_=c.identity('업무기기')
            text='업무기기는 발열 때문에 불편했어.';h['say'](c,text)
            from models.thing_report import ThingReport
            row=c.rows(ThingReport)[-1]
            mid=c.message('업무기기를 노트북이라고도 불러줘.')
            c.approved('add_thing_identity_alias',dict(identity_id=ids['identity_id'],expected_revision=1,
                alias='노트북',naming_basis='user_label'),str(mid))
            return memory(c,text,mid=row.message_id),row

        def recall(c,count=25):
            target,report=object_source(c)
            for i in range(count):memory(c,f'노트북 교체 판단과 무관한 시험용 항목 {i}.',importance=99)
            models=(Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent)
            before=[len(c.rows(m)) for m in models]
            value,data=send(c,'노트북을 교체할지 사용 경험을 고려해서 알려줘.',expect_selected=[target])
            c.assertTrue(data['selector_calls']);c.assertTrue(all(len(p['memory_candidates'])<=25 for p in data['selector_inputs']))
            c.assertEqual(before,[len(c.rows(m)) for m in models])
            c.observations.append(dict(case='Source-only recall, not real model intelligence or final personalized recommendation',memory_count=count+1,
                source=str(report.message_id),target=str(target),unauthorized_domain_writes=0))

        def ambiguous(c):
            target,_=object_source(c);c.identity('노트북')
            before=[len(c.rows(m)) for m in (Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent)]
            _,data=send(c,'노트북을 교체할지 사용 경험을 고려해서 알려줘.',expect_selected=[])
            c.assertFalse(any(r.get('source_associations') for p in data['selector_inputs'] for r in p['memory_candidates']))
            c.assertEqual(before,[len(c.rows(m)) for m in (Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent)])

        def stale_source(c):
            target,row=object_source(c)
            with c.factory() as db:db.get(Message,row.message_id).content='원래 보고 내용이 변경됐어.';db.commit()
            send(c,'노트북을 교체할지 사용 경험을 고려해서 알려줘.',expect_selected=[])

        def current_only(c):
            memory(c,'나는 오전에 공부하는 것을 선호해.',kind='preference')
            _,data=send(c,'지금 공부할 시간이 10분밖에 없어. 공부할지 추천해줘.')
            c.assertEqual(data['selector_calls'],0);c.assertEqual(data['offered'],[])

        def legacy_hold(c):
            from memory_ownership import original_turn_preference_held
            from memory_reconciliation_service import require_automatic_memory_scope
            mid=c.message('이번에만 조용한 장소가 좋아.')
            with c.factory() as db:
                row=AgentAction(user_id=c.uid,conversation_id=c.cid,message_id=mid,action_type='preference',tool_name='confirm_current_turn_preference',
                    action_id=uuid4(),intent='confirm_current_turn_preference',confidence=.9,execution_order=1,idempotency_key=uuid4().hex,
                    confirmation_status='pending',status='pending_confirmation',mode='suggest',arguments={},requires_confirmation=True,metadata_={})
                db.add(row);db.commit()
                from memory_reconciliation_service import MemorySourceScopeDeferred
                for status in ('pending_confirmation','ready','completed','rejected','failed','cancelled'):
                    row.status=status;db.commit()
                    c.assertTrue(original_turn_preference_held(db,c.uid,mid))
                    with c.assertRaises(MemorySourceScopeDeferred):require_automatic_memory_scope(db,c.uid,mid)
                c.assertFalse(original_turn_preference_held(db,c.oid,mid))
                c.assertFalse(original_turn_preference_held(db,c.uid,c.message('다른 원문')))

        def correction_cache(c,restrict=False):
            value=h['relation_memory'](c)
            old=c.rows(Memory)[0];original=c.rows(Message)
            independent=memory(c,'나는 독서를 즐겨.',kind='preference')
            if restrict:
                from memory_use_policy_service import update_policy,content_hash
                from memory_schemas import MemoryUsePolicyRequest
                with c.factory() as db:update_policy(db,c.principal,old.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=old.use_policy_revision,content_version=content_hash(old.content),
                    action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
            else:
                text='나는 그 친구와 대화하기 전에 연락하지 않고 경계를 유지하는 것을 선호해.';mid=c.message(text)
                target=c.call('GET',f'/memories/{old.id}/correction-target')
                c.assertEqual(target.status_code,200)
                corrected=c.request(f'/memories/{old.id}/corrections',dict(source_message_id=str(mid),source_text_sha256=sha256(text.encode()).hexdigest(),
                    target_version=target.json()['version'],replacement_content=text,scope='long_term'))
                c.assertNotEqual(corrected['id'],str(old.id))
            before=c.fingerprint()
            replay=c.call('POST','/chat',dict(text='그 친구에게 연락할지 내 대화 선호도 고려해서 추천해줘.',conversation_id=str(c.cid),request_id=value['request_id']))
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            detail=c.call('GET',f'/recommendations/{c.rows(Recommendation)[0].id}?user_id={c.uid}')
            c.observations.append(dict(invalidated_replay=dict(http=replay.status_code,body=replay.json()),display=dict(http=display.status_code,body=display.json()),detail_http=detail.status_code,
                invalidation='purpose restriction, not content withdrawal' if restrict else 'explicit correction'))
            c.assertEqual(replay.status_code,409);c.assertEqual((display.status_code,display.json()['state'],display.json()['reply']),(200,'restricted',None))
            c.assertEqual(detail.status_code,404);c.assertEqual(c.fingerprint(),before)
            with c.factory() as db:
                c.assertEqual(db.get(Memory,independent).status,'active')
                for row in original:c.assertEqual(db.get(Message,row.id).content,row.content)

        def unbound(c):
            target,row=object_source(c)
            # Same words are insufficient: evidence must be the existing canonical report Message.
            memory(c,'업무기기는 발열 때문에 불편했어.',importance=1)
            _,data=send(c,'노트북을 교체할지 사용 경험을 고려해서 알려줘.',expect_selected=[target])
            c.assertEqual(sum(bool(r.get('source_associations')) for r in data['selector_inputs'][0]['memory_candidates']),1)

        def race(c):
            target,row=object_source(c)
            def change():
                with c.factory() as db:db.get(Message,row.message_id).content='원문을 변경했어.';db.commit()
            _,data=send(c,'노트북 사용 경험을 알려줘.',selection_mutate=change,expect_selected=[],expected=403)
            c.assertEqual(data['selector_calls'],1)
            c.assertTrue(any(r.get('source_associations') for r in data['selector_inputs'][0]['memory_candidates']))

        def restricted_source(c):
            target,_=object_source(c)
            from memory_use_policy_service import content_hash
            row=next(r for r in c.rows(Memory) if r.id==target)
            response=c.call('PUT',f'/memories/{target}/use-policy',dict(operation_id=str(uuid4()),expected_use_policy_revision=row.use_policy_revision,
                content_version=content_hash(row.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
            c.assertEqual(response.status_code,200)
            _,data=send(c,'노트북 사용 경험을 알려줘.',expect_selected=[])
            c.assertFalse(any(r['memory_id']==str(target) for p in data['selector_inputs'] for r in p['memory_candidates']))

        def foreign(c):
            target,_=object_source(c)
            from auth_context import AuthPrincipal
            old=c.principal;c.principal=AuthPrincipal(c.oid)
            try:
                response=c.call('GET',f'/memories/{target}/correction-target')
                c.assertEqual(response.status_code,404)
                with patch.object(retrieval,'SessionLocal',c.factory),patch.dict(os.environ,NOIE_MEMORY_CORE_ENABLED='true'):
                    c.assertEqual(retrieval.fetch_memory_candidates(c.oid),[])
            finally:c.principal=old

        def conflict(c):
            ids={memory(c,'나는 조용한 카페를 좋아해.',kind='preference'),memory(c,'나는 조용한 카페를 싫어해.',kind='preference')}
            _,data=send(c,'내 카페 선호를 고려해 추천해줘.',expect_selected=[])
            c.assertFalse(any(r['memory_id'] in {str(i) for i in ids} for group in data['offered'] for r in group))

        def casual(c):
            target,_=object_source(c)
            _,data=send(c,'오늘 하늘이 예쁘네.',expect_selected=[])
            c.assertFalse(any(r.get('source_associations') for p in data['selector_inputs'] for r in p['memory_candidates']))
            c.observations.append(dict(limitation='Casual chat may still call the existing selector; no new intent classifier or blanket retrieval ban'))

        def hint_privacy(c):
            from memory_schemas import MemoryRetrievalCandidate,MemorySourceAssociation
            from datetime import datetime,timezone
            item=MemoryRetrievalCandidate(memory_id=uuid4(),content='업무기기는 불편했어.',kind='fact',importance=1,confidence=.9,
                created_at=datetime.now(timezone.utc),updated_at=datetime.now(timezone.utc),
                source_associations=(MemorySourceAssociation(domain='object',label='password=synthetic_only'),))
            c.assertNotIn('source_associations',item.model_dump())
            with patch.dict(os.environ,OPENAI_API_KEY='synthetic-not-network'),patch.object(retrieval,'OpenAI') as client:
                with c.assertRaises(ValueError):retrieval.select_relevant_memories('업무기기 사용 경험을 알려줘.',[item])
                client.assert_not_called()

        def no_forced_choice(c):
            target,_=object_source(c)
            with patch.object(retrieval,'select_relevant_memories',return_value=[]) as selector:
                send(c,'노트북 사용 경험을 알려줘.',expect_selected=[])
            c.assertEqual(selector.call_count,1)

        def pending_scope(c):
            from memory_reconciliation_service import require_automatic_memory_scope,MemorySourceScopeDeferred
            mid=c.message('현재 발화의 의미 확인이 필요해.')
            with c.factory() as db:
                require_automatic_memory_scope(db,c.uid,mid)
                source=db.get(Message,mid)
                for key in ('memory_correction_pending','memory_correction_resolution_source'):
                    source.metadata_={key:'synthetic_held_source'};db.commit()
                    with c.assertRaises(MemorySourceScopeDeferred):require_automatic_memory_scope(db,c.uid,mid)

        def complete_path(c,canonical=False):
            target,_=object_source(c)
            before=[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent)]
            question=('업무기기' if canonical else '노트북')+' 사용 경험과 불편 이유를 고려해 구매나 교체를 추천해줘.'
            value,data=send(c,question,joint=True,expect_selected=[target])
            c.assertIn('발열',value['reply']);c.assertIn('구매·교체를 결정하기 전에',value['reply'])
            c.assertEqual(data['selector_calls'],1);c.assertEqual(len(data['judgment']),1)
            c.assertTrue(any(row['source_type']=='memory' for row in data['judgment'][0]['recommendation_evidence']))
            c.assertEqual(len(c.rows(Recommendation)),1);c.expected_recommendations=1
            c.assertEqual(before,[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent)])
            fingerprint=c.fingerprint()
            send(c,data['request'],joint=True,body=dict(text=data['request'],conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(c.fingerprint(),fingerprint)

        def correction_recovery(c,committed=False):
            import memory_service as service,memory_router as router
            from sqlalchemy.exc import SQLAlchemyError
            target=memory(c,'나는 아침에 공부하는 것을 선호해.',kind='preference')
            text='나는 저녁에 공부하는 것을 선호해.';source=c.message(text)
            version=c.call('GET',f'/memories/{target}/correction-target').json()['version']
            body=dict(source_message_id=str(source),source_text_sha256=sha256(text.encode()).hexdigest(),target_version=version,
                replacement_content=text,scope='long_term')
            fingerprint=c.fingerprint()
            original=router.correct_memory if committed else service.create_memory_in_transaction
            def fail(*args,**kw):
                original(*args,**kw)
                if committed:raise service.MemoryDatabaseError()
                raise SQLAlchemyError('synthetic rollback before correction commit')
            with patch.object(router if committed else service,'correct_memory' if committed else 'create_memory_in_transaction',side_effect=fail):
                c.request(f'/memories/{target}/corrections',body,500)
            if not committed:c.assertEqual(c.fingerprint(),fingerprint)
            c.assertEqual(len(c.rows(Memory)),2 if committed else 1)
            value=c.request(f'/memories/{target}/corrections',body)
            c.assertEqual(len(c.rows(Memory)),2)
            fingerprint=c.fingerprint();again=c.request(f'/memories/{target}/corrections',body)
            c.assertEqual(value,again);c.assertEqual(c.fingerprint(),fingerprint)
            c.assertEqual(len(c.rows(AgentAction)),0);c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(correction_recovery='API commit completed then response exception' if committed else 'insert then transaction rollback',
                recovered_memory_id=value['id'],duplicate_successors=0,domain_writes=0))

        if env.get('a2_memory_extension'):return env['a2_memory_extension'](locals())
        return dict(A01=lambda c:recall(c,0),A25=recall,A100=lambda c:recall(c,100),A02=ambiguous,A03=stale_source,
            A04=current_only,A05=legacy_hold,A07=correction_cache,A08=lambda c:correction_cache(c,True),A09=unbound,
            A10=race,A11=restricted_source,A12=foreign,A13=conflict,A14=casual,A15=hint_privacy,A16=no_forced_choice,A17=pending_scope,A18=complete_path,
            A19=lambda c:complete_path(c,True),
            A20=correction_recovery,A21=lambda c:correction_recovery(c,True),
            RM04=lambda c:h['relation_memory'](c,'corrected'))

    return object_cases(previous,{**env,'joint_test_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        if sys.argv[4:] and sys.argv[4].startswith('MP'):
            def place(env):
                captured={}
                def capture(helpers):captured.update(helpers);return {}
                cases({}, {**env,'a2_memory_extension':capture})
                def check(c):
                    env['flow'](c);c.request=c.post
                    from models import PlaceEvent,Message
                    for row in c.rows(PlaceEvent):
                        with c.factory() as db:text=db.get(Message,row.message_id).content
                        captured['memory'](c,text,mid=row.message_id,kind='fact')
                    _,data=captured['send'](c,'독서할 장소를 내 경험에 맞춰 추천해줘.')
                    assert data['selected']
                    assert any(hint['domain']=='place' for payload in data['selector_inputs'] for record in payload['memory_candidates'] for hint in record.get('source_associations',[]))
                return dict(MP01=check)
            from place_suggestion_tests import run
            raise SystemExit(run(place))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
