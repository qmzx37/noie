"""Actual /chat ASGI + SQLite + H2 + Schedule services; no paid model or native DB."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_preview_tests as preview
from datetime import datetime,timedelta,timezone
import hashlib,importlib,json,os,re,subprocess,unittest
from uuid import UUID,uuid4
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import event,select,func
from sqlalchemy.exc import IntegrityError
import database,models,main
import chat_persistence_service as persistence
import agent.executor_service as common
from auth_context import AuthPrincipal,resolve_auth_principal
from auth_ownership import require_core_principal
from agent.schedule_recurrence_schemas import RecurrenceRule
from agent.schedule_recurrence import occurrence_id
from agent.schedule_schemas import CancelScheduleArguments
from agent.schedule_executor import execute_schedule
from agent.schedule_chat_guard import schedule_chat_scope
from chat_request_lifecycle import ChatLeaseLost
from models import Schedule,ScheduleSeries,AgentAction,ChatRequestRecord,Message


class Cases(preview.Cases):
    def setUp(self):
        super().setUp()
        database.Base.metadata.create_all(self.engine)
        with self.engine.connect() as connection:
            connection.connection.driver_connection.create_function('clock_timestamp',0,lambda:datetime.now(timezone.utc).isoformat(' '))
        self.client.close()
        self.actor=self.uid
        self.stack.enter_context(patch.dict(os.environ,{'NOIE_CHAT_LEASE_ENABLED':'true','NOIE_CHAT_LEASE_SECONDS':'30',
            'NOIE_CHAT_HEARTBEAT_SECONDS':'10','NOIE_LV4_SHADOW_ENABLED':'false','NOIE_MEMORY_USE_RESTRICTION_ENABLED':'true'}))
        self.stack.enter_context(patch.object(persistence,'SessionLocal',self.factory))
        main.app.dependency_overrides[database.get_db]=self.app.dependency_overrides[database.get_db]
        main.app.dependency_overrides[resolve_auth_principal]=lambda:AuthPrincipal(self.actor)
        main.app.dependency_overrides[require_core_principal]=lambda:AuthPrincipal(self.actor)
        self.stack.callback(main.app.dependency_overrides.clear)
        self.client=TestClient(main.app)
        self.spies={}
        for name in ('analyze_text','generate_chat_reply_with_openai','generate_project_chat_reply_with_checkpoint_openai',
                     'prepare_chat_recommendation','retrieve_relevant_memories_safe','run_memory_extraction_background',
                     'run_chat_agent_integration','schedule_shadow'):
            self.spies[name]=self.stack.enter_context(patch.object(main,name,side_effect=AssertionError('Unexpected model/private/background path')))
        self.personal_selects=[]
        def observe(conn,cursor,statement,parameters,context,many):
            if statement.lstrip().upper().startswith('SELECT') and re.search(r'\b(?:body_state_events|emotion_events|cognitive_state_events|relationship_events)\b',statement):
                self.personal_selects.append(statement)
        event.listen(self.engine,'before_cursor_execute',observe)
        self.stack.callback(lambda:event.remove(self.engine,'before_cursor_execute',observe))

    def send(self,text,*,rid=None,schedule=None):
        data={'text':text,'request_id':str(rid or uuid4())}
        if schedule is not None:data['schedule']=schedule
        response=self.client.post('/chat',json=data)
        return response,data

    def start_flow(self,text,**fields):
        response,data=self.send(text,schedule={'reference_at':self.reference.isoformat(),'timezone_name':'UTC',**fields})
        self.assertEqual(response.status_code,200,response.text)
        body=response.json();self.assertIsNone(body['analysis']);self.assertEqual(body['analysis_status'],'NOT_RUN')
        self.assert_saved(body,data['request_id'])
        return body['schedule']

    def assert_saved(self,body,rid):
        with self.factory() as db:
            row=db.get(ChatRequestRecord,UUID(rid))
            self.assertEqual(row.status,'completed')
            self.assertGreaterEqual(row.fence_epoch,1)
            self.assertEqual(row.response,body)
            self.assertEqual(db.get(Message,row.assistant_message_id).content,body['reply'])

    def follow(self,flow,*,phase='ROUTE',text='추가 정보',**fields):
        schedule={'phase':phase,'flow_id':flow['flow_id'],'origin_message_id':flow['origin_message_id'],**fields}
        response,data=self.send(text,schedule=schedule)
        self.assertEqual(response.status_code,200,response.text)
        self.assert_saved(response.json(),data['request_id'])
        return response.json()['schedule']

    def stage(self,flow):
        view=flow['interpretation']
        return self.follow(flow,phase='SUBMIT',text='미리보기 제출',candidate=view['candidate'],preview_digest=view['preview']['preview_digest'])

    def approve(self,flow,**fields):
        if not isinstance(flow,dict):return super().approve(flow)
        action=flow['action']
        approval={key:action[key] for key in ('action_id','confirmation_id','preview_digest')}
        return self.follow(flow,phase='APPROVE',text='승인',approval=approval,**fields)

    def assert_no_model_or_personal_reads(self):
        for name,spy in self.spies.items():self.assertEqual(spy.call_count,0,name)
        self.assertEqual(self.personal_selects,[])

    def test_T01_create_is_preview_only_and_no_fabricated_state(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약 추가해 줘')
        self.assertEqual(flow['status'],'PREVIEW_READY')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        self.assertEqual(self.counts(),(0,0));self.assertEqual(self.counts_series(),(0,0,0,0))
        with self.factory() as db:self.assertEqual(db.scalar(select(func.count()).select_from(AgentAction)),0)
        self.assert_no_model_or_personal_reads()

    def test_T02_mention_and_unrelated_read_no_automatic_plan(self):
        flow=self.start_flow('내일 3시에 약속 있어.')
        self.assertEqual(flow['status'],'MENTION')
        self.assertEqual(self.counts(),(0,0))
        self.assert_no_model_or_personal_reads()

    def test_T03_read_current_single_and_occurrence_not_ai_evidence(self):
        row=self.create(title='Own single',start_at=self.start+timedelta(days=1),end_at=None)
        self.apply(self.change(self.classes(),__import__('agent.schedule_schemas',fromlist=['CreateScheduleArguments']).CreateScheduleArguments(
            title='Moved class',start_at=self.start+timedelta(days=2,hours=3),end_at=None),index=2))
        flow=self.start_flow('이번 주 일정 알려줘.')
        self.assertEqual(flow['status'],'READ_ONLY')
        self.assertIn('Own single',[r['title'] for r in flow['schedules']])
        self.assertIn('Moved class',[r['title'] for r in flow['schedules']])
        self.assertTrue(all(r['snapshot_sha256'] for r in flow['schedules']))
        self.assertEqual(flow['capabilities']['schedule_h1_evidence'],'NOT_SUPPORTED')
        self.assert_no_model_or_personal_reads()

    def test_T04_ambiguous_clock_continuation_keeps_origin(self):
        flow=self.start_flow('내일 3시에 병원 예약 추가')
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
        later=self.follow(flow,text='오후',state=flow['interpretation']['state'])
        self.assertEqual(later['status'],'PREVIEW_READY',later)
        self.assertEqual(later['origin_message_id'],flow['origin_message_id'])
        self.assertEqual(later['origin_reference_at'],flow['origin_reference_at'])
        self.assertEqual(later['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        self.assert_no_model_or_personal_reads()

    def test_T05_this_occurrence_approved_exactly(self):
        sid=self.classes()
        flow=self.start_flow('이번 주 월요일 수업만 취소해.',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=8)).isoformat())
        self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        self.assertEqual(flow['interpretation']['candidate']['arguments']['scope'],'THIS_OCCURRENCE')
        staged=self.stage(flow);self.assertEqual(staged['status'],'PENDING_APPROVAL')
        self.assertEqual(len(self.rows(sid,to_at=self.start+timedelta(days=40))),6)
        applied=self.approve(staged)
        self.assertEqual(applied['status'],'EXECUTED',applied)
        self.assertEqual([r['occurrence_index'] for r in self.rows(sid,to_at=self.start+timedelta(days=40))],[2,3,4,5,6])
        self.assert_no_model_or_personal_reads()

    def test_T06_following_monday_scope_and_recurrence_create(self):
        sid=self.classes()
        flow=self.start_flow('다음 주부터 월요일 수업 10시로 옮겨줘.',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=35)).isoformat())
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION',flow)
        changed=self.follow(flow,text='오전',state=flow['interpretation']['state'],answers={'conflict_check_until':(self.start+timedelta(days=35)).isoformat()})
        self.assertEqual(changed['status'],'PREVIEW_READY',changed)
        self.assertEqual(changed['interpretation']['candidate']['arguments']['scope'],'THIS_AND_FOLLOWING')
        self.assertEqual(self.approve(self.stage(changed))['status'],'EXECUTED')
        rows=self.rows(sid,to_at=self.start+timedelta(days=40))
        self.assertEqual(rows[0]['start_at'].hour,9);self.assertEqual(rows[2]['start_at'].hour,10)
        create=self.start_flow('앞으로 매주 금요일 운동 일정으로 등록해 줘.')
        self.assertEqual(create['status'],'NEEDS_CLARIFICATION')
        complete=self.follow(create,text='금요일 오전 9시',state=create['interpretation']['state'],answers={
            'start_at':(self.start+timedelta(days=4)).isoformat(),'conflict_check_until':(self.start+timedelta(days=30)).isoformat()})
        self.assertEqual(complete['status'],'PREVIEW_READY',complete)
        self.assertEqual(complete['interpretation']['candidate']['arguments']['title'],'운동')

    def test_T07_entire_series_scope(self):
        sid=self.classes(weekdays=(0,),count=None)
        flow=self.start_flow('매주 월요일 수업 전부 취소해.',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=30)).isoformat())
        self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        self.assertEqual(flow['interpretation']['candidate']['arguments']['scope'],'ENTIRE_SERIES')
        result=self.approve(self.stage(flow));self.assertEqual(result['status'],'EXECUTED',result)
        self.assertEqual(self.rows(sid,to_at=self.start+timedelta(days=30)),[])

    def test_T08_submit_binds_and_generic_yes_never_executes(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약 추가')
        before=self.counts()
        staged=self.stage(flow)
        self.assertEqual(self.counts(),before)
        generic=self.follow(staged,text='네')
        self.assertNotEqual(generic['status'],'EXECUTED')
        self.assertEqual(self.counts(),before)
        rejected=self.follow(staged,phase='APPROVE',text='아니요 승인하지 마',approval={key:staged['action'][key] for key in ('action_id','confirmation_id','preview_digest')})
        self.assertEqual(rejected['status'],'REJECTED')
        self.assertEqual(self.counts(),before)
        self.assertEqual(self.approve(staged)['status'],'EXECUTED')
        self.assertEqual(self.counts(),(1,0))

    def test_T09_preview_hash_scope_and_revision_tamper_rejected(self):
        row=self.create(title='수업',start_at=self.start+timedelta(days=1),end_at=None)
        flow=self.start_flow('내일 오후 3시로 수업 변경')
        bad=self.follow(flow,phase='SUBMIT',text='제출',candidate=flow['interpretation']['candidate'],preview_digest='0'*64)
        self.assertEqual(bad['status'],'REJECTED')
        staged=self.stage(flow)
        execute_schedule(self.context(self.plan('update_schedule',self.change_args(row,title='Changed elsewhere',start_at=row.start_at,end_at=None))),self.factory)
        self.assertEqual(self.approve(staged)['status'],'REJECTED')
        with self.factory() as db:self.assertEqual(db.get(Schedule,row.id).title,'Changed elsewhere')

    def test_T10_origin_cross_account_and_payload_cache_reuse_rejected(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약 추가')
        staged=self.stage(flow)
        self.actor=self.oid
        foreign=self.follow(staged,phase='APPROVE',text='승인',approval={key:staged['action'][key] for key in ('action_id','confirmation_id','preview_digest')})
        self.assertEqual(foreign['status'],'REJECTED')
        self.assertNotIn('병원',json.dumps(foreign,ensure_ascii=False))
        self.actor=self.uid
        approval={key:staged['action'][key] for key in ('action_id','confirmation_id','preview_digest')}
        rid=uuid4();response,data=self.send('승인',rid=rid,schedule={'phase':'APPROVE','flow_id':staged['flow_id'],
            'origin_message_id':staged['origin_message_id'],'approval':approval})
        self.assertEqual(response.status_code,200,response.text)
        altered=json.loads(json.dumps(data));altered['schedule']['approval']['preview_digest']='0'*64
        denied=self.client.post('/chat',json=altered)
        self.assertEqual(denied.status_code,409)
        self.assertEqual(self.counts(),(1,0))

    def test_T11_duplicate_approval_and_chat_cache_no_duplicate_rows(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        approval={key:staged['action'][key] for key in ('action_id','confirmation_id','preview_digest')}
        rid=uuid4();response,data=self.send('승인',rid=rid,schedule={'phase':'APPROVE','flow_id':staged['flow_id'],
            'origin_message_id':staged['origin_message_id'],'approval':approval})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.post('/chat',json=data).json(),response.json())
        retry=self.approve(staged)
        self.assertEqual(retry['status'],'EXECUTED');self.assertFalse(retry['action']['executor_called'])
        self.assertEqual(self.counts(),(1,0))

    def test_T12_new_conflict_after_approval_stops_domain_write(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        confirmed=self.client.post('/agent/actions/'+staged['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':staged['action']['confirmation_id'],'preview_digest':staged['action']['preview_digest']})
        self.assertEqual(confirmed.status_code,200,confirmed.text)
        self.create(title='New conflict',start_at=self.start+timedelta(days=1,hours=6),end_at=None)
        result=self.approve(staged)
        self.assertEqual(result['status'],'FAILED',result)
        self.assertEqual(self.counts(),(1,0))

    def test_T13_old_evidence_filter_permission_and_no_fake_h1(self):
        from memory_use_policy_service import schedule_source_predicate,authorized_schedules,bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        row=self.create(title='Source eligibility',start_at=self.start+timedelta(days=1),end_at=None)
        with self.factory() as db:
            self.assertEqual([r.id for r in authorized_schedules(db,self.uid,[row],self.reference)],[row.id])
            source=db.get(Message,row.message_id)
            memory=models.Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(models.MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
            self.assertEqual(authorized_schedules(db,self.uid,[row],self.reference),[])
        another=self.create(title='Mutable source',start_at=self.start+timedelta(days=2),end_at=None)
        execute_schedule(self.context(self.plan('update_schedule',self.change_args(another,title='Changed',start_at=another.start_at,end_at=None))),self.factory)
        with self.factory() as db:self.assertEqual(db.scalar(select(Schedule.id).where(Schedule.id==another.id,schedule_source_predicate(self.uid,self.reference))),None)
        from agent.chat_recommendation_binding import SourceBinding
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):SourceBinding(domain='schedule',evidence_ref='schedule_1',owner_id=self.uid,
            record_id=row.id,message_ids=(row.message_id,),snapshot_sha256='a'*64,usage='PRODUCT_USED')
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        before=self.counts()
        with self.factory() as db:
            source=db.get(Message,UUID(staged['origin_message_id']))
            memory=models.Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(models.MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        approval={key:staged['action'][key] for key in ('action_id','confirmation_id','preview_digest')}
        response,_=self.send('승인',schedule={'phase':'APPROVE','flow_id':staged['flow_id'],
            'origin_message_id':staged['origin_message_id'],'approval':approval})
        self.assertEqual(response.status_code,403,response.text)
        self.assertEqual(self.counts(),before)
        changed=self.start_flow('모레 오후 3시에 병원 예약 추가')
        with self.factory() as db:
            db.get(Message,UUID(changed['origin_message_id'])).content='Synthetic changed source';db.commit()
        self.assertEqual(self.stage(changed)['status'],'REJECTED')
        self.assertEqual(self.counts(),before)

    def test_T14_personal_profiles_disabled_without_private_selects(self):
        for profile in ('STATE','RELATIONSHIP','STATE_RELATIONSHIP'):
            flow=self.start_flow('내일 오후 3시에 병원 예약 추가',context_profile=profile)
            self.assertEqual(flow['status'],'NOT_SUPPORTED')
            self.assertEqual(flow['capabilities']['MODEL_REPORTED_USED'],[])
            self.assertEqual(flow['capabilities']['PRODUCT_USED'],[])
        self.assert_no_model_or_personal_reads()

    def test_T15_stale_chat_fence_rolls_back_domain(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약 추가');staged=self.stage(flow)
        # Acquire a real fresh current chat request, then lose only its epoch inside the write transaction.
        fresh=persistence.begin_chat_request('Synthetic approval turn',uuid4(),authenticated_user_id=self.uid).context
        aid=UUID(staged['action']['action_id'])
        from agent.action_service import confirm_action
        from agent.action_schemas import ConfirmationRequest
        with self.factory() as db:confirm_action(db,aid,ConfirmationRequest(user_id=self.uid,
            confirmation_id=UUID(staged['action']['confirmation_id']),preview_digest=staged['action']['preview_digest']))
        _,lease=common._acquire_lease(aid,self.uid)
        context=preview.legacy.ExecutorContext(str(aid),str(self.uid),lease.tool_name,lease.attempt_count)
        def lose():
            with self.factory() as db:
                row=db.get(ChatRequestRecord,fresh.request_id);row.fence_epoch+=1;db.commit()
        with schedule_chat_scope(fresh):
            with self.assertRaises(ChatLeaseLost):execute_schedule(context,self.factory,before_insert=lose)
        self.assertEqual(self.counts(),(0,0))

    def test_T16_domain_and_assistant_failures_are_distinct_and_retry_once(self):
        import agent.create_schedule_executor as create_module
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        def fail_domain():raise RuntimeError('Synthetic domain commit failure')
        original=create_module.execute_schedule
        with patch.object(create_module,'execute_schedule',side_effect=lambda ctx,factory,**kw:original(ctx,factory,before_commit=fail_domain,**kw)):
            failed=self.approve(staged)
        self.assertEqual(failed['status'],'FAILED');self.assertEqual(self.counts(),(0,0))
        flag={'fail':True}
        def fail_assistant(conn,cursor,statement,parameters,context,many):
            if flag['fail'] and statement.startswith('INSERT INTO messages') and 'assistant' in parameters:
                raise IntegrityError(statement,parameters,RuntimeError('Synthetic assistant INSERT failure'))
        event.listen(self.engine,'before_cursor_execute',fail_assistant)
        approval={key:staged['action'][key] for key in ('action_id','confirmation_id','preview_digest')}
        try:
            response,data=self.send('승인',schedule={'phase':'APPROVE','flow_id':staged['flow_id'],
                'origin_message_id':staged['origin_message_id'],'approval':approval})
        finally:event.remove(self.engine,'before_cursor_execute',fail_assistant)
        self.assertEqual(response.status_code,503,response.text)
        self.assertEqual(self.counts(),(1,0))  # Approved domain commit is not falsely claimed rolled back.
        with self.factory() as db:
            row=db.get(ChatRequestRecord,UUID(data['request_id']));self.assertEqual(row.status,'failed');self.assertIsNone(row.assistant_message_id)
        recovered=self.approve(staged)
        self.assertEqual(recovered['status'],'EXECUTED');self.assertFalse(recovered['action']['executor_called'])
        self.assertEqual(self.counts(),(1,0))

    def test_T17_background_model_schedule_bypass_is_closed(self):
        import chat_agent_integration_service as integration
        from agent.schemas import OrchestratorAction,OrchestratorResult
        from agent.schedule_schemas import CreateScheduleArguments
        args=CreateScheduleArguments(title='Unbound model plan',start_at=self.start,end_at=None)
        routing=OrchestratorResult(needs_action=True,actions=[OrchestratorAction(type='schedule',intent='create_schedule',mode='execute',
            reason='Synthetic routing',confidence=.95,requires_confirmation=True,execution_order=1,arguments=args)])
        with patch.object(integration,'retrieve_relevant_memories_safe',return_value=[]),patch.object(integration,'orchestrate_with_openai',return_value=routing):
            integration.run_chat_agent_integration(self.mid,uuid4())
        with self.factory() as db:self.assertEqual(db.scalar(select(func.count()).select_from(AgentAction)),0)

    def test_T18_legacy_chat_serialization_and_non_schedule_route(self):
        analysis=main.build_response('안녕',{'primary_axis':{'like':.2,'dislike':.1},
            'emotion_axis':{axis:.1 for axis in 'FADJCGTR'},'state_summary':'SYNTHETIC_MODEL_FIXTURE'},'rule_based')
        import lv4_production_service as production
        from types import SimpleNamespace
        with patch.object(main,'analyze_text',return_value=(analysis,'rule_based')), \
             patch.object(main,'generate_chat_reply_with_openai',return_value='SYNTHETIC_LEGACY_REPLY'), \
             patch.object(main,'retrieve_relevant_memories_safe',return_value=[]), \
             patch.object(main,'prepare_chat_recommendation',return_value=(None,None)), \
             patch.object(production,'try_lv4_production_decision',return_value=SimpleNamespace(status='NOT_RUN')), \
             patch.object(main,'run_memory_extraction_background'),patch.object(main,'run_chat_agent_integration'),patch.object(main,'schedule_shadow'):
            # A temporal word plus an appointment noun is not itself a Schedule request.
            response,data=self.send('오늘 약속 때문에 마음이 힘들어')
        self.assertEqual(response.status_code,200,response.text)
        body=response.json();self.assertNotIn('schedule',body);self.assertNotIn('analysis_status',body)
        self.assert_saved(body,data['request_id'])
        old=Path(__file__).resolve().parents[3].parent/'noie-phase15-3-schedule-20261102-1/candidate/backend'
        program="import sys,json;sys.path.insert(0,sys.argv[1]);import dotenv;dotenv.load_dotenv=lambda *a,**k:False;import os;os.environ['DATABASE_URL']='';from schemas import ChatResponse;print(json.dumps(ChatResponse.model_validate(json.load(sys.stdin)).model_dump(mode='json'),sort_keys=True))"
        run=subprocess.run([sys.executable,'-I','-B','-c',program,str(old)],input=json.dumps(body).encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.assertEqual(run.returncode,0,run.stderr.decode(errors='replace'))
        self.assertEqual(json.loads(run.stdout),body)


if __name__=='__main__':
    suite=unittest.TestSuite(Cases(name) for name in sorted(Cases.__dict__) if name.startswith('test_T'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps({'kind':'REAL_CHAT_ASGI_SYNTHETIC_SQLITE_CURRENT_REQUEST_ONLY','PASS':result.testsRun-len(result.failures)-len(result.errors),
        'FAIL':len(result.failures),'ERROR':len(result.errors),'Schedule_models':'NOT_CALLED','Legacy_models':'MOCK_ONLY',
        'Native_PostgreSQL':'NOT_RUN','Luna':'NOT_RUN','live_authentication':'NOT_RUN'}))
    raise SystemExit(not result.wasSuccessful())
