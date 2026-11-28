"""D-3 joint judgment: real RAM/ASGI, synthetic candidate generation only."""
import sys
from pathlib import Path


def cases(previous, env):
    import json, os
    from uuid import UUID,uuid4
    from datetime import datetime, timedelta, timezone
    from contextlib import ExitStack
    from unittest.mock import patch
    from types import SimpleNamespace
    import main, database, chat_agent_integration_service as integration, lv4_production_service as production
    import agent.create_schedule_executor as schedule_executor
    import agent.record_body_state_executor as body_executor
    from agent.schemas import OrchestratorResult
    from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
    from models import Schedule, BodyStateEvent, Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent

    def create_action(c, kind, intent, arguments, text, confirm):
        mid=c.message(text)
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type=kind,intent=intent,
            mode='execute' if confirm else 'record',reason='Explicit synthetic source report',confidence=.95,
            requires_confirmation=confirm,execution_order=1,arguments=arguments)]))['plans']
        action=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(mid),plans=plans),201)[0]
        if confirm:action=c.confirm(action)
        c.execute(action)
        return mid

    def setup(c):
        with patch.object(schedule_executor,'SessionLocal',c.factory),patch.object(body_executor,'SessionLocal',c.factory):
            create_action(c,'body_state','record_body_state',dict(fatigue=.85,sleepiness=.7,confidence=.95),'지금 몸이 피곤하고 졸려.',False)
            now=datetime.now(timezone.utc)
            create_action(c,'schedule','create_schedule',dict(title='수업',start_at=(now+timedelta(minutes=25)).isoformat(),
                end_at=(now+timedelta(minutes=85)).isoformat(),location=None),'25분 뒤 수업 일정을 저장해줘.',True)
        c.assertEqual(len(c.rows(BodyStateEvent)),1);c.assertEqual(len(c.rows(Schedule)),1)

    def say(c,text,*,body=None,mutate=None,expected=200,choices=None,memories=()):
        captured=[];pipelines=[];inputs=[]
        def create(**kwargs):
            payload=json.loads(kwargs['input'][1]['content']);inputs.append(kwargs)
            refs=[e['evidence_ref'] for e in payload['recommendation_evidence']]
            captured.append(payload)
            if mutate:mutate(c,payload)
            args=dict(primary_action='60분 공부해볼까요?',alternative_action='5분 공부해볼까요?',
                rationale='현재 선택을 위한 후보예요.',confidence=.8,recommendation_kind='tradeoff',reassess_after_minutes=None)
            if choices:args.update(primary_action=choices[0],alternative_action=choices[1])
            output=dict(needs_action=True,actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',
                reason='Synthetic joint candidates',confidence=.8,requires_confirmation=False,execution_order=1,arguments=args)],
                used_evidence_refs=refs,needs_user_input=False,input_question=None,future_work=None)
            return SimpleNamespace(output_text=json.dumps(output,ensure_ascii=False),status='completed')
        project=production.project_lv4_decision
        def inspect(result,*args,**kwargs):
            pipelines.append(dict(result=result.model_dump(mode='json'),complete=getattr(result,'_evidence_inputs_complete',None),
                links=[dict(domain=x.domain,ref=x.evidence_ref,validity=x.validity,usage=x.usage) for x in result.evidence_read_links]))
            return project(result,*args,**kwargs)
        view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='Synthetic state')
        analysis=dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='true',NOIE_LV4_SHADOW_ENABLED='0'))
            stack.enter_context(patch.object(database,'SessionLocal',c.factory))
            stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
            stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='일반 응답입니다.'))
            for module in (main,integration):stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',return_value=list(memories)))
            stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=OrchestratorResult(needs_action=False,actions=[])))
            stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
            stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
            stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
            stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
            fake=SimpleNamespace(responses=SimpleNamespace(create=create))
            stack.enter_context(patch.object(production,'OpenAIRecommendationAdapter',return_value=OpenAIRecommendationAdapter(client=fake)))
            stack.enter_context(patch.object(production,'project_lv4_decision',side_effect=inspect))
            response=c.request('/chat',body or dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4())),expected)
        c.observations.append(dict(joint_input=text,model_input=captured,pipeline=pipelines,actual_model='NOT_RUN',
            model_calls=len(inputs),input_chars=[sum(len(m['content']) for m in x['input']) for x in inputs],
            schema_chars=[len(json.dumps(x['text']['format']['schema'])) for x in inputs],response=response))
        return response

    question='공부가 내 목표야. 지금은 공부를 짧게 시작하고 싶어. 피로와 다가오는 일정을 고려해 공부할지 쉴지 추천해줘.'
    def joint(c,prepared=False,body=None):
        if not prepared:setup(c)
        before=(len(c.rows(Schedule)),len(c.rows(BodyStateEvent)))
        value=say(c,question,body=body)
        c.assertIn('5분 공부해볼까요?',value['reply']);c.assertNotIn('60분 공부',value['reply'])
        c.assertIn('시간 범위',value['reply']);c.assertIn('공부 목표',value['reply']);c.assertIn('신체 부담',value['reply'])
        c.assertEqual(len(c.rows(Recommendation)),1);c.expected_recommendations=1
        c.assertEqual((len(c.rows(Schedule)),len(c.rows(BodyStateEvent))),before)
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        fingerprint=c.fingerprint()
        replay=say(c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
        c.assertEqual(replay,value);c.assertEqual(c.fingerprint(),fingerprint)

    def revised_schedule(c):
        setup(c);old=say(c,question);c.expected_recommendations=1
        schedule=c.rows(Schedule)[0];now=datetime.now(timezone.utc)
        with patch.object(schedule_executor,'SessionLocal',c.factory):
            create_action(c,'schedule','update_schedule',dict(schedule_id=str(schedule.id),expected_revision=schedule.revision,
                title='수업 변경',start_at=(now+timedelta(minutes=45)).isoformat(),end_at=(now+timedelta(minutes=105)).isoformat(),location=None),
                '수업을 45분 뒤로 변경해줘.',True)
        before=c.fingerprint()
        say(c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=old['request_id']),expected=409)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={old["user_message_id"]}')
        c.assertEqual(display.status_code,200);c.assertEqual((display.json()['state'],display.json()['reply']),('restricted',None))
        c.assertEqual(c.fingerprint(),before)
        new=say(c,question);c.assertIn('5분 공부해볼까요?',new['reply']);c.expected_recommendations=2
        c.assertNotEqual(old['reply'],new['reply']);c.assertEqual(c.rows(Schedule)[0].revision,2)

    def source_race(c):
        setup(c)
        def changed(c,payload):
            from models import Message
            with c.factory() as db:
                schedule=db.query(Schedule).one();db.get(Message,schedule.message_id).content='원래 일정 보고를 수정했어.';db.commit()
        before=len(c.rows(AgentAction));say(c,question,mutate=changed,expected=403)
        c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(len(c.rows(AgentAction)),before)

    def expired_window(c):
        setup(c);value=say(c,question);c.expected_recommendations=1
        import agent.chat_recommendation_binding as binding
        original=binding.validate_recovery_binding;failures=[]
        future=c.rows(Schedule)[0].start_at-timedelta(minutes=2)
        def advanced(*args,**kwargs):
            try:return original(*args,**{**kwargs,'now':future})
            except ValueError as error:failures.append(str(error));raise
        before=c.fingerprint()
        with patch.object(binding,'validate_recovery_binding',side_effect=advanced):
            say(c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
        c.assertIn('schedule_time_window_expired',failures);c.assertEqual(c.fingerprint(),before)
        c.observations.append(dict(logical_adoption_time=future.isoformat(),specific_rejection=failures,scope='Time injected at existing recovery validator; no global or database clock change'))

    def insufficient_time(c):
        setup(c);value=say(c,question,choices=('60분 공부해볼까요?','30분 공부해볼까요?'))
        c.assertNotIn('선택 후보:',value['reply']);c.assertNotIn('60분 공부',value['reply']);c.assertNotIn('30분 공부',value['reply'])
        c.assertEqual(c.rows(Recommendation),[])
        node=c.observations[-1]['pipeline'][0]['result']
        c.assertEqual(node['recommendation_opinion']['result_status'],'NEEDS_INPUT')

    def current_will(c):
        setup(c);value=say(c,'공부가 내 장기 목표지만 오늘은 쉬기로 했어. 추천은 필요 없어.')
        c.assertEqual(c.rows(Recommendation),[])
        c.assertEqual(c.observations[-1]['model_calls'],0)
        c.assertNotIn('공부해볼까요',value['reply'])

    def lost_response(c):
        setup(c);body=dict(text=question,conversation_id=str(c.cid),request_id=str(uuid4()))
        original=main.complete_chat_request
        def lost(*args,**kwargs):original(*args,**kwargs);raise main.AuthenticatedOwnershipError()
        with patch.object(main,'complete_chat_request',side_effect=lost):say(c,question,body=body,expected=403)
        c.expected_recommendations=1;c.assertEqual(len(c.rows(Recommendation)),1)
        value=say(c,question,body=body);c.assertIn('5분 공부해볼까요?',value['reply'])
        before=c.fingerprint();c.assertEqual(say(c,question,body=body),value);c.assertEqual(c.fingerprint(),before)

    def foreign(c):
        from auth_context import AuthPrincipal
        from agent.lv4.schedule_source import read_sources
        setup(c);value=say(c,question);c.expected_recommendations=1
        from models import Message
        original=c.principal;before=c.fingerprint();c.principal=AuthPrincipal(c.oid)
        counts=[len(c.rows(m)) for m in (Message,Schedule,BodyStateEvent,AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent)]
        try:
            with c.factory() as db:c.assertEqual(read_sources(db,c.oid,datetime.now(timezone.utc),question),())
            c.assertEqual(c.fingerprint(),before,'Foreign-owner source read must be read-only')
            say(c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=403)
        finally:c.principal=original
        c.assertEqual(counts,[len(c.rows(m)) for m in (Message,Schedule,BodyStateEvent,AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent)])
        c.observations.append(dict(foreign_read_empty=True,foreign_replay_http=403,domain_writes=0,
            full_database_unchanged=c.fingerprint()==before,scope='Common begin_chat may prepare the other user own default Conversation before rejecting a reused request key; not a domain write or source disclosure'))

    def history_conflict(c):
        from models import Memory,MemoryEvidence
        from memory_schemas import SelectedMemory
        from memory_use_policy_service import bind_provenance
        setup(c);text='나는 오전에 공부하는 것을 선호해.';mid=c.message(text)
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush();bind_provenance(db,memory);db.commit()
            selected=SelectedMemory(memory_id=memory.id,content=text,relevance=.95,confidence=.95,reason='Explicit same-topic preference',evidence_message_ids=frozenset({mid}))
        q='공부가 내 목표야. 예전 선호와 다르게 저녁에 공부하고 싶어. 피로와 다가오는 일정을 고려해 짧게 공부할지 추천해줘.'
        value=say(c,q,memories=[selected]);c.expected_recommendations=1
        c.assertIn('5분 공부해볼까요?',value['reply']);c.assertIn('과거 선호보다 이번에 명시한 선택',value['reply'])
        node=c.observations[-1]['pipeline'][0]
        c.assertEqual({x['domain'] for x in node['links']},{'body','schedule','memory'})
        c.assertTrue(node['complete']);c.assertNotIn('오전에 공부해',value['reply'])
        c.observations.append(dict(goal_basis='Current explicit user intent, not a persisted DreamGoal provider',memory_effect='Current preference overrides the contradictory historical period; no specific evening calendar booking'))

    def unsupported_guarantee(c):
        setup(c);value=say(c,question,choices=('5분 공부하면 성공을 보장합니다.','5분 공부해볼까요?'))
        c.assertNotIn('성공을 보장',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        node=c.observations[-1]['pipeline'][0]['result']
        c.assertIn('unverified_outcome_guarantee',{r['code'] for r in node['critic_opinion']['risks']})
        c.assertEqual(node['arbitrator_opinion']['result_status'],'NEEDS_INPUT')

    def cause_removed(c):
        setup(c);value=say(c,question,choices=('에너지가 높으니 5분 공부해볼까요?','5분 공부해볼까요?'))
        c.assertIn('5분 공부해볼까요?',value['reply']);c.assertNotIn('에너지가 높',value['reply'])
        c.assertEqual(len(c.rows(Recommendation)),1);c.expected_recommendations=1
        node=c.observations[-1]['pipeline'][0]['result']
        c.assertIn('unsupported_inference',{r['code'] for r in node['critic_opinion']['risks']})
        c.assertEqual(node['arbitrator_opinion']['result_status'],'OK')
        c.observations.append(dict(review='Actual existing Critic rule and Arbitrator cause removal, not injected opinions',
            public_reply=value['reply'],meaning='Safe action retained; unreported energy cause removed. Not a personalized-rationale success.'))

    def provider_failure(c):
        setup(c)
        import agent.lv4.schedule_source as source
        with patch.object(source,'read_sources',side_effect=RuntimeError('synthetic_read_failure')):value=say(c,question)
        c.assertEqual(c.observations[-1]['model_calls'],0);c.assertEqual(c.rows(Recommendation),[])
        c.assertNotIn('5분 공부',value['reply'])

    def permission(c):
        from models import Message,Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        setup(c);value=say(c,question);c.expected_recommendations=1
        schedule=c.rows(Schedule)[0]
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,schedule.message_id).content,metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=schedule.message_id));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                content_version=content_hash(memory.content),action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        before=c.fingerprint()
        say(c,question,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
        c.assertEqual(c.fingerprint(),before)

    def already_busy(c):
        setup(c);future=c.rows(Schedule)[0].start_at+timedelta(minutes=1)
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return future.astimezone(tz) if tz else future.replace(tzinfo=None)
        # 기존 Schedule은 그대로 두고 실제 시작 이후의 판단 시각만 주입합니다.
        with patch.object(production,'datetime',Clock):value=say(c,question)
        c.assertEqual(c.rows(Recommendation),[]);c.assertNotIn('선택 후보:',value['reply'])
        node=c.observations[-1]['pipeline'][0]['result']
        c.assertEqual(node['recommendation_opinion']['result_status'],'NEEDS_INPUT')
        c.observations.append(dict(planning_reference=future.isoformat(),scope='Production decision reference only; no global/DB clock override or past schedule mutation'))

    def batch_read(c):
        from sqlalchemy import event
        from agent.lv4.schedule_source import read_sources,read_source
        from agent.place_read_scope import read_scope
        setup(c);now=datetime.now(timezone.utc)
        with patch.object(schedule_executor,'SessionLocal',c.factory):
            for offset in (90,100):create_action(c,'schedule','create_schedule',dict(title=f'{offset}분 뒤 일정',
                start_at=(now+timedelta(minutes=offset)).isoformat(),end_at=(now+timedelta(minutes=offset+5)).isoformat(),location=None),
                f'{offset}분 뒤 일정을 저장해줘.',True)
        value=say(c,question);c.expected_recommendations=1;c.assertIn('5분 공부해볼까요?',value['reply'])
        queries=[];before=c.fingerprint();now=datetime.now(timezone.utc)
        def observe(conn,cursor,sql,*args):
            if 'ORDER BY schedules.start_at, schedules.id' in sql:queries.append(sql)
        event.listen(c.engine,'before_cursor_execute',observe)
        try:
            with c.factory() as db:
                with read_scope(db):
                    origins=read_sources(db,c.uid,now,question);c.assertEqual(len(origins),3)
                    for origin in origins:c.assertEqual(read_source(db,c.uid,origin.record_id,now,question),origin)
                    c.assertEqual(len(queries),1)
                with read_scope(db):read_sources(db,c.uid,now,question)
                c.assertEqual(len(queries),2)
        finally:event.remove(c.engine,'before_cursor_execute',observe)
        c.assertEqual(c.fingerprint(),before)
        c.observations.append(dict(schedule_records=3,selection_queries_per_clean_read=1,second_read_reverified=True,read_writes=0,
            scope='One batched existing selector within each clean reader, not a request/model-wide cache'))

    def direct_regressions(c):
        import unittest
        from run_critic_specialist_tests import CriticTests
        from run_arbitrator_specialist_tests import ArbitratorTests
        from run_context_bridge_tests import BridgeTests
        cases=[(CriticTests,'test_unknown_energy_cannot_infer_fatigue'),(CriticTests,'test_independent_axes_are_not_conflicts'),
            (CriticTests,'test_explicit_user_fatigue_supports_statement'),(CriticTests,'test_state_recommendation_conflict'),
            (CriticTests,'test_state_unsupported_statement'),(ArbitratorTests,'test_unsupported_cause_removed'),
            (ArbitratorTests,'test_unsplittable_unsupported'),(ArbitratorTests,'test_no_evidence_no_claim'),
            (ArbitratorTests,'test_unsubstantiated_critic'),(ArbitratorTests,'test_execute_excluded'),
            (ArbitratorTests,'test_actual_critic_unsupported'),(ArbitratorTests,'test_no_new_action'),
            (BridgeTests,'test_schedule_time_filter_precedes_limit')]
        failed=[]
        for cls,name in cases:
            result=unittest.TestResult();cls(name).run(result)
            c.observations.append(dict(unit=cls.__name__+'.'+name,status='PASS' if result.wasSuccessful() else 'FAIL',
                errors=[text for _,text in result.errors+result.failures]))
            failed.extend(result.errors+result.failures)
        c.assertEqual(failed,[])

    def report_before_question(c):
        from agent.lv4.state_specialist import interpret_state_transitions,state_review_issues
        now=datetime.now(timezone.utc)
        for utterance,expected in (
            ('몸이 피곤한데 쉴까?',True),('집중이 안 되는데 잠깐 쉬어볼까?',True),
            ('몸이 피곤한데?',False),('내 몸이 피곤한가?',False),
            ('친구가 피곤한데 나는 공부할까?',False),('만약 몸이 피곤한데도 공부한다면?',False),
            ('어제 몸이 피곤한데 오늘 공부할까?',False)):
            reports=interpret_state_transitions(None,reference_time=now,current_utterance=utterance)
            current=[r for r in reports if r.scope in {'current','persistent'}]
            c.assertEqual(bool(current),expected,(utterance,reports))
            c.observations.append(dict(utterance=utterance,current_self_report=bool(current),expected=expected))
        c.assertNotIn('unsupported',state_review_issues('몸이 피곤하니 잠깐 쉬어볼까요?',
            '몸이 피곤한데 쉴까?',None,reference_time=now))

    def capture(c):
        import hashlib
        setup(c);root=env['out'].parent;raw=c.engine.raw_connection()
        try:data=raw.driver_connection.serialize()
        finally:raw.close()
        with (root/'joint.sqlite').open('xb') as stream:stream.write(data)
        with (root/'joint.json').open('x',encoding='utf8') as stream:
            json.dump(dict(owner=str(c.uid),other=str(c.oid),conversation=str(c.cid),clock=datetime.now(timezone.utc).isoformat(),
                fingerprint=c.fingerprint(),sha256=hashlib.sha256(data).hexdigest(),
                body=dict(text=question,conversation_id=str(c.cid),request_id=str(uuid4()))),stream,ensure_ascii=False,indent=2)

    def same_snapshot(c):
        import hashlib
        from auth_context import AuthPrincipal
        root=env['out'].parent;data=(root/'joint.sqlite').read_bytes();metadata=json.loads((root/'joint.json').read_text('utf8'))
        c.assertEqual(hashlib.sha256(data).hexdigest(),metadata['sha256'])
        raw=c.engine.raw_connection()
        try:raw.driver_connection.deserialize(data)
        finally:raw.close()
        c.uid,c.oid,c.cid=map(UUID,(metadata['owner'],metadata['other'],metadata['conversation']))
        c.principal=AuthPrincipal(c.uid);c.assertEqual(c.fingerprint(),metadata['fingerprint'])
        frozen=datetime.fromisoformat(metadata['clock'])
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return frozen.astimezone(tz) if tz else frozen.replace(tzinfo=None)
        c.observations.append(dict(exact_fixture=metadata))
        with patch.object(production,'datetime',Clock):joint(c,True,metadata['body'])

    if env.get('joint_extension'):return env['joint_extension'](locals())
    result=dict(J01=joint,J02=revised_schedule,J03=source_race,J04=expired_window,J05=insufficient_time,
        J06=current_will,J07=lost_response,J08=foreign,J09=history_conflict,J10=unsupported_guarantee,
        J11=cause_removed,J12=provider_failure,J13=permission,J14=already_busy,J15=batch_read,
        RJ01=direct_regressions,RJ02=report_before_question)
    if env['requested']:result.update(JS01=capture,JS02=same_snapshot)
    return result


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
