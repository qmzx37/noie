"""Focused real PostgreSQL/ASGI tests with controlled model outputs, not model IQ."""
import contextlib, hashlib, json, os, threading, time
from datetime import datetime,timedelta,timezone
from uuid import UUID,uuid4
from unittest.mock import patch

def run(result,case,engine,factory):
    from sqlalchemy import event,select,text,func
    from sqlalchemy.exc import IntegrityError
    from fastapi.testclient import TestClient
    from fastapi import BackgroundTasks
    from models import User,Conversation,Message,AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent,ChatRequestRecord,Schedule
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from database import get_db
    import main
    import chat_agent_integration_service as integration
    import chat_persistence_service as persistence
    import lv4_production_service as production
    from agent.lv4.context_bridge import ContextProviders,Lv4ContextBridge,SOURCES
    from agent.lv4.recommendation_specialist import RecommendationDecision
    from agent.recommendation_schemas import RecommendationArguments
    from agent.executor_registry import register_executor
    from agent.suggest_recommendation_executor import suggest_recommendation_executor
    SQL=[];CALLS=[];SYNC={}
    @event.listens_for(engine,'connect')
    def pid(dbapi,record):
        with dbapi.cursor() as c:
            c.execute('select pg_backend_pid()');record.info['backend_pid']=c.fetchone()[0]
        dbapi.rollback()
    @event.listens_for(engine,'before_cursor_execute')
    def before(conn,cursor,statement,params,context,many):
        SQL.append(dict(pid=conn.info.get('backend_pid'),operation=statement.split()[0],sql=statement,time=time.time()))
    @event.listens_for(engine,'after_cursor_execute')
    def after(conn,cursor,statement,params,context,many):
        if SYNC.get('armed') and statement.lower().startswith('insert into chat_requests'):
            SYNC['armed']=False;SYNC['first_pid']=conn.info['backend_pid'];SYNC['first_insert_at']=time.time()
            SYNC['inserted'].set()
            assert SYNC['release'].wait(20),'first transaction barrier timed out'
        elif SYNC.get('different') and statement.lower().startswith('insert into chat_requests'):
            SYNC['second_pid']=conn.info['backend_pid'];SYNC['second_insert_at']=time.time();SYNC['second_inserted'].set()
            assert SYNC['release'].wait(20),'second transaction barrier timed out'
    with factory() as db:
        user=User(name='__approved_pg_product_'+uuid4().hex,metadata_={'synthetic':True});db.add(user);db.flush()
        conv=Conversation(user_id=user.id,title='actual PostgreSQL ASGI concurrency',metadata_={});db.add(conv);db.commit()
        uid,cid=user.id,conv.id
    principal=AuthPrincipal(uid)
    def sessions():
        with factory() as db:yield db
    def reasoner(context,evidence):
        CALLS.append({'context':str(type(context).__name__),'evidence_count':len(evidence)})
        return RecommendationDecision(recommendation=RecommendationArguments(primary_action='개발해볼까요?',
            rationale='현재 사용자 보고에 기반한 선택 후보입니다.',confidence=.7,recommendation_kind='direct'),
            used_evidence_refs=[e.evidence_ref for e in evidence][:12])
    def bridge(owner,memories):
        providers={name:lambda *a:[] for name in SOURCES}
        providers['memory']=lambda *a:list(memories)
        return Lv4ContextBridge(ContextProviders(**providers))
    def footprint():
        with factory() as db:
            return {m.__name__:db.scalar(select(func.count()).select_from(m).where(m.user_id==uid))
                    for m in (AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent,Schedule)}
    def rows(rid):
        with factory() as db:
            request=db.get(ChatRequestRecord,rid)
            messages=list(db.scalars(select(Message).where(Message.conversation_id==cid,
                Message.metadata_['request_id'].astext==str(rid))))
            recs=list(db.scalars(select(Recommendation).where(Recommendation.message_id==request.user_message_id))) if request else []
            return {'request_status':request.status if request else None,'response':request.response if request else None,
                'messages':[dict(id=str(m.id),role=m.role,content=m.content) for m in messages],
                'recommendations':[dict(id=str(r.id),action=str(r.agent_action_id),metadata=r.metadata_) for r in recs]}
    def send(rid,content='오늘 운동했어. 운동할까 개발할까?'):
        return TestClient(main.app).post('/chat',json={'text':content,'request_id':str(rid),'conversation_id':str(cid)})
    view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='합성 상태')
    analysis=dict(input='synthetic',user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
    with contextlib.ExitStack() as stack:
        stage=integration.stage_final_chat_recommendation
        def observe_stage(*a,**k):
            try:return stage(*a,**k)
            except Exception as e:
                chain=[];current=e
                while current is not None:
                    import traceback
                    chain.append({'type':type(current).__name__,'message':str(current)[:1200],
                        'frames':[dict(file=x.filename,line=x.lineno,function=x.name) for x in traceback.extract_tb(current.__traceback__)[-5:]]})
                    current=current.__cause__
                result.setdefault('stage_errors',[]).append(chain)
                raise
        stack.enter_context(patch.object(integration,'stage_final_chat_recommendation',side_effect=observe_stage))
        import agent.chat_recommendation_binding as binding_module
        validator=binding_module._validate_sealed_delivery
        def observe_validation(db,context,row,action,**kwargs):
            try:return validator(db,context,row,action,**kwargs)
            except ValueError as e:
                if str(e)=='source_invalid':
                    from chat_request_lifecycle import database_now
                    seal=binding_module._read_binding(action);original=db.get(Message,context.user_message_id)
                    now=datetime.now(timezone.utc)
                    result.setdefault('source_invalid_diagnostics',[]).append(dict(reported_at=seal.reported_at.isoformat(),
                        captured_at=seal.captured_at.isoformat(),host_now=now.isoformat(),db_now=database_now(db).isoformat(),
                        source_created_at=original.created_at.isoformat(),source_hash_equal=hashlib.sha256(original.content.encode()).hexdigest()==seal.source_sha256,
                        user_equal=original.user_id==context.user_id,role=original.role,policy_present=seal.recovery_policy is not None))
                raise
        stack.enter_context(patch.object(binding_module,'_validate_sealed_delivery',side_effect=observe_validation))
        import chat_recovery_service as recovery_module
        verify_material=recovery_module._verify_material
        def observe_material(db,context,record,row,action,now):
            seal=binding_module._read_binding(action)
            result['recovery_material_diagnostic']=dict(evidence_complete=seal.evidence_complete,
                grounding_complete=seal.grounding_complete,policy=seal.recovery_policy,
                managed_epoch=record.fence_epoch,has_authority='memory_use_authority_v1' in action.metadata_)
            try:return verify_material(db,context,record,row,action,now)
            except Exception as e:
                import traceback
                result['recovery_material_diagnostic']['failure']=dict(type=type(e).__name__,reason=str(e),
                    frames=[dict(file=x.filename,line=x.lineno,function=x.name) for x in traceback.extract_tb(e.__traceback__)[-6:]])
                raise
        stack.enter_context(patch.object(recovery_module,'_verify_material',side_effect=observe_material))
        stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='true',NOIE_LV4_SHADOW_ENABLED='0',
            NOIE_AUTH_ENABLED='true',NOIE_CHAT_RECOVERY_ENABLED='true',NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',
            NOIE_CHAT_RECOVERY_POLICY_VERSION='explicit-chat-recovery-v1',NOIE_DEV_USER_ID=str(uid),NOIE_DEV_CONVERSATION_ID=str(cid)))
        stack.enter_context(patch.dict(main.app.dependency_overrides,{get_db:sessions,require_core_principal:lambda:principal,
            main.resolve_auth_principal:lambda:principal}))
        stack.enter_context(patch.object(main,'retrieve_relevant_memories_safe',return_value=[]))
        stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
        stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='현재 보고 내용을 확인했어요.'))
        stack.enter_context(patch.object(main,'prepare_chat_recommendation',return_value=(None,None)))
        stack.enter_context(patch.object(production,'_make_bridge',side_effect=bridge))
        stack.enter_context(patch.object(production,'OpenAIRecommendationAdapter',return_value=reasoner))
        stack.enter_context(patch.object(BackgroundTasks,'add_task',lambda *a,**k:None))
        def baseline():
            rid=uuid4();start=len(SQL);calls=len(CALLS);before=footprint();response=send(rid);observed=rows(rid);after=footprint()
            result['baseline_response']={'http':response.status_code,'json':response.json(),'rows':observed,'sql':len(SQL)-start,
                'controlled_model_calls':len(CALLS)-calls,'before':before,'after':after}
            assert response.status_code==200,response.text
            assert '개발해볼까요?' in response.json()['reply']
            assert len(observed['recommendations'])==1
            assert sorted(m['role'] for m in observed['messages'])==['assistant','user']
            assert after['DailyLifeEvent']==before['DailyLifeEvent'] and after['GoalProgressEvent']==before['GoalProgressEvent']
            again=send(rid)
            assert again.status_code==200 and again.json()==response.json()
            assert len(CALLS)==calls+1
            return result['baseline_response']
        if not case('PG-C01-real-chat-sealed-replay',baseline):return
        def clock_boundary():
            class BehindClock(datetime):
                @classmethod
                def now(cls,tz=None):return datetime.now(tz)-timedelta(seconds=2)
            rid=uuid4();before=footprint()
            with patch.object(binding_module,'datetime',BehindClock):response=send(rid)
            data={'host_clock_offset_seconds':-2,'http':response.status_code,'response':response.json(),
                'before':before,'after':footprint(),'rows':rows(rid)}
            result['clock_boundary']=data
            assert response.status_code==200,response.text
            assert len(data['rows']['recommendations'])==1 and len(data['rows']['messages'])==2
            return data
        case('PG-C05-database-source-clock-consistency',clock_boundary)
        def concurrent(same=True):
            rid=uuid4();rids=[rid,rid if same else uuid4()];responses=[None,None];errors=[]
            SYNC.clear();SYNC.update(armed=True,inserted=threading.Event(),release=threading.Event(),different=not same,second_inserted=threading.Event())
            def worker(i):
                try:responses[i]=send(rids[i])
                except Exception as e:errors.append(type(e).__name__)
            threads=[threading.Thread(target=worker,args=(i,)) for i in (0,1)]
            before=footprint();start=len(SQL);calls=len(CALLS)
            threads[0].start();assert SYNC['inserted'].wait(15)
            threads[1].start();waits=[]
            try:
                if not same:
                    assert SYNC['second_inserted'].wait(12),'second request failed to overlap first transaction'
                    waits=[dict(pid=SYNC['second_pid'],state='both inserts executed before either barrier release',second_insert_at=SYNC['second_insert_at'])]
                else:
                    deadline=time.monotonic()+12
                    while time.monotonic()<deadline:
                        with engine.connect() as c:
                            waits=[dict(r._mapping) for r in c.execute(text("select pid,wait_event_type,wait_event,state,xact_start,query_start from pg_stat_activity where datname=current_database() and wait_event_type='Lock'"))]
                        if waits:break
                        time.sleep(.1)
            finally:SYNC['release'].set()
            for thread in threads:thread.join(60)
            SYNC['different']=False
            assert not any(t.is_alive() for t in threads),'product request did not finish'
            observed=[{'http':r.status_code,'json':r.json()} if r is not None else None for r in responses]
            data={'requests':list(map(str,rids)),'first_pid':SYNC['first_pid'],'blocked_transactions':waits,
                'first_insert_at':SYNC['first_insert_at'],'barrier_release_at':time.time(),
                'responses':observed,'errors':errors,'after':footprint(),'before':before,
                'controlled_model_calls':len(CALLS)-calls,'sql':len(SQL)-start}
            result['same_request' if same else 'different_requests']=data
            assert waits and all(w['pid']!=SYNC['first_pid'] for w in waits),'independent server overlap missing'
            assert not errors and all(r is not None and r.status_code==200 for r in responses),observed
            if same:
                assert responses[0].json()==responses[1].json()
                assert data['after']['Recommendation']-before['Recommendation']==1
                assert data['after']['AgentAction']-before['AgentAction']==1
                assert len(rows(rid)['messages'])==2
            else:
                assert data['after']['Recommendation']-before['Recommendation']==2
            assert data['after']['DailyLifeEvent']==before['DailyLifeEvent'] and data['after']['GoalProgressEvent']==before['GoalProgressEvent']
            return data
        case('PG-C02-same-request-independent-overlap',concurrent)
        case('PG-C03-different-requests-independent-overlap',lambda:concurrent(False))
        def rollback():
            rid=uuid4();before=footprint()
            def fail():raise RuntimeError('controlled pre-domain-commit failure')
            register_executor('suggest_recommendation',lambda c:suggest_recommendation_executor(c,before_commit=fail))
            try:response=send(rid)
            finally:register_executor('suggest_recommendation',suggest_recommendation_executor)
            after=footprint();observed=rows(rid)
            result['domain_rollback']={'http':response.status_code,'json':response.json(),'before':before,'after':after,'rows':observed}
            assert response.status_code==503
            assert after['Recommendation']==before['Recommendation']
            assert not any(m['role']=='assistant' for m in observed['messages'])
            return result['domain_rollback']
        case('PG-R01-domain-failure-rolls-back-recommendation-no-assistant',rollback)
        def response_lost():
            rid=uuid4();first=send(rid);assert first.status_code==200
            # Simulate transport discarding the already committed response, not a second model call.
            before=footprint();calls=len(CALLS);second=send(rid)
            assert second.status_code==200 and second.json()==first.json()
            assert footprint()==before and len(CALLS)==calls
            recovered=TestClient(main.app).post(f'/chat/requests/{rid}/recover')
            result['response_loss']={'request_id':str(rid),'replay_http':second.status_code,'response_equal':True,
                'extra_model_calls':0,'before':before,'after':footprint(),'recover_http':recovered.status_code,'recover_json':recovered.json()}
            assert recovered.status_code==200,recovered.text
            assert footprint()==before
            return result['response_loss']
        case('PG-R02-postcommit-response-loss-replay-and-explicit-recovery',response_lost)
        def assistant_rollback_recover(content='오늘 운동했어. 운동할까 개발할까?'):
            rid=uuid4();calls=len(CALLS);armed=[True]
            def fail_insert(mapper,connection,target):
                if armed[0] and target.role=='assistant' and target.conversation_id==cid:
                    armed[0]=False;raise RuntimeError('controlled assistant insert failure after domain commit')
            with patch.dict(os.environ,NOIE_CHAT_LEASE_ENABLED='true',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10'):
                event.listen(Message,'before_insert',fail_insert)
                try:first=send(rid,content)
                finally:event.remove(Message,'before_insert',fail_insert)
                failed_rows=rows(rid)
                data={'request_id':str(rid),'first_http':first.status_code,'first_response':first.json(),'failed_rows':failed_rows}
                result['assistant_rollback_recovery']=data
                assert first.status_code in (403,503),first.text
                assert len(failed_rows['recommendations'])==1 and not any(m['role']=='assistant' for m in failed_rows['messages'])
                old=failed_rows['recommendations'][0]['id']
                recovered=TestClient(main.app).post(f'/chat/requests/{rid}/recover')
                data.update(recovery_http=recovered.status_code,recovery_json=recovered.json(),after=rows(rid))
                assert recovered.status_code==200,recovered.text
                assert data['after']['request_status']=='completed'
                assert len(data['after']['recommendations'])==1 and data['after']['recommendations'][0]['id']==old
                assert sorted(m['role'] for m in data['after']['messages'])==['assistant','user']
                replay=send(rid,content)
                data.update(replay_http=replay.status_code,model_calls=len(CALLS)-calls)
                assert replay.status_code==200 and replay.json()==recovered.json() and len(CALLS)-calls==1
            return data
        case('PG-R03-domain-commit-assistant-rollback-explicit-recovery',assistant_rollback_recover)
        case('PG-R04-complete-evidence-domain-commit-recovery',lambda:assistant_rollback_recover('작업 순서를 추천해줘.'))
        def concurrent_recovery():
            rid=uuid4();armed=[True];before=footprint();calls=len(CALLS)
            def fail_insert(mapper,connection,target):
                if armed[0] and target.role=='assistant' and target.conversation_id==cid:
                    armed[0]=False;raise RuntimeError('controlled assistant failure before concurrent recovery')
            with patch.dict(os.environ,NOIE_CHAT_LEASE_ENABLED='true',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10'):
                event.listen(Message,'before_insert',fail_insert)
                try:first=send(rid,'작업 순서를 추천해줘.')
                finally:event.remove(Message,'before_insert',fail_insert)
                failed=rows(rid);assert first.status_code in (403,503) and len(failed['recommendations'])==1
                original_id=failed['recommendations'][0]['id']
                reached=threading.Event();release=threading.Event();pids=[];responses=[None,None];errors=[]
                transition=persistence._transition_managed_request
                def controlled(db,context,record,**kw):
                    value=transition(db,context,record,**kw)
                    if context.request_id==rid and kw['status']=='completed':
                        pids.append(db.connection().info['backend_pid']);reached.set()
                        assert release.wait(15),'recovery transaction barrier timeout'
                    return value
                def worker(i):
                    try:responses[i]=TestClient(main.app).post(f'/chat/requests/{rid}/recover')
                    except Exception as e:errors.append(type(e).__name__)
                with patch.object(persistence,'_transition_managed_request',side_effect=controlled):
                    threads=[threading.Thread(target=worker,args=(i,)) for i in (0,1)]
                    threads[0].start();assert reached.wait(15),'first recovery did not reach pending commit'
                    threads[1].start();waits=[]
                    try:
                        deadline=time.monotonic()+5
                        while time.monotonic()<deadline:
                            with engine.connect() as c:
                                waits=[dict(r._mapping) for r in c.execute(text("select pid,wait_event_type,wait_event,state,xact_start,query_start from pg_stat_activity where datname=current_database() and wait_event_type='Lock'"))]
                            if waits:break
                            time.sleep(.05)
                    finally:release.set()
                    for t in threads:t.join(30)
                data=dict(request_id=str(rid),first_pid=pids[0] if pids else None,blocked_transactions=waits,
                    responses=[dict(http=r.status_code,json=r.json()) if r is not None else None for r in responses],
                    errors=errors,before=before,after=footprint(),rows=rows(rid),controlled_model_calls=len(CALLS)-calls)
                result['concurrent_recovery']=data
                assert not errors and not any(t.is_alive() for t in threads)
                assert waits and all(w['pid']!=pids[0] for w in waits)
                assert all(r is not None and r.status_code==200 for r in responses),data['responses']
                assert responses[0].json()==responses[1].json()
                assert len(data['rows']['recommendations'])==1 and data['rows']['recommendations'][0]['id']==original_id
                assert sorted(m['role'] for m in data['rows']['messages'])==['assistant','user']
                assert len(CALLS)-calls==1
                assert data['after']['DailyLifeEvent']==before['DailyLifeEvent'] and data['after']['GoalProgressEvent']==before['GoalProgressEvent']
                return data
        case('PG-R05-independent-concurrent-explicit-recovery',concurrent_recovery)
        def approval_race():
            from agent.schedule_preview_schemas import ScheduleCandidate,PrepareSchedulePreviewRequest
            from agent.schedule_preview_service import preview_schedule,prepare_schedule_preview
            now=datetime.now(timezone.utc);source='이틀 뒤에 30분 동안 독서할 거야.'
            with factory() as db:
                m=Message(user_id=uid,conversation_id=cid,role='user',content=source,metadata_={'synthetic':True});db.add(m);db.commit();mid=m.id
            candidate=ScheduleCandidate(user_id=uid,request_id=uuid4(),tool_name='create_schedule',
                arguments={'title':'독서','start_at':(now+timedelta(days=2)).isoformat(),'end_at':(now+timedelta(days=2,minutes=30)).isoformat()},
                reference_at=now,input_sha256=hashlib.sha256(source.encode()).hexdigest(),conversation_id=cid,message_id=mid)
            with factory() as db:
                preview=preview_schedule(db,candidate)
                prepared,_=prepare_schedule_preview(db,PrepareSchedulePreviewRequest(candidate=candidate,preview_digest=preview['preview_digest']))
            aid,confirmation=prepared.action_id,prepared.confirmation_id
            barrier=threading.Barrier(2);responses=[]
            def approve():
                barrier.wait(10)
                responses.append(TestClient(main.app).post(f'/agent/actions/{aid}/confirm',json={'user_id':str(uid),'confirmation_id':str(confirmation),
                    'preview_digest':preview['preview_digest']}))
            threads=[threading.Thread(target=approve) for _ in (0,1)]
            for t in threads:t.start()
            for t in threads:t.join(30)
            result['approval_race']={'action_id':str(aid),'confirm_responses':[dict(http=r.status_code,json=r.json()) for r in responses]}
            assert len(responses)==2 and any(r.status_code==200 for r in responses) and all(r.status_code in (200,409) for r in responses),result['approval_race']
            executions=[];barrier=threading.Barrier(2)
            def execute():
                barrier.wait(10)
                executions.append(TestClient(main.app).post(f'/agent/actions/{aid}/execute',json={'user_id':str(uid)}))
            threads=[threading.Thread(target=execute) for _ in (0,1)]
            for t in threads:t.start()
            for t in threads:t.join(30)
            with factory() as db:
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==aid))
                records=list(db.scalars(select(Schedule).where(Schedule.agent_action_id==action.id)))
            result['approval_race'].update(execute_responses=[dict(http=r.status_code,json=r.json()) for r in executions],schedule_count=len(records),attempt_count=action.attempt_count)
            assert len(records)==1 and action.status=='completed' and action.attempt_count==1,result['approval_race']
            assert all(r.status_code in (200,409) for r in executions)
            return result['approval_race']
        case('PG-C04-same-approval-real-prepare-confirm-execute',approval_race)
        def constraints():
            tables=('place_event_identity_links','place_report_revisions','thing_reports','thing_report_revisions')
            with engine.connect() as c:
                records=[dict(r._mapping) for r in c.execute(text("select rel.relname as table_name,con.conname,con.contype,pg_get_constraintdef(con.oid) as definition from pg_constraint con join pg_class rel on rel.oid=con.conrelid where rel.relname=ANY(:names) order by rel.relname,con.conname"),{'names':list(tables)})]
            assert all(any(r['table_name']==t and r['contype']=='f' for r in records) for t in tables)
            assert any(r['conname']=='fk_peil_identity' and 'user_id, identity_id, identity_kind' in r['definition'] for r in records)
            failures=[]
            for kind,expected in [('thing','23503'),('place','23514')]:
                try:
                    with engine.begin() as c:
                        c.execute(text("INSERT INTO thing_reports (id,user_id,identity_id,identity_kind,agent_action_id,payload,source_digest,message_id) VALUES (:id,:uid,:iid,:kind,:aid,'{}'::jsonb,:digest,:mid)"),
                            dict(id=uuid4(),uid=uuid4(),iid=uuid4(),kind=kind,aid=uuid4(),digest='a'*64,mid=uuid4()))
                except IntegrityError as e:
                    assert e.orig.sqlstate==expected
                    failures.append(dict(kind=kind,sqlstate=e.orig.sqlstate,constraint=e.orig.diag.constraint_name))
                else:raise AssertionError('invalid relation accepted')
            return {'physical_constraints':records,'rejected_invalid_relations':failures}
        case('PG-M05-actual-relation-constraints',constraints)
    result['sql']['total']=len(SQL)
    result['sql']['operations']={op:sum(s['operation']==op for s in SQL) for op in {s['operation'] for s in SQL}}
    result['connections']=sorted({s['pid'] for s in SQL if s['pid']})
    result['controlled_model_calls']=len(CALLS)
    for name,fn in [('connect',pid),('before_cursor_execute',before),('after_cursor_execute',after)]:event.remove(engine,name,fn)
