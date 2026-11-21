"""Quoted examples must not become self-reports. Guarded RAM/ASGI only."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def parent():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--before', action='store_true')
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    (root / 'results').mkdir()
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1',
               PYTHONDONTWRITEBYTECODE='1', NOIE_C_TEST_OUTPUT=str(root))
    command = [sys.executable, '-I', '-u', '-B', __file__, '--child', str(root)]
    if args.before:
        command.append('--before')
    with (root / 'stdout.txt').open('x') as out, (root / 'stderr.txt').open('x') as err:
        child = subprocess.Popen(command, env=env, stdout=out, stderr=err)
        timeout = False
        try:
            code = child.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timeout = True
            child.kill()
            code = child.wait(timeout=10)
    (root / 'process.json').write_text(json.dumps(dict(exit=code, timeout=timeout,
        child_exited=child.poll() is not None, automatic_retries=0)), 'ascii')
    print(json.dumps(dict(exit=code, timeout=timeout, output=str(root))))
    return code or int(timeout)


def child():
    root = Path(sys.argv[2])
    before = '--before' in sys.argv
    sys.argv = [__file__, 'behavior-quote']
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parent / 'b_reuse'), str(here.parents[1])]
    import card_tests as fixture
    import asyncio
    import hashlib
    import time
    import unittest
    from datetime import datetime, timezone
    from unittest.mock import patch
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import event, inspect
    from sqlalchemy.exc import OperationalError
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from database import Base, get_db
    from models import Message
    from agent import behavior_router, behavior_service
    from agent.lv4 import behavior_adapter
    from agent.lv4.state_context import StateContext
    from agent.lv4.state_specialist import StateSpecialist
    from c_daily_life.sensitive_consent_tests import MemoryLoop

    examples = {
        'backtick': '예시 문장:\n```text\n운동했어\n```\n운동할까 개발할까?',
        'tilde': '예시 문장:\n~~~text\n운동했어\n~~~\n운동할까 개발할까?',
        'blockquote': '> 친구의 예시 문장\n운동했어\n\n운동할까 개발할까?',
    }

    class Cases(fixture.Cases):
        def setUp(self):
            super().setUp()
            self.app = FastAPI()
            self.app.include_router(behavior_router.router)
            self.app.dependency_overrides[require_core_principal] = lambda: self.principal
            def db():
                with self.factory() as session:
                    yield session
            self.app.dependency_overrides[get_db] = db

        def get(self, mid):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://synthetic.invalid') as client:
                    return await client.get(f'/messages/{mid}/behavior')
            return asyncio.run(invoke(), loop_factory=MemoryLoop)

        def all_data(self):
            with self.factory() as db:
                data = {name: [dict(r) for r in db.execute(Base.metadata.tables[name].select()).mappings()]
                        for name in sorted(inspect(self.engine).get_table_names())}
            return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()

        def analyze(self, mid):
            with self.factory() as db:
                return behavior_service.analyze_owned_behavior(db, mid, self.principal)

        def abstains(self, kind):
            mid = self.message(examples[kind])
            response = self.get(mid)
            self.assertEqual(response.status_code, 200)
            value = response.json()
            self.observations.update(HTTP=response.status_code, observed_statuses=[v['status'] for v in value['behaviors']])
            self.assertEqual(value['behaviors'], [])
            self.assertEqual(value['reason'], 'no_explicit_behavior')

        def test_B01_fenced_backtick_API(self):
            self.abstains('backtick')

        def test_B02_fenced_tilde_API(self):
            self.abstains('tilde')

        def test_B03_blockquote_lazy_line_API(self):
            self.abstains('blockquote')

        def test_B04_recommendation_adapter_and_state(self):
            text = examples['backtick']
            mid = self.message(text)
            with patch.object(behavior_adapter, 'SessionLocal', self.factory):
                result = behavior_adapter.read_behavior(user_id=self.uid, message_id=mid, current_utterance=text)
            self.observations['adapter_statuses'] = [v.status for v in result]
            self.assertEqual(result, [])
            opinion = StateSpecialist().run(StateContext(as_of=datetime(2026, 11, 21, tzinfo=timezone.utc), behaviors=result))
            self.assertFalse(any((v.evidence_ref or '').startswith('behavior_') for v in opinion.evidence))

        def test_B05_repeat_current_source_and_owner(self):
            mid = self.message('오늘 운동했어')
            self.assertEqual(self.get(mid).json()['behaviors'][0]['status'], 'performed')
            with self.factory() as db:
                db.get(Message, mid).content = examples['tilde']
                db.commit()
            before = self.all_data()
            for _ in range(2):
                self.assertEqual(self.get(mid).json()['behaviors'], [])
            self.assertEqual(before, self.all_data())
            self.principal = AuthPrincipal(self.oid)
            self.assertEqual(self.get(mid).status_code, 404)
            self.principal = None
            self.assertEqual(self.get(mid).status_code, 401)

        def test_B06_no_domain_writes_or_automatic_action(self):
            mid = self.message(examples['blockquote'])
            before = self.all_data()
            dml = []
            def trap(conn, cursor, statement, parameters, context, many):
                if statement.lstrip().split()[0].upper() in ('INSERT', 'UPDATE', 'DELETE'):
                    dml.append(statement.split()[0])
                    raise AssertionError('BEHAVIOR_READ_DML')
            event.listen(self.engine, 'before_cursor_execute', trap)
            try:
                for _ in range(2):
                    self.assertEqual(self.get(mid).status_code, 200)
                with patch.object(behavior_adapter, 'SessionLocal', self.factory):
                    behavior_adapter.read_behavior(user_id=self.uid, message_id=mid, current_utterance=examples['blockquote'])
            finally:
                event.remove(self.engine, 'before_cursor_execute', trap)
            self.assertEqual(dml, [])
            self.assertEqual(before, self.all_data())
            self.assertEqual(self.view()['reported_total'], '0.000')
            self.observations.update(DML=0, all_tables_unchanged=True, GoalProgress='0.000')

        def test_B07_same_fixture_SQL_and_latency(self):
            texts = dict(normal='오늘 운동했어', quoted=examples['backtick'])
            metrics = {}
            for kind, text in texts.items():
                mid = self.message(text)
                calls = dict(service=lambda: self.analyze(mid), ASGI=lambda: self.get(mid))
                for path, call in calls.items():
                    call()
                    counts, timings = [], []
                    for _ in range(7):
                        count = []
                        def sql(*args):
                            count.append(1)
                        event.listen(self.engine, 'before_cursor_execute', sql)
                        start = time.perf_counter_ns()
                        try:
                            value = call()
                        finally:
                            timings.append((time.perf_counter_ns() - start) / 1000000)
                            event.remove(self.engine, 'before_cursor_execute', sql)
                        counts.append(len(count))
                    metrics[kind + '_' + path] = dict(SQL_counts=counts, elapsed_ms=timings)
                    if kind == 'normal':
                        self.assertEqual(value.json()['behaviors'][0]['status'] if path == 'ASGI' else value.behaviors[0].status, 'performed')
            (root / 'results/performance.json').write_text(json.dumps(metrics, indent=2), 'ascii')
            self.observations['performance'] = metrics

        def test_B08_database_failure_and_explicit_retry(self):
            mid = self.message('오늘 운동했어')
            before = self.all_data()
            with patch.object(behavior_service, 'source_view', side_effect=OperationalError('synthetic', None, RuntimeError('PRIVATE_SENTINEL'))):
                response = self.get(mid)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('PRIVATE_SENTINEL', response.text)
            self.assertEqual(self.get(mid).json()['behaviors'][0]['status'], 'performed')
            self.assertEqual(before, self.all_data())

    selected = ['test_B01_fenced_backtick_API', 'test_B02_fenced_tilde_API', 'test_B03_blockquote_lazy_line_API',
                'test_B04_recommendation_adapter_and_state', 'test_B07_same_fixture_SQL_and_latency'] if before else sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    tests = {n: Cases(n) for n in selected}
    if not before:
        from evals.run_behavior_tests import BehaviorTests
        for name in ('test_polite_and_negative_forms', 'test_third_party_quote_condition_and_completion_question_abstain',
                     'test_registry_common_run', 'test_current_utterance_not_old_evidence', 'test_bounded_evidence_not_truncated',
                     'test_bounded_observations', 'test_privacy_restricted_and_no_debug_logs'):
            tests['regression.' + name] = BehaviorTests(name)
    result = unittest.TestResult()
    unittest.TestSuite(tests.values()).run(result)
    failed = {t.id() for t, _ in result.failures}
    errors = {t.id() for t, _ in result.errors}
    rows = [dict(case_id=name, status='FAIL' if case.id() in failed else 'ERROR' if case.id() in errors else 'PASS',
                 observations=getattr(case, 'observations', {})) for name, case in tests.items()]
    data = dict(cases=rows, counts={s: sum(r['status'] == s for r in rows) for s in ('PASS', 'FAIL', 'ERROR')},
                failures=[dict(case=t._testMethodName, trace=trace) for t, trace in result.failures + result.errors],
                safety=__import__('relationship_regression').SAFE, actual_HTTP_servers=0, browsers=0, PostgreSQL='NOT_RUN')
    (root / 'results/RESULT.json').write_text(json.dumps(data, indent=2), 'ascii')
    print(json.dumps(data['counts']))
    return int(not result.wasSuccessful())


if __name__ == '__main__':
    raise SystemExit(child() if '--child' in sys.argv else parent())
