"""State/Receipt authority at actual chat delivery and existing approved actions."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from behavior_reply_safety_tests import build_cases, parent


def run():
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    BaseCases = build_cases(subject)
    import time
    import hashlib
    import unittest
    import asyncio
    import httpx
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import select
    from models import AgentAction, Recommendation
    from sqlalchemy.orm.attributes import flag_modified
    from sqlalchemy import event
    from sensitive_consent_tests import MemoryLoop

    class ChatCases(BaseCases):
        def test_AR01_valid_completed_receipt_replay(self):
            self.test_BR09_duplicate_response_is_exact_and_does_not_execute_again()

        def test_AR02_failed_action_cannot_back_completed_reply(self):
            self.changed_cached_receipt('status')

        def changed_cached_receipt(self, kind):
            request = uuid4()
            self.assert_published(self.send(request_id=request))
            with self.factory() as db:
                action = db.scalar(select(AgentAction))
                row = db.scalar(select(Recommendation))
                if kind == 'status': action.status = 'failed'
                elif kind == 'owner': action.user_id = self.oid
                elif kind == 'target': row.message_id = self.mid
                elif kind == 'approval': action.action_id = uuid4()
                elif kind == 'result':
                    action.result = {**action.result, 'data': {**action.result['data'], 'recommendation_id': str(uuid4())}}
                    flag_modified(action, 'result')
                elif kind == 'payload': row.primary_action = 'Different current candidate'
                elif kind == 'missing': db.delete(row)
                else: raise AssertionError('Unknown mutation')
                db.commit()
            observed = len(self.captured)
            response = self.send(request_id=request)
            self.observations.update(http=response.status_code, reply=response.json(), model_replay_calls=len(self.captured)-observed,
                action_status=self.rows(AgentAction)[0].status, mutation=kind)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(len(self.captured), observed)

        def test_AR03_other_owner_receipt_rejected(self): self.changed_cached_receipt('owner')
        def test_AR04_other_target_receipt_rejected(self): self.changed_cached_receipt('target')
        def test_AR05_other_action_identifier_rejected(self): self.changed_cached_receipt('approval')
        def test_AR06_result_points_to_other_effect_rejected(self): self.changed_cached_receipt('result')
        def test_AR07_changed_current_candidate_rejected(self): self.changed_cached_receipt('payload')
        def test_AR08_missing_bound_receipt_rejected(self): self.changed_cached_receipt('missing')

        def test_AR09_plain_report_without_receipt_still_replays(self):
            request = uuid4()
            first = self.assert_published(self.send('오늘 운동했어.', request_id=request))
            self.assertEqual(self.rows(Recommendation), [])
            self.assertEqual(self.assert_published(self.send('오늘 운동했어.', request_id=request)), first)

        def test_AR10_cache_validation_is_readonly(self):
            request = uuid4()
            self.assert_published(self.send(request_id=request))
            writes = []
            def trap(conn, cursor, sql, *args):
                if sql.split()[0].upper() in ('INSERT', 'UPDATE', 'DELETE'):
                    writes.append(sql)
                    raise AssertionError('REPLAY_DML')
            import chat_persistence_service as persistence
            row = self.rows(__import__('models').ChatRequestRecord)[0]
            event.listen(self.engine, 'before_cursor_execute', trap)
            try:
                start = persistence._wait_for_existing_request(request, row.request_hash, authenticated_user_id=self.uid)
                self.assertIsNotNone(start.cached_response)
            finally:
                event.remove(self.engine, 'before_cursor_execute', trap)
            self.assertEqual(writes, [])
            self.observations.update(cache_read_DML=0)

        def test_AR11_read_and_replay_cost(self):
            self.test_BR19_read_and_final_delivery_sql_metrics()
            request = uuid4()
            self.assert_published(self.send(request_id=request))
            samples = []
            for _ in range(5):
                sql = []
                def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
                event.listen(self.engine, 'before_cursor_execute', observe)
                try:
                    start = time.perf_counter()
                    response = self.send(request_id=request)
                    duration = 1000*(time.perf_counter()-start)
                finally:
                    event.remove(self.engine, 'before_cursor_execute', observe)
                self.assert_published(response)
                samples.append(dict(sql=len(sql), milliseconds=duration, counts={op:sql.count(op) for op in set(sql)}))
            self.observations['duplicate_asgi_samples'] = samples

    sys.path.insert(0, str(subject/'backend/evals/c_goal_progress'))
    import card_tests as card_fixture
    from agent import goal_progress_card_service as card, goal_progress_card_router as card_api
    from agent import goal_progress_service as progress, executor_service as executor
    from agent.executor_registry import get_executor, register_executor
    from auth_ownership import require_core_principal
    from auth_context import AuthPrincipal
    from fastapi import FastAPI

    class ActionCases(card_fixture.Cases):
        def setUp(self):
            super().setUp()
            self.app = FastAPI()
            self.app.include_router(card_api.router)
            self.app.dependency_overrides[require_core_principal] = lambda: self.principal

        def call(self, method, suffix, body=None):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://synthetic.invalid') as client:
                    return await client.request(method, '/agent/goal-progress'+suffix, json=body)
            return asyncio.run(invoke(), loop_factory=MemoryLoop)

        def prepared_api(self):
            p = self.card_preview()
            response = self.call('POST', '/cards', p.model_dump(mode='json'))
            self.assertEqual(response.status_code, 200, response.text)
            return p, response.json()

        def execute_api(self, p, r):
            response = self.call('POST', f'/cards/{p.request_id}/confirm-execute',
                dict(card_digest=p.card_digest, confirmation_digest=r['confirmation_digest']))
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.observe(value)
            return value

        def observe(self, value):
            current = value.get('current') or {}
            self.observations.update(state=value['state'], domain_committed=value.get('progress_domain_committed'),
                total=current.get('reported_total'), link_status=value.get('link_status'),
                historical=value.get('receipt_is_historical'), steps=value.get('steps'), event_ids=value.get('event_ids'))
            self.assertTrue(all('result' not in item and 'error' not in item for item in value.get('steps', [])))

        def test_AE01_approved_effect_completed_and_duplicate_is_not_reapplied(self):
            p, r = self.prepared_api()
            self.assertEqual(r['state'], 'NOT_EXECUTED')
            done = self.execute_api(p, r)
            self.assertEqual((done['state'], done['current']['reported_total']), ('COMPLETED', '20.000'))
            replay = self.call('POST', f'/cards/{p.request_id}/retry', dict(card_digest=p.card_digest))
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()['event_ids'], done['event_ids'])
            self.assertEqual(replay.json()['link_id'], done['link_id'])
            self.assertEqual(replay.json()['current']['reported_total'], '20.000')

        def test_AE02_pending_cannot_execute_without_explicit_approval(self):
            p, r = self.prepared_api()
            response = self.call('POST', f'/cards/{p.request_id}/retry', dict(card_digest=p.card_digest))
            self.assertEqual(response.status_code, 409, response.text)
            current = self.call('GET', f'/cards/{p.request_id}').json()
            self.observe(current)
            self.assertEqual(current['state'], 'NOT_EXECUTED')
            self.assertFalse(current['progress_domain_committed'])

        def failure(self, tool):
            p, r = self.prepared_api()
            original = get_executor(tool)
            def fail(context): raise RuntimeError('synthetic authorized execution failure')
            register_executor(tool, fail)
            try: value = self.execute_api(p, r)
            finally: register_executor(tool, original)
            self.assertNotEqual(value['state'], 'COMPLETED')
            self.assertEqual(value['current']['reported_total'], '0.000')
            return value

        def test_AE03_confirmed_failure_is_not_completed(self):
            self.assertEqual(self.failure('link_goal_daily')['state'], 'LINK_FAILED_PROGRESS_NOT_RUN')

        def test_AE04_partial_effect_is_not_whole_success(self):
            self.assertEqual(self.failure(progress.TOOL)['state'], 'LINKED_NOT_APPLIED')

        def finalize_failure(self, tool):
            p, r = self.prepared_api()
            original = executor._finish_success
            def fail(lease, result):
                if lease.tool_name == tool: raise RuntimeError('synthetic finalize failure')
                return original(lease, result)
            with patch.object(executor, '_finish_success', side_effect=fail): done = self.execute_api(p, r)
            replay = self.call('POST', f'/cards/{p.request_id}/retry', dict(card_digest=p.card_digest))
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()['state'], 'COMPLETED')
            self.assertEqual(replay.json()['link_id'], done['link_id'])
            if done['event_ids']: self.assertEqual(replay.json()['event_ids'], done['event_ids'])
            self.observations['after_explicit_retry'] = replay.json()['state']
            return done

        def test_AE05_link_domain_commit_finalize_incomplete(self):
            self.assertEqual(self.finalize_failure('link_goal_daily')['state'], 'LINK_COMMITTED_FINALIZE_FAILED')

        def test_AE06_progress_domain_commit_finalize_incomplete(self):
            value = self.finalize_failure(progress.TOOL)
            self.assertEqual((value['state'], value['current']['reported_total']), ('APPLIED_FINALIZE_PENDING', '20.000'))

        def test_AE07_observation_unknown_is_not_rollback_or_success(self):
            p, r = self.confirmed()
            with patch.object(card, 'get_card', side_effect=progress.GoalProgressError('history_integrity_invalid')):
                response = self.call('POST', f'/cards/{p.request_id}/retry', dict(card_digest=p.card_digest))
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.observe(value)
            self.assertEqual(value['state'], 'UNKNOWN')
            self.assertIsNone(value['progress_domain_committed'])
            self.assertEqual(self.view()['reported_total'], '20.000')

        def test_AE08_old_receipt_does_not_restore_retracted_effect(self):
            self.test_old_card_after_retract_unlink_and_new_link_never_restores()
            with self.factory() as db:
                request = next(row.metadata_[card.KEY]['review']['request_id'] for row in db.scalars(select(AgentAction))
                    if card.KEY in row.metadata_)
            response = self.call('GET', f'/cards/{request}')
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.assertTrue(value['receipt_is_historical'])
            self.assertEqual(value['state'], 'HISTORICAL_COMPLETION')
            self.assertEqual(value['current']['reported_total'], '0.000')
            self.observe(value)
            self.observations['restored'] = False

        def test_AE09_other_confirmation_or_owner_cannot_execute(self):
            p, r = self.prepared_api()
            response = self.call('POST', f'/cards/{p.request_id}/confirm-execute',
                dict(card_digest=p.card_digest, confirmation_digest='0'*64))
            self.assertEqual(response.status_code, 409, response.text)
            self.principal = AuthPrincipal(self.oid)
            response = self.call('POST', f'/cards/{p.request_id}/confirm-execute',
                dict(card_digest=p.card_digest, confirmation_digest=r['confirmation_digest']))
            self.assertEqual(response.status_code, 404, response.text)
            self.observations.update(wrong_confirmation=409, other_owner=404, domain_writes=0)

        def test_AE10_restricted_source_is_redacted_in_public_result(self):
            from memory_use_policy_service import MemoryUseDenied
            p, r = self.prepared_api()
            self.execute_api(p, r)
            with patch.object(progress, 'source_view', side_effect=MemoryUseDenied('synthetic restriction')):
                response = self.call('GET', f'/cards/{p.request_id}')
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.assertTrue(value['review_redacted'])
            self.assertIsNone(value['review']['progress'])
            self.assertEqual(value['current']['status'], 'evaluation_blocked')
            self.assertIsNone(value['current']['reported_total'])
            self.assertEqual(value['event_ids'], [])
            self.observe(value)
            self.observations.update(review_redacted=True, source_policy_boundary='injected denial, real projection')

        def test_AE11_replaced_confirmation_id_rejects_old_approval(self):
            p, r = self.prepared_api()
            with self.factory() as db:
                action = db.scalar(select(AgentAction).where(AgentAction.action_id == p.link_action_id))
                action.confirmation_id = uuid4()
                db.commit()
            response = self.call('POST', f'/cards/{p.request_id}/confirm-execute',
                dict(card_digest=p.card_digest, confirmation_digest=r['confirmation_digest']))
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(self.view()['reported_total'], '0.000')
            self.observations.update(http=409, replaced_confirmation_id=True, applied_total='0.000')

    available = {name: cls for cls, prefix in ((ChatCases, 'test_AR'), (ActionCases, 'test_AE'))
        for name in dir(cls) if name.startswith(prefix)}
    selected = requested or sorted(available)
    cases = []
    for name in selected:
        case = available[name](name)
        result = unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        item = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            observations=getattr(case, 'observations', {}), errors=[v for _, v in result.errors+result.failures],
            seconds=time.perf_counter()-start)
        cases.append(item)
        (out/'results'/f'{name}.json').write_text(json.dumps(item, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(name, item['status'], flush=True)
    from relationship_regression import SAFE
    import chat_persistence_service
    from agent import recommendation_service, behavior_service
    product = [dict(path=module.__file__, sha256=hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest())
        for module in (chat_persistence_service, recommendation_service, behavior_service)]
    value = dict(subject_root=str(subject), product_sources=product, cases=cases,
        counts={state:sum(v['status']==state for v in cases) for state in ('PASS','FAIL','ERROR')}, safety=SAFE)
    (out/'summary.json').write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(c['status']!='PASS' for c in cases))


if __name__ == '__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent(entrypoint=__file__))
