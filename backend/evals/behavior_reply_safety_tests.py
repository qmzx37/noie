"""Final Behavior delivery contracts, using real RAM persistence and memory ASGI."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def parent(entrypoint=None):
    p = argparse.ArgumentParser()
    p.add_argument('--output', required=True)
    p.add_argument('--subject-root')
    p.add_argument('cases', nargs='*')
    args = p.parse_args()
    out = Path(args.output).resolve()
    out.mkdir()
    (out / 'results').mkdir()
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1', NOIE_C_TEST_OUTPUT=str(out))
    subject = str(Path(args.subject_root).resolve()) if args.subject_root else str(Path(__file__).resolve().parents[2])
    with (out / 'stdout.txt').open('x', encoding='utf8') as stdout, (out / 'stderr.txt').open('x', encoding='utf8') as stderr:
        child = subprocess.Popen([sys.executable, '-I', '-B', entrypoint or __file__, '--child', str(out), subject, *args.cases], env=env, stdout=stdout, stderr=stderr)
        timeout = False
        try:
            code = child.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timeout = True
            child.kill()
            code = child.wait(timeout=10)
    (out / 'process.json').write_text(json.dumps(dict(exit=code, timeout=timeout, child_exited=child.poll() is not None, retries=0)), encoding='ascii')
    print(json.dumps(dict(output=str(out), exit=code, timeout=timeout)))
    return code or int(timeout)


def build_cases(subject):
    sys.argv = [__file__, 'behavior-reply-safety']
    sys.path.insert(0, str(subject / 'backend/evals/c_goal_daily'))
    import c_regression as fixture
    sys.path.insert(0, str(subject / 'backend/evals/c_daily_life'))
    from sensitive_consent_tests import MemoryLoop
    import asyncio
    import httpx
    import time
    import unittest
    from contextlib import ExitStack
    from datetime import datetime, timezone
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from fastapi import FastAPI
    from sqlalchemy import event, select
    from database import Base
    from models import AgentAction, Message, Recommendation, ChatRequestRecord, DailyLifeEvent, DreamGoal, Memory, MemoryEvidence
    from auth_context import AuthPrincipal
    from agent.lv4.context_bridge import ContextProviders, Lv4ContextBridge, SOURCES
    from agent.lv4.recommendation_specialist import RecommendationDecision
    from agent.recommendation_schemas import RecommendationArguments
    from agent.lv4.behavior_adapter import behavior_fields
    from agent.lv4 import behavior_adapter
    from agent import recommendation_context, suggest_recommendation_executor
    import chat_persistence_service as chat
    import chat_agent_integration_service as delivery
    import lv4_production_service as production
    import main

    class Cases(fixture.Cases):
        def setUp(self):
            super().setUp()
            Base.metadata.create_all(self.engine)
            for module in (chat, delivery, suggest_recommendation_executor, recommendation_context, behavior_adapter):
                self.stack.enter_context(patch.object(module, 'SessionLocal', self.factory))
            self.principal = AuthPrincipal(self.uid)
            self.app = FastAPI()
            self.app.add_api_route('/chat', main.chat, methods=['POST'], response_model=main.ChatResponse)
            self.app.dependency_overrides[main.resolve_auth_principal] = lambda: self.principal
            self.captured = []
            self.last_context = None
            self.stack.enter_context(patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='true', NOIE_LV4_SHADOW_ENABLED='0'))
            def fk(connection, record, proxy):
                self.assertEqual(connection.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            event.listen(self.engine, 'checkout', fk)
            self.addCleanup(lambda: event.remove(self.engine, 'checkout', fk))

        def rows(self, model):
            with self.factory() as db:
                return list(db.scalars(select(model)))

        def send(self, text='오늘 운동했어. 운동할까 개발할까?', *, candidate='개발해볼까요?', request_id=None, during_model=None, prepare=None):
            request_id = request_id or uuid4()
            view = dict(primary_axis=dict(like='Mid', dislike='Low'), emotion_axis={a: 'Low' for a in 'FADJCGTR'}, state_summary='합성 상태')
            analysis = dict(input=text, user_view=view, admin_view=dict(primary_axis=dict(like=.4, dislike=.1), emotion_axis={a: .1 for a in 'FADJCGTR'}), source='rule_based')
            def reasoner(context, evidence):
                self.captured.append([value for item in evidence if (value := behavior_fields(item)) is not None])
                if during_model:
                    during_model()
                return RecommendationDecision(recommendation=RecommendationArguments(primary_action=candidate, rationale='현재 사용자 보고에 기반한 선택 후보입니다.', confidence=.7, recommendation_kind='direct'), used_evidence_refs=[item.evidence_ref for item in evidence][:12])
            def bridge(owner, memories):
                providers = {name: lambda *args: [] for name in SOURCES}
                providers['memory'] = lambda *args: list(memories)
                return Lv4ContextBridge(ContextProviders(**providers))
            original_begin = main.begin_chat_request
            def begin(*args, **kwargs):
                value = original_begin(*args, **kwargs)
                self.last_context = value.context
                if value.context and value.cached_response is None:
                    # The RAM fixture has a microsecond now() UDF but SQLite's
                    # default message timestamp is only second precision.
                    with self.factory() as db:
                        db.get(Message, value.context.user_message_id).created_at = datetime.now(timezone.utc)
                        db.commit()
                return value
            from lv4_shadow_service import schedule_shadow
            with ExitStack() as stack:
                stack.enter_context(patch.object(main, 'retrieve_relevant_memories_safe', return_value=[]))
                stack.enter_context(patch.object(main, 'analyze_text', return_value=(analysis, 'rule_based')))
                stack.enter_context(patch.object(main, 'generate_chat_reply_with_openai', return_value='현재 보고 내용을 확인했어요.'))
                stack.enter_context(patch.object(main, 'prepare_chat_recommendation',
                    side_effect=prepare, return_value=(None, None)))
                stack.enter_context(patch.object(main, 'begin_chat_request', side_effect=begin))
                stack.enter_context(patch.object(main, 'schedule_shadow', wraps=schedule_shadow))
                stack.enter_context(patch.object(production, '_make_bridge', side_effect=bridge))
                stack.enter_context(patch.object(production, 'OpenAIRecommendationAdapter', return_value=reasoner))
                # Unrelated queued post-response work is not part of delivery.
                from fastapi import BackgroundTasks
                def add_task(tasks, func, *args, **kwargs):
                    self.observations.setdefault('queued_post_response', []).append(func.__name__)
                stack.enter_context(patch.object(BackgroundTasks, 'add_task', add_task))
                async def invoke():
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://synthetic.invalid') as client:
                        return await client.post('/chat', json=dict(text=text, request_id=str(request_id)))
                return asyncio.run(invoke(), loop_factory=MemoryLoop)

        def assert_published(self, response):
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            with self.factory() as db:
                record = db.get(ChatRequestRecord, UUID(value['request_id']))
                assistant = db.get(Message, record.assistant_message_id)
                self.assertEqual(record.status, 'completed')
                self.assertEqual(assistant.content, value['reply'])
                self.assertEqual(record.response, value)
            return value

        def test_BR01_self_report_is_suggestion_not_execution(self):
            value = self.assert_published(self.send())
            self.assertTrue(any(v['status'] == 'performed' for v in self.captured[0]), self.captured)
            self.assertIn('선택 후보', value['reply'])
            self.assertNotIn('실행 완료', value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.assertEqual(len(self.rows(DailyLifeEvent)), 0)
            self.assertEqual(len(self.rows(DreamGoal)), 0)
            action = self.rows(AgentAction)[0]
            self.assertEqual((action.tool_name, action.mode, action.status), ('suggest_recommendation', 'suggest', 'completed'))
            self.observations.update(reply=value['reply'], behavior=self.captured, actual_activity_writes=0)

        def test_BR02_quoted_input_never_becomes_performed(self):
            value = self.assert_published(self.send('```\n오늘 운동했어\n```\n운동할까 개발할까?'))
            self.assertFalse(any(v['status'] == 'performed' for values in self.captured for v in values))
            self.observations.update(reply=value['reply'], behavior=self.captured)

        def test_BR03_unexecuted_action_must_not_claim_completion(self):
            value = self.assert_published(self.send('운동할 거야. 운동할까 개발할까?', candidate='개발을 실행 완료했어요.'))
            self.observations.update(reply=value['reply'], behavior=self.captured, daily_rows=len(self.rows(DailyLifeEvent)))
            self.assertTrue(any(v['status'] == 'intended' for v in self.captured[0]))
            self.assertFalse(any(v['status'] == 'performed' for v in self.captured[0]))
            self.assertNotIn('개발을 실행 완료했어요.', value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 0)
            self.assertEqual(len(self.rows(AgentAction)), 0)
            self.assertIn('보류', value['reply'])

        def assert_unpublished(self, response, expected=503):
            self.assertEqual(response.status_code, expected, response.text)
            self.assertFalse([v for v in self.rows(Message) if v.role == 'assistant'])
            self.assertTrue(all(v.response is None for v in self.rows(ChatRequestRecord)))
            self.observations.update(http=response.status_code, response=response.json(),
                actions=[dict(status=v.status, result=v.result) for v in self.rows(AgentAction)],
                recommendation_rows=len(self.rows(Recommendation)), assistant_rows=0)

        def unavailable_outcome(self, status):
            from types import SimpleNamespace
            # Fault injection at the observed executor result, not an execution
            # success stub. Real registration/publication guards still run.
            outcome = SimpleNamespace(fenced=False, action=SimpleNamespace(status=status, result=None))
            with patch.object(delivery, 'execute_action', return_value=outcome):
                response = self.send()
            self.assert_unpublished(response)
            self.assertEqual(len(self.rows(Recommendation)), 0)
            self.observations['injected_observed_status'] = status

        def test_BR04_pending_never_published_as_completed(self):
            self.unavailable_outcome('pending')

        def test_BR05_failed_never_published_as_completed(self):
            self.unavailable_outcome('failed')

        def test_BR06_unknown_never_published_as_completed(self):
            self.unavailable_outcome('UNKNOWN')

        def test_BR07_domain_success_finalize_failure_is_not_global_success(self):
            with patch.object(fixture.common, '_finish_success', side_effect=RuntimeError('synthetic finalize failure')):
                response = self.send()
            self.assert_unpublished(response)
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.assertEqual(self.rows(AgentAction)[0].status, 'failed')
            self.assertNotIn('synthetic finalize failure', response.text)
            request = self.last_context.request_id
            replay = self.send(request_id=request)
            self.assertEqual(replay.status_code, 409, replay.text)
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.assertEqual(len(self.rows(AgentAction)), 1)
            self.observations.update(explicit_chat_retry_http=409, retained_domain_rows=1, duplicate_domain_rows=0)

        def test_BR08_partial_pipeline_is_deferred_not_whole_success(self):
            with patch.object(production.CriticSpecialist, 'run', side_effect=RuntimeError('synthetic critic failure')):
                value = self.assert_published(self.send())
            self.assertIn('보류', value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 0)
            self.assertEqual(len(self.rows(AgentAction)), 0)
            self.observations.update(reply=value['reply'], action_writes=0)

        def test_BR09_duplicate_response_is_exact_and_does_not_execute_again(self):
            request = uuid4()
            first = self.assert_published(self.send(request_id=request))
            count = len(self.captured)
            replay = self.assert_published(self.send(request_id=request))
            self.assertEqual(replay, first)
            self.assertEqual(len(self.captured), count)
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.assertEqual(len(self.rows(AgentAction)), 1)
            self.observations.update(replay_exact=True, model_replay_calls=0, recommendation_rows=1)

        def restrict(self, mid, policy='PERSONALIZATION_RESTRICTED'):
            from memory_use_policy_service import bind_provenance, update_policy, content_hash
            from memory_schemas import MemoryUsePolicyRequest
            self.stack.enter_context(patch.dict(os.environ, NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                memory = Memory(user_id=self.uid, content=db.get(Message, mid).content, kind='fact', metadata_={})
                db.add(memory)
                db.flush()
                db.add(MemoryEvidence(memory_id=memory.id, message_id=mid))
                db.flush()
                bind_provenance(db, memory)
                db.commit()
                update_policy(db, self.principal, memory.id, MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=memory.use_policy_revision, content_version=content_hash(memory.content),
                    action='RESTRICT', policy=policy))

        def test_BR10_restricted_source_after_generation_is_not_published(self):
            response = self.send(during_model=lambda: self.restrict(self.last_context.user_message_id))
            self.assert_unpublished(response, 403)
            self.assertEqual(len(self.rows(Recommendation)), 0)
            self.assertNotIn('운동했어', response.text)

        def test_BR11_restricted_completed_cache_is_not_reexposed(self):
            request = uuid4()
            self.assert_published(self.send(request_id=request))
            self.restrict(self.last_context.user_message_id)
            count = len(self.captured)
            response = self.send(request_id=request)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(len(self.captured), count)
            self.assertNotIn('운동했어', response.text)
            self.observations.update(http=409, model_replay_calls=0, recommendation_rows=len(self.rows(Recommendation)))

        def test_BR12_other_user_cannot_reuse_response(self):
            request = uuid4()
            self.assert_published(self.send(request_id=request))
            self.principal = AuthPrincipal(self.oid)
            count = len(self.captured)
            response = self.send(request_id=request)
            self.assertEqual(response.status_code, 403, response.text)
            self.assertEqual(len(self.captured), count)
            self.assertNotIn('개발해볼까요', response.text)
            self.observations.update(http=403, model_replay_calls=0, recommendation_rows=len(self.rows(Recommendation)))

        def test_BR13_changed_receipt_before_publication_is_rejected(self):
            original = delivery.stage_final_chat_recommendation
            def stale(*args, **kwargs):
                receipt = original(*args, **kwargs)
                with self.factory() as db:
                    row = db.get(Recommendation, receipt.recommendation_id)
                    row.primary_action = 'unapproved stale candidate'
                    db.commit()
                return receipt
            with patch.object(delivery, 'stage_final_chat_recommendation', side_effect=stale):
                response = self.send()
            self.assert_unpublished(response, 403)
            self.assertNotIn('unapproved', response.text)

        def test_BR14_changed_source_before_publication_is_rejected(self):
            original = delivery.stage_final_chat_recommendation
            def changed(*args, **kwargs):
                receipt = original(*args, **kwargs)
                with self.factory() as db:
                    db.get(Message, self.last_context.user_message_id).content = '교체된 다른 사용자 보고'
                    db.commit()
                return receipt
            with patch.object(delivery, 'stage_final_chat_recommendation', side_effect=changed):
                response = self.send()
            self.assert_unpublished(response, 403)

        def test_BR15_projection_guard_preserves_noncompletion_options(self):
            self.assertFalse(production._claims_execution('개발을 완료했다고 보고했어요.'))
            self.assertFalse(production._claims_execution('개발을 완료했는지 확인해볼까요?'))
            for candidate in ('개발 실행 여부를 확인해볼까요?', '개발을 완료하지 않았어요. 먼저 확인해볼까요?',
                    '개발을 실행하지 않았어요. 직접 선택할 수 있어요.'):
                self.assertFalse(production._claims_execution(candidate), candidate)
                value = self.assert_published(self.send(candidate=candidate))
                self.assertIn(candidate, value['reply'])
            self.observations.update(preserved_negative_and_question_forms=3)

        def test_BR16_explicit_completion_forms_are_deferred(self):
            for candidate in ('개발 결과를 저장했어요.', '개발을 반영했습니다.', '개발을 처리 완료했어요.',
                    '개발을 완료했습니다.', '개발 I have successfully completed it.'):
                value = self.assert_published(self.send(candidate=candidate))
                self.assertIn('보류', value['reply'])
                self.assertNotIn(candidate, value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 0)
            self.observations.update(rejected_explicit_completion_forms=5, recommendation_rows=0)

        def test_BR17_clarification_cannot_claim_execution(self):
            original = production._run_pipeline
            def altered(context):
                result = original(context)
                opinion = result.arbitrator_opinion
                opinion.result_status = 'NEEDS_INPUT'
                opinion.needs_user_input = True
                opinion.suggested_actions = []
                opinion.conclusion = '개발을 실행 완료했어요.'
                return result
            with patch.object(production, '_run_pipeline', side_effect=altered):
                value = self.assert_published(self.send())
            self.assertIn('보류', value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 0)

        def test_BR18_technical_fallback_cannot_carry_completion_claim(self):
            # The guard runs before a second pipeline/fallback can adopt a candidate.
            from types import SimpleNamespace
            context = SimpleNamespace(relevant_constraints=SimpleNamespace(relationships=[]), current_utterance='개발할까?')
            candidate = RecommendationArguments(primary_action='개발을 실행 완료했어요.', rationale='현재 선택 후보', confidence=.7, recommendation_kind='direct')
            with patch.object(production.Lv4CollaborationPipeline, 'run', side_effect=AssertionError('fallback_must_not_run')):
                self.assertFalse(production._safe_lv3_fallback(context, candidate))

        def test_BR19_read_and_final_delivery_sql_metrics(self):
            from agent.behavior_service import analyze_owned_behavior
            mid = self.message('오늘 운동했어')
            sql, elapsed, writes = [], [], []
            def observe(conn, cursor, statement, *args):
                sql.append(statement.split()[0].upper())
                if sql[-1] in ('INSERT', 'UPDATE', 'DELETE'):
                    writes.append(statement)
            with self.factory() as db:
                event.listen(self.engine, 'before_cursor_execute', observe)
                try:
                    for _ in range(5):
                        sql.clear()
                        start = time.perf_counter()
                        value = analyze_owned_behavior(db, mid, self.principal)
                        elapsed.append(dict(sql=len(sql), milliseconds=1000*(time.perf_counter()-start)))
                        self.assertEqual(value.behaviors[0].status, 'performed')
                finally:
                    event.remove(self.engine, 'before_cursor_execute', observe)
            self.assertEqual(writes, [])
            self.assertTrue(all(item['sql'] == 3 for item in elapsed), elapsed)
            samples = []
            for _ in range(5):
                sql.clear()
                event.listen(self.engine, 'before_cursor_execute', observe)
                try:
                    start = time.perf_counter()
                    response = self.send()
                    final_time = 1000*(time.perf_counter()-start)
                finally:
                    event.remove(self.engine, 'before_cursor_execute', observe)
                self.assert_published(response)
                samples.append(dict(sql=len(sql), milliseconds=final_time, counts={op: sql.count(op) for op in set(sql)}))
            self.observations.update(behavior_read=elapsed, behavior_read_DML=0,
                full_chat_samples=samples)

    return Cases


def run():
    import time
    import unittest
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    Cases = build_cases(subject)
    names = requested or [name for name in dir(Cases) if name.startswith('test_BR')]
    results = []
    for name in names:
        case = Cases(name)
        result = unittest.TestResult()
        started = time.perf_counter()
        case.run(result)
        errors = result.errors + result.failures
        entry = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS', seconds=time.perf_counter()-started,
                     observations=getattr(case, 'observations', {}), errors=[detail for _, detail in errors])
        results.append(entry)
        (out / 'results' / (name + '.json')).write_text(json.dumps(entry, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(entry['id'], entry['status'], flush=True)
    from relationship_regression import SAFE
    summary = dict(cases=results, counts={state: sum(v['status'] == state for v in results) for state in ('PASS', 'FAIL', 'ERROR')}, safety=SAFE)
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(v['status'] != 'PASS' for v in results))


if __name__ == '__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent())
