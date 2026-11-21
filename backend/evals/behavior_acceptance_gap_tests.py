"""Only the missing explicit Recovery API evidence; product code stays frozen."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from behavior_reply_safety_tests import build_cases, parent


def run():
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    BaseCases = build_cases(subject)
    import asyncio
    import hashlib
    import os
    import time
    import unittest
    import httpx
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import select
    from sensitive_consent_tests import MemoryLoop
    from models import AgentAction, Recommendation, ChatRequestRecord, Message
    import main
    import chat_persistence_service as persistence
    import chat_recovery_service as recovery
    import chat_recovery_router as routes
    from chat_request_lifecycle import managed, guard_context, ChatLeaseLost
    from agent.chat_recommendation_binding import _read_binding
    from auth_context import AuthPrincipal

    class Cases(BaseCases):
        text = '20분밖에 없어. 개발할까?'
        candidate = '10분 개발해볼까요?'

        def setUp(self):
            super().setUp()
            self.offset = timedelta(0)
            with self.engine.connect() as conn:
                conn.connection.driver_connection.create_function('clock_timestamp', 0,
                    lambda: (datetime.now(timezone.utc)+self.offset).isoformat(' '))
            self.stack.enter_context(patch.dict(os.environ, NOIE_CHAT_LEASE_ENABLED='true',
                NOIE_CHAT_LEASE_SECONDS='60', NOIE_CHAT_HEARTBEAT_SECONDS='10',
                NOIE_CHAT_RECOVERY_ENABLED='true', NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',
                NOIE_CHAT_RECOVERY_POLICY_VERSION='explicit-chat-recovery-v1'))
            self.app.include_router(routes.router)

        def fingerprint(self):
            # Synthetic assertions only; no extra product query or cached authority.
            from database import Base
            with self.factory() as db:
                data = {name:sorted([dict(row) for row in db.execute(table.select()).mappings()],
                    key=lambda row:json.dumps(row,sort_keys=True,default=str))
                    for name,table in Base.metadata.tables.items()}
            return hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()

        def api(self, request):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as client:
                    return await client.post(f'/chat/requests/{request}/recover')
            return asyncio.run(invoke(),loop_factory=MemoryLoop)

        def completed(self):
            response = self.send(self.text,candidate=self.candidate)
            value = self.assert_published(response)
            context = self.last_context
            with self.factory() as db:
                row = db.get(ChatRequestRecord,context.request_id)
                self.assertTrue(managed(row))
                self.assertEqual(row.fence_epoch,1)
            return context,value

        def failed_delivery(self):
            with patch.object(persistence,'_insert_chat_assistant',side_effect=RuntimeError('synthetic assistant insert failure')):
                response = self.send(self.text,candidate=self.candidate)
            self.assertEqual(response.status_code,403,response.text)
            context = self.last_context
            with self.factory() as db:
                row = db.get(ChatRequestRecord,context.request_id)
                self.assertEqual(row.status,'failed')
                self.assertTrue(managed(row))
                self.assertEqual(row.fence_epoch,1)
                self.assertIsNone(row.assistant_message_id)
                self.assertIsNone(row.response)
                action = db.scalar(select(AgentAction))
                self.assertEqual(action.status,'completed')
                envelope = _read_binding(action)
                self.assertTrue(envelope.evidence_complete)
                self.assertTrue(envelope.grounding_complete)
                self.assertIsNotNone(envelope.recovery_policy)
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.observations.update(request_before='failed',action_before='completed',recommendation_rows=1,
                sealed_evidence_complete=True,sealed_grounding_complete=True)
            return context

        def test_G01_managed_completed_recovery_is_exact_readonly(self):
            context,value = self.completed()
            before = self.fingerprint()
            calls = len(self.captured)
            for _ in range(2):
                response = self.api(context.request_id)
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.json(),value)
            self.assertEqual(self.fingerprint(),before)
            self.assertEqual(len(self.captured),calls)
            self.observations.update(status=200,managed=True,epoch=1,exact_response=True,DB_unchanged=True,model_replay_calls=0)

        def test_G02_failed_assistant_delivery_can_recover_once(self):
            context = self.failed_delivery()
            calls = len(self.captured)
            response = self.api(context.request_id)
            self.assertEqual(response.status_code,200,response.text)
            with self.factory() as db:
                row = db.get(ChatRequestRecord,context.request_id)
                self.assertEqual(row.status,'completed')
                self.assertEqual(row.fence_epoch,2)
                self.assertNotEqual(row.lease_owner,context.chat_lease.owner)
                self.assertEqual(row.response,response.json())
                self.assertEqual(db.get(Message,row.assistant_message_id).content,response.json()['reply'])
                with self.assertRaises(ChatLeaseLost):guard_context(db,context)
            before = self.fingerprint()
            replay = self.api(context.request_id)
            self.assertEqual(replay.status_code,200,replay.text)
            self.assertEqual(replay.json(),response.json())
            self.assertEqual(before,self.fingerprint())
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.assertEqual(len(self.rows(AgentAction)),1)
            self.assertEqual(len(self.captured),calls)
            self.observations.update(status=200,epoch_before=1,epoch_after=2,old_lease_rejected=True,
                recommendations=1,actions=1,duplicate_recovery_unchanged=True,model_replay_calls=0)

        def assert_rejected_unchanged(self,context,status,reason=None):
            before = self.fingerprint()
            calls = len(self.captured)
            response = self.api(context.request_id)
            self.assertEqual(response.status_code,status,response.text)
            if reason is not None:self.assertEqual(response.json()['detail'],reason)
            self.assertEqual(self.fingerprint(),before)
            self.assertEqual(len(self.captured),calls)
            self.observations.update(status=status,response=response.json(),DB_unchanged=True,model_replay_calls=0)

        def test_G03_completed_receipt_change_rejected(self):
            context,_ = self.completed()
            with self.factory() as db:
                db.scalar(select(AgentAction)).status = 'failed'
                db.commit()
            self.assert_rejected_unchanged(context,409,'UNKNOWN')

        def test_G04_other_owner_cannot_recover(self):
            context,_ = self.completed()
            self.principal = AuthPrincipal(self.oid)
            self.assert_rejected_unchanged(context,404,'Not found')

        def test_G05_revoked_source_cannot_recover(self):
            context,_ = self.completed()
            self.restrict(context.user_message_id)
            self.assert_rejected_unchanged(context,409,'UNKNOWN')

        def test_G06_processing_is_not_taken_over(self):
            context = persistence.begin_chat_request(self.text,uuid4(),authenticated_user_id=self.uid).context
            self.assertIsNotNone(context.chat_lease)
            self.assert_rejected_unchanged(context,409,'UNKNOWN')
            self.assertEqual(len(self.rows(Recommendation)),0)

        def test_G07_expired_processing_lease_does_not_authorize_recovery(self):
            context = persistence.begin_chat_request(self.text,uuid4(),authenticated_user_id=self.uid).context
            with self.factory() as db:
                db.get(ChatRequestRecord,context.request_id).lease_expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
                db.commit()
            with self.factory() as db:
                with self.assertRaises(ChatLeaseLost):guard_context(db,context)
            self.assert_rejected_unchanged(context,409,'UNKNOWN')
            self.observations.update(old_lease_rejected=True,automatic_takeover=False)

        def test_G08_failed_material_past_policy_deadline_is_not_adopted(self):
            context = self.failed_delivery()
            self.offset = timedelta(seconds=301)
            self.assert_rejected_unchanged(context,409,'recovery_unavailable')
            self.assertEqual(self.rows(ChatRequestRecord)[0].status,'failed')

        def test_G09_completed_read_does_not_need_new_execution_lease(self):
            context,value = self.completed()
            with self.factory() as db:
                row = db.get(ChatRequestRecord,context.request_id)
                row.lease_expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
                db.commit()
            before = self.fingerprint()
            response = self.api(context.request_id)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json(),value)
            self.assertEqual(before,self.fingerprint())
            self.observations.update(status=200,historical_completed_read=True,new_lease=False,DB_unchanged=True)

        def test_G10_recovery_auth_and_feature_gate(self):
            context,_ = self.completed()
            self.principal = None
            self.assert_rejected_unchanged(context,401,'Authentication required')
            self.observations['anonymous_status'] = 401
            self.principal = AuthPrincipal(self.uid)
            with patch.dict(os.environ,NOIE_CHAT_RECOVERY_ENABLED='false'):
                self.assert_rejected_unchanged(context,404,'Not found')
            self.observations['feature_off_status'] = 404

        def test_G11_optional_behavior_failure_keeps_guarded_reply(self):
            import lv4_production_service
            with patch.object(lv4_production_service,'read_behavior',side_effect=RuntimeError('ADAPTER_PRIVATE_ERROR')):
                value = self.assert_published(self.send())
            self.assertIn('개발해볼까요?',value['reply'])
            self.assertNotIn('ADAPTER_PRIVATE_ERROR',value['reply'])
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.observations.update(optional_adapter_failure=True,reply=value['reply'],recommendations=1)

        def test_C01_final_reply_does_not_assert_unperformed_activity(self):
            text = '운동할 거야. 운동할까 개발할까?'
            claim = '개발을 마쳤어요.'
            value = self.assert_published(self.send(text,candidate=claim))
            actions = self.rows(AgentAction)
            action = actions[0] if actions else None
            if action:
                self.assertEqual((action.tool_name,action.mode,action.status),('suggest_recommendation','suggest','completed'))
            from models import DailyLifeEvent,GoalProgressEvent
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])
            self.assertFalse(any(item['status']=='performed' for values in self.captured for item in values))
            self.observations.update(input=text,model_candidate=claim,reply=value['reply'],behavior=self.captured,
                action_tool=action.tool_name if action else None,action_mode=action.mode if action else None,
                action_status=action.status if action else None,
                activity_writes=0,progress_writes=0,receipt_effect='recommendation storage only')
            self.assertNotIn(claim,value['reply'])

    available = {name for name in Cases.__dict__ if name.startswith(('test_G','test_C'))}
    names = requested or sorted(available)
    if len(names)!=len(set(names)) or any(name not in available for name in names):
        raise ValueError('Invalid acceptance case selection')
    cases = []
    for name in names:
        case = Cases(name)
        result = unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        row = dict(id=name,status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter()-start,observations=getattr(case,'observations',{}),
            errors=[v for _,v in result.errors+result.failures])
        cases.append(row)
        (out/'results'/f'{name}.json').write_text(json.dumps(row,ensure_ascii=False,indent=2,default=str),encoding='utf8')
        print(name,row['status'],flush=True)
    from relationship_regression import SAFE
    import lv4_production_service as projection
    import chat_agent_integration_service as delivery
    from agent import behavior_service, behavior_specialist, recommendation_service, chat_recommendation_binding
    value = dict(subject_root=str(subject),cases=cases,safety=SAFE,
        counts={status:sum(c['status']==status for c in cases) for status in ('PASS','FAIL','ERROR')},
        product_sources=[dict(path=m.__file__,sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest())
            for m in (main,persistence,recovery,routes,projection,delivery,behavior_service,behavior_specialist,
                recommendation_service,chat_recommendation_binding)])
    (out/'summary.json').write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf8')
    return int(any(c['status']!='PASS' for c in cases))


if __name__ == '__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent(entrypoint=__file__))
