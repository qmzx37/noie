"""Long-term declared Goal composition through actual RAM/ASGI and synthetic adapter."""
import sys
from pathlib import Path


def cases(previous,env):
    from d3_judgment_tests import cases as joint_cases
    def extend(h):
        from unittest.mock import patch
        from uuid import UUID,uuid4
        from datetime import datetime,timezone
        from models import DreamGoal,Recommendation,GoalProgressEvent,DailyLifeEvent,Message
        import agent.record_dream_goal_executor as executor
        question='지금 공부를 짧게 시작할지 쉴지 추천해줘. 저장한 목표와 피로, 다가오는 일정을 고려해줘.'

        def goal(c,*,legacy=False,text='나는 꾸준히 공부하는 것이 장기 목표야.'):
            before=len(c.rows(DreamGoal))
            mid=str(c.message(text)) if legacy else c.chat(text)
            plan=c.request('/agent/tool-plan',dict(actions=[dict(type='dream_goal',intent='record_dream_goal',mode='record',
                reason='Explicit declared goal',confidence=.95,requires_confirmation=False,execution_order=1,
                arguments=dict(statement=text,kind='goal'))]))['plans']
            action=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=mid,plans=plan),201)[0]
            with patch.object(executor,'SessionLocal',c.factory):c.execute(action)
            c.assertEqual(len(c.rows(DreamGoal)),before+1)
            return next(g for g in c.rows(DreamGoal) if str(g.message_id)==str(mid))

        def complete(c):
            goal(c);h['setup'](c)
            import lv4_production_service as production
            import chat_agent_integration_service as integration
            import traceback
            from agent.lv4.context_bridge import Lv4ContextBridge,ContextProviders
            project=production.project_lv4_decision;stage=integration.stage_final_chat_recommendation
            bridge=production._make_bridge;provider_calls={}
            def bridge_read(*a,**kw):
                value=bridge(*a,**kw);readers={}
                for name,reader in vars(value._providers).items():
                    if reader is None:readers[name]=None;continue
                    def counted(*a,_name=name,_reader=reader,**kw):
                        provider_calls[_name]=provider_calls.get(_name,0)+1
                        return _reader(*a,**kw)
                    readers[name]=counted
                return Lv4ContextBridge(ContextProviders(**readers))
            def inspect(*a,**kw):
                value=project(*a,**kw)
                c.observations.append(dict(projected=repr(value),reviewed_reason=getattr(a[0],'_reviewed_selection_reason',None)))
                return value
            def staging(*a,**kw):
                try:return stage(*a,**kw)
                except Exception:c.observations.append(dict(stage_error=traceback.format_exc()));raise
            with patch.object(production,'project_lv4_decision',side_effect=inspect),patch.object(integration,'stage_final_chat_recommendation',side_effect=staging),patch.object(production,'_make_bridge',side_effect=bridge_read):
                value=h['say'](c,question)
            c.observations.append(dict(provider_calls=provider_calls,scope='Initial joint request only; not revalidation SQL'))
            c.expected_recommendations=1
            c.assertIn('5분 공부해볼까요?',value['reply'])
            c.assertIn('이전에 직접 보고한 공부 목표',value['reply'])
            c.assertIn('신체 부담',value['reply']);c.assertIn('시간 범위',value['reply'])
            observed=next(o for o in reversed(c.observations) if 'model_input' in o)
            c.assertTrue(any(e['source_type']=='goal' and '장기 목표' in e['summary']
                for e in observed['model_input'][0]['recommendation_evidence']))
            c.assertEqual(c.rows(GoalProgressEvent),[]);c.assertEqual(c.rows(DailyLifeEvent),[])
            before=c.fingerprint()
            replay=h['say'](c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(value,replay);c.assertEqual(c.fingerprint(),before)
            return value

        def changed(c):
            row=goal(c);h['setup'](c)
            def mutate(c,payload):
                with c.factory() as db:db.get(Message,row.message_id).content='이 목표 보고는 잘못됐어.';db.commit()
            h['say'](c,question,mutate=mutate,expected=403)
            c.assertEqual(c.rows(Recommendation),[])

        def old(c):
            value=complete(c);row=c.rows(DreamGoal)[0]
            with c.factory() as db:db.get(Message,row.message_id).content='이전 보고를 철회할게.';db.commit()
            before=c.fingerprint()
            h['say'](c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.status_code,200);c.assertEqual((display.json()['state'],display.json()['reply']),('restricted',None))
            c.assertEqual(c.fingerprint(),before)

        def no_reference(c):
            goal(c,legacy=True);h['setup'](c)
            value=h['say'](c,question);c.expected_recommendations=1
            c.assertNotIn('이전에 직접 보고한',value['reply'])
            observed=next(o for o in reversed(c.observations) if 'model_input' in o)
            c.assertFalse(any(e['source_type']=='goal' for e in observed['model_input'][0]['recommendation_evidence']))

        def autonomy(c):
            goal(c);h['setup'](c)
            value=h['say'](c,'공부가 장기 목표지만 지금은 쉬기로 했어. 추천하지 마.')
            c.assertEqual(c.rows(Recommendation),[]);c.assertNotIn('선택 후보:',value['reply'])
            c.assertEqual(c.observations[-1]['model_calls'],0)

        def irrelevant(c):
            goal(c)
            from agent.lv4.read_providers import make_read_providers
            from agent.lv4.context_bridge import Lv4ContextBridge
            from sqlalchemy import event
            queries=[]
            def observe(conn,cursor,sql,*args):queries.append(sql)
            before=c.fingerprint();event.listen(c.engine,'before_cursor_execute',observe)
            try:bridge=Lv4ContextBridge(make_read_providers(session_factory=c.factory)).build(
                user_id=c.uid,current_utterance='오늘 하늘이 예쁘네.',reference_time=datetime.now(timezone.utc))
            finally:event.remove(c.engine,'before_cursor_execute',observe)
            c.assertEqual(bridge.context.relevant_constraints.goals,[])
            c.assertFalse(any('dream_goals' in s for s in queries));c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(goal_select_queries=0,source_writes=0,scope='Unrelated utterance provider selection'))

        def foreign(c):
            row=goal(c)
            from agent.lv4.goal_context import read_source
            before=c.fingerprint()
            with c.factory() as db:
                with c.assertRaises(ValueError):read_source(db,c.oid,row.id,datetime.now(timezone.utc),question)
            c.assertEqual(c.fingerprint(),before)

        def restricted(c):
            from models import Memory,MemoryEvidence
            from memory_use_policy_service import update_policy,bind_provenance,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            value=complete(c);row=c.rows(DreamGoal)[0]
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,row.message_id).content,metadata_={})
                db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=row.message_id));db.flush()
                bind_provenance(db,memory);db.commit()
                update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                    action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
            before=c.fingerprint()
            h['say'](c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            c.assertEqual(c.fingerprint(),before)

        def newer_invalid(c):
            goal(c);new=goal(c,text='나는 매일 공부하는 것을 새로운 목표로 정했어.')
            with c.factory() as db:db.get(Message,new.message_id).content='이 기록은 잘못됐어.';db.commit()
            from agent.lv4.goal_context import provider
            before=c.fingerprint()
            c.assertEqual(provider(c.factory)(c.uid,question,datetime.now(timezone.utc)),[])
            c.assertEqual(c.fingerprint(),before)

        def guard_profile(c):
            from agent.recommendation_schemas import RecommendationArguments
            from lv4_production_service import validate_suggest_arguments
            args=RecommendationArguments(primary_action='5분 공부해볼까요?',
                rationale='이전에 직접 보고한 공부 목표를 참고하되 현재 의사를 우선했습니다.',confidence=.8,recommendation_kind='direct')
            with c.assertRaises(ValueError):validate_suggest_arguments(args)
            with c.assertRaises(ValueError):validate_suggest_arguments(args,decision={'reported_goal':{'version':'other','reference':'goal_0'}})
            c.observations.append(dict(scope='Public Guard remains closed without exact server profile; real source proof separately covered by LG01-08',writes=0))

        def structured(c,text,writer,**kwargs):
            import json
            from types import SimpleNamespace
            import agent.lv4.recommendation_adapter as adapter
            budget=adapter.budgeted_client
            def client(fake):
                def create(**kw):
                    original=fake.responses.create(**kw)
                    payload=json.loads(kw['input'][1]['content'])
                    return SimpleNamespace(status='completed',output_text=json.dumps(writer(payload),ensure_ascii=False))
                return budget(SimpleNamespace(responses=SimpleNamespace(create=create)))
            with patch.object(adapter,'budgeted_client',side_effect=client):return h['say'](c,text,**kwargs)

        def relationship(c,unsafe=False,setup_only=False):
            import json
            from models import Memory,MemoryEvidence
            from memory_schemas import SelectedMemory
            from memory_use_policy_service import bind_provenance
            import agent.record_relationship_event_executor as executor
            import agent.record_body_state_executor as body
            text='지난주 그 친구와 다퉜어.'
            record=dict(person_label='그 친구',identity_kind='temporary',record_kind='observation',relationship_type=None,
                meaning_relation_type=None,relationship_statement=text,temporal_scope='past',confidence=.95)
            with patch.object(executor,'SessionLocal',c.factory),patch.object(body,'SessionLocal',c.factory):
                h['create_action'](c,'relationship','record_relationship_event',dict(records=[record]),text,False)
                h['create_action'](c,'body_state','record_body_state',dict(fatigue=.85,confidence=.95),'지금 몸이 피곤해.',False)
            text='그 친구와 대화하기 전에 내 생각을 적는 것을 선호해.';mid=c.message(text)
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush();bind_provenance(db,memory);db.commit()
                selected=SelectedMemory(memory_id=memory.id,content=text,relevance=.95,confidence=.95,
                    reason='Same relationship conversation preference',evidence_message_ids=frozenset({mid}))
            def candidate(payload):
                refs=[e['evidence_ref'] for e in payload['recommendation_evidence']]
                c.assertTrue(any(r.startswith('relationship_') for r in refs));c.assertIn('body_source',refs);c.assertIn('memory_0',refs)
                target=next(r for r in refs if r.startswith('relationship_'))
                choices=[dict(candidate_id='primary',kind='greeting',target_ref=target,channel='message',brief=True,
                    low_burden=True,first=False,defer_now=False,review_condition='none'),
                    dict(candidate_id='alternative',kind='draft',target_ref=target,channel='message',brief=True,
                    low_burden=True,first=False,defer_now=False,review_condition='none')]
                return dict(profile='relationship-semantic-v1',status='recommend',choices=choices,used_evidence_refs=refs,
                    rationale='그 친구는 지금 화가 나서 연락을 기다리고 있어.' if unsafe else None,confidence=.95,clarification=None)
            if setup_only:return selected,candidate
            value=structured(c,'지금 피곤해. 그 친구에게 연락할지 내 대화 선호도 고려해서 추천해줘.',candidate,memories=[selected])
            if unsafe:
                c.assertNotIn('기다리고 있어',value['reply']);c.assertEqual(c.rows(Recommendation),[])
                node=next(o for o in reversed(c.observations) if 'pipeline' in o)['pipeline'][0]['result']
                c.assertEqual(node['failed_stage'],'recommendation')
                c.observations.append(dict(rejected_at='Joint structured adapter: rationale must be null',
                    critic_for_rejected_candidate='NOT_RUN; actual Critic/Arbitrator exercised separately by LG11'))
                return
            c.assertIn('초안',value['reply']);c.assertNotIn('기다리고 있어',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1);c.expected_recommendations=1
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(scope='Actual Relationship + State candidate selection; nonempty Memory source delivered/bound',
                memory_semantic_contribution='NOT_PROVEN: final fixed expression does not explain the Memory preference',reply=value['reply']))

        if env.get('long_term_extension'):return env['long_term_extension']({**h,**locals()})
        def irrelevant_schedule(c):
            h['setup'](c);relationship(c)
            observed=next(o for o in reversed(c.observations) if 'model_input' in o)
            c.assertFalse(any(e['source_type']=='schedule' for e in observed['model_input'][0]['recommendation_evidence']))
        def temporal_selection(c):
            from agent.lv4.recommendation_specialist import schedule_context_requested
            for text,expected in [('지금 피곤해. 그 친구에게 연락할지 추천해줘.',False),
                ('다가오는 일정을 고려해 그 친구에게 연락할지 추천해줘.',True),
                ('수업 전에 그 친구와 대화할지 추천해줘.',True),('공부할지 쉴지 추천해줘.',True)]:
                c.assertEqual(schedule_context_requested(text),expected)
                c.observations.append(dict(question=text,schedule_requested=expected))
        def ambiguity(c):
            value=complete(c)
            goal(c,text='자격시험 공부를 하는 것도 내 장기 목표야.')
            before=c.fingerprint()
            h['say'](c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            c.assertEqual(c.fingerprint(),before)
            from agent.lv4.goal_context import provider
            c.assertEqual(provider(c.factory)(c.uid,question,datetime.now(timezone.utc)),[])
        def recovery(c):
            goal(c);h['lost_response'](c)
            c.observations.append(dict(scope='Existing post-commit exception/replay contract with a real stored Goal dependency; not physical packet loss'))
        def speaker(c,kind):
            text='친구는 꾸준히 공부하는 것이 목표야.' if kind=='foreign' else '만약 공부를 목표로 한다면 어떨까?'
            goal(c,text=text)
            from agent.lv4.goal_context import provider
            before=c.fingerprint()
            c.assertEqual(provider(c.factory)(c.uid,question,datetime.now(timezone.utc)),[])
            c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(source=text,scope='Existing bounded self-report relevance guard, not free-form Goal understanding',writes=0))
        return dict(LG01=complete,LG02=changed,LG03=old,LG04=no_reference,LG05=autonomy,
            LG06=irrelevant,LG07=foreign,LG08=restricted,LG09=newer_invalid,LG10=guard_profile,LG11=relationship,
            LG12=lambda c:relationship(c,True),LG13=irrelevant_schedule,LG14=temporal_selection,LG15=ambiguity,LG16=recovery,
            LG17=lambda c:speaker(c,'foreign'),LG18=lambda c:speaker(c,'hypothetical'))
    return joint_cases(previous,{**env,'joint_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
