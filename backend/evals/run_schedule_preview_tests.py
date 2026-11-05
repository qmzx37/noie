"""S1-S15 real deterministic interpretation/preview/approval on synthetic SQLite."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_recurrence_tests as recurrence
import run_schedule_crud_tests as legacy
import hashlib,json,unittest
from datetime import datetime,timedelta,timezone
from uuid import UUID,uuid4
from zoneinfo import ZoneInfo
from unittest.mock import patch
from sqlalchemy import select,inspect,func
import database,models
from models import Schedule,ScheduleSeries,AgentAction
from agent.schedule_preview_schemas import InterpretScheduleRequest,ScheduleCandidate,PrepareSchedulePreviewRequest
from agent.schedule_interpretation import interpret_schedule
from agent.schedule_preview_service import preview_schedule,prepare_schedule_preview,SchedulePreviewError
from agent.schedule_temporal import parse_temporal
from agent.schedule_recurrence_schemas import RecurrenceRule
from agent.schedule_recurrence import occurrence_id
from agent.schedule_schemas import CreateScheduleArguments
import agent.executor_service as common


class Cases(recurrence.Cases):
    def setUp(self):
        super().setUp()
        self.start=datetime(2030,1,7,9,tzinfo=timezone.utc)
        self.reference=self.start-timedelta(hours=1)

    def interpret(self,text,**fields):
        data={'user_id':str(self.uid),'request_id':str(uuid4()),'text':text,
              'reference_at':self.reference.isoformat(),'timezone_name':'UTC',**fields}
        result=self.client.post('/schedule/interpret',json=data)
        self.assertEqual(result.status_code,200,result.text)
        return result.json(),data

    def snapshot(self):
        tables=database.Base.metadata.tables
        with self.engine.connect() as conn:
            rows={name:[dict(row) for row in conn.execute(select(tables[name]).order_by(*tables[name].primary_key.columns)).mappings()]
                  for name in sorted(inspect(conn).get_table_names()) if name in tables}
        return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest()

    def submit(self,view):
        response=self.client.post('/schedule/preview/prepare',json={'candidate':view['candidate'],'preview_digest':view['preview']['preview_digest']})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def approve_preview(self,saved):
        response=self.client.post('/agent/actions/'+saved['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':saved['action']['confirmation_id'],'preview_digest':saved['preview_digest']})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def run_saved(self,saved):
        response=self.client.post('/agent/actions/'+saved['action']['action_id']+'/execute',json={'user_id':str(self.uid)})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def classes(self,weekdays=(0,2),count=6):
        return self.series(self.spec(title='수업',recurrence=RecurrenceRule(frequency='weekly',weekdays=list(weekdays),count=count)),
                           self.start+timedelta(days=40))

    def test_S01_tomorrow_exact_local_date_and_preview(self):
        view,_=self.interpret('내일 오후 3시에 병원 예약',timezone_name=None,
            reference_at='2030-01-07T23:30:00+00:00')
        self.assertEqual(view['status'],'PREVIEW_READY',view)
        self.assertEqual(view['candidate']['timezone_name'],'Asia/Seoul')
        self.assertEqual(view['candidate']['arguments']['start_at'],'2030-01-09T15:00:00+09:00')
        self.assertTrue(view['preview']['requires_approval'])
        self.assertEqual(view['preview']['operation'],'CREATE')

    def test_S02_missing_meridiem_state_carries_resolved_date(self):
        view,request=self.interpret('내일 3시에 약속 추가')
        self.assertEqual(view['status'],'NEEDS_CLARIFICATION')
        self.assertTrue(any('오전' in q for q in view['questions']))
        view2,_=self.interpret(request['text'],**{k:v for k,v in request.items() if k not in {'text','user_id'}},
            state=view['state'],answers={'meridiem':'PM'})
        self.assertEqual(view2['status'],'PREVIEW_READY',view2)
        self.assertEqual(view2['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        missing,_=self.interpret('내일 오후 3시에 약속 추가',reference_at=None)
        self.assertEqual(missing['status'],'NEEDS_CLARIFICATION')

    def test_S03_recurring_start_missing_time(self):
        view,request=self.interpret('다음 주 월요일부터 매주 수업')
        self.assertEqual(view['status'],'NEEDS_CLARIFICATION')
        self.assertTrue(any('시작 시각' in q for q in view['questions']))
        next_week=self.start+timedelta(days=7)
        view2,_=self.interpret(request['text'],request_id=request['request_id'],state=view['state'],
            answers={'start_at':next_week.isoformat(),'conflict_check_until':(next_week+timedelta(days=30)).isoformat()})
        self.assertEqual(view2['status'],'PREVIEW_READY',view2)
        self.assertEqual(view2['candidate']['tool_name'],'create_schedule_series')
        self.assertEqual(view2['candidate']['arguments']['recurrence']['weekdays'],[0])

    def test_S04_multiple_occurrences_and_same_name_targets(self):
        sid=self.classes()
        view,_=self.interpret('이번 주 수업만 취소',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=7)).isoformat())
        self.assertEqual(view['status'],'NEEDS_CLARIFICATION')
        self.assertEqual(len(view['options']),2)
        self.assertEqual(view['state']['answers']['target_id'],str(sid))
        self.create(title='수업',start_at=self.start+timedelta(hours=5),end_at=None)
        ambiguous,_=self.interpret('이번 주 수업 취소')
        self.assertEqual(ambiguous['status'],'NEEDS_CLARIFICATION')
        self.assertTrue(any('어떤 일정' in q for q in ambiguous['questions']))

    def test_S05_only_original_monday_occurrence_cancelled(self):
        sid=self.classes();before=self.snapshot()
        view,_=self.interpret('이번 주 월요일만 취소',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=8)).isoformat())
        self.assertEqual(view['status'],'PREVIEW_READY',view)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(view['candidate']['arguments']['occurrence_id'],str(occurrence_id(sid,1)))
        self.assertEqual(view['preview']['scope'],'THIS_OCCURRENCE')
        saved=self.submit(view);self.approve_preview(saved)
        self.assertEqual(self.run_saved(saved)['action']['status'],'completed')
        rows=self.rows(sid,to_at=self.start+timedelta(days=40))
        self.assertNotIn(1,[r['occurrence_index'] for r in rows]);self.assertIn(2,[r['occurrence_index'] for r in rows])

    def test_S06_following_cutoff_and_clock_are_not_guessed(self):
        sid=self.classes()
        view,request=self.interpret('다음 주부터 10시로 변경',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=30)).isoformat())
        self.assertEqual(view['status'],'NEEDS_CLARIFICATION')
        self.assertTrue(any('회차' in q for q in view['questions']))
        later,_=self.interpret(request['text'],request_id=request['request_id'],state=view['state'],answers={
            'meridiem':'AM','occurrence_index':3,'occurrence_id':str(occurrence_id(sid,3)),
            'conflict_check_until':(self.start+timedelta(days=35)).isoformat()})
        self.assertEqual(later['status'],'PREVIEW_READY',later)
        self.assertEqual(later['candidate']['arguments']['scope'],'THIS_AND_FOLLOWING')
        self.assertEqual(later['candidate']['arguments']['replacement']['start_at'],'2030-01-14T10:00:00Z')
        self.assertEqual(later['candidate']['arguments']['replacement']['recurrence']['count'],4)

    def test_S07_entire_series_scope_preview_not_infinite_count(self):
        self.classes(weekdays=(0,),count=None)
        view,_=self.interpret('매주 월요일 수업 전부 취소',review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=30)).isoformat())
        self.assertEqual(view['status'],'PREVIEW_READY',view)
        self.assertEqual(view['preview']['scope'],'ENTIRE_SERIES')
        self.assertIsNone(view['preview']['recurrence']['count'])
        self.assertEqual(view['preview']['outside_window'],'NOT_VERIFIED')
        self.assertEqual(view['preview']['affected_in_window']['before'],5)
        self.assertEqual(view['preview']['affected_in_window']['active_after'],0)

    def test_S08_interpret_and_preview_do_not_write_any_table(self):
        self.classes()
        original=self.snapshot()
        view,_=self.interpret('내일 오후 3시에 병원 예약')
        self.assertEqual(self.snapshot(),original)
        response=self.client.post('/schedule/preview',json=view['candidate'])
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['preview_digest'],view['preview']['preview_digest'])
        self.assertEqual(self.snapshot(),original)
        mention,_=self.interpret('내일 오후 3시에 병원 약속이 있어')
        self.assertEqual(mention['status'],'MENTION')
        query,_=self.interpret('이번 주 일정 보여줘')
        self.assertEqual(query['status'],'READ_ONLY')
        self.assertEqual(self.snapshot(),original)

    def test_S09_prepare_approval_digest_and_exact_execution(self):
        view,_=self.interpret('내일 오후 3시에 병원 예약')
        import copy
        altered=copy.deepcopy(view['candidate']);altered['arguments']['title']='Unreviewed title'
        before=self.snapshot()
        wrong_preview=self.client.post('/schedule/preview/prepare',json={'candidate':altered,'preview_digest':view['preview']['preview_digest']})
        self.assertEqual(wrong_preview.status_code,409)
        self.assertEqual(self.snapshot(),before)
        saved=self.submit(view)
        blocked=self.client.post('/agent/actions/'+saved['action']['action_id']+'/execute',json={'user_id':str(self.uid)})
        self.assertEqual(blocked.status_code,409)
        wrong=self.client.post('/agent/actions/'+saved['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':saved['action']['confirmation_id'],'preview_digest':'0'*64})
        self.assertEqual(wrong.status_code,403)
        missing=self.client.post('/agent/actions/'+saved['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':saved['action']['confirmation_id']})
        self.assertEqual(missing.status_code,403)
        self.approve_preview(saved)
        outcome=self.run_saved(saved)
        self.assertEqual(outcome['action']['status'],'completed',outcome)
        with self.factory() as db:
            row=db.scalar(select(Schedule))
            self.assertEqual(row.title,view['preview']['after'][0]['title'])
            self.assertEqual(row.start_at,datetime.fromisoformat(view['preview']['after'][0]['start_at']))

    def test_S10_target_revision_stale_before_confirm_and_after_approval(self):
        row=self.create(title='수업',start_at=self.start+timedelta(days=1),end_at=None)
        view,_=self.interpret('내일 오후 3시로 수업 변경')
        self.assertEqual(view['status'],'PREVIEW_READY',view)
        saved=self.submit(view)
        args=self.change_args(row,title='Third-party revision',start_at=row.start_at,end_at=None)
        from agent.schedule_executor import execute_schedule
        execute_schedule(self.context(self.plan('update_schedule',args)),self.factory)
        denied=self.client.post('/agent/actions/'+saved['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':saved['action']['confirmation_id'],'preview_digest':saved['preview_digest']})
        self.assertEqual(denied.status_code,409)
        view2,_=self.interpret('내일 오후 4시로 Third-party revision 변경')
        self.assertEqual(view2['status'],'PREVIEW_READY',view2)
        second=self.submit(view2);self.approve_preview(second)
        with self.factory() as db:
            current=db.get(Schedule,row.id);current.revision+=1;current.title='Changed after approval';db.commit()
        self.assertEqual(self.run_saved(second)['action']['status'],'failed')
        with self.factory() as db:self.assertEqual(db.get(Schedule,row.id).title,'Changed after approval')

    def test_S11_foreign_target_has_no_disclosure_or_write(self):
        row=self.create(title='PRIVATE_SYNTHETIC',start_at=self.start+timedelta(days=1),end_at=None)
        with self.factory() as db:db.get(Schedule,row.id).user_id=self.oid;db.commit()
        before=self.snapshot()
        view,_=self.interpret('내일 약속 취소',answers={'target_kind':'single','target_id':str(row.id)})
        self.assertEqual(view['status'],'NEEDS_CLARIFICATION')
        self.assertNotIn('PRIVATE_SYNTHETIC',json.dumps(view))
        self.assertEqual(view['options'],[])
        candidate=ScheduleCandidate(user_id=self.uid,request_id=uuid4(),tool_name='delete_schedule',
            arguments={'schedule_id':str(row.id),'expected_revision':1},input_sha256='a'*64)
        self.assertEqual(self.client.post('/schedule/preview',json=candidate.model_dump(mode='json')).status_code,409)
        self.assertEqual(self.snapshot(),before)
        self.create(title='휴가',start_at=self.start+timedelta(days=2),end_at=None)
        no_fallback,_=self.interpret('모레 스터디 취소')
        self.assertEqual(no_fallback['status'],'NEEDS_CLARIFICATION')
        self.assertEqual(no_fallback['options'],[])

    def test_S12_duplicate_execution_and_token_reuse(self):
        view,_=self.interpret('내일 오후 3시에 병원 예약')
        saved=self.submit(view);self.approve_preview(saved)
        self.assertEqual(self.run_saved(saved)['action']['status'],'completed')
        repeat=self.run_saved(saved)
        self.assertFalse(repeat['executor_called']);self.assertEqual(self.counts(),(1,0))
        again=self.client.post('/agent/actions/'+saved['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':saved['action']['confirmation_id'],'preview_digest':saved['preview_digest']})
        self.assertEqual(again.status_code,409)
        other,_=self.interpret('모레 오후 3시에 병원 예약')
        second=self.submit(other)
        misuse=self.client.post('/agent/actions/'+second['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':saved['action']['confirmation_id'],'preview_digest':saved['preview_digest']})
        self.assertEqual(misuse.status_code,403)

    def test_S13_bounded_series_conflicts_and_postapproval_change(self):
        self.create(title='Outside review',start_at=self.start+timedelta(days=30),end_at=None)
        request={'answers':{'conflict_check_until':(self.start+timedelta(days=14)).isoformat()}}
        view,_=self.interpret('매일 오전 9시에 수업 등록',**request)
        self.assertEqual(view['status'],'PREVIEW_READY',view)
        self.assertEqual(view['preview']['conflicts']['outside_window'],'NOT_VERIFIED')
        saved=self.submit(view);self.approve_preview(saved)
        self.create(title='Inserted after approval',start_at=self.start+timedelta(days=1),end_at=None)
        self.assertEqual(self.run_saved(saved)['action']['status'],'failed')
        with self.factory() as db:self.assertEqual(db.scalar(select(func.count()).select_from(ScheduleSeries)),0)
        refreshed,_=self.interpret('매일 오전 9시에 수업 등록',**request)
        self.assertEqual(refreshed['status'],'BLOCKED')
        self.assertTrue(refreshed['preview']['conflicts']['has_conflict'])

    def test_S14_calendar_range_repeat_timezone_and_dst(self):
        from agent.schedule_preview_schemas import ClarificationAnswers
        answers=ClarificationAnswers()
        def parse(text,ref=None,zone='UTC',ans=answers):return parse_temporal(text,ref or self.reference,zone,ans)
        self.assertEqual(parse('11월 10일 오후 3시').start_at,datetime(2030,11,10,15,tzinfo=timezone.utc))
        self.assertEqual(parse('2026년 12월 1일 오전 9시').start_at.year,2026)
        interval=parse('내일 오후 2시부터 4시까지')
        self.assertEqual((interval.start_at.hour,interval.end_at.hour),(14,16))
        self.assertEqual(parse('모레').day,self.reference.date()+timedelta(days=2))
        self.assertEqual(parse('이번 주').period_from,datetime(2030,1,7).date())
        self.assertEqual(parse('다음 달 첫째 주').period_from,datetime(2030,2,1).date())
        self.assertTrue(parse('다음 달 첫째 주').questions)
        self.assertEqual(parse('매주 월·수·금').recurrence.weekdays,[0,2,4])
        self.assertEqual(parse('2주마다 금요일').recurrence.interval,2)
        self.assertEqual(parse('매월 15일').day.day,15)
        self.assertEqual(parse('매주 월요일 오전 9시 12월 말까지 반복').recurrence.until,datetime(2030,12,31).date())
        ending_only,_=self.interpret('12월 말까지 반복')
        self.assertEqual(ending_only['status'],'NEEDS_CLARIFICATION')
        self.assertEqual(ending_only['time']['repeat_until'],'2030-12-31')
        self.assertEqual(parse('2028년 2월 29일 오후 3시').day,datetime(2028,2,29).date())
        self.assertTrue(parse('2026년 2월 29일 오후 3시').questions)
        gap=parse('2030년 3월 10일 오전 2시 30분',zone='America/New_York')
        self.assertTrue(gap.questions);self.assertIsNone(gap.start_at)
        ambiguous=parse('2030년 11월 3일 오전 1시 30분',zone='America/New_York')
        self.assertTrue(ambiguous.questions)
        explicit=parse('2030년 11월 3일 오전 1시 30분',zone='America/New_York',ans=ClarificationAnswers(start_at='2030-11-03T01:30:00-05:00'))
        self.assertFalse(explicit.questions);self.assertEqual(explicit.start_at.utcoffset(),timedelta(hours=-5))
        carried=parse('오후 2시부터 4시까지',ans=ClarificationAnswers(start_at='2030-01-08T14:00:00Z'))
        self.assertEqual(carried.end_at,datetime(2030,1,8,16,tzinfo=timezone.utc))
        duration=parse('내일 오후 2시에 2시간 동안')
        self.assertFalse(duration.questions);self.assertEqual(duration.end_at.hour,16)
        self.assertTrue(parse('내일 밤 12시').questions)
        self.assertEqual(parse('내일 오후 3시 반').start_at.minute,30)
        self.assertTrue(parse('다다음 주 월요일 오전 9시').questions)
        self.assertTrue(parse('내일 오후 3시부터').questions)
        self.assertIsNone(parse('내일 오후 3시까지').start_at)
        zone,_=self.interpret('내일 오후 3시에 약속 등록 America/New_York',timezone_name=None)
        self.assertEqual(zone['candidate']['timezone_name'],'America/New_York')
        invalid,_=self.interpret('내일 오후 3시에 약속 등록',timezone_name='Unknown/Zone')
        self.assertEqual(invalid['status'],'NEEDS_CLARIFICATION')

    def test_S15_bound_payload_source_rollback_and_finalize_retry(self):
        from agent.schedule_executor import execute_schedule
        view,_=self.interpret('내일 오후 3시에 병원 예약')
        saved=self.submit(view);self.approve_preview(saved)
        aid=UUID(saved['action']['action_id'])
        _,lease=common._acquire_lease(aid,self.uid)
        context=legacy.ExecutorContext(str(aid),str(self.uid),lease.tool_name,lease.attempt_count)
        def fail():raise RuntimeError('Synthetic commit failure')
        with self.assertRaises(RuntimeError):execute_schedule(context,self.factory,before_commit=fail)
        self.assertEqual(self.counts(),(0,0))
        execute_schedule(context,self.factory)
        common._finish_failure(lease,RuntimeError('Synthetic finalize loss'))
        recovered=common.execute_action(aid,self.uid)
        self.assertEqual(recovered.action.status,'completed');self.assertEqual(self.counts(),(1,0))
        later,_=self.interpret('모레 오후 3시에 병원 예약')
        changed=self.submit(later);self.approve_preview(changed)
        with self.factory() as db:
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(changed['action']['action_id'])))
            action.arguments={**action.arguments,'title':'Unapproved payload'};db.commit()
        self.assertEqual(self.run_saved(changed)['action']['status'],'failed')
        self.assertEqual(self.counts(),(1,0))
        actual_text='모레 오후 5시에 병원 예약'
        with self.factory() as db:
            db.get(models.Message,self.mid).content=actual_text;db.commit()
        sourced,_=self.interpret(actual_text,message_id=str(self.mid),conversation_id=str(self.cid))
        bound=self.submit(sourced);self.approve_preview(bound)
        with self.factory() as db:
            db.get(models.Message,self.mid).content='Synthetic source changed after approval';db.commit()
        self.assertEqual(self.run_saved(bound)['action']['status'],'failed')
        self.assertEqual(self.counts(),(1,0))
        source_text='모레 오후 6시에 병원 예약'
        with self.factory() as db:db.get(models.Message,self.mid).content=source_text;db.commit()
        owned,_=self.interpret(source_text,message_id=str(self.mid),conversation_id=str(self.cid))
        pending=self.submit(owned)
        with self.factory() as db:db.get(models.Message,self.mid).user_id=self.oid;db.commit()
        refused=self.client.post('/agent/actions/'+pending['action']['action_id']+'/confirm',json={
            'user_id':str(self.uid),'confirmation_id':pending['action']['confirmation_id'],'preview_digest':pending['preview_digest']})
        self.assertEqual(refused.status_code,409)
        self.assertEqual(self.counts(),(1,0))


if __name__=='__main__':
    suite=unittest.TestSuite(Cases(name) for name in sorted(Cases.__dict__) if name.startswith('test_S'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps({'kind':'SYNTHETIC_SQLITE_DETERMINISTIC_TEMPORAL_PREVIEW_APPROVAL','PASS':result.testsRun-len(result.failures)-len(result.errors),
        'FAIL':len(result.failures),'ERROR':len(result.errors),'Native_PostgreSQL':'NOT_RUN','LLM':'NOT_RUN'}))
    raise SystemExit(not result.wasSuccessful())
