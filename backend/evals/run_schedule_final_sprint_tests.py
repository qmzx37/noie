"""Focused continuation tests through real /chat + RAM SQLite; never a live model or DB."""
from pathlib import Path
import json,os,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_completion_tests as prior
import run_schedule_semantic_tests as sdk
import run_bundle_schedule_context_tests as mixed
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID
from sqlalchemy import select
from models import Schedule,ScheduleException,ScheduleSeries,Message,AgentAction
from agent.schedule_executor import execute_schedule
from agent.schedule_preview_schemas import ScheduleCandidate
from agent.schedule_preview_service import preview_schedule


class Turns(prior.Cases):
    def target_flow(self):
        first=self.create(title='수업',start_at=self.start+timedelta(days=1),end_at=None)
        second=self.create(title='수업',start_at=self.start+timedelta(days=1,hours=3),end_at=None)
        flow=self.start_flow('내일 오후 3시로 수업 변경')
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
        self.assertEqual(len(flow['interpretation']['options']),2)
        return first,second,flow

    def choose(self,flow,target,**fields):
        return self.follow(flow,text='선택한 수업',state=flow['interpretation']['state'],
            answers={'target_id':str(target.id),'target_kind':'single',**fields})

    def expire(self,flow):
        with self.factory() as db:
            source=db.get(Message,UUID(flow['origin_message_id']))
            source.created_at=datetime.now(timezone.utc)-timedelta(minutes=16);db.commit()

    def test_M01_create_clock_answer_Preview_then_explicit_approval(self):
        before=self.domain();flow=self.start_flow('내일 3시에 병원 예약 추가')
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
        ready=self.follow(flow,text='오후',state=flow['interpretation']['state'])
        self.assertEqual(ready['status'],'PREVIEW_READY',ready)
        self.assertEqual(ready['origin_message_id'],flow['origin_message_id'])
        self.assertEqual(ready['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        self.assertEqual(self.domain(),before)
        staged=self.stage(ready);self.assertEqual(self.domain(),before)
        self.assertEqual(self.approve(staged)['status'],'EXECUTED')
        self.assertFalse(self.approve(staged)['action']['executor_called'])
        self.assertEqual(self.counts(),(1,0));self.assert_no_model_or_personal_reads()

    def test_M02_insufficient_answer_asks_again_without_write(self):
        before=self.domain();flow=self.start_flow('내일 3시에 약속 추가')
        unknown=self.follow(flow,text='모르겠어',state=flow['interpretation']['state'])
        self.assertEqual(unknown['status'],'NEEDS_CLARIFICATION');self.assertIsNone(unknown['interpretation']['candidate'])
        ready=self.follow(unknown,text='오후',state=unknown['interpretation']['state'])
        self.assertEqual(ready['status'],'PREVIEW_READY');self.assertEqual(self.domain(),before)

    def test_M03_update_target_answer_binds_saved_Revision(self):
        first,second,flow=self.target_flow();before=self.domain()
        ready=self.choose(flow,second)
        self.assertEqual(ready['status'],'PREVIEW_READY',ready)
        args=ready['interpretation']['candidate']['arguments']
        self.assertEqual(args['schedule_id'],str(second.id));self.assertEqual(args['expected_revision'],second.revision)
        self.assertEqual(ready['interpretation']['state']['answers']['target_revision'],second.revision)
        self.assertEqual(self.domain(),before)
        staged=self.stage(ready);self.assertEqual(staged['status'],'PENDING_APPROVAL',staged)
        self.assertEqual(self.approve(staged)['status'],'EXECUTED')
        with self.factory() as db:
            self.assertEqual(db.get(Schedule,first.id).revision,1)
            self.assertEqual(db.get(Schedule,second.id).revision,2)

    def test_M04_target_modified_after_question_old_option_is_stale(self):
        first,second,flow=self.target_flow()
        execute_schedule(self.context(self.plan('update_schedule',self.change_args(second,title='Changed elsewhere',
            start_at=second.start_at,end_at=None))),self.factory)
        before=self.domain();stale=self.choose(flow,second)
        self.assertEqual(stale['status'],'NEEDS_CLARIFICATION');self.assertIsNone(stale['interpretation']['candidate'])
        self.assertTrue(any('변경' in question for question in stale['questions']))
        self.assertEqual(self.domain(),before)

    def test_M05_selected_target_cannot_be_switched_in_same_flow(self):
        first,second,flow=self.target_flow();ready=self.choose(flow,first);before=self.domain()
        denied=self.follow(ready,text='다른 수업',state=ready['interpretation']['state'],
            answers={'target_id':str(second.id),'target_kind':'single','target_revision':second.revision})
        self.assertEqual(denied['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M06_forged_state_and_foreign_option_rejected(self):
        first,second,flow=self.target_flow();before=self.domain()
        forged=json.loads(json.dumps(flow['interpretation']['state']))
        forged['answers'].update(target_id=str(first.id),target_revision=first.revision,target_kind='single')
        result=self.follow(flow,text='선택',state=forged)
        self.assertEqual(result['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M07_other_account_cannot_continue_or_see_target(self):
        first,second,flow=self.target_flow();before=self.domain();self.actor=self.oid
        denied=self.choose(flow,first)
        self.assertEqual(denied['status'],'REJECTED')
        self.assertNotIn('수업',json.dumps(denied,ensure_ascii=False));self.assertEqual(self.domain(),before)

    def test_M08_expired_question_not_resumed_by_new_reference(self):
        flow=self.start_flow('내일 3시에 병원 예약 추가');self.expire(flow);before=self.domain()
        denied=self.follow(flow,text='오후',state=flow['interpretation']['state'],reference_at=self.reference.isoformat())
        self.assertEqual(denied['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M09_expired_approval_rejected_at_chat_and_Action_API(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        self.expire(staged);before=self.domain()
        self.assertEqual(self.approve(staged)['status'],'REJECTED')
        action=staged['action']
        response=self.client.post('/agent/actions/'+action['action_id']+'/confirm',json={'user_id':str(self.uid),
            'confirmation_id':action['confirmation_id'],'preview_digest':action['preview_digest']})
        self.assertEqual(response.status_code,409,response.text);self.assertEqual(self.domain(),before)

    def test_M10_old_state_cannot_replace_latest_resolved_state(self):
        flow=self.start_flow('내일 3시에 병원 예약 추가')
        ready=self.follow(flow,text='오후',state=flow['interpretation']['state']);before=self.domain()
        self.assertEqual(ready['status'],'PREVIEW_READY')
        replay=self.follow(flow,text='오전',state=flow['interpretation']['state'])
        self.assertEqual(replay['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M11_new_valid_hash_does_not_replace_reviewed_candidate(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약 추가')
        candidate=ScheduleCandidate.model_validate(flow['interpretation']['candidate'])
        candidate.arguments={**candidate.arguments,'title':'Unreviewed title'}
        with self.factory() as db:view=preview_schedule(db,candidate)
        before=self.domain()
        denied=self.follow(flow,phase='SUBMIT',candidate=candidate.model_dump(mode='json'),preview_digest=view['preview_digest'])
        self.assertEqual(denied['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M12_recurrence_scope_answer_only_then_Preview_and_approval(self):
        sid=self.classes(weekdays=(0,),count=4)
        upper=self.start+timedelta(days=35);before=self.domain()
        flow=self.start_flow('이번 주 월요일 수업 오전 10시로 변경',review_from=self.start.isoformat(),review_to=upper.isoformat(),
            answers={'conflict_check_until':upper.isoformat()})
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION',flow)
        self.assertEqual(flow['interpretation']['state']['answers']['target_id'],str(sid))
        ready=self.follow(flow,text='이번만',state=flow['interpretation']['state'])
        self.assertEqual(ready['status'],'PREVIEW_READY',ready)
        args=ready['interpretation']['candidate']['arguments']
        self.assertEqual(args['scope'],'THIS_OCCURRENCE');self.assertEqual(args['occurrence_index'],1)
        self.assertEqual(self.domain(),before)
        staged=self.stage(ready);self.assertEqual(staged['status'],'PENDING_APPROVAL',staged);self.assertEqual(self.domain(),before)
        self.assertEqual(self.approve(staged)['status'],'EXECUTED')
        rows=self.rows(sid,to_at=upper)
        self.assertEqual(rows[0]['start_at'].hour,10);self.assertEqual(rows[1]['start_at'].hour,9)
        self.assertFalse(self.approve(staged)['action']['executor_called'])

    def test_M13_explicit_scope_conflict_and_forged_Revision_rejected(self):
        first,second,flow=self.target_flow();before=self.domain()
        denied=self.choose(flow,first,target_revision=999)
        self.assertEqual(denied['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M14_missing_saved_state_cannot_resume(self):
        flow=self.start_flow('내일 3시에 약속 추가');before=self.domain()
        result=self.follow(flow,text='오후')
        self.assertEqual(result['status'],'REJECTED');self.assertEqual(self.domain(),before)

    def test_M15_already_completed_Action_status_survives_expiry(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        self.assertEqual(self.approve(staged)['status'],'EXECUTED');before=self.domain();self.expire(staged)
        status=self.client.get('/agent/actions/'+staged['action']['action_id'],params={'user_id':str(self.uid)})
        self.assertEqual(status.status_code,200,status.text);self.assertEqual(status.json()['status'],'completed')
        self.assertEqual(self.domain(),before)

    def test_M16_context_Native_switch_is_default_OFF_not_a_PASS(self):
        from agent.schedule_personalization import context_backend_supported
        db=SimpleNamespace(get_bind=lambda:SimpleNamespace(dialect=SimpleNamespace(name='postgresql')))
        with patch.dict(os.environ,{'NOIE_SCHEDULE_CONTEXT_NATIVE_ENABLED':'false'}):self.assertFalse(context_backend_supported(db))
        with patch.dict(os.environ,{'NOIE_SCHEDULE_CONTEXT_NATIVE_ENABLED':'true'}):self.assertTrue(context_backend_supported(db))
        db=SimpleNamespace(get_bind=lambda:SimpleNamespace(dialect=SimpleNamespace(name='unknown')))
        self.assertFalse(context_backend_supported(db))

    def test_M18_expired_confirmed_Action_cannot_execute(self):
        staged=self.stage(self.start_flow('내일 오후 3시에 병원 예약 추가'))
        action=staged['action']
        confirmed=self.client.post('/agent/actions/'+action['action_id']+'/confirm',json={'user_id':str(self.uid),
            'confirmation_id':action['confirmation_id'],'preview_digest':action['preview_digest']})
        self.assertEqual(confirmed.status_code,200,confirmed.text)
        self.expire(staged);before=self.domain()
        attempt=self.client.post('/agent/actions/'+action['action_id']+'/execute',json={'user_id':str(self.uid)})
        self.assertEqual(attempt.status_code,200,attempt.text)
        self.assertEqual(attempt.json()['action']['status'],'failed')
        self.assertEqual(self.domain(),before)

    def test_M19_ambiguous_saved_response_order_is_not_guessed(self):
        fixed=datetime.now(timezone.utc)
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return fixed if tz else fixed.replace(tzinfo=None)
        with patch('agent.schedule_chat_service.datetime',Clock):
            flow=self.start_flow('내일 3시에 병원 예약 추가')
            ready=self.follow(flow,text='오후',state=flow['interpretation']['state'])
        self.assertEqual(ready['status'],'PREVIEW_READY',ready);before=self.domain()
        staged=self.stage(ready)
        self.assertEqual(staged['status'],'REJECTED');self.assertEqual(self.domain(),before)


class Semantic(sdk.Cases):
    def test_M17_saved_semantic_clarification_reuses_normalized_text_answer(self):
        text='내일 3시에 병원 예약을 캘린더에 남겨줘'
        value={'profile':'schedule-semantic-v1','source':'current','proposal':{'kind':'CLARIFY','operation':'CREATE','missing':['meridiem']}}
        with self.model(value):flow=self.start_flow(text)
        before=self.domain()
        with patch('agent.orchestrator.orchestrate_schedule_preview',side_effect=AssertionError('No second model call')):
            ready=self.follow(flow,text='오후',state=flow['interpretation']['state'],answers={'title':'병원 예약'})
        self.assertEqual(ready['status'],'PREVIEW_READY',ready)
        self.assertEqual(len(self.sdk),1);self.assertEqual(self.domain(),before)
        self.assertFalse(ready['capabilities']['model_called'])


def suite():
    tests=unittest.TestSuite(Turns(name) for name in sorted(vars(Turns)) if name.startswith('test_M'))
    tests.addTest(Semantic('test_M17_saved_semantic_clarification_reuses_normalized_text_answer'))
    # Only the changed integration boundaries, not the prior 49-test suite.
    for name in ('test_T09_preview_hash_scope_and_revision_tamper_rejected',
        'test_T11_duplicate_approval_and_chat_cache_no_duplicate_rows','test_A2_committed_failure_notice_status_and_idempotency'):
        tests.addTest(Turns(name))
    for name in ('test_F10_ASGI_read_only_personalization_and_cache','test_F09_failed_only_recovery_idempotence'):
        tests.addTest(mixed.Cases(name))
    return tests


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(suite())
    summary=dict(PASS=result.testsRun-len(result.failures)-len(result.errors),FAIL=len(result.failures),ERROR=len(result.errors),
        failures=[(str(test),detail) for test,detail in result.failures],errors=[(str(test),detail) for test,detail in result.errors],
        actual_API_calls=0,Native_PostgreSQL='NOT_RUN',browser='NOT_RUN')
    Path(sys.argv[1]).write_text(json.dumps(summary,ensure_ascii=True,indent=2)+'\n',encoding='ascii')
    print(json.dumps({key:value for key,value in summary.items() if key not in {'failures','errors'}}))
    raise SystemExit(not result.wasSuccessful())
