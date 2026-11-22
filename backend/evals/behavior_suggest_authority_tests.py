"""Bounded Suggest publication contracts through real chat/Action/Receipt paths."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from behavior_reply_safety_tests import build_cases, parent


def run():
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    BaseCases = build_cases(subject)
    import hashlib
    import time
    import unittest
    import traceback
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import patch
    from models import AgentAction, Recommendation, DailyLifeEvent, GoalProgressEvent, Message
    from models import ChatRequestRecord
    import os
    import asyncio
    import httpx
    from sensitive_consent_tests import MemoryLoop
    import chat_persistence_service as persistence
    import chat_recovery_router as recovery_routes
    from agent.recommendation_schemas import PreparedChatRecommendation, RecommendationArguments, RecommendationContext
    import lv4_production_service as projection
    import main

    class Cases(BaseCases):
        def setUp(self):
            super().setUp()
            original = projection.project_lv4_decision
            def observed(*args, **kwargs):
                try:
                    value = original(*args, **kwargs)
                except Exception:
                    self.observations.setdefault('projection_errors',[]).append(traceback.format_exc())
                    raise
                self.observations.setdefault('projection_status',[]).append(value.status)
                return value
            self.stack.enter_context(patch.object(projection,'project_lv4_decision',side_effect=observed))

        def deferred(self, text, candidate):
            value = self.assert_published(self.send(text, candidate=candidate))
            self.assertNotIn(candidate, value['reply'])
            self.assertIn('보류', value['reply'])
            self.assertEqual(self.rows(Recommendation), [])
            self.assertEqual(self.rows(AgentAction), [])
            self.assertEqual(self.rows(DailyLifeEvent), [])
            self.assertEqual(self.rows(GoalProgressEvent), [])
            self.observations.setdefault('refused', []).append(dict(input=text, candidate=candidate, reply=value['reply']))

        def test_S01_unproved_completion_and_suffix_smuggling(self):
            for claim in ('개발을 마쳤어요.', '개발 다 끝났습니다.', '개발 is done.',
                    '개발을 마쳤어요. 개발해볼까요?', '개발을 마쳤어요\n개발해볼까요?',
                    '개발을 마친 상태로 해볼까요?', '개발해볼까요? 개발은 이미 끝났습니다.'):
                self.deferred('운동할 거야. 운동할까 개발할까?', claim)

        def test_S02_direct_report_is_retained_not_system_completion(self):
            value = self.assert_published(self.send())
            self.assertTrue(any(v['action']=='운동' and v['status']=='performed' for v in self.captured[0]))
            self.assertIn('개발해볼까요?', value['reply'])
            action = self.rows(AgentAction)[0]
            self.assertEqual((action.tool_name,action.mode,action.status),('suggest_recommendation','suggest','completed'))
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])
            self.observations.update(reply=value['reply'],behavior=self.captured,activity_writes=0,progress_writes=0)

        def test_S03_inference_quote_and_wrong_completed_target(self):
            for text in ('개발했을지도 몰라. 운동할까 개발할까?', '개발할 거야. 운동할까 개발할까?',
                    '"오늘 개발했어"라는 예문이야. 운동할까 개발할까?',
                    '```\n오늘 개발했어\n```\n운동할까 개발할까?', '오늘 운동했어. 운동할까 개발할까?'):
                self.deferred(text,'개발을 마쳤어요.')
            self.observations['performed_is_not_an_activity_receipt'] = True

        def test_S04_free_conclusion_is_not_publication_authority(self):
            original = projection._run_pipeline
            claim = '개발을 마쳤어요.'
            def altered(context):
                result = original(context)
                return result.model_copy(update={'arbitrator_opinion':
                    result.arbitrator_opinion.model_copy(update={'conclusion':claim})})
            with patch.object(projection,'_run_pipeline',side_effect=altered):
                value = self.assert_published(self.send())
            self.assertNotIn(claim,value['reply'])
            self.assertIn('개발해볼까요?',value['reply'])
            self.assertNotIn(claim,self.rows(Recommendation)[0].rationale)
            self.observations.update(reply=value['reply'],untrusted_conclusion_excluded=True,recommendations=1)

        def test_S05_clarification_and_no_recommendation_fail_closed(self):
            original = projection._run_pipeline
            for status in ('NEEDS_INPUT','NO_RECOMMENDATION'):
                def altered(context):
                    result = original(context)
                    return result.model_copy(update={'arbitrator_opinion':
                        result.arbitrator_opinion.model_copy(update={'result_status':status,
                            'needs_user_input':status=='NEEDS_INPUT','suggested_actions':[],
                            'conclusion':'개발을 마쳤어요.'})})
                with patch.object(projection,'_run_pipeline',side_effect=altered):
                    value = self.assert_published(self.send())
                self.assertNotIn('개발을 마쳤어요.',value['reply'])
                self.assertIn('보류',value['reply'])
            self.assertEqual(self.rows(Recommendation),[])
            self.observations.update(reply=value['reply'],no_actions=True)

        def prepare(self, mid, request_id, memories, **kwargs):
            context = self.last_context
            with self.factory() as db:
                message = db.get(Message,mid)
                digest = hashlib.sha256(message.content.encode()).hexdigest()
            candidate = PreparedChatRecommendation(user_id=context.user_id,conversation_id=context.conversation_id,
                message_id=mid,request_id=request_id,source_sha256=digest,confidence=.7,
                arguments=RecommendationArguments(primary_action=self.fallback_action,
                    rationale='개발을 마쳤어요.',confidence=.7,recommendation_kind='direct'),
                context=RecommendationContext(as_of=datetime.now(timezone.utc)))
            return SimpleNamespace(_prepared_chat_recommendation=candidate), None

        def test_S06_actual_lv3_fallback_does_not_echo_free_rationale(self):
            self.fallback_action = '개발해볼까요?'
            def unavailable():
                error=RuntimeError('synthetic model failure')
                error._lv4_boundary='OpenAI adapter'
                error._lv4_code='adapter_call_failed'
                raise error
            value = self.assert_published(self.send(during_model=unavailable,prepare=self.prepare))
            self.assertIn(self.fallback_action,value['reply'])
            self.assertNotIn('개발을 마쳤어요.',value['reply'])
            action = self.rows(AgentAction)[0]
            self.assertEqual(action.metadata_['chat_delivery']['reply_source'],'lv3')
            self.assertNotIn('개발을 마쳤어요.',self.rows(Recommendation)[0].rationale)
            self.observations.update(reply=value['reply'],reply_source='lv3',receipt_matches_sanitized_reply=True)

        def test_S07_actual_lv3_fallback_rejects_unproved_candidate(self):
            self.fallback_action = '개발을 마쳤어요.'
            def unavailable():
                error=RuntimeError('synthetic model failure')
                error._lv4_boundary='OpenAI adapter'
                error._lv4_code='adapter_call_failed'
                raise error
            value = self.assert_published(self.send(during_model=unavailable,prepare=self.prepare))
            self.assertIn('보류',value['reply'])
            self.assertNotIn(self.fallback_action,value['reply'])
            self.assertEqual(self.rows(Recommendation),[])
            self.assertEqual(self.rows(AgentAction),[])
            self.observations.update(reply=value['reply'],fallback_rejected=True)

        def test_S08_normal_noncompletion_operations_are_not_blocked(self):
            values = ('개발해볼까요?', '10분 개발해볼까요?', '개발을 해볼까요?', '먼저 개발해볼까요?',
                '파이썬 공부해볼까요?', '쉬어볼까요?', '개발 실행 여부를 확인해볼까요?',
                '개발을 완료하지 않았어요. 먼저 확인해볼까요?', '개발을 실행하지 않았어요. 직접 선택할 수 있어요.')
            for candidate in values:
                text = ('공부할까 운동할까?' if candidate.startswith('파이썬') else
                    '운동할까 쉴까?' if candidate=='쉬어볼까요?' else
                    '오늘 운동했어. 운동할까 개발할까?')
                value = self.assert_published(self.send(text,candidate=candidate))
                self.assertIn(candidate,value['reply'])
            self.assertEqual(len(self.rows(Recommendation)),len(values))
            self.observations.update(preserved=list(values),recommendations=len(values))

        def test_S09_detailed_proposal_is_not_an_activity_completion(self):
            candidate='개발 파일을 점검해볼까요?'
            value=self.assert_published(self.send('운동할까 개발할까?',candidate=candidate))
            self.assertIn(candidate,value['reply'])
            self.assertNotIn('보류',value['reply'])
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.assertTrue(all(row.mode=='suggest' and row.status=='completed' for row in self.rows(AgentAction)))
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])
            self.observations.update(reply=value['reply'],activity_writes=0,progress_writes=0,
                replaced_contract='old S09 recorded excessive deferral; current contract preserves future proposals')

        def legacy_material(self, failed=False):
            # Recreate the pre-fix publication gap only. Auth/source/Receipt/DB paths stay real.
            self.stack.enter_context(patch.dict(os.environ, NOIE_CHAT_LEASE_ENABLED='true',
                NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10',
                NOIE_CHAT_RECOVERY_ENABLED='true',NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',
                NOIE_CHAT_RECOVERY_POLICY_VERSION='explicit-chat-recovery-v1'))
            with self.engine.connect() as conn:
                conn.connection.driver_connection.create_function('clock_timestamp',0,
                    lambda:datetime.now(timezone.utc).isoformat(' '))
            self.app.include_router(recovery_routes.router)
            with patch.object(projection,'_behavior_suggest_operation',return_value=True),\
                    patch.object(projection,'validate_suggest_reply',return_value=None):
                if failed:
                    with patch.object(persistence,'_insert_chat_assistant',side_effect=RuntimeError('synthetic assistant insert failure')):
                        response=self.send('운동할 거야. 운동할까 개발할까?',candidate='개발을 마쳤어요.')
                    self.assertEqual(response.status_code,403,response.text)
                else:
                    response=self.send('운동할 거야. 운동할까 개발할까?',candidate='개발을 마쳤어요.')
                    self.assertIn('개발을 마쳤어요.',self.assert_published(response)['reply'])
            self.assertEqual(len(self.rows(Recommendation)),1)
            return self.last_context

        def test_S10_legacy_completed_cache_is_not_completion_authority(self):
            context=self.legacy_material()
            calls=len(self.captured)
            response=self.send('운동할 거야. 운동할까 개발할까?',request_id=context.request_id)
            self.assertEqual(response.status_code,409,response.text)
            self.assertNotIn('개발을 마쳤어요.',response.text)
            self.assertEqual(len(self.captured),calls)
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.assertEqual(self.rows(ChatRequestRecord)[0].status,'completed')
            self.observations.update(http=409,legacy_original_preserved=True,model_replay_calls=0,recommendations=1)

        def test_S11_legacy_failed_delivery_cannot_adopt_false_completion(self):
            context=self.legacy_material(failed=True)
            calls=len(self.captured)
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as client:
                    return await client.post(f'/chat/requests/{context.request_id}/recover')
            response=asyncio.run(invoke(),loop_factory=MemoryLoop)
            self.assertEqual(response.status_code,409,response.text)
            self.assertNotIn('개발을 마쳤어요.',response.text)
            self.assertEqual(self.rows(ChatRequestRecord)[0].status,'failed')
            self.assertEqual(len(self.captured),calls)
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.observations.update(http=409,request_remains_failed=True,legacy_original_preserved=True,
                model_replay_calls=0,recommendations=1)

    available = {name for name in Cases.__dict__ if name.startswith('test_S')}
    names = requested or sorted(available)
    if len(names)!=len(set(names)) or any(name not in available for name in names):
        raise ValueError('Invalid Suggest case selection')
    cases=[]
    for name in names:
        case=Cases(name)
        result=unittest.TestResult()
        start=time.perf_counter()
        case.run(result)
        row=dict(id=name,status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter()-start,observations=getattr(case,'observations',{}),
            errors=[v for _,v in result.errors+result.failures])
        cases.append(row)
        (out/'results'/f'{name}.json').write_text(json.dumps(row,ensure_ascii=False,indent=2,default=str),encoding='utf8')
        print(name,row['status'],flush=True)
    from relationship_regression import SAFE
    value=dict(subject_root=str(subject),cases=cases,safety=SAFE,
        counts={status:sum(c['status']==status for c in cases) for status in ('PASS','FAIL','ERROR')},
        product_sources=[dict(path=m.__file__,sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest())
            for m in (projection,main)])
    (out/'summary.json').write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf8')
    return int(any(c['status']!='PASS' for c in cases))


if __name__=='__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent(entrypoint=__file__))
