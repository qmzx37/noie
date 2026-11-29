"""Independent answers and one existing judgment through real RAM/ASGI /chat."""
import sys
from pathlib import Path


def cases(previous, env):
    from d3_joint_tests import object_cases

    def extend(h):
        from contextlib import ExitStack
        from unittest.mock import patch
        from uuid import uuid4
        from models import Recommendation, Message, ThingReport, DailyLifeEvent, GoalProgressEvent
        from agent.schemas import OrchestratorResult
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from agent.lv4.state_specialist import StateSpecialist
        import chat_agent_integration_service as integration
        import main

        first = '노트북 사용 경험은 어땠어?'
        second = '내가 말한 개발 목표는 뭐였어?'

        def nodes(text, judge=False, chain=False, pending=False, dependent=False):
            def task(key, kind, phrase, source='current', deps=(), answer=True, tool='context', result_from=None):
                start=text.index(phrase)
                return dict(task_id=key,kind=kind,source=source,start=start,end=start+len(phrase),text=phrase,
                    depends_on=list(deps),action_order=None,answer=answer,tool=tool,result_from=result_from)
            tasks=[task('object','read',first,'object'),task('goal','read',second,'goal',deps=['object'] if dependent else [])]
            if chain:
                tasks[1]=task('detail','read',second,'object',deps=['object'],tool='object_detail',result_from='object')
            actions=[]
            if judge:
                tasks=[task('goal','read',first,'goal'),task('judge','judge',second)]
            if pending:
                actions=[dict(type='relationship',intent='update_relationship_status',mode='execute',reason='Explicit change request',
                    confidence=.9,requires_confirmation=True,execution_order=1,arguments=None)]
                tasks[1]=task('change','change',second,'relationship')
                tasks[1]['action_order']=1
            return dict(needs_action=bool(actions),actions=actions,task_plan=dict(version='request-tasks-v2',tasks=tasks))

        def send(c, mode='read', body=None, expected=200):
            nonlocal first,second
            old_first,old_second=first,second
            judgment_modes={'judge','repair','repeat','integrated','condition','omit_goal','model_failure'}
            if mode in judgment_modes:
                first='내가 말한 개발 목표는 뭐였어?'
                second='노트북 사용 경험을 참고해 구매나 교체를 추천해줘.'
            if mode in {'integrated','condition','omit_goal'}:
                second='개발 목표와 노트북 사용 경험을 함께 고려해 구매나 교체를 추천해줘.'
            if mode=='chain':second='그 사물의 사용 경험을 더 확인해줘.'
            if mode=='pending':second='그 친구와의 관계 기록을 바꿔줘.'
            if mode in {'record','record_failure','record_judge'}:
                first='지금 몸이 피곤해.';second='노트북 사용 경험은 어땠어?'
            if mode=='record_judge':second='피곤한 몸 상태와 노트북 사용 경험을 고려해 구매나 교체를 추천해줘.'
            text=first+' '+second
            raw=nodes(text,judge=mode in judgment_modes,chain=mode=='chain',pending=mode=='pending',dependent=mode=='dependent')
            if mode in {'integrated','condition','omit_goal'}:raw['task_plan']['tasks'][-1]['depends_on']=['goal']
            if mode=='bad_tool':raw['task_plan']['tasks'][0]['tool']='arbitrary_network_execute'
            if mode=='bad_arguments':raw['task_plan']['tasks'][0]['identity_id']=str(uuid4())
            if mode in {'record','record_failure','record_judge'}:
                raw['actions']=[dict(type='body_state',intent='record_body_state',mode='record',reason='Explicit current report',
                    confidence=.95,requires_confirmation=False,execution_order=1,arguments=dict(fatigue=.85,confidence=.95))]
                raw['needs_action']=True
                raw['task_plan']['tasks'][0].update(kind='record',source='body',action_order=1)
                raw['task_plan']['tasks'][1]['source']='object'
                if mode=='record_judge':raw['task_plan']['tasks'][1].update(kind='judge',source='current',depends_on=['object'])
            prepare=integration.prepare_chat_recommendation
            models=[];stages=[];saved=[]
            def routed(*a,**kw):return OrchestratorResult.model_validate(raw)
            def prepared(*a,**kw):
                if mode=='adapter':
                    import os,json
                    from types import SimpleNamespace
                    import agent.orchestrator as orchestrator
                    calls=[]
                    def create(**kwargs):
                        calls.append(kwargs)
                        return SimpleNamespace(status='completed',output_text=json.dumps(raw,ensure_ascii=False))
                    with patch.dict(os.environ,OPENAI_API_KEY='synthetic-not-a-credential'), \
                            patch.object(orchestrator,'OpenAI',return_value=SimpleNamespace(responses=SimpleNamespace(create=create))), \
                            patch.object(integration,'orchestrate_with_openai',orchestrator.orchestrate_with_openai):value=prepare(*a,**kw)
                    c.assertEqual(len(calls),1);c.observations.append(dict(routing_adapter=calls,actual_model='NOT_RUN'))
                else:
                    with patch.object(integration,'orchestrate_with_openai',side_effect=routed):value=prepare(*a,**kw)
                saved.append(getattr(value[0],'_task_runtime',None));return value
            def writer(data):
                attempt=len(models);models.append(data)
                if mode=='model_failure':raise RuntimeError('controlled recommendation boundary failure')
                refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
                if mode in {'integrated','condition'}:c.assertIn('goal_0',refs)
                import json
                current=next((json.loads(e['summary'])['current'] for e in data['recommendation_evidence'] if e['source_type']=='object'),{})
                option=dict(operation='review_replacement' if mode in {'repair','repeat'} and (not attempt or mode=='repeat') else 'check_use',
                    object_ref='object_0',place=None,context_refs=[r for r in refs if r not in {'current','object_0'}])
                if mode=='condition' and current.get('condition')=='working':option['operation']='continue_use'
                if mode=='omit_goal':option['context_refs']=[r for r in option['context_refs'] if r!='goal_0']
                return dict(needs_action=True,actions=[],needs_user_input=False,input_question=None,future_work=None,
                    used_evidence_refs=refs,joint=dict(version='joint-judgment-v1',choices=[option]))
            with ExitStack() as stack:
                from d3_joint_tests import providers
                stack.enter_context(providers(c))
                if mode in {'record','record_failure','record_judge'}:
                    import agent.record_body_state_executor as body_executor
                    stack.enter_context(patch.object(body_executor,'SessionLocal',c.factory))
                if mode=='record_failure':
                    executor=stack.enter_context(patch.object(integration,'execute_action',side_effect=RuntimeError('controlled record failure')))
                import traceback
                try:
                    import agent.task_response as composition
                except ModuleNotFoundError:pass
                else:
                    original_compose=composition.compose
                    def inspect_compose(*a,**kw):
                        try:return original_compose(*a,**kw)
                        except Exception:
                            c.observations.append(dict(composition_error=traceback.format_exc()));raise
                    stack.enter_context(patch.object(composition,'compose',side_effect=inspect_compose))
                    original_complete=main.complete_chat_request
                    def inspect_complete(*a,**kw):
                        try:return original_complete(*a,**kw)
                        except Exception:
                            c.observations.append(dict(completion_error=traceback.format_exc()));raise
                    stack.enter_context(patch.object(main,'complete_chat_request',side_effect=inspect_complete))
                stack.enter_context(patch.object(integration,'prepare_chat_recommendation',side_effect=prepared))
                for name,cls in [('state',StateSpecialist),('critic',CriticSpecialist),('arbitrator',ArbitratorSpecialist)]:
                    original=cls._run
                    def observe(self,request,_original=original,_name=name):
                        stages.append(_name);return _original(self,request)
                    stack.enter_context(patch.object(cls,'_run',observe))
                if mode in {'failure','dependent'}:
                    import agent.lv4.object_context as objects
                    stack.enter_context(patch.object(objects,'read',side_effect=RuntimeError('controlled independent read failure')))
                if mode in {'preseal','preseal_policy'}:
                    try:
                        import agent.task_response as composition
                    except ModuleNotFoundError:pass
                    else:
                        seal=composition.seal_parts
                        def changed(*a,**kw):
                            with c.factory() as db:
                                if mode=='preseal_policy':
                                    from models import Memory
                                    from memory_use_policy_service import update_policy,content_hash
                                    from memory_schemas import MemoryUsePolicyRequest
                                    row=c.rows(Memory)[0]
                                    update_policy(db,c.principal,row.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                                        expected_use_policy_revision=row.use_policy_revision,content_version=content_hash(row.content),
                                        action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
                                else:
                                    row=c.rows(ThingReport)[0];db.get(Message,row.message_id).content='이전 사물 보고는 정정됐어.';db.commit()
                            return seal(*a,**kw)
                        stack.enter_context(patch.object(composition,'seal_parts',side_effect=changed))
                try:value=h['h']['structured'](c,text,writer,body=body,expected=expected,memories=[])
                finally:first,second=old_first,old_second
            trace=saved[0].audit() if saved and saved[0] else None
            if mode=='record_failure':c.assertEqual(executor.call_count,1,'No failed Record background retry')
            c.observations.append(dict(task_trace=trace,model_inputs=models,model_calls=len(models),stages=stages))
            c.expected_recommendations=len(c.rows(Recommendation))
            return value,models,stages,trace

        def setup(c):
            h['setup'](c)
            c.domain_before=[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent,ThingReport)]

        def read(c):
            setup(c);value,models,stages,trace=send(c)
            c.assertIn('발열',value['reply']);c.assertIn('개발 역량',value['reply'])
            c.assertIn('노트북 사용 경험은 어땠어?',value['reply']);c.assertIn('내가 말한 개발 목표는 뭐였어?',value['reply'])
            c.assertEqual(models,[]);c.assertEqual(stages,[]);c.assertIsNone(value['analysis'])
            c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(c.domain_before,[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent,ThingReport)])
            return value

        def partial(c,mode='failure'):
            setup(c);value,models,_,trace=send(c,mode)
            c.assertIn('개발 역량',value['reply']);c.assertNotIn('발열',value['reply']);c.assertEqual(models,[])
            c.assertIn('확인',value['reply']);c.assertIsNotNone(trace)

        def dependent(c):
            setup(c);value,models,_,trace=send(c,'dependent')
            c.assertNotIn('개발 역량',value['reply']);c.assertNotIn('발열',value['reply'])
            c.assertEqual(trace['tasks']['goal'],'blocked');c.assertEqual(models,[])

        def pending(c):
            setup(c);value,models,_,trace=send(c,'pending')
            c.assertIn('발열',value['reply']);c.assertIn('승인',value['reply'])
            c.assertEqual(trace['tasks']['change'],'approval_required');c.assertEqual(models,[])

        def judge(c,mode='judge'):
            setup(c);value,models,stages,trace=send(c,mode)
            c.assertIn('개발 역량',value['reply']);c.assertIn('발열',value['reply'])
            c.assertIn('구매·교체를 결정하기 전에',value['reply'])
            c.assertEqual(len(models),2 if mode=='repair' else 1)
            if mode not in {'integrated','condition'}:
                c.assertTrue(all(not any(e['source_type']=='goal' for e in v['recommendation_evidence']) for v in models))
            else:
                c.assertIn('과거에 선언한 개발 목표',value['reply'])
                c.assertTrue(all(any(e['source_type']=='goal' for e in v['recommendation_evidence']) for v in models))
            c.assertEqual(len(c.rows(Recommendation)),1)
            return value

        def chain(c):
            setup(c);value,models,_,trace=send(c,'chain')
            c.assertIn('발열',value['reply']);c.assertIn('그 사물의 사용 경험',value['reply'])
            c.assertEqual(trace['tasks']['detail'],'completed');c.assertEqual(models,[])
            c.assertIn('object_detail',str(trace))

        def stale(c):
            value=read(c);row=c.rows(ThingReport)[0]
            with c.factory() as db:db.get(Message,row.message_id).content='원문 사용을 철회했어.';db.commit()
            before=c.fingerprint()
            send(c,body=dict(text=first+' '+second,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.json()['state'],'restricted');c.assertIsNone(display.json()['reply'])
            c.assertEqual(c.fingerprint(),before)

        def replay(c):
            value=judge(c,'repair');before=c.fingerprint()
            text='내가 말한 개발 목표는 뭐였어? 노트북 사용 경험을 참고해 구매나 교체를 추천해줘.'
            again,models,_,_=send(c,'repair',body=dict(text=text,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(value,again);c.assertEqual(models,[]);c.assertEqual(c.fingerprint(),before)

        def condition(c):
            setup(c);before,_,_,_=send(c,'condition')
            c.assertIn('구매·교체를 결정하기 전에',before['reply'])
            h['say'](c,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
            after,models,_,_=send(c,'condition')
            c.assertIn('사용을 이어가며',after['reply']);c.assertIn('현재 정상 작동 보고',after['reply'])
            c.assertNotIn('지금도 고장이라고',after['reply']);c.assertEqual(len(models),1)
            c.assertEqual(len(c.rows(Recommendation)),2)

        def required(c):
            setup(c);value,models,_,trace=send(c,'omit_goal')
            c.assertEqual(len(models),1);c.assertEqual(trace['tasks']['goal'],'completed')
            c.assertEqual(trace['tasks']['judge'],'unavailable');c.assertEqual(c.rows(Recommendation),[])
            c.assertIn('개발 역량',value['reply']);c.assertNotIn('선택 후보:',value['reply'])

        def invalid_tool(c):
            setup(c)
            from models import AgentAction
            before=len(c.rows(AgentAction))
            for mode in ('bad_tool','bad_arguments'):
                _,models,_,trace=send(c,mode)
                c.assertIsNone(trace);c.assertEqual(models,[])
                c.assertEqual(len(c.rows(AgentAction)),before);c.assertEqual(c.rows(Recommendation),[])

        def approval(c):
            from a2_arbitrator_product_tests import cases as approval_cases
            approval_cases(previous,env)['AR15'](c)
            c.observations.append(dict(contract='DS15 reuses unchanged AR15 real Gateway/confirm/execute assertion'))

        def adapter(c):
            setup(c);value,models,_,trace=send(c,'adapter')
            c.assertIn('발열',value['reply']);c.assertIn('개발 역량',value['reply'])
            c.assertEqual(models,[]);c.assertEqual(trace['tasks']['goal'],'completed')

        def loss(c):
            setup(c);body=dict(text=first+' '+second,conversation_id=str(c.cid),request_id=str(uuid4()))
            complete=main.complete_chat_request
            def lost(*a,**kw):complete(*a,**kw);raise main.AuthenticatedOwnershipError()
            with patch.object(main,'complete_chat_request',side_effect=lost):send(c,body=body,expected=403)
            before=c.fingerprint();value,models,_,_=send(c,body=body)
            c.assertIn('발열',value['reply']);c.assertEqual(models,[]);c.assertEqual(c.fingerprint(),before)

        def isolated(c):
            from memory_use_policy_service import independent_read_scope,usage_scope,MemoryUseDenied
            from private_model_access import require_private_model_access,PrivateModelAccessDenied
            with usage_scope(c.uid,'RECOMMENDATION',c.factory):
                with c.assertRaises(MemoryUseDenied):
                    with independent_read_scope(c.oid,'RECOMMENDATION'):pass
                with independent_read_scope(c.uid,'RECOMMENDATION'):
                    with c.assertRaises(PrivateModelAccessDenied):require_private_model_access()

        def record(c,failed=False):
            from models import BodyStateEvent
            setup(c);before=len(c.rows(BodyStateEvent))
            value,models,_,trace=send(c,'record_failure' if failed else 'record')
            c.assertIn('발열',value['reply']);c.assertEqual(models,[])
            c.assertEqual(trace['tasks']['object'],'failed' if failed else 'completed')
            c.assertEqual(len(c.rows(BodyStateEvent)),before+int(not failed))
            c.assertEqual(c.rows(Recommendation),[])
            if failed:c.assertNotIn('보고를 기록했어요',value['reply'])
            else:c.assertIn('보고를 기록했어요',value['reply'])

        def marker(c):
            value=read(c)
            from models import ChatRequestRecord
            from uuid import UUID
            with c.factory() as db:
                request=db.get(ChatRequestRecord,UUID(value['request_id']))
                assistant=db.get(Message,request.assistant_message_id)
                assistant.metadata_={k:v for k,v in assistant.metadata_.items() if k not in {'task_response_v1','recommendation_decision'}}
                db.commit()
            before=c.fingerprint()
            send(c,body=dict(text=first+' '+second,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            c.assertEqual(c.fingerprint(),before)

        def exhausted(c):
            setup(c);value,models,_,trace=send(c,'repeat')
            c.assertEqual(len(models),2);c.assertIn('개발 역량',value['reply'])
            c.assertNotIn('선택 후보:',value['reply']);c.assertEqual(c.rows(Recommendation),[])

        def model_failure(c):
            setup(c);value,models,_,trace=send(c,'model_failure')
            c.assertEqual(len(models),1);c.assertIn('개발 역량',value['reply'])
            c.assertEqual(trace['tasks']['judge'],'held');c.assertEqual(c.rows(Recommendation),[])

        def recovery(c):
            import os
            from datetime import datetime,timezone
            from uuid import UUID
            from models import AgentAction
            from sqlalchemy.exc import SQLAlchemyError
            import chat_persistence_service as persistence,chat_recovery_service as recover,chat_request_lifecycle as lifecycle
            setup(c);body=dict(text='내가 말한 개발 목표는 뭐였어? 노트북 사용 경험을 참고해 구매나 교체를 추천해줘.',
                conversation_id=str(c.cid),request_id=str(uuid4()))
            insert=persistence._insert_chat_assistant
            def fail(db,*a,**kw):insert(db,*a,**kw);raise SQLAlchemyError('controlled assistant rollback')
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recover.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=lambda db:datetime.now(timezone.utc)), \
                    patch.object(recover,'database_now',side_effect=lambda db:datetime.now(timezone.utc)):
                with patch.object(persistence,'_insert_chat_assistant',side_effect=fail):send(c,'judge',body=body,expected=403)
                row=c.rows(Recommendation)[0];action=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                value=recover.recover_chat_request(c.principal,UUID(body['request_id']))
                c.assertIn('발열',value['reply']);c.assertEqual(c.rows(Recommendation)[0].id,row.id)
                from models import ChatRequestRecord
                with c.factory() as db:
                    request=db.get(ChatRequestRecord,UUID(body['request_id']))
                    c.observations.append(dict(recovered_source_stamp=db.get(Message,request.user_message_id).metadata_.get('task_response_v1'),
                        recovered_assistant_stamp=db.get(Message,request.assistant_message_id).metadata_.get('task_response_v1')))
                current=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                c.assertEqual((current.id,current.attempt_count,current.result),(action.id,action.attempt_count,action.result))
                verify=persistence._verify_daily_cached_response
                def inspect(*a,**kw):
                    import traceback
                    try:return verify(*a,**kw)
                    except Exception:c.observations.append(dict(cached_error=traceback.format_exc()));raise
                before=c.fingerprint()
                with patch.object(persistence,'_verify_daily_cached_response',side_effect=inspect):again,models,_,_=send(c,'judge',body=body)
                c.assertEqual(again,value);c.assertEqual(models,[]);c.assertEqual(c.fingerprint(),before)

        def record_judge(c):
            from models import BodyStateEvent
            setup(c);before=len(c.rows(BodyStateEvent))
            value,models,_,trace=send(c,'record_judge')
            c.assertIn('보고를 기록했어요',value['reply']);c.assertIn('보고된 부담',value['reply'])
            c.assertEqual(len(models),1);c.assertEqual(len(c.rows(BodyStateEvent)),before+1)
            c.assertEqual(len(c.rows(Recommendation)),1);c.assertEqual(trace['tasks']['goal'],'completed')

        def freeze(c):
            import json,hashlib
            setup(c);connection=c.engine.raw_connection()
            try:data=connection.driver_connection.serialize()
            finally:connection.close()
            root=env['out'].parent
            (root/'synthesis.sqlite').write_bytes(data)
            (root/'synthesis.json').write_text(json.dumps(dict(uid=str(c.uid),oid=str(c.oid),cid=str(c.cid),
                fingerprint=c.fingerprint(),sha256=hashlib.sha256(data).hexdigest(),body=dict(
                    text='내가 말한 개발 목표는 뭐였어? 개발 목표와 노트북 사용 경험을 함께 고려해 구매나 교체를 추천해줘.',
                    conversation_id=str(c.cid),request_id=str(uuid4())))),encoding='utf8')

        def paired(c):
            import json,hashlib
            from uuid import UUID
            from auth_context import AuthPrincipal
            root=env['out'].parent;data=(root/'synthesis.sqlite').read_bytes();meta=json.loads((root/'synthesis.json').read_text('utf8'))
            c.assertEqual(hashlib.sha256(data).hexdigest(),meta['sha256']);connection=c.engine.raw_connection()
            try:connection.driver_connection.deserialize(data)
            finally:connection.close()
            c.uid,c.oid,c.cid=map(UUID,(meta['uid'],meta['oid'],meta['cid']));c.principal=AuthPrincipal(c.uid)
            c.assertEqual(c.fingerprint(),meta['fingerprint']);c.observations.append(dict(exact_snapshot=meta))
            value,models,_,_=send(c,'integrated',body=meta['body'])
            c.assertIn('과거에 선언한 개발 목표',value['reply']);c.assertIn('발열',value['reply'])
            c.assertEqual(len(models),1);c.assertEqual(len(c.rows(Recommendation)),1)

        tests=dict(DS01=read,DS02=lambda c:judge(c,'integrated'),DS03=partial,DS04=dependent,DS05=pending,DS06=read,
            DS07=required,DS08=condition,DS09=chain,DS10=invalid_tool,
            DS11=lambda c:judge(c,'repair'),DS12=lambda c:partial(c,'preseal'),DS13=stale,DS14=replay,
            DS15=approval,DS16=adapter,DS17=loss,DS18=isolated,DS19=record,
            DS20=lambda c:record(c,True),DS21=marker,DS22=exhausted,
            DS23=lambda c:partial(c,'preseal_policy'),DS24=model_failure,DS25=recovery,DS26=record_judge)
        if env['requested']:tests.update(DSSNAPSHOT=freeze,DSPAIRED=paired)
        return env['synthesis_extension'](locals()) if env.get('synthesis_extension') else tests

    return object_cases(previous,{**env,'joint_test_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
