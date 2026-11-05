"""Schedule H1 profile-specific SQLite/ASGI tests. No network or Native DB."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_evidence_tests as previous
import contextlib,json,os,unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from unittest.mock import patch
from types import SimpleNamespace
from sqlalchemy import select,func
from models import Message,ChatRequestRecord
from models import Schedule
from auth_context import AuthPrincipal
from agent.chat_recommendation_binding import digest,read_h1_material,_read_binding,KEY as OLD_KEY
from agent.chat_schedule_binding import (KEY,ScheduleDeliverySeal,ScheduleH1Rejected,read_schedule_seal,
    capture_schedule_seal,prepare_response,ScheduleReceipt)
from agent.schedule_evidence_reader import read_schedule_question
from agent.schedule_chat_schemas import ScheduleChatResult
from schemas import ChatResponse
import chat_persistence_service as persistence
import chat_recovery_service as recovery

class Cases(previous.Cases):
    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch.dict(os.environ,{'NOIE_SCHEDULE_H1_ENABLED':'true',
            'NOIE_CHAT_RECOVERY_ENABLED':'true','NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS':'300',
            'NOIE_CHAT_RECOVERY_POLICY_VERSION':'explicit-chat-recovery-v1'}))

    def pending(self,seed=True):
        if seed:self.create(title='병원 예약',start_at=self.start+timedelta(days=1),end_at=None)
        question='내일 일정이 뭐야?'
        context=persistence.begin_chat_request(question,uuid4(),authenticated_user_id=self.uid).context
        reading=read_schedule_question(self.factory,self.uid,question,self.reference,'Asia/Seoul')
        self.assertEqual(reading.status,'READ_ONLY')
        from agent.schedule_chat_service import _capabilities
        capabilities=_capabilities();capabilities['schedule_snapshot_reader']='VERIFIED_READ_TIME_ONLY'
        schedule=ScheduleChatResult(status='READ_ONLY',intent='READ',flow_id=context.request_id,
            origin_message_id=context.user_message_id,origin_reference_at=self.reference,origin_timezone_name='Asia/Seoul',
            turn_fingerprint=digest({'text':question}),capabilities=capabilities,read_window=reading.snapshot.window.model_dump(mode='json'),
            interpretation={'candidate':None,'schedule_evidence':reading.model_dump(mode='json')})
        response=ChatResponse(reply=reading.reply,state_summary='일정 전용 처리: 상태 분석 미실행',analysis=None,analysis_status='NOT_RUN',
            source='rule_based',conversation_id=context.conversation_id,request_id=context.request_id,schedule=schedule).model_dump(mode='json')
        response=prepare_response(response)
        receipt=capture_schedule_seal(self.factory,context,response)
        return context,response,receipt

    def assistant_count(self):
        with self.factory() as db:return db.scalar(select(func.count()).select_from(Message).where(Message.role=='assistant'))

    def test_H01_schedule_seal_registered_version(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            original=db.get(Message,context.user_message_id)
            seal=read_schedule_seal(original)
            self.assertIsInstance(read_h1_material(original.metadata_[KEY]['seal']),ScheduleDeliverySeal)
            self.assertEqual(seal.version,'chat-recovery-schedule-v1')
            self.assertEqual(seal.evidence[0].query_snapshot.items[0].source.owner_id,self.uid)
            self.assertEqual(seal.evidence[0].usage,'PRODUCT_USED')
            self.assertEqual(original.metadata_[KEY]['receipt']['state'],'pending')
        self.assertEqual(self.assistant_count(),0)

    def test_H02_old_reader_rejects_schedule_version(self):
        from pydantic import ValidationError
        context,response,receipt=self.pending()
        with self.factory() as db:raw=db.get(Message,context.user_message_id).metadata_[KEY]['seal']
        with self.assertRaises(ValidationError):_read_binding(SimpleNamespace(metadata_={OLD_KEY:raw}))
        self.assertEqual(self.assistant_count(),0)

    def test_H03_owner_revision_and_mixed_sources_rejected(self):
        from pydantic import ValidationError
        context,response,receipt=self.pending()
        raw=response['schedule']['interpretation']['schedule_evidence']['snapshot']
        changed=json.loads(json.dumps(raw));changed['owner_id']=str(self.oid)
        bad=json.loads(json.dumps(response));bad['schedule']['interpretation']['schedule_evidence']['snapshot']=changed
        with self.assertRaises((ScheduleH1Rejected,ValueError)):capture_schedule_seal(self.factory,context,bad)
        with self.factory() as db:material=db.get(Message,context.user_message_id).metadata_[KEY]['seal']
        material=json.loads(json.dumps(material));material['evidence'].append({'domain':'memory'})
        with self.assertRaises(ValidationError):read_h1_material(material)

    def test_H04_unsupported_future_and_answer_tamper(self):
        from pydantic import ValidationError
        context,response,receipt=self.pending()
        with self.factory() as db:material=db.get(Message,context.user_message_id).metadata_[KEY]['seal']
        material={**material,'version':'chat-recovery-schedule-future'}
        with self.assertRaises(ValidationError):read_h1_material(material)
        response['reply']='현재 조회와 무관한 답변'
        with self.assertRaises(ScheduleH1Rejected):capture_schedule_seal(self.factory,context,response)

    def test_H05_frozen_legacy_reader_rejects_new_and_downgraded_seal(self):
        import hashlib,importlib.util
        from pydantic import ValidationError
        root=Path(__file__).resolve().parents[4]/'noie-b-bundle-phase14-8-6-preflight-20261101-1'
        manifest=json.loads((root/'candidate-manifest.json').read_text(encoding='utf8'))
        name='backend/agent/chat_recommendation_binding.py';path=root/'candidate'/name
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),manifest['files'][name])
        spec=importlib.util.spec_from_file_location('frozen_legacy_schedule_boundary',path)
        legacy=importlib.util.module_from_spec(spec);spec.loader.exec_module(legacy)
        context,response,receipt=self.pending()
        with self.factory() as db:raw=db.get(Message,context.user_message_id).metadata_[KEY]['seal']
        for version in ('chat-recovery-schedule-v1','chat-recovery-v1'):
            changed={**raw,'version':version}
            with self.assertRaises(ValidationError):legacy._read_binding(SimpleNamespace(metadata_={legacy.KEY:changed}))
        self.assertEqual(self.assistant_count(),0)

    def test_H06_native_gate_default_off_without_DB_execution(self):
        from agent.chat_schedule_binding import require_backend
        fake=SimpleNamespace(get_bind=lambda:SimpleNamespace(dialect=SimpleNamespace(name='postgresql')))
        with patch.dict(os.environ,{'NOIE_SCHEDULE_H1_NATIVE_ENABLED':'false'}):
            with self.assertRaisesRegex(ScheduleH1Rejected,'schedule_native_gate_not_accepted'):require_backend(fake)

    def test_H07_private_pending_material_not_in_history_DTO(self):
        from chat_storage_schemas import MessageResponse
        context,response,receipt=self.pending()
        with self.factory() as db:
            original=db.get(Message,context.user_message_id)
            public=MessageResponse.model_validate(original).model_dump(mode='json')
        self.assertNotIn(KEY,public);self.assertNotIn('metadata_',public)
        self.assertNotIn('seal_sha256',json.dumps(public));self.assertEqual(self.assistant_count(),0)

    def test_H08_current_reader_rejects_version_downgrade(self):
        from pydantic import ValidationError
        context,response,receipt=self.pending()
        with self.factory() as db:raw=db.get(Message,context.user_message_id).metadata_[KEY]['seal']
        with self.assertRaises(ValidationError):read_h1_material({**raw,'version':'chat-recovery-v1'})

    def finish(self,context,response,receipt):
        return persistence.complete_chat_request(context,response['reply'],'schedule',response,
            reject_unsafe_response=True,schedule_delivery=receipt)

    def assert_receipt(self,context,response):
        with self.factory() as db:
            record=db.get(ChatRequestRecord,context.request_id)
            self.assertEqual(record.status,'completed');self.assertEqual(record.response,response)
            original=db.get(Message,context.user_message_id)
            assistant=db.get(Message,record.assistant_message_id)
            receipt=original.metadata_[KEY]['receipt']
            self.assertEqual(receipt['state'],'adopted')
            self.assertEqual(receipt['assistant_id'],str(assistant.id))
            self.assertEqual(assistant.metadata_[KEY]['receipt'],receipt)
            self.assertEqual(original.metadata_[KEY]['receipt_sha256'],digest(receipt))
            self.assertEqual(assistant.content,response['reply'])

    def fail_assistant(self,context,response,receipt):
        with patch.object(persistence,'_insert_chat_assistant',side_effect=RuntimeError('injected_insert_failure')):
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        with self.factory() as db:
            self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'failed')
            self.assertEqual(db.get(Message,context.user_message_id).metadata_[KEY]['receipt']['state'],'pending')
        self.assertEqual(self.assistant_count(),0)

    def test_C01_normal_atomic_completion_and_duplicate(self):
        context,response,receipt=self.pending()
        self.assertTrue(self.finish(context,response,receipt));self.assert_receipt(context,response)
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),1);self.assert_receipt(context,response)

    def test_C02_assistant_failure_then_failed_only_recovery(self):
        context,response,receipt=self.pending();self.fail_assistant(context,response,receipt)
        recovered=recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(recovered,response);self.assert_receipt(context,response)
        self.assertEqual(self.assistant_count(),1)
        with self.factory() as db:self.assertEqual(db.get(ChatRequestRecord,context.request_id).fence_epoch,2)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),1)

    def test_C03_receipt_write_failure_rolls_back_Assistant(self):
        import agent.chat_schedule_binding as binding
        context,response,receipt=self.pending();publish=binding.publish_schedule_receipt
        def fail(*args,**kwargs):
            publish(*args,**kwargs);raise RuntimeError('injected_receipt_write_failure')
        with patch.object(binding,'publish_schedule_receipt',side_effect=fail):
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)
        with self.factory() as db:self.assertEqual(db.get(Message,context.user_message_id).metadata_[KEY]['receipt']['state'],'pending')
        self.assertEqual(recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id),response)
        self.assert_receipt(context,response)

    def test_C04_source_update_between_capture_and_completion(self):
        context,response,receipt=self.pending()
        with self.factory() as db:row=db.scalar(select(Schedule).where(Schedule.user_id==self.uid))
        self.apply_plan('update_schedule',self.change_args(row,title='변경됨',start_at=row.start_at,end_at=None))
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)

    def test_C05_same_transaction_tamper_before_CAS_recheck_rolls_back(self):
        context,response,receipt=self.pending();insert=persistence._insert_chat_assistant
        before=self.domain()
        def mutate(db,*args,**kwargs):
            item=db.scalar(select(Schedule).where(Schedule.user_id==self.uid));item.title='injected';db.flush()
            return insert(db,*args,**kwargs)
        with patch.object(persistence,'_insert_chat_assistant',side_effect=mutate):
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0);self.assertEqual(self.domain(),before)

    def test_C06_bare_completion_missing_receipt_is_rejected(self):
        context,response,receipt=self.pending()
        with self.assertRaises(persistence.AuthenticatedOwnershipError):
            persistence.complete_chat_request(context,response['reply'],'schedule',response,reject_unsafe_response=True)
        self.assertEqual(self.assistant_count(),0)

    def test_C07_actual_chat_H1_receipt_completion(self):
        self.create(title='병원 예약',start_at=self.start+timedelta(days=1),end_at=None)
        response,data=self.send('내일 일정이 뭐야?',schedule={'reference_at':self.reference.isoformat(),'timezone_name':'Asia/Seoul'})
        self.assertEqual(response.status_code,200,response.text)
        with self.factory() as db:
            from uuid import UUID
            request=db.get(ChatRequestRecord,UUID(data['request_id']))
            original=db.get(Message,request.user_message_id)
            self.assertEqual(original.metadata_[KEY]['receipt']['state'],'adopted')
            self.assertEqual(request.response,response.json())
            self.assertEqual(response.json()['schedule']['interpretation']['schedule_evidence']['h1_status'],'SCHEDULE_H1_BOUND')

    def test_C08_cancel_after_seal_is_rejected(self):
        from agent.schedule_schemas import CancelScheduleArguments
        context,response,receipt=self.pending()
        with self.factory() as db:row=db.scalar(select(Schedule).where(Schedule.user_id==self.uid))
        self.apply_plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1))
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)

    def test_C09_series_exception_and_empty_window_phantom(self):
        from agent.schedule_recurrence_schemas import CancelSeriesArguments
        from agent.schedule_recurrence_schemas import RecurrenceRule
        sid=self.series(self.spec(title='수업',start_at=self.start+timedelta(days=1,hours=2),end_at=None,
            recurrence=RecurrenceRule(frequency='weekly',weekdays=[1],count=3)),until=self.start+timedelta(days=40))
        context,response,receipt=self.pending()
        self.apply_plan('cancel_schedule_series',CancelSeriesArguments(**self.target(sid,index=1)))
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)

    def test_C10_real_permission_revocation_blocks_recovery(self):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        context,response,receipt=self.pending();self.fail_assistant(context,response,receipt)
        with self.factory() as db:
            source=db.get(Message,self.mid);memory=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),0)

    def test_C11_receipt_hash_and_owner_tamper_rejected(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            original=db.get(Message,context.user_message_id);material=json.loads(json.dumps(original.metadata_))
            material[KEY]['receipt']['owner_id']=str(self.oid);original.metadata_=material;db.commit()
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),0)

    def test_C12_CAS_failure_rolls_back_but_does_not_take_over_processing(self):
        from chat_request_lifecycle import ChatLeaseLost
        context,response,receipt=self.pending()
        with patch.object(persistence,'_transition_managed_request',side_effect=ChatLeaseLost('injected_CAS')):
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)
        with self.factory() as db:
            self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'processing')
            self.assertEqual(db.get(Message,context.user_message_id).metadata_[KEY]['receipt']['state'],'pending')
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)

    def test_C13_SQL_receipt_failure_actual_flush_rollback(self):
        from sqlalchemy import event
        from sqlalchemy.exc import IntegrityError
        context,response,receipt=self.pending();seen=[]
        def fail(conn,cursor,statement,parameters,execution_context,many):
            if statement.startswith('UPDATE messages') and 'adopted' in str(parameters):
                seen.append(1);raise IntegrityError(statement,parameters,RuntimeError('injected_receipt_flush'))
        event.listen(self.engine,'before_cursor_execute',fail)
        try:
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        finally:event.remove(self.engine,'before_cursor_execute',fail)
        self.assertEqual(len(seen),1);self.assertEqual(self.assistant_count(),0)
        with self.factory() as db:self.assertEqual(db.get(Message,context.user_message_id).metadata_[KEY]['receipt']['state'],'pending')

    def test_C14_public_extra_fields_and_mixed_delivery_are_rejected(self):
        context,response,receipt=self.pending()
        response['state_summary']='관계 근거를 몰래 추가한 문자열'
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)

    def test_C15_cached_H1_receipt_tamper_is_rejected(self):
        from uuid import UUID
        self.create(title='병원 예약',start_at=self.start+timedelta(days=1),end_at=None)
        rid=uuid4();options={'reference_at':self.reference.isoformat(),'timezone_name':'Asia/Seoul'}
        response,_=self.send('내일 일정이 뭐야?',rid=rid,schedule=options);self.assertEqual(response.status_code,200)
        cached,_=self.send('내일 일정이 뭐야?',rid=rid,schedule=options);self.assertEqual(cached.status_code,200,cached.text)
        with self.factory() as db:
            request=db.get(ChatRequestRecord,rid);assistant=db.get(Message,request.assistant_message_id)
            assistant.metadata_={**assistant.metadata_,KEY:{'receipt':{},'receipt_sha256':'0'*64}};db.commit()
        rejected,_=self.send('내일 일정이 뭐야?',rid=rid,schedule=options)
        self.assertEqual(rejected.status_code,409,rejected.text)

    def test_C16_empty_query_after_seal_then_insert_is_stale(self):
        context,response,receipt=self.pending(seed=False)
        self.assertEqual(response['schedule']['interpretation']['schedule_evidence']['snapshot']['items'],[])
        self.create(title='new membership',start_at=self.start+timedelta(days=1),end_at=None)
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)

    def test_C17_multiple_schedule_facts_same_window_supported(self):
        self.create(title='one',start_at=self.start+timedelta(days=1),end_at=None)
        self.create(title='two',start_at=self.start+timedelta(days=1,hours=2),end_at=None)
        context,response,receipt=self.pending(seed=False)
        self.assertEqual(len(response['schedule']['interpretation']['schedule_evidence']['snapshot']['items']),2)
        self.assertTrue(self.finish(context,response,receipt));self.assert_receipt(context,response)

    def test_C18_unbound_public_intent_not_allowed(self):
        context,response,receipt=self.pending()
        response['schedule']['intent']='unverified private statement'
        with self.assertRaises(ScheduleH1Rejected):capture_schedule_seal(self.factory,context,response)
        self.assertEqual(self.assistant_count(),0)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--stage',default='H');parser.add_argument('--result');args=parser.parse_args()
    suite=unittest.TestSuite(Cases(name) for name in sorted(vars(Cases)) if name.startswith('test_'+args.stage))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    summary={'stage':args.stage,'tests':result.testsRun,'PASS':result.testsRun-len(result.failures)-len(result.errors),
        'FAIL':len(result.failures),'ERROR':len(result.errors),'Native_PostgreSQL':'NOT_RUN','actual_API_calls':0}
    if args.result:Path(args.result).write_text(json.dumps(summary,indent=2)+'\n',encoding='ascii')
    print(json.dumps(summary));raise SystemExit(0 if result.wasSuccessful() else 1)
