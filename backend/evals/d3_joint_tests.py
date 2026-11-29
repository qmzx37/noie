"""Joint Place/Object product contracts. Captured/synthetic model outputs, never real LLM PASS."""
import sys
from pathlib import Path
from contextlib import contextmanager


@contextmanager
def providers(c):
    from unittest.mock import patch
    from agent.lv4.context_bridge import Lv4ContextBridge,ContextProviders
    build=Lv4ContextBridge.build;calls={}
    def counted(self,*args,**kwargs):
        readers={}
        for name,reader in vars(self._providers).items():
            if reader is None:readers[name]=None;continue
            def read(*a,_reader=reader,_name=name,**kw):
                calls[_name]=calls.get(_name,0)+1;return _reader(*a,**kw)
            readers[name]=read
        return build(Lv4ContextBridge(ContextProviders(**readers)),*args,**kwargs)
    try:
        with patch.object(Lv4ContextBridge,'build',counted):yield
    finally:c.observations.append(dict(provider_calls=calls,scope='Bridge calls; source/execution revalidation is included in SQL, not in this count'))


def place_cases(env):
    import json
    from datetime import datetime,timedelta,timezone
    from unittest.mock import patch
    from types import SimpleNamespace
    from uuid import uuid4
    from models import Recommendation,DailyLifeEvent,GoalProgressEvent,Message
    import agent.record_body_state_executor as body
    import agent.create_schedule_executor as schedule
    from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
    def action(c,kind,intent,args,text,confirm=False,mid=None):
        mid=mid or c.message(text)
        plans=c.post('/agent/tool-plan',dict(actions=[dict(type=kind,intent=intent,mode='execute' if confirm else 'record',
            reason='Explicit synthetic report',confidence=.95,requires_confirmation=confirm,execution_order=1,arguments=args)]))['plans']
        row=c.post('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(mid),plans=plans),201)[0]
        if confirm:c.post(f'/agent/actions/{row["action_id"]}/confirm',dict(user_id=str(c.uid),confirmation_id=row['confirmation_id']))
        result=c.post(f'/agent/actions/{row["action_id"]}/execute',dict(user_id=str(c.uid)))
        c.assertEqual(result['action']['status'],'completed');return mid
    def setup(c,goal=False):
        env['flow'](c)
        with patch.object(body,'SessionLocal',c.factory),patch.object(schedule,'SessionLocal',c.factory):
            action(c,'body_state','record_body_state',dict(fatigue=.85,confidence=.95),'지금 몸이 피곤해.')
            now=datetime.now(timezone.utc)
            action(c,'schedule','create_schedule',dict(title='수업',start_at=(now+timedelta(minutes=25)).isoformat(),
                end_at=(now+timedelta(minutes=85)).isoformat(),location=None),'25분 뒤 수업을 저장해줘.',True)
        if goal:
            import agent.record_dream_goal_executor as executor
            text='나는 꾸준히 공부하는 것이 장기 목표야.';mid=c.chat(text)['user_message_id']
            with patch.object(executor,'SessionLocal',c.factory):action(c,'dream_goal','record_dream_goal',dict(statement=text,kind='goal'),text,mid=mid)
    def send(c,text,request=None,operation='defer_place',mutate=None,omit_visits=False,mixed=False,expected=200):
        calls=[]
        def create(**kw):
            data=json.loads(kw['input'][1]['content']);calls.append(kw)
            rows=data['recommendation_evidence'];refs=[e['evidence_ref'] for e in rows]
            places=[e for e in rows if e['source_type']=='place']
            pref=next(e['evidence_ref'] for e in places if json.loads(e['summary'])['kind']=='preference')
            visits=[e['evidence_ref'] for e in places if json.loads(e['summary'])['kind']=='visit']
            option=dict(operation=operation,place=dict(version='place-suggestion-v1',purpose='reading',preference_ref=pref,experience_refs=visits),
                object_ref=None,context_refs=[e['evidence_ref'] for e in rows if e['source_type'] not in {'utterance','place'}])
            if omit_visits:option['place']['experience_refs']=[]
            choices=[option]
            if mixed:
                option['context_refs']=[e['evidence_ref'] for e in rows if e['source_type'] not in {'utterance','place','object'}]
                choices.append(dict(operation='check_use',place=None,object_ref='object_0',context_refs=option['context_refs']))
            if mutate:mutate(c)
            output=dict(needs_action=True,actions=[],used_evidence_refs=refs,needs_user_input=False,input_question=None,future_work=None,
                joint=dict(version='joint-judgment-v1',choices=choices))
            return SimpleNamespace(status='completed',output_text=json.dumps(output,ensure_ascii=False))
        adapter=OpenAIRecommendationAdapter(client=SimpleNamespace(responses=SimpleNamespace(create=create)))
        import lv4_production_service as production
        original=production.project_lv4_decision
        def inspect(result,*a,**kw):
            c.observations.append(dict(pipeline=result.model_dump(mode='json'),complete=production._evidence_complete(result,result)))
            import traceback
            try:
                value=original(result,*a,**kw);c.observations.append(dict(projected_status=value.status));return value
            except Exception:c.observations.append(dict(projection_error=traceback.format_exc()));raise
        from sqlalchemy import event
        queries=[]
        def sql(conn,cursor,statement,*args):queries.append(statement)
        event.listen(c.engine,'before_cursor_execute',sql)
        try:
            with providers(c),patch.object(production,'project_lv4_decision',side_effect=inspect):value=c.recommend(text,reasoner=adapter,request=request,expected_http=expected)
        finally:event.remove(c.engine,'before_cursor_execute',sql)
        c.observations.append(dict(model_calls=len(calls),input_chars=[sum(len(x['content']) for x in kw['input']) for kw in calls],
            schema_chars=[len(json.dumps(kw['text']['format']['schema'])) for kw in calls],actual_model='NOT_RUN',response=value,
            sql_total=len(queries),sql_select=sum(s.lstrip().upper().startswith('SELECT') for s in queries)))
        return value
    original='피곤한 상태와 다가오는 일정을 고려해서 독서할 장소를 추천해줘.'
    def joint(c,with_goal=False):
        setup(c,with_goal)
        q=original if not with_goal else '저장한 공부 목표와 피곤한 상태, 다가오는 일정을 고려해서 독서할 장소를 추천해줘.'
        result=send(c,q)
        # Original expert-boundary assertions remain, now with a source-only joint candidate.
        c.assertIn('독서해 보는 것을 제안',result['reply']);c.assertIn('일정',result['reply'])
        c.assertIn('지금 이동 대신',result['reply']);c.assertIn('사람이 많아 불편',result['reply'])
        c.assertNotIn('Atlas 본점',result['reply']);c.assertEqual(len(c.rows(Recommendation)),1)
        if with_goal:c.assertIn('과거에 선언한 공부 목표',result['reply'])
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        before=c.fingerprint();c.assertEqual(send(c,q,request=result['request_id']),result);c.assertEqual(c.fingerprint(),before)
        return result
    def stale(c):
        value=joint(c);pref=c.rows(env['PlaceEvent'])[0]
        with c.factory() as db:db.get(Message,pref.message_id).content='이전 장소 보고가 변경됐어.';db.commit()
        before=c.fingerprint();response=c.call('POST','/chat',dict(text=original,conversation_id=str(c.cid),request_id=value['request_id']))
        c.assertEqual(response.status_code,409);c.assertEqual(c.fingerprint(),before)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
        c.assertEqual((display.status_code,display.json()['state'],display.json()['reply']),(200,'restricted',None))
        c.assertEqual(c.fingerprint(),before)
    def blocked(c,omitted=False):
        from models import AgentAction
        setup(c);before=len(c.rows(AgentAction))
        value=send(c,original,operation='defer_place' if omitted else 'consider_place',omit_visits=omitted)
        c.assertNotIn('독서해 보는 것을 제안',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        c.assertEqual(len(c.rows(AgentAction)),before);c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
    def seed_object(c):
        import agent.thing_report_executor as executor
        from object_context_tests import cases as context_cases
        mid=c.chat('기타 연습했어')['user_message_id']
        c.execute('record_daily_trace',dict(summary='기타 연습했어',category=None),mid)
        from models import Activity
        activity=next(a for a in c.rows(Activity) if str(a.message_id)==mid)
        mention=c.execute('save_object_mention',dict(activity_id=str(activity.id),kind='thing',label='기타',source_span=dict(start=0,end=2)),mid,approved=True)
        c.execute('create_object_identity_from_mention',dict(mention_id=mention['mention_id'],alias='노트북',naming_basis='user_label'),mid,approved=True)
        original=context_cases({},env)['OCTX01']
        helpers=dict(zip(original.__code__.co_freevars,(cell.cell_contents for cell in original.__closure__)))
        c.request=c.post
        with patch.object(executor,'SessionLocal',c.factory):helpers['say'](c,'노트북은 발열 때문에 불편했어.')
    def mixed(c):
        setup(c);seed_object(c)
        before=len(c.rows(DailyLifeEvent))
        text='피곤한 상태와 다가오는 일정을 고려해 독서할 장소와 노트북 사용 경험 및 불편 이유를 함께 고려해 구매나 교체를 추천해줘.'
        value=send(c,text,mixed=True)
        c.assertIn('독서해 보는 것을 제안',value['reply']);c.assertIn('구매·교체를 결정하기 전에',value['reply']);c.assertIn('발열',value['reply'])
        c.assertEqual(len(c.rows(Recommendation)),1);c.assertEqual(len(c.rows(DailyLifeEvent)),before);c.assertEqual(c.rows(GoalProgressEvent),[])
    def loss(c):
        import main
        setup(c);request=uuid4();complete=main.complete_chat_request
        def lost(*a,**kw):complete(*a,**kw);raise main.AuthenticatedOwnershipError()
        with patch.object(main,'complete_chat_request',side_effect=lost):send(c,original,request=request,expected=403)
        c.assertEqual(len(c.rows(Recommendation)),1)
        before=c.fingerprint();value=send(c,original,request=request)
        c.assertIn('독서해 보는 것을 제안',value['reply']);c.assertEqual(c.fingerprint(),before)
        c.observations.append(dict(injection='Exception after actual completed commit, not physical packet loss',replay_writes=0))
    def expired(c):
        value=joint(c)
        import agent.chat_recommendation_binding as binding
        validate=binding.validate_recovery_binding;future=datetime.now(timezone.utc)+timedelta(minutes=121)
        def later(*a,**kw):return validate(*a,**{**kw,'now':future})
        before=c.fingerprint()
        with patch.object(binding,'validate_recovery_binding',side_effect=later):send(c,original,request=value['request_id'],expected=409)
        c.assertEqual(c.fingerprint(),before)
        c.observations.append(dict(validation_time=future.isoformat(),scope='Existing validator clock injection; no database/global clock changed'))
    def failure(c,stage):
        import os
        import chat_persistence_service as persistence,chat_recovery_service as recovery,chat_request_lifecycle as lifecycle
        from agent.executor_registry import get_executor,register_executor
        from agent import suggest_recommendation_executor as executor
        from models import AgentAction,ChatRequestRecord
        from sqlalchemy.exc import SQLAlchemyError
        setup(c);request=uuid4()
        if stage=='precommit':
            old=get_executor('suggest_recommendation')
            def fail():raise RuntimeError('synthetic precommit failure')
            register_executor('suggest_recommendation',lambda ctx:executor.suggest_recommendation_executor(ctx,before_commit=fail))
            try:send(c,original,request=request,expected=503)
            finally:register_executor('suggest_recommendation',old)
            c.assertEqual(c.rows(Recommendation),[])
            send(c,original,request=request,expected=409)
        else:
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            insert=persistence._insert_chat_assistant
            def fail(db,*a,**kw):insert(db,*a,**kw);raise SQLAlchemyError('synthetic assistant rollback')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=lambda db:datetime.now(timezone.utc)),patch.object(recovery,'database_now',side_effect=lambda db:datetime.now(timezone.utc)):
                with patch.object(persistence,'_insert_chat_assistant',side_effect=fail):send(c,original,request=request,expected=403)
                c.assertEqual(len(c.rows(Recommendation)),1);row=c.rows(Recommendation)[0]
                act=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                value=recovery.recover_chat_request(c.principal,request)
                c.assertIn('독서해 보는 것을 제안',value['reply']);c.assertEqual(c.rows(Recommendation)[0].id,row.id)
                current=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                c.assertEqual((current.id,current.attempt_count,current.result),(act.id,act.attempt_count,act.result))
                c.assertEqual(send(c,original,request=request),value)
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
    if env.get('joint_place_extension'):return env['joint_place_extension'](locals())
    return dict(PJ01=joint,PJ02=lambda c:joint(c,True),PJ03=stale,PJ04=blocked,PJ05=lambda c:blocked(c,True),PJ06=mixed,PJ07=loss,
        PJ08=lambda c:failure(c,'precommit'),PJ09=lambda c:failure(c,'assistant'),PJ10=expired)


def object_cases(previous,env):
    from d3_long_term_tests import cases
    def extend(h):
        import json
        from unittest.mock import patch
        from models import Memory,MemoryEvidence,Recommendation,DailyLifeEvent,GoalProgressEvent,Message
        from models.thing_report import ThingReport
        from memory_schemas import SelectedMemory
        from memory_use_policy_service import bind_provenance
        from object_context_tests import cases as object_tests
        original=object_tests(previous,env)['OCTX01']
        helpers=dict(zip(original.__code__.co_freevars,(cell.cell_contents for cell in original.__closure__)))
        say=helpers['say']
        q='개발 목표와 노트북 사용 경험 및 불편 이유를 고려해 구매나 교체를 추천해줘.'
        def setup(c):
            c.identity('노트북');say(c,'노트북은 발열 때문에 불편했어.')
            h['goal'](c,text='개발 역량을 높이는 것이 내 장기 목표야.')
            row=c.rows(ThingReport)[0]
            with c.factory() as db:
                source=db.get(Message,row.message_id)
                memory=Memory(user_id=c.uid,kind='fact',content=source.content,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush();bind_provenance(db,memory);db.commit()
                return SelectedMemory(memory_id=memory.id,content=source.content,relevance=.95,confidence=.95,
                    reason='Same original Object report, not an independent fact',evidence_message_ids=frozenset({source.id}))
        def send(c,memory,body=None,operation='check_use',bad_option=False,mutate=None,unsafe=False,expected=200):
            def candidate(data):
                rows=data['recommendation_evidence'];refs=[e['evidence_ref'] for e in rows]
                c.assertTrue({'object_0','goal_0','memory_0'}<=set(refs))
                option=dict(operation=operation,place=None,object_ref='object_0',context_refs=[r for r in refs if r not in {'object_0','current'}])
                if unsafe:option['external_fact']='현재 가격과 고장 원인이 확정됐다.'
                choices=[option]
                if bad_option:choices.insert(0,{**option,'operation':'review_replacement'})
                return dict(needs_action=True,actions=[],needs_user_input=False,input_question=None,future_work=None,
                    used_evidence_refs=refs,joint=dict(version='joint-judgment-v1',choices=choices))
            with providers(c):return h['structured'](c,q,candidate,body=body,memories=[memory],mutate=mutate,expected=expected)
        def joint(c):
            memory=setup(c);before=[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent)]
            value=send(c,memory);c.expected_recommendations=1
            c.assertIn('발열',value['reply']);c.assertIn('목표',value['reply'])
            c.assertIn('구매·교체를 결정하기 전에',value['reply']);c.assertIn('필수라고 보지',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1);c.assertEqual(before,[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent)])
            fingerprint=c.fingerprint()
            body=dict(text=q,conversation_id=str(c.cid),request_id=value['request_id'])
            c.assertEqual(send(c,memory,body=body),value);c.assertEqual(c.fingerprint(),fingerprint)
            return memory,value
        def independent(c):
            memory=setup(c);value=send(c,memory,bad_option=True);c.expected_recommendations=1
            c.assertIn('구매·교체를 결정하기 전에',value['reply']);c.assertNotIn('수리 가능 여부와 교체 대안',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
        def changed(c):
            memory,value=joint(c);row=c.rows(ThingReport)[0]
            with c.factory() as db:db.get(Message,row.message_id).content='이전 보고가 변경됐어.';db.commit()
            before=c.fingerprint();response=c.call('POST','/chat',dict(text=q,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(response.status_code,409);c.assertEqual(c.fingerprint(),before)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual((display.status_code,display.json()['state'],display.json()['reply']),(200,'restricted',None))
            c.assertEqual(c.fingerprint(),before)
        def working(c):
            memory=setup(c);say(c,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
            from agent import joint_judgment
            import lv4_production_service as production
            validate=joint_judgment.validate_saved
            def inspect(*a,**kw):
                import traceback
                try:return validate(*a,**kw)
                except Exception:c.observations.append(dict(validation_error=traceback.format_exc()));raise
            reader=production.read_evidence_links
            def read(*a,**kw):
                import traceback
                try:return reader(*a,**kw)
                except Exception:c.observations.append(dict(source_error=traceback.format_exc()));raise
            with patch.object(joint_judgment,'validate_saved',side_effect=inspect),patch.object(production,'read_evidence_links',side_effect=read):value=send(c,memory,operation='continue_use')
            c.expected_recommendations=1
            c.assertIn('사용을 이어가며',value['reply']);c.assertIn('현재 정상 작동 보고',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
        def refused(c,unsafe=False):
            from models import AgentAction
            memory=setup(c);before=len(c.rows(AgentAction))
            domain=[len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent,ThingReport)]
            value=send(c,memory,operation='check_use' if unsafe else 'review_replacement',unsafe=unsafe)
            c.assertNotIn('선택 후보:',value['reply']);c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(len(c.rows(AgentAction)),before)
            c.assertEqual([len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent,ThingReport)],domain)
        def disposed(c):
            memory=setup(c);say(c,'노트북을 수리했어. 지금 노트북은 정상 작동해.');say(c,'노트북을 처분했어.')
            value=send(c,memory,operation='continue_use')
            c.assertNotIn('사용을 이어가며',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def cost(c):
            from agent.lv4.context_bridge import Lv4ContextBridge
            from agent.lv4.object_context import read
            from uuid import uuid4
            memory=setup(c);raw=c.engine.raw_connection()
            try:frozen=raw.driver_connection.serialize()
            finally:raw.close()
            fingerprint=c.fingerprint();build=Lv4ContextBridge.build
            body=dict(text=q,conversation_id=str(c.cid),request_id=str(uuid4()));measured=[]
            for duplicate in (True,False):
                if not duplicate:
                    raw=c.engine.raw_connection()
                    try:raw.driver_connection.deserialize(frozen)
                    finally:raw.close()
                    c.assertEqual(c.fingerprint(),fingerprint)
                def duplicate_build(self,*args,**kwargs):
                    if duplicate:
                        with c.factory() as db:read(db,c.uid,q,purpose='RECOMMENDATION')
                    return build(self,*args,**kwargs)
                with patch.object(Lv4ContextBridge,'build',duplicate_build):value=send(c,memory,body=body)
                sql=next(o['SQL'] for o in reversed(c.observations) if o.get('path')=='/chat')
                measured.append(dict(duplicate_proof_pre_read=duplicate,SQL=sql,reply=value['reply']))
                c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertEqual(measured[0]['reply'],measured[1]['reply']);c.assertLess(measured[1]['SQL'],measured[0]['SQL'])
            c.expected_recommendations=1
            c.observations.append(dict(exact_initial_database=fingerprint,cost_comparison=measured,
                scope='Same serialized RAM snapshot and request; removed duplicate initial Object read restored only in control. No model/execution revalidation removed.'))
        def nullable(c):
            import ast,inspect,textwrap
            from uuid import uuid4
            from types import SimpleNamespace
            from models import AgentAction
            from agent.recommendation_service import verify_completed_sealed_chat
            tree=ast.parse(textwrap.dedent(inspect.getsource(verify_completed_sealed_chat)))
            check=next(n.test for n in ast.walk(tree) if isinstance(n,ast.If) and 'joint_judgment' in ast.unparse(n.test))
            c.assertFalse(eval(compile(ast.Expression(check),'<actual sealed cache condition>','eval'),
                dict(envelope=SimpleNamespace(evidence=[]),binding={'decision':None})))
            request=uuid4();observations=c.observations;c.observations={}
            try:
                value=c.assert_published(c.send('개발할지 추천해줘.',candidate='개발해볼까요?',request_id=request))
                c.expected_recommendations=1
                action=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                c.assertNotIn('joint_judgment',action.metadata_['chat_delivery']['decision'])
                before=c.fingerprint()
                c.assertEqual(c.assert_published(c.send('개발할지 추천해줘.',candidate='개발해볼까요?',request_id=request)),value)
                c.assertEqual(c.fingerprint(),before);c.assertEqual(len(c.rows(Recommendation)),1)
            finally:
                evidence=c.observations;c.observations=observations;observations.append(dict(nullable_cache=evidence))
        def recovery(c):
            import os
            import chat_persistence_service as persistence,chat_recovery_service as recover,chat_request_lifecycle as lifecycle
            from datetime import datetime,timezone
            from uuid import UUID,uuid4
            from models import AgentAction
            from sqlalchemy.exc import SQLAlchemyError
            memory=setup(c);body=dict(text=q,conversation_id=str(c.cid),request_id=str(uuid4()))
            insert=persistence._insert_chat_assistant
            def fail(db,*a,**kw):insert(db,*a,**kw);raise SQLAlchemyError('synthetic assistant rollback')
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recover.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=lambda db:datetime.now(timezone.utc)),patch.object(recover,'database_now',side_effect=lambda db:datetime.now(timezone.utc)):
                with patch.object(persistence,'_insert_chat_assistant',side_effect=fail):send(c,memory,body=body,expected=403)
                row=c.rows(Recommendation)[0];action=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                result=recover.recover_chat_request(c.principal,UUID(body['request_id']))
                c.assertIn('발열',result['reply'])
                c.assertEqual(c.rows(Recommendation)[0].id,row.id)
                current=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                c.assertEqual((current.id,current.attempt_count,current.result),(action.id,action.attempt_count,action.result))
                before=c.fingerprint();c.assertEqual(send(c,memory,body=body),result);c.assertEqual(c.fingerprint(),before)
            c.expected_recommendations=1
        def relation_memory(c,mode='present'):
            import agent.record_relationship_event_executor as executor
            text='나는 그 친구와 대화하기 전에 문자 초안을 작성하는 것을 선호해.'
            if mode=='negated':text='나는 그 친구와 대화하기 전에 문자 초안을 작성하지 않는 것을 선호해.'
            report='지난주 그 친구와 다퉜어.' if mode in {'unrelated','unbound'} else text
            record=dict(person_label='그 친구',identity_kind='temporary',record_kind='observation',relationship_type=None,
                meaning_relation_type=None,relationship_statement=report,temporal_scope='past' if report!=text else 'current',confidence=.95)
            with patch.object(executor,'SessionLocal',c.factory):
                report_id=h['create_action'](c,'relationship','record_relationship_event',dict(records=[record]),report,False)
            if mode=='unrelated':text='나는 아버지와 대화하기 전에 문자 초안을 작성하는 것을 선호해.'
            mid=c.message(text) if mode in {'unrelated','unbound'} else report_id
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush();bind_provenance(db,memory);db.commit()
                selected=SelectedMemory(memory_id=memory.id,content=text,relevance=.95,confidence=.95,
                    reason='Source-bound direct preference',evidence_message_ids=frozenset({mid}))
            question='그 친구에게 연락할지 내 대화 선호도 고려해서 추천해줘.'
            if mode=='current':question='지금은 연락하고 싶어. '+question
            if mode=='mismatch':
                with c.factory() as db:db.get(Message,mid).content='나는 그 친구에 대해 질문했을 뿐이야.';db.commit()
            if mode=='corrected':
                from hashlib import sha256
                text='나는 그 친구와 대화하기 전에 연락하지 않고 경계를 유지하는 것을 선호해.'
                mid=c.message(text)
                target=c.call('GET',f'/memories/{memory.id}/correction-target')
                c.assertEqual(target.status_code,200)
                updated=c.request(f'/memories/{memory.id}/corrections',dict(source_message_id=str(mid),
                    source_text_sha256=sha256(text.encode()).hexdigest(),target_version=target.json()['version'],
                    replacement_content=text,scope='long_term'))
                selected=SelectedMemory(memory_id=updated['id'],content=text,relevance=.95,confidence=.95,
                    reason='Explicit corrected preference; old memory superseded',evidence_message_ids=frozenset({mid}))
                c.assertEqual(next(m for m in c.rows(Memory) if m.id==memory.id).status,'superseded')
            def candidate(payload):
                refs=[e['evidence_ref'] for e in payload['recommendation_evidence']]
                if mode=='omitted':refs=[ref for ref in refs if not ref.startswith('memory_')]
                target=next(r for r in refs if r.startswith('relationship_'))
                choices=[dict(candidate_id=ident,kind=kind,target_ref=target,channel='message',brief=True,low_burden=True,
                    first=False,defer_now=False,review_condition='none') for ident,kind in [('primary','greeting'),('alternative','draft')]]
                return dict(profile='relationship-semantic-v1',status='recommend',choices=choices,used_evidence_refs=refs,
                    rationale=None if any(e['source_type'] in {'memory','state'} for e in payload['recommendation_evidence'])
                        else '현재 원하는 선택을 비교하는 후보입니다.',confidence=.95,clarification=None)
            value=h['structured'](c,question,candidate,memories=[] if mode=='none' else [selected])
            if mode=='mismatch':
                # Here the changed source is also the Relationship origin; it is excluded before selection.
                c.assertEqual(c.rows(Recommendation),[]);c.assertNotIn('선택 후보:',value['reply']);return
            if mode=='omitted':
                c.assertEqual(c.rows(Recommendation),[]);c.assertNotIn('선택 후보:',value['reply']);return
            c.expected_recommendations=1;c.assertEqual(len(c.rows(Recommendation)),1)
            primary=c.rows(Recommendation)[0].primary_action
            if mode=='present':c.assertIn('초안',primary)
            else:c.assertIn('안부',primary)
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(memory_mode=mode,question=question,primary=primary,reply=value['reply'],
                correction_scope='Existing explicit correction API; original retained as superseded' if mode=='corrected' else None))
            return value
        if env.get('joint_test_extension'):return env['joint_test_extension'](locals())
        return dict(OJ01=joint,OJ02=independent,OJ03=changed,OJ04=working,OJ05=refused,OJ06=lambda c:refused(c,True),OJ07=recovery,OJ08=disposed,OJ09=cost,
            RM01=relation_memory,RM02=lambda c:relation_memory(c,'none'),RM03=lambda c:relation_memory(c,'unrelated'),
            RM04=lambda c:relation_memory(c,'corrected'),RM05=lambda c:relation_memory(c,'current'),RM06=lambda c:relation_memory(c,'negated'),RM07=lambda c:relation_memory(c,'mismatch'),RM08=lambda c:relation_memory(c,'omitted'),RM09=lambda c:relation_memory(c,'unbound'),NJ01=nullable)
    return cases(previous,{**env,'long_term_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        if sys.argv[4:] and sys.argv[4].startswith('PJ'):
            from place_suggestion_tests import run
            raise SystemExit(run(place_cases))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(object_cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
