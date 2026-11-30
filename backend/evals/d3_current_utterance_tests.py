"""Current utterance contracts on real RAM/ASGI with controlled model boundaries."""
import sys
from pathlib import Path


def cases(previous,env):
    from d3_adaptive_tests import cases as adaptive
    def extend(h):
        import json,os
        from contextlib import ExitStack
        from datetime import datetime,timedelta,timezone
        from unittest.mock import patch
        from uuid import UUID,uuid4
        from models import Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Memory,MemoryEvidence,Message,Activity,ThingReport,PlaceEvent
        from agent.schemas import OrchestratorResult
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        import chat_agent_integration_service as integration
        import main
        question='지금은 10분밖에 없어. 개발을 시작할지 쉴지 추천해줘.'
        structured=h['base']['h']['h']['structured']

        def free(data,minutes=5,category='개발'):
            return dict(needs_action=True,used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']],
                needs_user_input=False,input_question=None,future_work=None,actions=[dict(type='recommendation',
                    intent='suggest_recommendation',mode='suggest',reason='Controlled bounded current choice',confidence=.8,
                    requires_confirmation=False,execution_order=1,arguments=dict(primary_action=f'{minutes}분 {category}해볼까요?',
                        alternative_action=None,rationale='현재 선택을 위한 후보예요.',confidence=.8,recommendation_kind='direct'))])

        def joint(data,minutes=5,category='development',operation='start_activity'):
            refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
            return dict(needs_action=True,actions=[],used_evidence_refs=refs,needs_user_input=False,input_question=None,
                future_work=None,joint=dict(version='joint-judgment-v1',choices=[dict(operation=operation,
                    activity=dict(category=category,minutes=minutes),context_refs=[r for r in refs if r!='current'])]))

        def send(c,text=question,writer=free,*,body=None,memories=(),graph=None,expected=200):
            graph=graph or dict(version='request-tasks-v2',tasks=[h['task'](text,'judge','judge',text)])
            prepared=integration.prepare_chat_recommendation;calls=[];traces=[];roles=[]
            before=dict(daily=len(c.rows(DailyLifeEvent)),progress=len(c.rows(GoalProgressEvent)),memory=len(c.rows(Memory)),
                        recommendations=len(c.rows(Recommendation)),actions=len(c.rows(AgentAction)),
                        activity=len(c.rows(Activity)),thing=len(c.rows(ThingReport)),place=len(c.rows(PlaceEvent)))
            def prepare(*a,**kw):
                raw=OrchestratorResult(needs_action=False,actions=[],task_plan=graph)
                with patch.object(integration,'orchestrate_with_openai',return_value=raw):value=prepared(*a,**kw)
                traces.append(value[0]._task_runtime);return value
            def generate(data):
                value=writer(data);calls.append(dict(input=data,output=value));return value
            from d3_joint_tests import providers
            with ExitStack() as stack:
                stack.enter_context(providers(c))
                stack.enter_context(patch.object(integration,'prepare_chat_recommendation',side_effect=prepare))
                for name,cls in [('critic',CriticSpecialist),('arbitrator',ArbitratorSpecialist)]:
                    run=cls._run
                    def observe(self,value,_run=run,_name=name):roles.append(_name);return _run(self,value)
                    stack.enter_context(patch.object(cls,'_run',observe))
                response=structured(c,text,generate,body=body,memories=list(memories),expected=expected)
            after=dict(daily=len(c.rows(DailyLifeEvent)),progress=len(c.rows(GoalProgressEvent)),memory=len(c.rows(Memory)),
                       recommendations=len(c.rows(Recommendation)),actions=len(c.rows(AgentAction)),
                       activity=len(c.rows(Activity)),thing=len(c.rows(ThingReport)),place=len(c.rows(PlaceEvent)))
            domains=('daily','progress','memory','activity','thing','place')
            c.assertEqual([before[k] for k in domains],[after[k] for k in domains])
            c.assertEqual(after['actions']-before['actions'],after['recommendations']-before['recommendations'])
            c.expected_recommendations=after['recommendations']
            trace=traces[0].audit() if traces and traces[0] else None
            c.observations.append(dict(current_utterance=text,graph=graph,candidates=calls,roles=roles,trace=trace,
                response=response,before=before,after=after,actual_model='NOT_RUN'))
            return response,calls,trace

        def no_memory(c):
            value,calls,trace=send(c)
            c.assertIn('5분 개발',value['reply']);c.assertEqual(len(calls),1)
            c.assertEqual(trace['tasks']['judge'],'completed');c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertEqual({e['source_type'] for e in calls[0]['input']['recommendation_evidence']},{'utterance'})
            source=next(m for m in c.rows(Message) if str(m.id)==value['user_message_id'])
            c.assertEqual(datetime.fromisoformat(calls[0]['input']['utterance_reported_at']),source.created_at)
            before=c.fingerprint();again,models,_=send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(again,value);c.assertEqual(models,[]);c.assertEqual(c.fingerprint(),before)
            return value

        def current_state(c):
            text='지금 피곤하지만 개발을 하고 싶어. 개발을 시작할지 쉴지 추천해줘.'
            value,calls,trace=send(c,text,writer=joint)
            c.assertIn('5분',value['reply']);c.assertIn('무리가 없다면',value['reply'])
            c.assertNotIn('수행할 수 없',value['reply']);c.assertEqual(trace['tasks']['judge'],'completed')
            c.assertEqual(len(calls),1)

        def preference(c):
            from memory_use_policy_service import bind_provenance
            from memory_schemas import SelectedMemory
            original='나는 아침에 공부하기를 선호해.';mid=c.message(original)
            with c.factory() as db:
                m=Memory(user_id=c.uid,kind='preference',content=original,metadata_={});db.add(m);db.flush()
                db.add(MemoryEvidence(memory_id=m.id,message_id=mid));db.flush();bind_provenance(db,m);db.commit();ident=m.id
            text='과거 공부 선호보다 지금은 개발을 하고 싶어. 개발을 시작할지 추천해줘.'
            value,calls,_=send(c,text,writer=joint,memories=[SelectedMemory(memory_id=ident,content=original,relevance=.95,
                confidence=.95,reason='Controlled conflicting past preference',evidence_message_ids=frozenset({mid}))])
            c.assertIn('개발',value['reply']);c.assertIn('5분',value['reply']);c.assertNotIn('공부를 시작',value['reply'])
            c.assertEqual(c.rows(Memory)[0].content,original);c.assertEqual(len(calls),1)

        def schedule(c):
            import agent.create_schedule_executor as executor
            now=datetime.now(timezone.utc);text='다가오는 일정을 고려해서 지금은 10분밖에 없어. 개발을 시작할지 추천해줘.'
            mid=c.message('2분 뒤 수업 일정을 저장해줘.')
            args=dict(title='수업',start_at=(now+timedelta(minutes=2)).isoformat(),end_at=(now+timedelta(minutes=32)).isoformat(),location=None)
            action=dict(type='schedule',intent='create_schedule',mode='execute',reason='Explicit synthetic selection',confidence=.95,
                        requires_confirmation=True,execution_order=1,arguments=args)
            with patch.object(executor,'SessionLocal',c.factory):
                plans=c.request('/agent/tool-plan',dict(actions=[action]))['plans']
                row=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(mid),plans=plans),201)[0]
                c.request(f'/agent/actions/{row["action_id"]}/confirm',dict(user_id=str(c.uid),confirmation_id=row['confirmation_id']))
                c.request(f'/agent/actions/{row["action_id"]}/execute',dict(user_id=str(c.uid)))
            value,calls,trace=send(c,text,writer=joint)
            c.assertNotIn('5분 동안',value['reply']);c.assertEqual(c.rows(Recommendation),[])
            c.assertTrue(any(e['source_type']=='schedule' for e in calls[0]['input']['recommendation_evidence']))

        def missing(c):
            value,calls,trace=send(c,writer=lambda data:joint(data,minutes=None))
            c.assertIn('시간 범위',value['reply']);c.assertEqual(c.rows(Recommendation),[])
            c.assertNotIn('알려주실래요',value['reply']);c.assertIn('제안 후보의 소요',value['reply'])
            c.assertEqual(len(calls),1)

        def nonfacts(c):
            for text in ('만약 시간이 10분 있다면 개발을 추천해줘.',
                         '친구는 지금 10분밖에 없어. 친구의 개발 계획을 추천해줘.',
                         '"지금은 10분밖에 없어. 개발할래"라는 예문을 설명해줘.'):
                value,calls,_=send(c,text,writer=joint)
                c.assertNotIn('확인된 시간 제약',value['reply']);c.assertEqual(c.rows(Recommendation),[])

        def source(c,contract=False):
            value=no_memory(c)
            with c.factory() as db:db.get(Message,UUID(value['user_message_id'])).content='앞선 요청은 철회했어.';db.commit()
            before=c.fingerprint()
            send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.observations.append(dict(display_status=display.status_code,display=display.json()))
            if contract:
                c.assertEqual((display.status_code,display.json()),(409,dict(detail='suggest_display_unavailable')))
            else:c.assertEqual((display.json()['state'],display.json()['reply']),('restricted',None))
            c.assertEqual(c.fingerprint(),before)

        def independent(c):
            first='지금은 2분밖에 없어. 공부를 추천해줘.';text=first+' '+question
            graph=dict(version='request-tasks-v2',tasks=[h['task'](text,'first','judge',first),h['task'](text,'second','judge',question)])
            def writer(data):
                return joint(data,minutes=60,category='study') if data['current_user_utterance']==first else free(data)
            value,calls,trace=send(c,text,writer=writer,graph=graph)
            c.assertEqual(len(calls),3);c.assertEqual(trace['tasks'],dict(first='held',second='completed'))
            c.assertIn('5분 개발',value['reply']);c.assertNotIn('60분',value['reply']);c.assertEqual(len(c.rows(Recommendation)),1)

        def repair(c):
            outputs=[]
            def writer(data):
                outputs.append(data);return joint(data,minutes=60 if len(outputs)==1 else 5)
            value,calls,trace=send(c,writer=writer)
            c.assertEqual(len(calls),2);c.assertEqual(calls[0]['input']['current_user_utterance'],calls[1]['input']['current_user_utterance'])
            c.assertEqual(calls[0]['input']['utterance_reported_at'],calls[1]['input']['utterance_reported_at'])
            c.assertIn('5분',value['reply']);c.assertNotIn('60분',value['reply']);c.assertEqual(len(c.rows(Recommendation)),1)

        def recover(c,lost=False):
            import chat_persistence_service as persistence,chat_recovery_service as recovery,chat_request_lifecycle as lifecycle
            from sqlalchemy.exc import SQLAlchemyError
            body=dict(text=question,conversation_id=str(c.cid),request_id=str(uuid4()))
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=lambda db:datetime.now(timezone.utc)), \
                    patch.object(recovery,'database_now',side_effect=lambda db:datetime.now(timezone.utc)):
                if lost:
                    complete=main.complete_chat_request
                    def fail(*a,**kw):complete(*a,**kw);raise main.AuthenticatedOwnershipError()
                    with patch.object(main,'complete_chat_request',side_effect=fail):send(c,body=body,expected=403)
                else:
                    insert=persistence._insert_chat_assistant
                    def fail(db,*a,**kw):insert(db,*a,**kw);raise SQLAlchemyError('controlled current-utterance assistant rollback')
                    with patch.object(persistence,'_insert_chat_assistant',side_effect=fail):send(c,body=body,expected=403)
                row=c.rows(Recommendation)[0];action=c.rows(AgentAction)[0]
                value=recovery.recover_chat_request(c.principal,UUID(body['request_id']));c.assertIn('5분 개발',value['reply'])
                c.assertEqual(c.rows(Recommendation)[0].id,row.id)
                current=c.rows(AgentAction)[0];c.assertEqual((current.id,current.attempt_count,current.result),(action.id,action.attempt_count,action.result))
                before=c.fingerprint();again,calls,_=send(c,body=body)
                c.assertEqual(again,value);c.assertEqual(calls,[]);c.assertEqual(c.fingerprint(),before)

        def expired(c):
            value=no_memory(c)
            import agent.current_utterance_judgment as current
            future=datetime.now(timezone.utc)+timedelta(minutes=6);before=c.fingerprint()
            with patch.object(current,'now_utc',return_value=future):
                send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
                display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
                c.assertEqual((display.json()['state'],display.json()['reply']),('restricted',None))
            c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(validation_clock=future.isoformat(),original_time_budget_minutes=10,proposed_minutes=5,expired_for_full_timebox=True))

        def false_claim(c):
            def writer(data):
                value=free(data);value['actions'][0]['arguments']['primary_action']='복구에 성공했으니 개발해볼까요?';return value
            value,calls,_=send(c,writer=writer);c.assertNotIn('복구에 성공',value['reply']);c.assertEqual(c.rows(Recommendation),[])

        def mutation(c):
            def writer(data):
                with c.factory() as db:
                    row=next(m for m in c.rows(Message) if m.role=='user' and m.content==question)
                    db.get(Message,row.id).content='앞선 현재 요청을 철회했어.';db.commit()
                return joint(data,minutes=60)
            value,calls,_=send(c,writer=writer,expected=403)
            c.assertEqual(len(calls),1);c.assertEqual(c.rows(Recommendation),[])

        def time_semantics(c):
            h['setup'](c);before=len(c.rows(DailyLifeEvent));value,calls,_,trace,reserves=h['submit'](c,'budget')
            c.assertEqual(len(calls),3);c.assertEqual(sum(reserves),1);c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertIn('60분을 낼 수 있고',value['reply']);c.assertNotIn('확인된 10분',value['reply'])
            c.assertEqual(len(c.rows(DailyLifeEvent)),before);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(semantic_contract='Reported10 is not an explicit maximum; proposed60 is conditional, not elapsed/scheduled/completed time',
                clocks=[d['reference_time'] for d in calls],timezone='Aware UTC adapter reference; no frozen clock or stored Schedule in this Fixture'))

        def elapsed(c,typed=False):
            begin=main.begin_chat_request
            def older(*a,**kw):
                value=begin(*a,**kw)
                if value.context and value.cached_response is None:
                    with c.factory() as db:
                        source=db.get(Message,value.context.user_message_id)
                        source.created_at=datetime.now(timezone.utc)-timedelta(minutes=6);db.commit()
                        c.observations.append(dict(report_time=source.created_at.isoformat(),routing_delay_minutes=6,
                            injection='Owned original report timestamp represents time elapsed before recommendation, not global clock change'))
                return value
            with patch.object(main,'begin_chat_request',side_effect=older):value,calls,trace=send(c,writer=joint if typed else free)
            c.assertNotIn('5분 개발',value['reply']);c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(len(calls),1)

        def changed_clock(c):
            value=no_memory(c)
            with c.factory() as db:
                source=db.get(Message,UUID(value['user_message_id']));source.created_at+=timedelta(seconds=1);db.commit()
            before=c.fingerprint()
            send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual((display.json()['state'],display.json()['reply']),('restricted',None));c.assertEqual(c.fingerprint(),before)

        tests={**h['tests'], 'CU01':no_memory,'CU02':current_state,'CU03':preference,'CU04':schedule,
            'CU05':h['tests']['AD03'],'CU06':missing,'CU07':nonfacts,'CU08':source,'CU09':independent,
            'CU10':false_claim,'CU11':repair,'CU12':recover,'CULOSS':lambda c:recover(c,True),'CUEXPIRE':expired,
            'CU08A':lambda c:source(c,True),'CUMUTATE':mutation,'AD12S':time_semantics,'CUELAPSED':elapsed,
            'CUELAPSEDJ':lambda c:elapsed(c,True),'CUCLOCK':changed_clock}
        (env['out']/'CU_EXPECTATIONS.json').write_text(json.dumps(dict(
            scope='Actual RAM/ASGI; controlled routing/model, not autonomous model understanding',
            cases={k:v.__name__ for k,v in tests.items() if k.startswith('CU')},
            assertions='d3_current_utterance_tests.py original source retained; original AD12/B/CUR are imported unchanged',
            current_evidence='Exact Message/task spans; not a new Memory or execution permission'),ensure_ascii=False,indent=2),'utf8')
        return env['current_extension'](locals()) if env.get('current_extension') else tests
    return adaptive(previous,{**env,'adaptive_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
