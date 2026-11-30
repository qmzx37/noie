"""Adaptive purpose boundaries on RAM/ASGI; controlled routing is not model autonomy."""
import sys
from pathlib import Path


def cases(previous,env):
    from d3_synthesis_tests import cases as synthesis
    def extend(base):
        import json
        from contextlib import ExitStack
        from unittest.mock import patch
        from uuid import uuid4,UUID
        from models import Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,ThingReport,Message
        from agent.schemas import OrchestratorResult
        from agent.lv4.state_specialist import StateSpecialist
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        import chat_agent_integration_service as integration
        import main
        goal='내가 말한 개발 목표는 뭐였어?'
        obj='노트북 사용 경험은 어땠어?'
        judge='노트북 사용 경험을 참고해 구매나 교체를 추천해줘.'
        work='지금 10분 있어. 개발을 시작할지 쉴지 추천해줘.'

        def task(text,key,kind,phrase,source='current',deps=(),result_from=None):
            start=text.index(phrase)
            return dict(task_id=key,kind=kind,source=source,start=start,end=start+len(phrase),text=phrase,
                depends_on=list(deps),action_order=None,answer=True,tool='context',result_from=result_from)

        def plan(mode):
            if mode=='simple':return '안녕. 오늘은 그냥 대화하고 싶어.',None
            if mode=='current':
                text='지금은 10분밖에 없어. 개발을 시작할지 쉴지 추천해줘.'
                tasks=[task(text,'judge','judge',text)]
            elif mode=='read':
                text=obj;tasks=[task(text,'object','read',obj,'object')]
            elif mode in {'follow','missing','failed_read'}:
                first=obj if mode!='missing' else '휴대기기 사용 경험은 어땠어?'
                last='그 사물의 경험을 고려해 구매나 교체를 추천해줘.'
                text=first+' '+last
                tasks=[task(text,'object','read',first,'object'),task(text,'judge','judge',last,deps=['object'],result_from='object')]
            elif mode in {'dual','first_failure','budget','budget_bounded','budget_objects','omit_required','invalidate','loss','stale','recovery'}:
                last=work if mode!='budget_bounded' else '지금은 10분밖에 없어. 개발을 시작할지 쉴지 추천해줘.'
                if mode=='budget_objects':last='노트북은 계속 사용할지 별도로 추천해줘.'
                first=judge if mode!='omit_required' else '개발 목표와 노트북 사용 경험을 함께 고려해 구매나 교체를 추천해줘.'
                text=goal+' '+first+' '+last
                tasks=[task(text,'goal','read',goal,'goal'),task(text,'object_judge','judge',first,
                    deps=['goal'] if mode=='omit_required' else []),task(text,'work_judge','judge',last)]
            elif mode=='integrated':
                last='개발 목표와 노트북 사용 경험을 함께 고려해 구매나 교체를 추천해줘.'
                text=goal+' '+last;tasks=[task(text,'goal','read',goal,'goal'),task(text,'judge','judge',last,deps=['goal'])]
            else:
                text=judge;tasks=[task(text,'judge','judge',judge)]
            return text,dict(version='request-tasks-v2',tasks=tasks)

        def submit(c,mode='single',*,body=None,memories=(),expected=200,text_plan=None):
            text,graph=text_plan or plan(mode)
            raw=dict(needs_action=False,actions=[],task_plan=graph)
            prepared=integration.prepare_chat_recommendation;traces=[];calls=[];stages=[];reserves=[]
            def prepare(*a,**kw):
                with patch.object(integration,'orchestrate_with_openai',return_value=OrchestratorResult.model_validate(raw)):
                    value=prepared(*a,**kw)
                traces.append(getattr(value[0],'_task_runtime',None));return value
            def writer(data):
                calls.append(data);refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
                is_object=any(e['source_type']=='object' for e in data['recommendation_evidence'])
                if mode=='current':
                    return dict(needs_action=True,used_evidence_refs=refs,needs_user_input=False,input_question=None,future_work=None,
                        actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Current explicit purpose',
                            confidence=.8,requires_confirmation=False,execution_order=1,arguments=dict(primary_action='5분 개발해볼까요?',
                                alternative_action=None,rationale='현재 선택을 위한 후보예요.',confidence=.8,recommendation_kind='direct'))])
                if mode=='first_failure' and is_object:raise RuntimeError('controlled first independent judgment failure')
                if mode=='invalidate' and len(calls)==1:
                    with c.factory() as db:
                        report=c.rows(ThingReport)[0];db.get(Message,report.message_id).content='앞선 사물 경험 보고는 정정됐어.';db.commit()
                if is_object:
                    option=dict(operation='review_replacement' if mode in {'budget','budget_bounded','budget_objects'} else 'check_use',object_ref='object_0',
                        context_refs=[r for r in refs if r not in {'current','object_0'}])
                else:
                    option=dict(operation='start_activity',activity=dict(category='development',minutes=60 if mode in {'budget','budget_bounded'} else 5),
                        context_refs=[r for r in refs if r!='current'])
                if mode=='omit_required' and is_object:option['context_refs']=[r for r in option['context_refs'] if r!='goal_0']
                return dict(needs_action=True,actions=[],used_evidence_refs=refs,needs_user_input=False,input_question=None,
                    future_work=None,joint=dict(version='joint-judgment-v1',choices=[option]))
            import resource_budget
            reserve=resource_budget.reserve_reconsideration
            def counted():
                value=reserve();reserves.append(value);return value
            with ExitStack() as stack:
                from d3_joint_tests import providers
                stack.enter_context(providers(c))
                stack.enter_context(patch.object(integration,'prepare_chat_recommendation',side_effect=prepare))
                stack.enter_context(patch.object(resource_budget,'reserve_reconsideration',side_effect=counted))
                for name,cls in [('state',StateSpecialist),('critic',CriticSpecialist),('arbitrator',ArbitratorSpecialist)]:
                    run=cls._run
                    def observe(self,value,_run=run,_name=name):stages.append(_name);return _run(self,value)
                    stack.enter_context(patch.object(cls,'_run',observe))
                if mode=='failed_read':
                    import agent.lv4.object_context as objects
                    stack.enter_context(patch.object(objects,'read',side_effect=RuntimeError('controlled lookup failure')))
                value=base['h']['h']['structured'](c,text,writer,body=body,memories=list(memories),expected=expected)
            trace=traces[0].audit() if traces and traces[0] else None
            c.observations.append(dict(adaptive_mode=mode,task_trace=trace,model_calls=len(calls),model_inputs=calls,
                stages=stages,reconsideration_reservations=reserves,response=value,original_question=text))
            c.expected_recommendations=len(c.rows(Recommendation))
            return value,calls,stages,trace,reserves

        def setup(c):base['setup'](c)
        def simple(c):
            before=c.fingerprint();value,calls,stages,trace,_=submit(c,'simple')
            c.assertEqual(calls,[]);c.assertEqual(stages,[]);c.assertIsNone(trace)
            c.assertEqual(c.rows(Recommendation),[]);c.assertIsNotNone(value['analysis'])
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])

        def depth(c):
            setup(c);value,reads,stages,_,_=submit(c,'read')
            c.assertIn('발열',value['reply']);c.assertEqual(reads,[]);c.assertEqual(stages,[])
            value,calls,stages,_,_=submit(c)
            c.assertIn('발열',value['reply']);c.assertEqual(len(calls),1)
            c.assertIn('critic',stages);c.assertIn('arbitrator',stages)
            c.assertFalse(any(e['source_type']=='goal' for e in calls[0]['recommendation_evidence']))

        def integrated(c):
            setup(c);value,calls,stages,_,_=submit(c,'integrated')
            c.assertIn('과거에 선언한 개발 목표',value['reply']);c.assertIn('발열',value['reply'])
            c.assertTrue({'object_0','goal_0'}<=set(calls[0]['used_evidence_refs']) if 'used_evidence_refs' in calls[0] else
                {'object_0','goal_0'}<={e['evidence_ref'] for e in calls[0]['recommendation_evidence']})
            c.assertIn('critic',stages);c.assertIn('arbitrator',stages)

        def same_length(c):
            setup(c);text,graph=plan('integrated');plain='안녕.'+'.'*(len(text)-3)
            c.assertEqual(len(plain),len(text))
            _,simple_calls,simple_stages,_,_=submit(c,'simple',text_plan=(plain,None))
            value,complex_calls,stages,_,_=submit(c,'integrated')
            c.assertEqual(simple_calls,[]);c.assertEqual(simple_stages,[]);c.assertEqual(len(complex_calls),1)
            c.assertIn('과거에 선언한 개발 목표',value['reply']);c.assertIn('critic',stages)

        def unrelated(c):
            from models import Memory,MemoryEvidence
            from memory_use_policy_service import bind_provenance
            from memory_schemas import SelectedMemory
            setup(c);first,_,_,_,_=submit(c)
            text='친구의 노트북은 야외 관측용이라고 들었어.';mid=c.message(text)
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='fact',content=text,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush();bind_provenance(db,memory);db.commit();ident=memory.id
            second,calls,_,_,_=submit(c,memories=[SelectedMemory(memory_id=ident,content=text,relevance=.95,confidence=.95,
                reason='Adversarial irrelevant same-word memory',evidence_message_ids=frozenset({mid}))])
            c.assertEqual(first['reply'],second['reply']);c.assertNotIn('야외 관측',json.dumps(calls,ensure_ascii=False))

        def dual(c,mode='dual'):
            setup(c);value,calls,_,trace,_=submit(c,mode)
            c.assertIn('개발 역량',value['reply']);c.assertIn(judge,value['reply']);c.assertIn(work,value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertEqual(sum(v=='completed' for k,v in trace['tasks'].items() if k.endswith('_judge')),1)
            if mode=='first_failure':
                c.assertEqual(len(calls),2);c.assertIn('5분',value['reply']);c.assertEqual(trace['tasks']['object_judge'],'held')
            else:
                c.assertEqual(len(calls),1);c.assertIn('별도로',value['reply'])
                c.assertEqual(trace['tasks']['work_judge'],'needs_input')
            return value

        def follow(c):
            setup(c);value,calls,_,trace,_=submit(c,'follow')
            c.assertIn('발열',value['reply']);c.assertIn('구매·교체를 결정하기 전에',value['reply'])
            c.assertEqual(len(calls),1);c.assertEqual(trace['tasks']['judge'],'completed')
            c.assertIn(obj,calls[0]['current_user_utterance'])
            c.assertIn('그 사물의 경험',calls[0]['current_user_utterance'])
            c.assertEqual(len(c.rows(Recommendation)),1)
            return value

        def missing(c,failed=False):
            setup(c);value,calls,_,trace,_=submit(c,'failed_read' if failed else 'missing')
            c.assertEqual(calls,[]);c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(trace['tasks']['judge'],'blocked')
            if failed:c.assertIn('조회',value['reply'])
            else:c.assertIn('경험',value['reply']);c.assertIn('알려',value['reply'])

        def budget(c,mode='budget'):
            setup(c);value,calls,_,trace,reserves=submit(c,mode)
            c.assertEqual(len(calls),3);c.assertEqual(sum(reserves),1)
            c.assertIn('개발 역량',value['reply']);c.assertEqual(c.rows(Recommendation),[])
            c.assertTrue(all(trace['tasks'][key]=='held' for key in ('object_judge','work_judge')))

        def legacy_snapshot(c):
            import hashlib
            setup(c);value,_,_,_=base['send'](c,'dependent')
            conn=c.engine.raw_connection()
            try:data=conn.driver_connection.serialize()
            finally:conn.close()
            out=env['out'].parent
            (out/'legacy.sqlite').write_bytes(data)
            (out/'legacy.json').write_text(json.dumps(dict(uid=str(c.uid),oid=str(c.oid),cid=str(c.cid),
                sha256=hashlib.sha256(data).hexdigest(),fingerprint=c.fingerprint(),response=value,
                body=dict(text=obj+' '+goal,conversation_id=str(c.cid),request_id=value['request_id']))),encoding='utf8')

        def legacy(c):
            import hashlib
            from auth_context import AuthPrincipal
            out=env['out'].parent;data=(out/'legacy.sqlite').read_bytes();meta=json.loads((out/'legacy.json').read_text('utf8'))
            c.assertEqual(hashlib.sha256(data).hexdigest(),meta['sha256']);conn=c.engine.raw_connection()
            try:conn.driver_connection.deserialize(data)
            finally:conn.close()
            c.uid,c.oid,c.cid=map(UUID,(meta['uid'],meta['oid'],meta['cid']));c.principal=AuthPrincipal(c.uid)
            c.assertEqual(c.fingerprint(),meta['fingerprint']);before=c.fingerprint()
            value,models,_,_=base['send'](c,'dependent',body=meta['body'])
            c.assertEqual(value,meta['response']);c.assertEqual(models,[]);c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(legacy_database=meta['sha256'],exact_old_response=True,model_calls=0))

        def snapshot(c):
            setup(c);value,calls,_,_,_=submit(c,'invalidate',expected=403)
            c.assertEqual(len(calls),1);c.assertEqual(c.rows(Recommendation),[])
            c.assertNotIn('발열',json.dumps(value,ensure_ascii=False))

        def stale(c):
            value=dual(c);report=c.rows(ThingReport)[0]
            with c.factory() as db:db.get(Message,report.message_id).content='이전 사물 경험 원문을 정정했어.';db.commit()
            before=c.fingerprint();text,_=plan('dual')
            submit(c,'dual',body=dict(text=text,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.json()['state'],'restricted');c.assertIsNone(display.json()['reply']);c.assertEqual(c.fingerprint(),before)

        def recover_multi(c,lost=False):
            import os
            from datetime import datetime,timezone
            from sqlalchemy.exc import SQLAlchemyError
            import chat_persistence_service as persistence,chat_recovery_service as recovery,chat_request_lifecycle as lifecycle
            setup(c);text,_=plan('dual');body=dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()))
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=lambda db:datetime.now(timezone.utc)), \
                    patch.object(recovery,'database_now',side_effect=lambda db:datetime.now(timezone.utc)):
                if lost:
                    complete=main.complete_chat_request
                    def fail(*a,**kw):complete(*a,**kw);raise main.AuthenticatedOwnershipError()
                    with patch.object(main,'complete_chat_request',side_effect=fail):submit(c,'dual',body=body,expected=403)
                else:
                    insert=persistence._insert_chat_assistant
                    def fail(db,*a,**kw):insert(db,*a,**kw);raise SQLAlchemyError('controlled compound assistant rollback')
                    with patch.object(persistence,'_insert_chat_assistant',side_effect=fail):submit(c,'dual',body=body,expected=403)
                row=c.rows(Recommendation)[0];action=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                value=recovery.recover_chat_request(c.principal,UUID(body['request_id']))
                c.assertIn('별도로',value['reply']);c.assertIn('발열',value['reply'])
                c.assertEqual(c.rows(Recommendation)[0].id,row.id)
                current=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                c.assertEqual((current.id,current.attempt_count,current.result),(action.id,action.attempt_count,action.result))
                before=c.fingerprint();again,calls,stages,_,_=submit(c,'dual',body=body)
                c.assertEqual(again,value);c.assertEqual(calls,[]);c.assertEqual(stages,[]);c.assertEqual(c.fingerprint(),before)
                c.assertEqual(len(c.rows(Recommendation)),1)

        def required_failure(c):
            setup(c);value,calls,_,trace,_=submit(c,'omit_required')
            c.assertEqual(len(calls),2);c.assertEqual(trace['tasks']['object_judge'],'unavailable')
            c.assertEqual(trace['tasks']['work_judge'],'completed');c.assertIn('5분',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)

        def current(c):
            setup(c);value,calls,stages,trace,_=submit(c,'current')
            c.assertIn('5분 개발',value['reply']);c.assertEqual(len(calls),1)
            c.assertTrue(all(e['source_type']=='utterance' for e in calls[0]['recommendation_evidence']))
            c.assertEqual(trace['tasks']['judge'],'completed');c.assertEqual(len(c.rows(Recommendation)),1)
            return value

        tests=dict(AD01=simple,AD02=depth,AD03=integrated,AD04=same_length,
            AD05=base['condition'],AD06=unrelated,AD07=lambda c:base['judge'](c,'integrated'),AD08=dual,
            AD09=follow,AD10=missing,AD11=lambda c:dual(c,'first_failure'),AD12=budget,
            AD13=snapshot,AD14=base['approval'],AD15=base['recovery'],AD16=stale,
            ADEX=lambda c:missing(c,True),AD12B=lambda c:budget(c,'budget_bounded'),AD12C=lambda c:budget(c,'budget_objects'),
            ADR2=recover_multi,ADLOSS=lambda c:recover_multi(c,True),ADREQ=required_failure,ADCUR=current)
        if env['requested']:tests.update(ADOLD=legacy_snapshot,ADCOMPAT=legacy)
        expectations={key:fn.__name__ for key,fn in tests.items()}
        (env['out']/'EXPECTATIONS.json').write_text(json.dumps(dict(scope='Controlled routing/model, actual product API except reused explicit boundary checks',
            assertions='Original test code in d3_adaptive_tests.py; freeze before execution',cases=expectations,
            multi_receipt='NOT_IMPLEMENTED; one completed Recommendation plus explicit incomplete purposes'),indent=2),'utf8')
        return env['adaptive_extension'](locals()) if env.get('adaptive_extension') else tests
    return synthesis(previous,{**env,'synthesis_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
