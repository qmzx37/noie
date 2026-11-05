"""Focused RAM SQLite/ASGI completion and title tests; no model or Native DB."""
from pathlib import Path
import os,sys
ROOT=Path(__file__).resolve().parents[3]
baseline=os.environ.get('NOIE_157_BASELINE')
sys.path.insert(0,str(Path(baseline)/'backend/evals' if baseline else Path(__file__).resolve().parent))
import run_schedule_chat_tests as chat
import hashlib,json,unittest
from datetime import timedelta
from uuid import UUID,uuid4
from unittest.mock import patch
from sqlalchemy import select,func,event
from sqlalchemy.exc import IntegrityError
from models import Schedule,ScheduleMutation,ScheduleSeries,ScheduleSegment,ScheduleException,ScheduleSeriesMutation,AgentAction,ChatRequestRecord,Message,Recommendation
from agent.schedule_schemas import CreateScheduleArguments
import agent.schedule_chat_service as service
import agent.executor_service as common

TRACES={}


class Cases(chat.Cases):
    def setUp(self):
        super().setUp();self.trace=[]

    def tearDown(self):
        TRACES[self._testMethodName]=self.trace
        super().tearDown()

    def send(self,text,**fields):
        response,data=super().send(text,**fields)
        self.trace.append({'request':data,'http':response.status_code,'body':response.json()})
        return response,data

    def domain(self):
        with self.factory() as db:
            rows={m.__tablename__:[{c.name:getattr(r,m.__mapper__.get_property_by_column(c).key) for c in m.__table__.columns}
                for r in db.scalars(select(m).order_by(*m.__table__.primary_key.columns))] for m in
                (Schedule,ScheduleMutation,ScheduleSeries,ScheduleSegment,ScheduleException,ScheduleSeriesMutation)}
        return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest()

    def failed_assistant(self,staged):
        def fail(conn,cursor,statement,parameters,context,many):
            role=parameters.get('role') if isinstance(parameters,dict) else 'assistant' if 'assistant' in parameters else None
            if statement.startswith('INSERT INTO messages') and role=='assistant':
                raise IntegrityError(statement,parameters,RuntimeError('Synthetic Assistant failure'))
        event.listen(self.engine,'before_cursor_execute',fail)
        try:
            response,data=self.send('승인',schedule={'phase':'APPROVE','flow_id':staged['flow_id'],
                'origin_message_id':staged['origin_message_id'],
                'approval':{k:staged['action'][k] for k in ('action_id','confirmation_id','preview_digest')}})
        finally:event.remove(self.engine,'before_cursor_execute',fail)
        self.assertEqual(response.status_code,503,response.text)
        return response,data

    def test_A1_success_and_preview_title(self):
        before=self.domain();flow=self.start_flow('내일 오후 3시에 병원 예약해 줘')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['title'],'병원 예약')
        self.assertEqual(self.domain(),before)
        result=self.approve(self.stage(flow));self.assertEqual(result['status'],'EXECUTED')
        with self.factory() as db:
            row=db.scalar(select(Schedule));self.assertEqual(row.title,'병원 예약');self.assertEqual(row.revision,1)
        self.assert_no_model_or_personal_reads()

    def test_A2_committed_failure_notice_status_and_idempotency(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약해 줘'))
        response,data=self.failed_assistant(staged);detail=response.json()['detail']
        self.assertIsInstance(detail,dict)
        self.assertEqual(detail['operation_status'],'COMPLETED')
        self.assertFalse(detail['assistant_response_saved']);self.assertFalse(detail['automatic_execution_retry'])
        action_id=staged['action']['action_id'];self.assertEqual(detail['action_id'],action_id)
        status=self.client.get(detail['status_path'],params={'user_id':str(self.uid)})
        self.assertEqual(status.status_code,200);self.assertEqual(status.json()['result'],detail['result'])
        with self.factory() as db:
            request=db.get(ChatRequestRecord,UUID(data['request_id']))
            self.assertEqual(request.status,'failed');self.assertIsNone(request.assistant_message_id)
            self.assertEqual(db.scalar(select(func.count()).select_from(Schedule)),1)
            self.assertEqual(db.scalar(select(func.count()).select_from(Recommendation)),0)
        before=self.domain()
        self.assertEqual(self.client.post('/chat',json=data).status_code,409)
        for _ in range(2):
            again=self.approve(staged);self.assertEqual(again['status'],'EXECUTED')
            self.assertFalse(again['action']['executor_called']);self.assertEqual(again['action']['result'],detail['result'])
        self.assertEqual(self.domain(),before)
        self.actor=self.oid
        self.assertEqual(self.client.get(detail['status_path'],params={'user_id':str(self.oid)}).status_code,404)
        self.assert_no_model_or_personal_reads()

    def test_A3_unknown_read_failure_is_not_success(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 약속 추가'))
        with patch('agent.action_service.get_action',side_effect=RuntimeError('Synthetic status read unavailable')):
            response,_=self.failed_assistant(staged)
        detail=response.json()['detail'];self.assertEqual(detail['operation_status'],'UNKNOWN')
        self.assertNotIn('result',detail);self.assertNotIn('action_id',detail)
        with self.factory() as db:self.assertEqual(db.scalar(select(func.count()).select_from(Schedule)),1)

    def test_A4_domain_save_failure_is_not_success(self):
        import agent.create_schedule_executor as executor
        staged=self.stage(self.start_flow('내일 오후 3시에 약속 추가'));before=self.domain()
        original=executor.execute_schedule
        def fail():raise RuntimeError('Synthetic domain precommit failure')
        with patch.object(executor,'execute_schedule',side_effect=lambda ctx,fac,**kw:original(ctx,fac,before_commit=fail,**kw)):
            result=self.approve(staged)
        self.assertEqual(result['status'],'FAILED');self.assertEqual(self.domain(),before)
        self.assertEqual(self.counts(),(0,0))

    def test_A5_status_is_read_only_and_origin_revocation_fails_closed(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 약속 추가'))
        captured={};original=service.schedule_failure_detail
        def capture(request,context,factory):
            captured.update(request=request,context=context,factory=factory)
            return original(request,context,factory)
        with patch.object(service,'schedule_failure_detail',side_effect=capture):response,_=self.failed_assistant(staged)
        before=self.snapshot()
        for _ in range(2):self.assertEqual(original(**captured)['operation_status'],'COMPLETED')
        self.assertEqual(self.snapshot(),before)
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        from auth_context import AuthPrincipal
        import models
        with self.factory() as db:
            source=db.get(Message,UUID(staged['origin_message_id']))
            memory=models.Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(models.MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        before=self.snapshot();self.assertEqual(original(**captured)['operation_status'],'UNKNOWN')
        self.assertEqual(self.snapshot(),before)
        with self.factory() as db:db.get(Message,UUID(staged['origin_message_id'])).content='Synthetic changed source';db.commit()
        before=self.snapshot();self.assertEqual(original(**captured)['operation_status'],'UNKNOWN')
        self.assertEqual(self.snapshot(),before)

    def retry_series(self,text):
        sid=self.classes(weekdays=(0,),count=5)
        flow=self.start_flow(text,review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=40)).isoformat())
        self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        staged=self.stage(flow);response,_=self.failed_assistant(staged)
        self.assertEqual(response.json()['detail']['operation_status'],'COMPLETED')
        before=self.domain();old=self.rows(sid,include_cancelled=True,to_at=self.start+timedelta(days=40))
        self.assertFalse(self.approve(staged)['action']['executor_called'])
        self.assertEqual(self.domain(),before)
        self.assertEqual(self.rows(sid,include_cancelled=True,to_at=self.start+timedelta(days=40)),old)

    def test_A6_this_occurrence_retry(self):self.retry_series('이번 주 월요일 수업만 취소해')
    def test_A7_following_retry(self):self.retry_series('다음 주부터 수업 이후 전부 취소해')
    def test_A8_entire_series_retry(self):self.retry_series('매주 월요일 수업 전부 취소해')

    def test_B1_command_titles(self):
        for text,title in [('내일 오후 3시에 병원 예약해 줘','병원 예약'),
                ('매주 월요일 오전 9시에 수업 등록해 줘','수업'),
                ('금요일 오후 6시에 운동 일정 만들어 줘','운동')]:
            with self.subTest(text=text):
                flow=self.start_flow(text,answers={'conflict_check_until':(self.start+timedelta(days=40)).isoformat()})
                self.assertEqual(flow['status'],'PREVIEW_READY',flow)
                self.assertEqual(flow['interpretation']['candidate']['arguments']['title'],title)
        missing=self.start_flow('매주 월요일 수업 등록해 줘')
        self.assertEqual(missing['status'],'NEEDS_CLARIFICATION')
        ready=self.follow(missing,state=missing['interpretation']['state'],answers={'meridiem':'AM',
            'start_at':self.start.isoformat(),'conflict_check_until':(self.start+timedelta(days=40)).isoformat()})
        self.assertEqual(ready['interpretation']['candidate']['arguments']['title'],'수업')

    def test_B2_explicit_title_preserves_meaningful_time_and_command_words(self):
        text='내일 오후 3시에 제목은 "오후 6시 등록 카페에서 내일 준비"로 등록해 줘'
        flow=self.start_flow(text);self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        self.assertEqual(flow['interpretation']['candidate']['arguments']['title'],'오후 6시 등록 카페에서 내일 준비')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        self.assertEqual(self.approve(self.stage(flow))['status'],'EXECUTED')

    def test_B3_ambiguous_title_requires_confirmation(self):
        text='내일 오후 3시에 병원 예약하고 약 받는 일정 만들어 줘'
        flow=self.start_flow(text);self.assertEqual(flow['status'],'NEEDS_CLARIFICATION',flow)
        self.assertIsNone(flow['interpretation']['candidate']);self.assertEqual(self.counts(),(0,0))
        ready=self.follow(flow,state=flow['interpretation']['state'],answers={'title':'병원 예약 및 약 수령'})
        self.assertEqual(ready['status'],'PREVIEW_READY',ready)
        self.assertEqual(ready['interpretation']['candidate']['arguments']['title'],'병원 예약 및 약 수령')
        ambiguous=self.start_flow('내일 오후 3시에 6시내고향 촬영 일정 만들어 줘')
        self.assertEqual(ambiguous['status'],'NEEDS_CLARIFICATION')
        self.assertIsNone(ambiguous['interpretation']['candidate'])
        self.assertEqual(self.counts(),(0,0))

    def test_B4_series_stored_title_matches_preview(self):
        flow=self.start_flow('매주 월요일 오전 9시에 수업 등록해 줘',answers={
            'conflict_check_until':(self.start+timedelta(days=40)).isoformat()})
        self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        self.assertEqual(self.approve(self.stage(flow))['status'],'EXECUTED')
        with self.factory() as db:
            segment=db.scalar(select(ScheduleSegment));self.assertEqual(segment.spec['title'],'수업')

    def test_B5_existing_rows_and_named_places_unchanged(self):
        row=self.create(title='병원 예약해 줘',start_at=self.start+timedelta(days=10),end_at=None)
        sid=self.classes(weekdays=(0,),count=3);before=self.domain()
        flow=self.start_flow('내일 오후 3시에 추가역 등록센터 방문 일정 만들어 줘')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['title'],'추가역 등록센터 방문')
        self.assertEqual(self.domain(),before)
        with self.factory() as db:
            saved=db.get(Schedule,row.id);self.assertEqual(saved.title,'병원 예약해 줘');self.assertEqual(saved.revision,1)

    def test_B6_preview_tampering_rejected(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약해 줘');candidate=json.loads(json.dumps(flow['interpretation']['candidate']))
        candidate['arguments']['title']='Changed after preview';before=self.domain()
        changed=self.follow(flow,phase='SUBMIT',candidate=candidate,preview_digest=flow['interpretation']['preview']['preview_digest'])
        self.assertEqual(changed['status'],'REJECTED');self.assertEqual(self.domain(),before)


NAMES=[name for name in Cases.__dict__ if name.startswith('test_')]
# Existing product regressions are deliberately selected, not entire suites.
REGRESSIONS=['test_02_api_detail_list_update_cancel','test_S10_target_revision_stale_before_confirm_and_after_approval',
             'test_T12_new_conflict_after_approval_stops_domain_write','test_T13_old_evidence_filter_permission_and_no_fake_h1',
             'test_T18_legacy_chat_serialization_and_non_schedule_route']


def run():
    wanted=['test_A2_committed_failure_notice_status_and_idempotency','test_B1_command_titles'] if baseline else NAMES+REGRESSIONS
    suite=unittest.TestSuite([Cases(name) for name in wanted])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    out=Path(os.environ['NOIE_157_RESULTS']);out.mkdir(exist_ok=True,parents=True)
    (out/'traces.json').write_text(json.dumps(TRACES,ensure_ascii=True,indent=2,default=str)+'\n',encoding='ascii')
    failed={test.id().split(' (')[0] for test,_ in result.failures}
    errored={test.id().split(' (')[0] for test,_ in result.errors}
    record={'mode':'BASELINE' if baseline else 'MODIFIED','tests':result.testsRun,'PASS':result.testsRun-len(failed|errored),
        'FAIL':len(failed),'ERROR':len(errored),'failed_assertions_including_subtests':len(result.failures),
        'Browser_E2E':'NOT_RUN','Native_PostgreSQL':'NOT_RUN','paid_API_calls':0}
    (out/'result.json').write_text(json.dumps(record,indent=2)+'\n',encoding='ascii');print(json.dumps(record))
    return not result.wasSuccessful()

if __name__=='__main__':raise SystemExit(run())
