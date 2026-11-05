"""Schedule commit guard: actual synthetic SQLite/ASGI. No Native/model execution."""
from pathlib import Path
import json,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_h1_tests as prior
from unittest.mock import patch
from uuid import uuid4
from sqlalchemy import select,update
from models import ChatRequestRecord,Message,Schedule
import chat_persistence_service as persistence
import chat_recovery_service as recovery
from agent.chat_schedule_binding import KEY,ScheduleH1Rejected,capture_schedule_seal
from agent.chat_recommendation_binding import digest
from agent.schedule_evidence_schemas import ScheduleSnapshot
from agent.schedule_evidence_snapshot import _payload
from auth_context import AuthPrincipal

class Cases(prior.Cases):
    def legacy(self):
        import hashlib,importlib.util
        root=Path(__file__).resolve().parents[4]/'noie-b-bundle-phase14-8-6-preflight-20261101-1'
        name='backend/chat_persistence_service.py'
        manifest=json.loads((root/'candidate-manifest.json').read_text())
        self.assertEqual(hashlib.sha256((root/'candidate'/name).read_bytes()).hexdigest(),manifest['files'][name])
        spec=importlib.util.spec_from_file_location('preserved_legacy_guard_regression',root/'candidate'/name)
        module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
        module.SessionLocal=self.factory
        return module

    def test_T01_new_completion(self):self.test_C01_normal_atomic_completion_and_duplicate()
    def test_T02_Assistant_failure_and_repeated_Recovery(self):self.test_C02_assistant_failure_then_failed_only_recovery()
    def test_T03_receipt_publish_failure(self):self.test_C03_receipt_write_failure_rolls_back_Assistant()
    def test_T04_Source_revision_changed(self):self.test_C04_source_update_between_capture_and_completion()
    def test_T05_Source_changed_before_Assistant(self):self.test_C05_same_transaction_tamper_before_CAS_recheck_rolls_back()
    def test_T06_missing_receipt(self):self.test_C06_bare_completion_missing_receipt_is_rejected()
    def test_T07_ASGI_normal(self):self.test_C07_actual_chat_H1_receipt_completion()
    def test_T08_Source_cancelled(self):self.test_C08_cancel_after_seal_is_rejected()
    def test_T09_recurrence_exception(self):self.test_C09_series_exception_and_empty_window_phantom()
    def test_T10_permission_revocation(self):self.test_C10_real_permission_revocation_blocks_recovery()
    def test_T11_CAS_rollback_and_no_takeover(self):self.test_C12_CAS_failure_rolls_back_but_does_not_take_over_processing()
    def test_T12_actual_receipt_SQL_failure(self):self.test_C13_SQL_receipt_failure_actual_flush_rollback()
    def test_T13_old_Reader(self):self.test_H05_frozen_legacy_reader_rejects_new_and_downgraded_seal()
    def test_T14_foreign_Source(self):self.test_H03_owner_revision_and_mixed_sources_rejected()

    def test_T15_pending_receipt_generic_ORM_completion_rejected(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            record=db.get(ChatRequestRecord,context.request_id)
            assistant=persistence._insert_chat_assistant(db,context,response['reply'],'schedule',None)
            record.status='completed';record.assistant_message_id=assistant.id;record.response=response
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        with self.factory() as db:
            self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'processing')
            self.assertEqual(db.get(Message,context.user_message_id).metadata_[KEY]['receipt']['state'],'pending')
        self.assertEqual(self.assistant_count(),0)

    def test_T16_Core_update_survives_expunge_but_cannot_bypass(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            assistant=persistence._insert_chat_assistant(db,context,response['reply'],'schedule',None)
            aid=assistant.id;db.expunge_all()
            db.execute(update(ChatRequestRecord.__table__).where(ChatRequestRecord.request_id==context.request_id)
                .values(status='completed',assistant_message_id=aid,response=response))
            db.expunge_all()
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assertEqual(self.assistant_count(),0)

    def test_T17_pending_receipt_owner_tamper_blocked_at_commit(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            original=db.get(Message,context.user_message_id);before=json.loads(json.dumps(original.metadata_))
            changed=json.loads(json.dumps(before));changed[KEY]['receipt']['owner_id']=str(self.oid)
            original.metadata_=changed
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback();self.assertEqual(db.get(Message,context.user_message_id).metadata_,before)
        self.assertTrue(self.finish(context,response,receipt));self.assert_receipt(context,response)

    def test_T18_completed_receipt_Core_tamper_rollback(self):
        context,response,receipt=self.pending();self.finish(context,response,receipt)
        with self.factory() as db:
            original=db.get(Message,context.user_message_id);before=json.loads(json.dumps(original.metadata_))
            changed=json.loads(json.dumps(before));changed[KEY]['receipt']['state']='pending'
            changed[KEY]['receipt_sha256']=digest(changed[KEY]['receipt'])
            db.execute(update(Message.__table__).where(Message.id==context.user_message_id).values(metadata=changed))
            db.expunge_all()
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assert_receipt(context,response);self.assertEqual(self.assistant_count(),1)

    def test_T19_completed_Assistant_receipt_tamper_rollback(self):
        context,response,receipt=self.pending();self.finish(context,response,receipt)
        with self.factory() as db:
            record=db.get(ChatRequestRecord,context.request_id);assistant=db.get(Message,record.assistant_message_id)
            assistant.metadata_={**assistant.metadata_,KEY:{'receipt':{},'receipt_sha256':'0'*64}}
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assert_receipt(context,response)

    def test_T20_forged_revision_and_occurrence_rehashed_snapshot(self):
        context,response,receipt=self.pending()
        for field,value in (('revision',999),('occurrence_id',str(uuid4()))):
            changed=json.loads(json.dumps(response));snapshot=changed['schedule']['interpretation']['schedule_evidence']['snapshot']
            snapshot['items'][0]['source'][field]=value
            snapshot['sha256']=digest(_payload(ScheduleSnapshot.model_validate(snapshot)))
            with self.assertRaises((ScheduleH1Rejected,ValueError)):capture_schedule_seal(self.factory,context,changed)
        self.assertEqual(self.assistant_count(),0)

    def test_T21_raw_Source_original_changed(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            source=db.get(Message,self.mid);source.content='synthetic tamper';db.commit()
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),0)

    def test_T22_reject_orphan_Assistant_commit(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            persistence._insert_chat_assistant(db,context,response['reply'],'schedule',None)
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assertEqual(self.assistant_count(),0)

    def test_T23_pending_and_failed_staging_remain_valid(self):
        context,response,receipt=self.pending();persistence.mark_chat_request_failed(context)
        with self.factory() as db:self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'failed')
        self.assertEqual(recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id),response)
        self.assert_receipt(context,response)

    def test_T24_normal_legacy_non_Schedule_completion_still_works(self):
        legacy=self.legacy()
        context=persistence.begin_chat_request('일반 합성 대화',uuid4(),authenticated_user_id=self.uid).context
        response={'reply':'일반 합성 답변','request_id':str(context.request_id),'conversation_id':str(context.conversation_id)}
        self.assertTrue(legacy.complete_chat_request(context,response['reply'],'rule_based',response,reject_unsafe_response=True))
        with self.factory() as db:
            self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'completed')
            self.assertNotIn(KEY,db.get(Message,context.user_message_id).metadata_)
        self.assertEqual(self.assistant_count(),1)

    def test_T25_Core_bound_response_without_seal_cannot_complete(self):
        context=persistence.begin_chat_request('일반 합성 대화',uuid4(),authenticated_user_id=self.uid).context
        response={'reply':'unbound','schedule':{'interpretation':{'schedule_evidence':{'h1_status':'SCHEDULE_H1_BOUND'}}}}
        with self.factory() as db:
            db.execute(update(ChatRequestRecord.__table__).where(ChatRequestRecord.request_id==context.request_id)
                .values(status='completed',response=response))
            db.expunge_all()
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assertEqual(self.assistant_count(),0)

    def test_T26_pending_seal_deletion_cannot_hide_guard(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            original=db.get(Message,context.user_message_id)
            original.metadata_={key:value for key,value in original.metadata_.items() if key!=KEY}
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback();self.assertIn(KEY,db.get(Message,context.user_message_id).metadata_)

    def test_T27_Assistant_metadata_deletion_cannot_hide_guard(self):
        context,response,receipt=self.pending();self.finish(context,response,receipt)
        with self.factory() as db:
            record=db.get(ChatRequestRecord,context.request_id);assistant=db.get(Message,record.assistant_message_id)
            assistant.metadata_={}
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assert_receipt(context,response)

    def test_T28_savepoint_rollback_does_not_clear_outer_guard(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            assistant=persistence._insert_chat_assistant(db,context,response['reply'],'schedule',None)
            aid=assistant.id;db.expunge_all()
            nested=db.begin_nested()
            db.execute(update(ChatRequestRecord.__table__).where(ChatRequestRecord.request_id==context.request_id)
                .values(status='completed',assistant_message_id=aid,response=response))
            db.expunge_all();nested.rollback()
            with self.assertRaises(ScheduleH1Rejected):db.commit()
            db.rollback()
        self.assertEqual(self.assistant_count(),0)

    def test_T29_Source_change_after_previous_final_check(self):
        import agent.chat_schedule_binding as binding
        context,response,receipt=self.pending();before=self.domain()
        check=binding.revalidate_schedule_before_commit
        def late(db,*args,**kwargs):
            check(db,*args,**kwargs)
            source=db.scalar(select(Schedule).where(Schedule.user_id==self.uid));source.title='late tamper';db.flush()
        with patch.object(binding,'revalidate_schedule_before_commit',side_effect=late):
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0);self.assertEqual(self.domain(),before)

    def test_T30_blocked_legacy_then_authorized_failure_cleanup_and_Recovery(self):
        legacy=self.legacy();context,response,receipt=self.pending()
        with self.assertRaises(legacy.AuthenticatedOwnershipError):
            legacy.complete_chat_request(context,response['reply'],'schedule',response,reject_unsafe_response=True)
        with self.factory() as db:self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'processing')
        self.assertEqual(self.assistant_count(),0)
        # Not automatic takeover: the original live owner explicitly performs the existing H2 failure CAS.
        persistence.mark_chat_request_failed(context)
        self.assertEqual(recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id),response)
        self.assert_receipt(context,response)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),1)

    def test_T31_expired_lease_cannot_commit_even_with_consistent_receipt(self):
        from datetime import datetime,timedelta,timezone
        from agent.chat_schedule_binding import read_schedule_seal,publish_schedule_receipt
        context,response,receipt=self.pending()
        with self.factory() as db:
            original=db.get(Message,context.user_message_id);seal=read_schedule_seal(original)
            assistant=persistence._insert_chat_assistant(db,context,response['reply'],'schedule',None)
            publish_schedule_receipt(db,context,assistant,original,seal)
            record=db.get(ChatRequestRecord,context.request_id)
            record.status='completed';record.response=response;record.assistant_message_id=assistant.id
            record.lease_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
            with self.assertRaisesRegex(ScheduleH1Rejected,'lease_expired'):db.commit()
            db.rollback()
        self.assertEqual(self.assistant_count(),0)

    def test_T32_duplicate_join_rows_cannot_hide_limit_overflow(self):
        import chat_completion_guard as guard
        context,response,receipt=self.pending();self.finish(context,response,receipt)
        with self.factory() as db:
            record=db.get(ChatRequestRecord,context.request_id)
            with patch.object(guard,'LIMIT',1):
                with self.assertRaisesRegex(ScheduleH1Rejected,'row_budget'):
                    db.execute(update(Message.__table__).where(Message.id.in_(
                        [context.user_message_id,record.assistant_message_id])).values(content=Message.content))
            db.rollback()
        self.assert_receipt(context,response)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--result',required=True);args=parser.parse_args()
    suite=unittest.TestSuite(Cases(name) for name in sorted(vars(Cases)) if name.startswith('test_T'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    summary={'tests':result.testsRun,'PASS':result.testsRun-len(result.failures)-len(result.errors),
        'FAIL':len(result.failures),'ERROR':len(result.errors),'actual_API_calls':0,'Native_PostgreSQL':'NOT_RUN'}
    Path(args.result).write_text(json.dumps(summary,indent=2)+'\n',encoding='ascii')
    print(json.dumps(summary));raise SystemExit(0 if result.wasSuccessful() else 1)
