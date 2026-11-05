"""Focused product SQLite/ASGI checks; no external model, Docker or Native DB."""
from pathlib import Path
import json,os,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_personalization_tests as prior
import run_schedule_completion_guard_tests as guards
import run_schedule_semantic_tests as semantic_tests
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID,uuid4
from sqlalchemy import select
from models import BodyStateEvent,EmotionEvent,CognitiveStateEvent,RelationshipEvent,Message,ChatRequestRecord
from auth_context import AuthPrincipal
import chat_persistence_service as persistence
import chat_recovery_service as recovery
from agent.chat_schedule_binding import (KEY,ScheduleDeliverySeal,ScheduleContextDeliverySeal,ScheduleH1Rejected,
    capture_schedule_seal,prepare_response,read_schedule_seal)
from agent.chat_recommendation_binding import read_h1_material,digest
from agent.schedule_personalization import (build_schedule_context,verify_schedule_context,context_reply,
    context_question,context_capabilities,ScheduleContextUnavailable)
from agent.schedule_evidence_reader import read_schedule_question
from agent.schedule_chat_schemas import ScheduleChatResult
from schemas import ChatResponse


class Cases(prior.Cases):
    legacy=guards.Cases.legacy

    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch.dict(os.environ,{'NOIE_SCHEDULE_PERSONALIZATION_ENABLED':'true',
            'NOIE_SCHEDULE_SEMANTIC_ENABLED':'false'}))

    def pending(self,seed=True,profile='STATE',seal=True):
        if seed:
            self.create(title='병원 예약',start_at=self.start+timedelta(days=1),end_at=None)
            if profile!='RELATIONSHIP':
                self.record('body_state','record_body_state',{'energy':.2,'confidence':.95},'지금 기운이 없어.')
            if profile!='STATE':
                fields=dict(person_label='민수',identity_kind='named',record_kind='social_relation',relationship_type='friend',
                    meaning_relation_type=None,relationship_statement='민수는 내 친구야.',temporal_scope='current',confidence=.95)
                self.record('relationship','record_relationship_event',{'records':[fields]},'민수는 내 친구야.')
        question='내일 일정이 뭐야?' if profile=='STATE' else '민수와 내일 일정에 관해 생각해 볼까?'
        context=persistence.begin_chat_request(question,uuid4(),authenticated_user_id=self.uid).context
        reading=read_schedule_question(self.factory,self.uid,context_question(question),self.reference,'Asia/Seoul')
        self.assertEqual(reading.status,'READ_ONLY')
        with self.factory() as db:
            personal=build_schedule_context(db,self.uid,context.conversation_id,question,profile,reading.snapshot,datetime.now(timezone.utc))
        schedule=ScheduleChatResult(status='READ_ONLY',intent='READ',flow_id=context.request_id,
            origin_message_id=context.user_message_id,origin_reference_at=self.reference,origin_timezone_name='Asia/Seoul',
            turn_fingerprint=digest({'text':question}),capabilities=context_capabilities(profile),
            read_window=reading.snapshot.window.model_dump(mode='json'),interpretation={'candidate':None,
                'schedule_evidence':reading.model_dump(mode='json'),'personalization':personal.model_dump(mode='json')})
        response=ChatResponse(reply=context_reply(reading,personal),state_summary='일정 전용 처리: 상태 분석 미실행',
            analysis=None,analysis_status='NOT_RUN',source='rule_based',conversation_id=context.conversation_id,
            request_id=context.request_id,schedule=schedule).model_dump(mode='json')
        response=prepare_response(response)
        receipt=capture_schedule_seal(self.factory,context,response) if seal else None
        return context,response,receipt

    def test_F01_State_Context_H1_and_Receipt(self):
        context,response,receipt=self.pending()
        self.assertIn('낮은 에너지',response['reply'])
        with self.factory() as db:
            seal=read_schedule_seal(db.get(Message,context.user_message_id))
            self.assertIsInstance(seal,ScheduleContextDeliverySeal)
            self.assertEqual(seal.version,'chat-recovery-schedule-context-v1')
        self.assertTrue(self.finish(context,response,receipt));self.assert_receipt(context,response)

    def test_F02_Relationship_and_State_mixed_Product_only(self):
        context,response,receipt=self.pending(profile='STATE_RELATIONSHIP')
        personal=response['schedule']['interpretation']['personalization']
        self.assertEqual({s['domain'] for s in personal['sources']},{'body','relationship'})
        self.assertFalse(personal['model_allowed']);self.assertFalse(personal['execution_allowed'])
        self.assertEqual(personal['person_schedule_link'],'NOT_INFERRED')
        self.assertIn('추정하지 않았',response['reply'])
        self.assertTrue(self.finish(context,response,receipt));self.assert_receipt(context,response)

    def test_F03_all_State_domains_reuse_existing_readers(self):
        self.inputs()
        self.record('emotion','record_emotion',{**dict.fromkeys('FADJCGTR',.1),'confidence':.95},'지금 약간 불안해.')
        self.record('cognitive_state','record_cognitive_state',{'mental_load':.8,'confidence':.95},'지금 생각할 일이 많아.')
        context,response,receipt=self.pending(seed=False)
        personal=response['schedule']['interpretation']['personalization']
        self.assertEqual({s['domain'] for s in personal['sources']},{'body','emotion','cognitive'})
        self.assertIn('인지 부담',response['reply']);self.assertIn('감정 기록',response['reply'])
        self.assertTrue(self.finish(context,response,receipt))

    def test_F04_State_changed_before_Completion_rejected(self):
        context,response,receipt=self.pending()
        with self.factory() as db:
            row=db.get(BodyStateEvent,UUID(response['schedule']['interpretation']['personalization']['sources'][0]['record_id']))
            row.energy=.9;db.commit()
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),0)

    def test_F05_relationship_changed_blocks_Recovery(self):
        context,response,receipt=self.pending(profile='STATE_RELATIONSHIP');self.fail_assistant(context,response,receipt)
        with self.factory() as db:
            row=db.scalar(select(RelationshipEvent));row.metadata_={**row.metadata_,'synthetic_revision':2};db.commit()
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),0)

    def test_F06_owner_hash_and_reply_forgery_rejected(self):
        context,response,_=self.pending(seal=False)
        for field,value in [('owner_id',str(self.oid)),('snapshot_sha256','0'*64)]:
            bad=json.loads(json.dumps(response));bad['schedule']['interpretation']['personalization']['sources'][0][field]=value
            with self.assertRaises((PermissionError,ValueError)):capture_schedule_seal(self.factory,context,bad)
        bad=json.loads(json.dumps(response));bad['reply']='임의 개인화 사실'
        with self.assertRaises(ValueError):capture_schedule_seal(self.factory,context,bad)
        self.assertEqual(self.assistant_count(),0)

    def test_F07_old_Schedule_and_generic_Readers_reject(self):
        from agent.chat_recommendation_binding import DeliveryBinding
        from pydantic import ValidationError
        context,response,receipt=self.pending()
        with self.factory() as db:raw=db.get(Message,context.user_message_id).metadata_[KEY]['seal']
        self.assertIsInstance(read_h1_material(raw),ScheduleContextDeliverySeal)
        with self.assertRaises(ValidationError):ScheduleDeliverySeal.model_validate(raw)
        with self.assertRaises(ValidationError):DeliveryBinding.model_validate(raw)
        with self.factory() as db:
            original=db.get(Message,context.user_message_id)
            changed=json.loads(json.dumps(original.metadata_));changed[KEY]['seal']['version']='chat-recovery-schedule-v1'
            changed[KEY]['seal']['profile']='schedule-read-only-v1';changed[KEY]['seal_sha256']=digest(changed[KEY]['seal'])
            original.metadata_=changed
            with self.assertRaises(ValueError):read_schedule_seal(original)
            # context 필드가 없어도 response 안의 혼합 근거를 v1으로 다운그레이드할 수 없습니다.
            changed[KEY]['seal'].pop('context')
            changed[KEY]['seal_sha256']=digest(changed[KEY]['seal']);original.metadata_=changed
            with self.assertRaisesRegex(ScheduleH1Rejected,'version_mismatch'):read_schedule_seal(original)
            db.rollback()

    def test_F08_preserved_old_Completion_shared_Session_rejected(self):
        context,response,receipt=self.pending(profile='STATE_RELATIONSHIP')
        legacy=self.legacy()
        with self.assertRaises(legacy.AuthenticatedOwnershipError):
            legacy.complete_chat_request(context,response['reply'],'schedule',response,reject_unsafe_response=True)
        self.assertEqual(self.assistant_count(),0)
        with self.factory() as db:
            self.assertEqual(db.get(Message,context.user_message_id).metadata_[KEY]['receipt']['state'],'pending')
            self.assertEqual(db.get(ChatRequestRecord,context.request_id).status,'processing')
        persistence.mark_chat_request_failed(context)
        self.assertEqual(recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id),response)
        self.assert_receipt(context,response);self.assertEqual(self.assistant_count(),1)

    def test_F09_failed_only_recovery_idempotence(self):
        context,response,receipt=self.pending(profile='STATE_RELATIONSHIP');self.fail_assistant(context,response,receipt)
        self.assertEqual(recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id),response)
        self.assert_receipt(context,response)
        with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(AuthPrincipal(self.uid),context.request_id)
        self.assertEqual(self.assistant_count(),1)

    def test_F10_ASGI_read_only_personalization_and_cache(self):
        self.inputs('STATE_RELATIONSHIP');before=self.domain()
        response,request=self.send('민수와 내일 일정에 관해 생각해 볼까?',schedule={'context_profile':'STATE_RELATIONSHIP',
            'reference_at':self.reference.isoformat(),'timezone_name':'Asia/Seoul'})
        self.assertEqual(response.status_code,200,response.text)
        body=response.json();self.assertEqual(body['schedule']['status'],'READ_ONLY',body)
        self.assertEqual(body['schedule']['capabilities']['schedule_h1_evidence'],'SCHEDULE_CONTEXT_VERSIONED')
        self.assertEqual(self.domain(),before)
        cached=self.client.post('/chat',json=request);self.assertEqual(cached.status_code,200,cached.text)
        self.assertEqual(cached.json(),body)
        for spy in self.spies.values():self.assertEqual(spy.call_count,0)

    def test_F11_stale_Context_cache_requires_new_read(self):
        self.inputs();response,request=self.send('내일 일정이 뭐야?',schedule={'context_profile':'STATE',
            'reference_at':self.reference.isoformat(),'timezone_name':'Asia/Seoul'})
        self.assertEqual(response.status_code,200,response.text)
        with self.factory() as db:
            row=db.scalar(select(BodyStateEvent));row.energy=.9;db.commit()
        self.assertEqual(self.client.post('/chat',json=request).status_code,409)

    def test_F12_missing_or_ambiguous_relationship_no_guess(self):
        self.inputs('STATE_RELATIONSHIP')
        response,_=self.send('내일 일정이 뭐야?',schedule={'context_profile':'STATE_RELATIONSHIP',
            'reference_at':self.reference.isoformat()})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['schedule']['status'],'NEEDS_CLARIFICATION')
        self.assertNotIn('personalization',response.json()['schedule'].get('interpretation') or {})

    def test_F13_personalization_cannot_write_and_default_off(self):
        self.inputs();before=self.domain()
        response,_=self.send('내일 오후 3시에 병원 예약 추가해 줘',schedule={'context_profile':'STATE'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['schedule']['status'],'NEEDS_CLARIFICATION')
        self.assertEqual(self.domain(),before)
        with patch.dict(os.environ,{'NOIE_SCHEDULE_PERSONALIZATION_ENABLED':'false'}):
            response,_=self.send('내일 일정이 뭐야?',schedule={'context_profile':'STATE'})
        self.assertEqual(response.json()['schedule']['status'],'NOT_SUPPORTED')

    def test_F14_native_mixed_not_promoted_from_prior_PASS(self):
        context,response,receipt=self.pending()
        raw=response['schedule']['interpretation']['personalization']
        with self.factory() as db:
            original=db.get(Message,context.user_message_id)
            with patch.object(db,'get_bind',return_value=SimpleNamespace(dialect=SimpleNamespace(name='postgresql'))):
                with self.assertRaisesRegex(ScheduleContextUnavailable,'native_gate_pending'):
                    verify_schedule_context(db,self.uid,original,read_schedule_seal(original).evidence[0].query_snapshot,raw,datetime.now(timezone.utc))

    def test_F15_uncertain_State_not_used(self):
        self.inputs()
        with self.factory() as db:
            row=db.scalar(select(BodyStateEvent));row.confidence=.3;db.commit()
        response,_=self.send('내일 일정이 뭐야?',schedule={'context_profile':'STATE','reference_at':self.reference.isoformat()})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['schedule']['status'],'NEEDS_CLARIFICATION')

    def test_F16_current_State_reader_permission_guard_reused(self):
        context,response,receipt=self.pending()
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        source_id=UUID(response['schedule']['interpretation']['personalization']['sources'][0]['message_ids'][0])
        with self.factory() as db:
            source=db.get(Message,source_id);memory=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)

    def test_F17_CLARIFY_followup_resolves_explicit_slot_only(self):
        from agent.schedule_preview_schemas import InterpretScheduleRequest,ClarificationAnswers,ClarificationState
        from agent.schedule_semantic_schemas import ScheduleSemanticEnvelope
        from agent.schedule_semantics import resolve_semantic
        text='내일 3시에 병원 예약 추가해 줘'
        args=InterpretScheduleRequest(user_id=self.uid,request_id=uuid4(),text=text,reference_at=self.reference,timezone_name='UTC',
            conversation_id=self.cid,message_id=self.message(text))
        envelope=ScheduleSemanticEnvelope.model_validate({'profile':'schedule-semantic-v1','source':'current','proposal':{
            'kind':'CLARIFY','operation':'CREATE','missing':['meridiem']}})
        with self.factory() as db:
            initial=resolve_semantic(db,args,envelope)
            self.assertEqual(initial['status'],'NEEDS_CLARIFICATION')
            follow=args.model_copy(update={'state':ClarificationState.model_validate(initial['state']),
                'answers':ClarificationAnswers(meridiem='PM')})
            before=self.domain();resolved=resolve_semantic(db,follow,envelope)
            self.assertEqual(resolved['status'],'PREVIEW_READY',resolved)
            self.assertEqual(resolved['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
            self.assertEqual(self.domain(),before)
            uncertain=envelope.model_copy(update={'proposal':envelope.proposal.model_copy(update={'missing':['condition']})})
            self.assertEqual(resolve_semantic(db,follow,uncertain)['status'],'NEEDS_CLARIFICATION')

    def test_F18_late_State_change_rollback_at_shared_commit(self):
        import agent.chat_schedule_binding as binding
        context,response,receipt=self.pending()
        check=binding.revalidate_schedule_before_commit
        with self.factory() as db:before=db.scalar(select(BodyStateEvent.energy))
        def late(db,*args,**kwargs):
            check(db,*args,**kwargs)
            row=db.scalar(select(BodyStateEvent));row.energy=.9;db.flush()
        with patch.object(binding,'revalidate_schedule_before_commit',side_effect=late):
            with self.assertRaises(persistence.AuthenticatedOwnershipError):self.finish(context,response,receipt)
        self.assertEqual(self.assistant_count(),0)
        with self.factory() as db:self.assertEqual(db.scalar(select(BodyStateEvent.energy)),before)

    def test_F19_pending_receipt_cannot_complete_generic_ORM(self):
        guards.Cases.test_T15_pending_receipt_generic_ORM_completion_rejected(self)

    def test_F20_expired_Context_and_unsupported_Memory_mix(self):
        context,response,_=self.pending(seal=False)
        bad=json.loads(json.dumps(response))
        bad['schedule']['interpretation']['personalization']['captured_at']=(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat()
        with self.assertRaises(ValueError):capture_schedule_seal(self.factory,context,bad)
        bad=json.loads(json.dumps(response));bad['schedule']['interpretation']['personalization']['sources'][0]['domain']='memory'
        with self.assertRaises(ValueError):capture_schedule_seal(self.factory,context,bad)
        self.assertEqual(self.assistant_count(),0)

    def test_F21_read_error_is_UNAVAILABLE_not_empty_schedule(self):
        from sqlalchemy.exc import OperationalError
        self.inputs()
        with patch('agent.schedule_personalization.build_schedule_context',side_effect=OperationalError('synthetic',{},RuntimeError())):
            response,_=self.send('내일 일정이 뭐야?',schedule={'context_profile':'STATE','reference_at':self.reference.isoformat()})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['schedule']['status'],'UNAVAILABLE')
        self.assertNotIn('personalization',response.json()['schedule'].get('interpretation') or {})


class Followup(semantic_tests.Cases):
    def test_F22_SDK_clarification_followup_to_Preview_and_approval(self):
        text='내일 3시에 병원 예약을 캘린더에 남겨줘'
        envelope={'profile':'schedule-semantic-v1','source':'current','proposal':{
            'kind':'CLARIFY','operation':'CREATE','missing':['meridiem']}}
        before=self.domain()
        with self.model(envelope):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
        with patch('agent.orchestrator.orchestrate_schedule_preview',side_effect=AssertionError('Must reuse stored proposal')):
            resolved=self.follow(flow,state=flow['interpretation']['state'],answers={'meridiem':'PM','title':'병원 예약'})
        self.assertEqual(resolved['status'],'PREVIEW_READY',resolved)
        self.assertTrue(resolved['capabilities']['reused_proposal']);self.assertFalse(resolved['capabilities']['model_called'])
        self.assertEqual(resolved['interpretation']['candidate']['arguments']['title'],'병원 예약')
        self.assertEqual(resolved['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        self.assertEqual(len(self.sdk),1);self.assertEqual(self.domain(),before)
        staged=self.stage(resolved);done=self.approve(staged)
        self.assertEqual(done['status'],'EXECUTED');self.assertFalse(self.approve(staged)['action']['executor_called'])

    def test_F23_condition_cannot_disappear_on_followup(self):
        text='내일 3시에 병원 예약을 캘린더에 남겨줘'
        envelope={'profile':'schedule-semantic-v1','source':'current','proposal':{
            'kind':'CLARIFY','operation':'CREATE','missing':['meridiem','condition']}}
        with self.model(envelope):flow=self.start_flow(text)
        before=self.domain()
        result=self.follow(flow,state=flow['interpretation']['state'],answers={'meridiem':'PM','title':'병원 예약'})
        self.assertEqual(result['status'],'NEEDS_CLARIFICATION');self.assertIsNone(result['interpretation']['candidate'])
        self.assertEqual(self.domain(),before);self.assertEqual(len(self.sdk),1)


def suite():
    result=unittest.TestSuite(Cases(name) for name in sorted(dir(Cases)) if name.startswith('test_F'))
    result.addTests(Followup(name) for name in sorted(vars(Followup)) if name.startswith('test_F'))
    # Existing actual product tests are applied to the mixed pending() fixture, not relabeled Native tests.
    for name in ('test_C03_receipt_write_failure_rolls_back_Assistant',
        'test_C05_same_transaction_tamper_before_CAS_recheck_rolls_back','test_C06_bare_completion_missing_receipt_is_rejected',
        'test_C08_cancel_after_seal_is_rejected','test_C09_series_exception_and_empty_window_phantom',
        'test_C10_real_permission_revocation_blocks_recovery','test_C12_CAS_failure_rolls_back_but_does_not_take_over_processing',
        'test_C13_SQL_receipt_failure_actual_flush_rollback'):
        result.addTest(Cases(name))
    return result


if __name__=='__main__':
    run=unittest.TextTestRunner(verbosity=2).run(suite())
    if len(sys.argv)>1:
        Path(sys.argv[1]).write_text(json.dumps(dict(PASS=run.testsRun-len(run.failures)-len(run.errors),
            FAIL=len(run.failures),ERROR=len(run.errors),failures=[(str(t),v) for t,v in run.failures],
            errors=[(str(t),v) for t,v in run.errors],Native_PostgreSQL='NOT_RUN',real_model='NOT_RUN'),indent=2)+'\n',encoding='utf8')
    raise SystemExit(not run.wasSuccessful())
