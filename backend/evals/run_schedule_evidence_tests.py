"""Bounded new Schedule Evidence tests on actual services and fresh RAM SQLite."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_completion_tests as fixtures
from datetime import datetime,timedelta,timezone
import json,unittest
from uuid import UUID,uuid4
from unittest.mock import patch
from sqlalchemy import select
from models import AgentAction,Message,Schedule,ScheduleSeries,ScheduleSegment,ScheduleException
from agent.schedule_evidence_schemas import EvidenceWindow
from agent.schedule_evidence_source import collect_schedule_evidence,ScheduleEvidenceError
from agent.schedule_evidence_snapshot import capture_schedule_snapshot,validate_schedule_snapshot,readonly_session,ScheduleReadUnavailable
from agent.schedule_schemas import CancelScheduleArguments,CreateScheduleArguments
from agent.schedule_recurrence_schemas import CancelSeriesArguments
import agent.executor_service as executor

class Cases(fixtures.Cases):
    def setUp(self):
        super().setUp()
        self.window=EvidenceWindow(from_at=self.start-timedelta(hours=1),to_at=self.start+timedelta(days=20))

    def evidence(self):
        with self.factory() as db:return collect_schedule_evidence(db,self.uid,self.window,datetime.now(timezone.utc))

    def apply_plan(self,tool,args):
        plan=self.plan(tool,args);self.approve(self.persist(plan))
        result=executor.execute_action(plan.action_id,self.uid)
        self.assertEqual(result.action.status,'completed',result.action.error_message)
        return result

    def test_B01_single_and_ownership(self):
        row=self.create(title='병원 예약');before=self.domain();items=self.evidence()
        self.assertEqual(len(items),1);item=items[0]
        self.assertEqual(item.source.owner_id,self.uid);self.assertEqual(item.source.schedule_id,row.id)
        self.assertEqual(item.source.origins[0].message_id,self.mid)
        self.assertEqual(item.source.trust,'VERIFIED_OPERATIONAL_RECORD_NOT_REAL_WORLD_FACT')
        self.assertEqual(self.domain(),before)
        with self.factory() as db:self.assertEqual(collect_schedule_evidence(db,self.oid,self.window,datetime.now(timezone.utc)),())

    def test_B02_updated_and_cancelled_single(self):
        row=self.create()
        self.apply_plan('update_schedule',self.change_args(row,title='변경 일정'))
        self.assertEqual(self.evidence()[0].source.revision,2)
        self.apply_plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=2))
        item=self.evidence()[0]
        self.assertEqual(item.status,'cancelled');self.assertEqual(item.source.revision,3)
        self.assertEqual([x.operation for x in item.source.origins],['create_schedule','update_schedule','delete_schedule'])

    def test_B03_series_exception_identity(self):
        sid=self.classes(weekdays=(0,),count=3);before=self.evidence()
        args=self.target(sid,index=1)
        self.apply_plan('cancel_schedule_series',CancelSeriesArguments(**args))
        after=self.evidence();self.assertEqual([x.source.occurrence_id for x in before],[x.source.occurrence_id for x in after])
        self.assertEqual(after[0].status,'cancelled');self.assertEqual(after[1].status,'active')
        self.assertEqual(after[0].source.exception_revision,1)
        self.assertEqual(after[0].source.origins[-1].scope,'THIS_OCCURRENCE')

    def test_B04_following_and_entire_lineage(self):
        sid=self.classes(weekdays=(0,),count=3)
        replacement=self.spec(title='수업',start_at=self.start+timedelta(days=7,hours=2),end_at=None)
        self.apply_plan('update_schedule_series',self.change(sid,replacement,scope='THIS_AND_FOLLOWING',index=2))
        rows=self.evidence();self.assertEqual(rows[0].start_at,self.start)
        self.assertEqual(rows[1].start_at,self.start+timedelta(days=7,hours=2))
        self.assertNotEqual(rows[0].source.segment_id,rows[1].source.segment_id)
        self.apply_plan('cancel_schedule_series',CancelSeriesArguments(**self.target(sid,scope='ENTIRE_SERIES')))
        self.assertTrue(all(x.status=='cancelled' for x in self.evidence()))

    def test_B05_tampered_owner_action_revision_and_payload(self):
        row=self.create()
        with self.factory() as db:
            action=db.get(AgentAction,row.agent_action_id);action.confirmation_status='pending';db.commit()
        with self.assertRaises(ScheduleEvidenceError):self.evidence()
        with self.factory() as db:
            action=db.get(AgentAction,row.agent_action_id);action.confirmation_status='confirmed'
            schedule=db.get(Schedule,row.id);schedule.title='forged';db.commit()
        with self.assertRaises(ScheduleEvidenceError):self.evidence()

    def test_B06_window_timezone_contract(self):
        from pydantic import ValidationError
        for values in ({'from_at':self.start.replace(tzinfo=None),'to_at':self.start+timedelta(days=1)},
            {'from_at':self.start,'to_at':self.start-timedelta(seconds=1)},
            {'from_at':self.start,'to_at':self.start+timedelta(days=32)}):
            with self.assertRaises(ValidationError):EvidenceWindow(**values)

    def capture(self):return capture_schedule_snapshot(self.factory,self.uid,self.window)

    def check(self,snapshot,**changes):
        return validate_schedule_snapshot(self.factory,self.uid,snapshot,self.window,**changes)

    def test_S01_snapshot_fresh_readonly(self):
        self.create();before=self.snapshot();snapshot=self.capture()
        self.assertEqual(self.check(snapshot).status,'FRESH')
        self.assertEqual(self.snapshot(),before)
        with self.factory() as db:self.assertEqual(db.connection().exec_driver_sql('PRAGMA query_only').scalar(),0)

    def test_S02_update_cancel_and_membership_invalidate(self):
        row=self.create();snapshot=self.capture()
        self.apply_plan('update_schedule',self.change_args(row,title='changed'))
        self.assertEqual(self.check(snapshot).status,'STALE')
        snapshot=self.capture()
        self.apply_plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=2))
        self.assertEqual(self.check(snapshot).status,'STALE')
        self.assertEqual(self.capture().items[0].status,'cancelled')
        snapshot=self.capture();self.create(title='new member',start_at=self.start+timedelta(days=1),end_at=None)
        self.assertEqual(self.check(snapshot).status,'STALE')

    def test_S03_series_single_exception_stale_and_mix(self):
        sid=self.classes(weekdays=(0,),count=3);snapshot=self.capture()
        self.apply_plan('cancel_schedule_series',CancelSeriesArguments(**self.target(sid,index=1)))
        self.assertEqual(self.check(snapshot).status,'STALE')
        fresh=self.capture();data=fresh.model_dump(mode='json')
        data['items'][0]=snapshot.model_dump(mode='json')['items'][0]
        from agent.chat_recommendation_binding import digest
        data['sha256']=digest({k:v for k,v in data.items() if k!='sha256'})
        self.assertNotEqual(self.check(data).status,'FRESH')

    def test_S04_forged_owner_revision_id_window(self):
        self.create();snapshot=self.capture()
        for path,value in (('owner_id',str(self.oid)),('revision',999),('schedule_id',str(uuid4()))):
            raw=snapshot.model_dump(mode='json')
            if path=='owner_id':raw[path]=value
            else:raw['items'][0]['source'][path]=value
            self.assertEqual(self.check(raw).status,'INVALID')
        other=EvidenceWindow(from_at=self.window.from_at+timedelta(days=1),to_at=self.window.to_at)
        self.assertEqual(validate_schedule_snapshot(self.factory,self.uid,snapshot,other).status,'INVALID')

    def test_S05_query_error_never_empty(self):
        with patch('agent.schedule_evidence_snapshot.collect_schedule_evidence',side_effect=ScheduleEvidenceError('synthetic')):
            with self.assertRaises(ScheduleReadUnavailable):self.capture()
        self.create();snapshot=self.capture()
        with patch('agent.schedule_evidence_snapshot.collect_schedule_evidence',side_effect=ScheduleEvidenceError('synthetic')):
            self.assertEqual(self.check(snapshot).status,'UNAVAILABLE')

    def test_S06_expiry_source_and_account(self):
        self.create();snapshot=self.capture()
        self.assertEqual(self.check(snapshot,now=snapshot.captured_at+timedelta(minutes=6)).status,'EXPIRED')
        with self.factory() as db:
            message=db.get(Message,self.mid);message.content+=' changed';db.commit()
        self.assertNotEqual(self.check(snapshot).status,'FRESH')

    def test_S07_timezone_midnight_and_empty_scope(self):
        from zoneinfo import ZoneInfo
        local=ZoneInfo('Asia/Seoul')
        self.window=EvidenceWindow(from_at=datetime(2030,1,8,tzinfo=local),to_at=datetime(2030,1,9,tzinfo=local),timezone_name='Asia/Seoul')
        self.create(title='inside',start_at=datetime(2030,1,7,15,tzinfo=timezone.utc),end_at=None)
        self.create(title='outside',start_at=datetime(2030,1,8,15,tzinfo=timezone.utc),end_at=None)
        snapshot=self.capture();self.assertEqual([x.title for x in snapshot.items],['inside'])
        self.assertEqual(snapshot.window.timezone_name,'Asia/Seoul')

    def test_S08_restriction_blocks_snapshot(self):
        from memory_use_policy_service import MemoryUseDenied
        self.create()
        with patch('agent.schedule_evidence_source.source_view',side_effect=MemoryUseDenied('synthetic_restricted')):
            from agent.schedule_evidence_source import ScheduleEvidenceForbidden
            with self.assertRaises(ScheduleEvidenceForbidden):self.capture()

    def test_S09_real_policy_revocation(self):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        from auth_context import AuthPrincipal
        self.create();snapshot=self.capture()
        with self.factory() as db:
            source=db.get(Message,self.mid)
            memory=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        self.assertEqual(self.check(snapshot).status,'FORBIDDEN')

    def test_S10_DST_and_forged_rehashed_subset(self):
        from zoneinfo import ZoneInfo
        from agent.chat_recommendation_binding import digest
        zone=ZoneInfo('America/New_York')
        self.window=EvidenceWindow(from_at=datetime(2030,3,10,tzinfo=zone),to_at=datetime(2030,3,11,tzinfo=zone),timezone_name=zone.key)
        self.create(title='DST day',start_at=datetime(2030,3,10,7,tzinfo=timezone.utc),end_at=None)
        snapshot=self.capture();self.assertEqual(len(snapshot.items),1)
        self.assertEqual((self.window.to_at.astimezone(timezone.utc)-self.window.from_at.astimezone(timezone.utc)).total_seconds(),23*3600)
        raw=snapshot.model_dump(mode='json');raw['items']=[]
        raw['sha256']=digest({k:v for k,v in raw.items() if k!='sha256'})
        self.assertEqual(self.check(raw).status,'STALE')

    def test_S11_deleted_owner_and_rehashed_owner_forgery(self):
        from models import User
        from agent.chat_recommendation_binding import digest
        self.create();snapshot=self.capture()
        raw=snapshot.model_dump(mode='json');raw['items'][0]['source']['owner_id']=str(self.oid)
        raw['sha256']=digest({k:v for k,v in raw.items() if k!='sha256'})
        self.assertEqual(self.check(raw).status,'INVALID')
        with self.factory() as db:
            db.get(User,self.uid).deleted_at=datetime.now(timezone.utc);db.commit()
        self.assertEqual(self.check(snapshot).status,'FORBIDDEN')

    def test_S12_following_scope_preserves_past_but_requires_new_snapshot(self):
        sid=self.classes(weekdays=(0,),count=3);old=self.capture()
        replacement=self.spec(title='수업',start_at=self.start+timedelta(days=7,hours=2),end_at=None)
        self.apply_plan('update_schedule_series',self.change(sid,replacement,scope='THIS_AND_FOLLOWING',index=2))
        self.assertEqual(self.check(old).status,'STALE')
        fresh=self.capture()
        self.assertEqual(fresh.items[0].start_at,old.items[0].start_at)
        self.assertEqual(fresh.items[0].source.segment_revision,1)
        self.assertEqual(fresh.items[1].source.segment_revision,2)
        self.assertEqual(fresh.items[1].source.origins[-1].scope,'THIS_AND_FOLLOWING')

    def read_question(self,text,**kwargs):
        from agent.schedule_evidence_reader import read_schedule_question
        return read_schedule_question(self.factory,self.uid,text,self.reference,'Asia/Seoul',**kwargs)

    def test_R01_list_and_source_chain(self):
        self.create(title='병원 예약',start_at=datetime(2030,1,8,6,tzinfo=timezone.utc),end_at=None)
        before=self.domain();result=self.read_question('내일 일정이 뭐야?')
        self.assertEqual(result.status,'READ_ONLY');self.assertIn('15:00 병원 예약',result.reply)
        self.assertFalse(result.model_supplied);self.assertTrue(result.snapshot.complete)
        self.assertEqual(self.domain(),before)

    def test_R02_class_occurrence_exists(self):
        self.classes(weekdays=(0,),count=3)
        result=self.read_question('이번 주 월요일 수업 있어?')
        self.assertEqual(result.status,'READ_ONLY');self.assertEqual(result.conclusion,'FOUND')
        self.assertEqual(len(result.snapshot.items),1)
        self.assertEqual(result.snapshot.items[0].source.occurrence_index,1)

    def test_R03_availability_is_bounded_and_unknown_duration(self):
        result=self.read_question('내일 오후에 시간이 비어 있어?')
        self.assertEqual(result.conclusion,'NO_RECORDED_OVERLAP')
        self.assertIn('보장은 아니',result.reply)
        self.assertEqual(result.snapshot.window.from_at.hour,12)
        self.create(title='종료 미상',start_at=datetime(2030,1,8,6,tzinfo=timezone.utc),end_at=None)
        self.assertEqual(self.read_question('내일 오후에 시간이 비어 있어?').conclusion,'UNKNOWN_DURATION')

    def test_R04_cancelled_lookup_requires_window(self):
        row=self.create(title='병원 예약')
        self.apply_plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1))
        self.assertEqual(self.read_question('취소한 병원 예약이 아직 남아 있어?').status,'NEEDS_CLARIFICATION')
        result=self.read_question('취소한 병원 예약이 아직 남아 있어?',window=self.window.model_copy(update={'timezone_name':'Asia/Seoul'}))
        self.assertEqual(result.conclusion,'CANCELLED_ONLY')
        self.assertEqual(result.snapshot.items[0].status,'cancelled')

    def test_R05_read_failure_not_empty_and_stale_is_not_supplied(self):
        from agent.schedule_evidence_reader import prepare_schedule_model_context
        self.create();snapshot=self.capture()
        with patch('agent.schedule_evidence_snapshot.collect_schedule_evidence',side_effect=ScheduleEvidenceError('injected')):
            result=self.read_question('내일 일정이 뭐야?')
        self.assertEqual(result.status,'UNAVAILABLE');self.assertIsNone(result.snapshot)
        self.assertEqual(prepare_schedule_model_context(self.factory,self.oid,snapshot,self.window)['model_context'],None)

    def test_R06_H1_domain_rejected_without_bypass(self):
        from agent.schedule_evidence_reader import prepare_schedule_model_context
        from agent.chat_recommendation_binding import SourceBinding
        from pydantic import ValidationError
        self.create();snapshot=self.capture()
        result=prepare_schedule_model_context(self.factory,self.uid,snapshot,self.window)
        self.assertEqual(result['status'],'NOT_SUPPORTED_H1');self.assertIsNone(result['model_context'])
        item=snapshot.items[0]
        with self.assertRaises(ValidationError):SourceBinding(domain='schedule',evidence_ref=item.source.source_ref,
            owner_id=self.uid,record_id=item.source.schedule_id,message_ids=(self.mid,),snapshot_sha256=snapshot.sha256,usage='PRODUCT_USED')

    def test_R07_chat_and_cached_revision_revalidation(self):
        from uuid import uuid4
        row=self.create(title='내일 일정',start_at=self.start+timedelta(days=1),end_at=None)
        rid=uuid4();options={'reference_at':self.reference.isoformat(),'timezone_name':'Asia/Seoul'}
        response,_=self.send('내일 일정이 뭐야?',rid=rid,schedule=options)
        self.assertEqual(response.status_code,200,response.text)
        reading=response.json()['schedule']['interpretation']['schedule_evidence']
        self.assertEqual(reading['status'],'READ_ONLY');self.assertFalse(reading['model_supplied'])
        cached,_=self.send('내일 일정이 뭐야?',rid=rid,schedule=options)
        self.assertEqual(cached.status_code,200)
        self.apply_plan('update_schedule',self.change_args(row,title='수정됨',start_at=row.start_at,end_at=None))
        stale,_=self.send('내일 일정이 뭐야?',rid=rid,schedule=options)
        self.assertEqual(stale.status_code,409,stale.text)

    def test_R08_evidence_API_owner_and_extra_fields(self):
        body={'user_id':str(self.uid),'text':'내일 일정이 뭐야?','reference_at':self.reference.isoformat()}
        response=self.client.post('/schedule/evidence/read',json=body)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['status'],'READ_ONLY')
        self.assertEqual(self.client.post('/schedule/evidence/read',json={**body,'user_id':str(self.oid)}).status_code,403)
        self.assertEqual(self.client.post('/schedule/evidence/read',json={**body,'owner_id':str(self.oid)}).status_code,422)
        self.assertEqual(self.client.post('/schedule/evidence/read',json={**body,'revision':1}).status_code,422)

    def test_R09_no_approval_no_mutation(self):
        before=self.domain();plan=self.plan();self.persist(plan)
        with self.assertRaises(executor.ExecutorConflictError):executor.execute_action(plan.action_id,self.uid)
        self.assertEqual(self.domain(),before)

    def test_G01_existing_create_Preview_and_completion(self):
        flow=self.start_flow('내일 오후 3시에 병원 예약해 줘')
        self.assertEqual(flow['status'],'PREVIEW_READY')
        self.assertEqual(self.approve(self.stage(flow))['status'],'EXECUTED')
        self.assertEqual(len(self.capture().items),1)

    def test_G02_existing_series_scope_and_read(self):
        sid=self.classes(weekdays=(0,),count=3)
        flow=self.start_flow('이번 주 월요일 수업만 취소해.',review_from=self.window.from_at.isoformat(),review_to=self.window.to_at.isoformat())
        self.assertEqual(flow['status'],'PREVIEW_READY')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['scope'],'THIS_OCCURRENCE')
        self.assertEqual(self.approve(self.stage(flow))['status'],'EXECUTED')
        self.assertTrue(all(row['occurrence_index']!=1 for row in self.rows(sid)))

    def test_G03_old_v1_H1_and_semantic_flags_unchanged(self):
        from agent.chat_recommendation_binding import DeliveryBinding,LEGACY_BINDING_VERSION,SEMANTIC_BINDING_VERSION
        from agent.schedule_semantics import enabled
        self.assertEqual(LEGACY_BINDING_VERSION,'chat-recovery-v1')
        self.assertEqual(SEMANTIC_BINDING_VERSION,'chat-recovery-rel-semantic-v1')
        self.assertFalse(enabled());self.assert_no_model_or_personal_reads()

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--stage',default='B');parser.add_argument('--result');args=parser.parse_args()
    names=[name for name in vars(Cases) if name.startswith('test_'+args.stage)]
    suite=unittest.TestSuite(Cases(name) for name in sorted(names))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    summary={'stage':args.stage,'tests':result.testsRun,'PASS':result.testsRun-len(result.failures)-len(result.errors),
        'FAIL':len(result.failures),'ERROR':len(result.errors),'actual_API_calls':0,'Native_PostgreSQL':'NOT_RUN'}
    if args.result:Path(args.result).write_text(json.dumps(summary,indent=2)+'\n',encoding='ascii')
    print(json.dumps(summary));raise SystemExit(0 if result.wasSuccessful() else 1)
