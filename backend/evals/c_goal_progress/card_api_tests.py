"""Actual FastAPI/GP24 boundary on the existing FK-on synthetic RAM fixture."""
import contextlib
import asyncio
import io
import json
import selectors
import time
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_tests as original
from sqlalchemy import event, select
from fastapi import HTTPException
from fastapi.testclient import TestClient
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal
from models import AgentAction, DailyLifeEvent, Message
from agent import goal_progress_card_router as api
from agent import goal_progress_card_service as card, goal_progress_service as service
from agent import goal_progress_executor as executor, executor_service as common
from agent.executor_registry import get_executor, register_executor

BASE = '/agent/goal-progress'


class MemorySelector(selectors.BaseSelector):
    """ASGI 스레드 알림만 사용. OS descriptor/네트워크 등록은 허용하지 않습니다."""
    def register(self, *args, **kwargs): raise AssertionError('ASGI_DESCRIPTOR_FORBIDDEN')
    def unregister(self, *args, **kwargs): raise AssertionError('ASGI_DESCRIPTOR_FORBIDDEN')
    def get_map(self): return {}
    def select(self, timeout=None):
        time.sleep(min(.001, timeout) if timeout is not None else .001)
        return []


class MemoryLoop(asyncio.SelectorEventLoop):
    def __init__(self): super().__init__(MemorySelector())
    def _make_self_pipe(self): pass
    def _close_self_pipe(self): pass
    def _write_to_self(self): pass


class Cases(original.Cases):
    def setUp(self):
        super().setUp()
        self.app.include_router(api.router)
        self.client.close()
        self.client = TestClient(self.app, backend_options={'loop_factory': MemoryLoop})

    def post(self, suffix, data, expected=200):
        response = self.client.post(BASE + suffix, json=data)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def draft(self, value='20.001', **kw):
        return dict(request_id=str(uuid4()), goal_id=str(self.gid), daily_id=str(self.did), effects=[dict(kind='apply',
            daily_life_event_id=str(self.did), performed_on='2026-11-01', quantity_after=value, unit='page',
            user_reported_performed=True)], **kw)

    def prepared_api(self, draft=None):
        preview = self.post('/preview', draft or self.draft())
        result = self.post('/cards', preview['review'])
        return preview, result

    def send_confirmation(self, p, r):
        review = p['review']
        return self.post('/cards/' + review['request_id'] + '/confirm-execute',
            dict(card_digest=review['card_digest'], confirmation_digest=r['confirmation_digest']))

    def retry_api(self, p):
        return self.post('/cards/' + p['review']['request_id'] + '/retry', dict(card_digest=p['review']['card_digest']))

    def test_API_auth_required_even_with_dev_off(self):
        self.app.dependency_overrides[require_core_principal] = lambda: None
        self.post('/preview', self.draft(), 401)
        self.assertEqual(self.client.get(BASE + '/targets').status_code, 401)

    def test_API_registered_in_real_agent_router(self):
        from agent.router import router
        paths = [r.path for r in router.routes]
        for suffix in ('/preview', '/cards', '/cards/{request_id}/confirm-execute', '/cards/{request_id}/retry'):
            self.assertEqual(paths.count(BASE + suffix), 1)

    def test_API_invalid_unit_period_and_performance_report(self):
        for change in ({'unit': 'minute'}, {'performed_on': '2027-01-01'}, {'user_reported_performed': False}):
            draft = self.draft(); draft['effects'][0].update(change)
            self.post('/preview', draft, 409)
        self.assertEqual(self.view()['reported_total'], '0.000')

    def test_API_unverified_auth_rejected(self):
        def deny(): raise HTTPException(401, 'synthetic authentication failure')
        self.app.dependency_overrides[require_core_principal] = deny
        self.post('/preview', self.draft(), 401)

    def test_API_principal_not_body_authority(self):
        self.post('/preview', {**self.draft(), 'user_id': str(self.uid), 'approved': True}, 422)
        self.app.dependency_overrides[require_core_principal] = lambda: AuthPrincipal(self.oid)
        response = self.client.post(BASE + '/preview', json=self.draft())
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Keep learning', response.text)

    def test_API_get_preview_targets_have_no_DML(self):
        before = self.fingerprint(); writes = []
        def trap(conn, cursor, statement, params, context, many):
            if statement.lstrip().split()[0].upper() in ('INSERT', 'UPDATE', 'DELETE'):
                writes.append(statement); raise AssertionError('READ_DML')
        event.listen(self.engine, 'before_cursor_execute', trap)
        try:
            choices = self.client.get(BASE + '/targets'); self.assertEqual(choices.status_code, 200)
            self.assertIn(str(self.gid), [r['id'] for r in choices.json()['goals']])
            self.assertEqual(self.client.get(BASE + '/goals/' + str(self.gid)).status_code, 200)
            self.post('/preview', self.draft())
        finally: event.remove(self.engine, 'before_cursor_execute', trap)
        self.assertEqual(writes, []); self.assertEqual(self.fingerprint(), before)

    def test_API_pending_prepare_is_not_approval_or_effect(self):
        old = self.link_count(); p, r = self.prepared_api()
        self.assertTrue(all(row['status'] == 'pending_confirmation' for row in r['steps']))
        self.assertEqual(self.link_count(), old); self.assertEqual(self.view()['reported_total'], '0.000')
        self.post('/cards/' + p['review']['request_id'] + '/retry', {'card_digest': p['review']['card_digest']}, 409)

    def test_API_new_link_one_explicit_confirmation_exact_decimal(self):
        p, r = self.prepared_api(); done = self.send_confirmation(p, r)
        self.assertEqual((done['state'], done['current']['reported_total']), ('COMPLETED', '20.001'))
        self.assertEqual(p['definition']['target_quantity'], '100.000')
        self.assertEqual(p['review']['progress']['records'][0]['after_quantity'], '20.001')
        self.assertTrue(all('result' not in s and 'error' not in s for s in done['steps']))
        self.assertFalse(done['current']['independently_verified'])

    def test_API_existing_pair_no_extra_link(self):
        self.linked(self.gid, self.did); old = self.link_count()
        p, r = self.prepared_api(); self.assertIsNone(p['review']['link_action_id'])
        self.send_confirmation(p, r); self.assertEqual(self.link_count(), old)

    def test_API_initial_definition_and_minimum_quantity(self):
        self.gid, self.did, _, _ = self.c_pair()
        draft = self.draft('0.001')
        draft['definition'] = original.original.DEFINITION
        draft['effects'].insert(0, dict(kind='configure'))
        p, r = self.prepared_api(draft); result = self.send_confirmation(p, r)
        self.assertEqual(result['current']['reported_total'], '0.001')
        self.assertEqual(result['current']['reported_state'], 'unreported')

    def test_API_duplicate_confirmation_and_retry_no_extra_effect(self):
        p, r = self.prepared_api(); done = self.send_confirmation(p, r)
        count = self.link_count(); before = self.view()
        self.assertEqual(self.send_confirmation(p, r)['current'], done['current'])
        self.retry_api(p); self.assertEqual(self.view(), before); self.assertEqual(self.link_count(), count)

    def test_API_same_request_changed_quantity_rejected(self):
        p, r = self.prepared_api(); other = self.draft('21')
        other['request_id'] = p['review']['request_id']
        q = self.post('/preview', other)
        self.post('/cards', q['review'], 409)
        self.assertEqual(self.view()['reported_total'], '0.000')

    def test_API_tampered_preview_and_mixed_confirmation_rejected(self):
        p, r = self.prepared_api(); changed = json.loads(json.dumps(p['review']))
        changed['progress']['arguments']['effects'][0]['quantity_after'] = '90.000'
        self.post('/cards', changed, 409)
        self.post('/cards/' + p['review']['request_id'] + '/confirm-execute',
            dict(card_digest=p['review']['card_digest'], confirmation_digest='0'*64), 409)
        self.assertEqual(self.view()['reported_total'], '0.000')

    def test_API_source_changed_before_confirmation_refused(self):
        p, r = self.prepared_api(); old = self.link_count()
        with self.factory() as db:
            row = db.get(DailyLifeEvent, self.did); db.get(Message, row.message_id).content = 'Changed synthetic source'; db.commit()
        self.post('/cards/' + p['review']['request_id'] + '/confirm-execute',
            dict(card_digest=p['review']['card_digest'], confirmation_digest=r['confirmation_digest']), 409)
        self.assertEqual(self.link_count(), old)

    def test_API_cancel_keeps_originals_and_no_effect(self):
        p, r = self.prepared_api(); old = self.domain_rows()
        cancelled = self.post('/cards/' + p['review']['request_id'] + '/cancel', {'card_digest': p['review']['card_digest']})
        self.assertEqual(cancelled['state'], 'CANCELLED'); self.assertEqual(self.domain_rows(), old)
        self.post('/cards/' + p['review']['request_id'] + '/retry', {'card_digest': p['review']['card_digest']}, 409)

    def test_API_progress_failure_keeps_link_then_explicit_retry(self):
        p, r = self.prepared_api(); previous = get_executor(service.TOOL)
        def fail(context):
            def inject(): raise RuntimeError('synthetic progress rollback')
            return executor.execute_goal_progress(context, before_commit=inject)
        register_executor(service.TOOL, fail)
        try: done = self.send_confirmation(p, r)
        finally: register_executor(service.TOOL, previous)
        self.assertEqual((done['state'], done['link_status'], done['current']['reported_total']), ('LINKED_NOT_APPLIED', 'active', '0.000'))
        self.assertEqual(self.retry_api(p)['current']['reported_total'], '20.001')

    def test_API_finalize_failure_does_not_double_apply(self):
        p, r = self.prepared_api(); finish = common._finish_success
        def fail(lease, result):
            if lease.tool_name == service.TOOL: raise RuntimeError('synthetic finalize failure')
            return finish(lease, result)
        with patch.object(common, '_finish_success', side_effect=fail): done = self.send_confirmation(p, r)
        self.observations.update(observed_state=done['state'], reported_total=done['current']['reported_total'])
        self.assertEqual((done['state'], done['current']['reported_total']), ('APPLIED_FINALIZE_PENDING', '20.001'))
        self.assertEqual(self.retry_api(p)['current']['reported_total'], '20.001')

    def test_API_post_execute_observation_unknown_keeps_real_effect(self):
        p, r = self.prepared_api(); observe = card.get_card
        def read(*args):
            if self.view()['reported_total'] == '20.001': raise service.GoalProgressError('synthetic observation failure')
            return observe(*args)
        with patch.object(card, 'get_card', side_effect=read): done = self.send_confirmation(p, r)
        self.assertEqual(done['state'], 'UNKNOWN'); self.assertIsNone(done['current'])
        self.assertEqual(self.view()['reported_total'], '20.001')

    def test_API_restricted_get_never_returns_old_display(self):
        from memory_use_policy_service import MemoryUseDenied
        p, r = self.prepared_api(); self.send_confirmation(p, r)
        with patch.object(service, 'source_view', side_effect=MemoryUseDenied('synthetic restriction')):
            response = self.client.get(BASE + '/cards/' + p['review']['request_id'])
        self.assertEqual(response.status_code, 200); data = response.json()
        self.assertTrue(data['review_redacted']); self.assertIsNone(data['review']['progress'])
        self.assertIsNone(data['current']['reported_total']); self.assertNotIn('Keep learning', response.text)

    def test_API_foreign_get_and_internal_generic_actions_blocked(self):
        p, r = self.prepared_api()
        for confirmation in r['confirmations']:
            aid = confirmation['action_id']
            self.assertEqual(self.client.get('/agent/actions/' + aid, params={'user_id': str(self.uid)}).status_code, 404)
            response = self.client.post('/agent/actions/' + aid + '/execute', json={'user_id': str(self.uid)})
            self.observations['generic_execute_status'] = response.status_code
            self.observations['generic_execute_detail'] = response.json().get('detail')
            tool = next(s['tool'] for s in r['steps'] if s['action_id'] == aid)
            # 기존 Progress는 내부 Principal 문맥 부재(401), link는 카드 gate(409)로 거부됩니다.
            self.assertEqual(response.status_code, 401 if tool == service.TOOL else 409)
        self.app.dependency_overrides[require_core_principal] = lambda: AuthPrincipal(self.oid)
        self.assertEqual(self.client.get(BASE + '/cards/' + p['review']['request_id']).status_code, 404)

    def test_API_get_card_DML_zero_after_execution(self):
        p, r = self.prepared_api(); self.send_confirmation(p, r); before = self.fingerprint(); writes = []
        def trap(conn, cursor, statement, params, context, many):
            if statement.lstrip().split()[0].upper() in ('INSERT', 'UPDATE', 'DELETE'): writes.append(statement)
        event.listen(self.engine, 'before_cursor_execute', trap)
        try: self.assertEqual(self.client.get(BASE + '/cards/' + p['review']['request_id']).status_code, 200)
        finally: event.remove(self.engine, 'before_cursor_execute', trap)
        self.assertEqual(writes, []); self.assertEqual(self.fingerprint(), before)

    def test_API_minimum_maximum_and_excess_precision(self):
        for amount in ('0.001', '999999999999999.999'):
            with self.subTest(amount=amount):
                p = self.post('/preview', self.draft(amount))
                self.assertEqual(p['review']['progress']['arguments']['effects'][0]['quantity_after'], amount)
        for amount in ('0.0001', '1000000000000000.000', 0.001): self.post('/preview', self.draft(amount), 409)

    def test_API_completed_below_100_and_downward_choice(self):
        d = self.draft('20'); d['effects'].append(dict(kind='set_state', reported_state_after='completed'))
        p, r = self.prepared_api(d); done = self.send_confirmation(p, r)
        self.assertEqual((done['current']['reported_state'], done['current']['quantity_progress']['percent']), ('completed', '20.0'))
        root = done['current']['contributions'][0]['root_event_id']
        d = self.draft('10'); d['effects'][0].update(kind='revise', root_event_id=root)
        self.post('/preview', d, 409)
        p, r = self.prepared_api({**d, 'completion_choice': 'reopen_to_in_progress'})
        self.assertEqual(self.send_confirmation(p, r)['current']['reported_state'], 'in_progress')

    def test_API_withdraw_unlink_and_old_receipt_no_restore(self):
        p, r = self.prepared_api(); done = self.send_confirmation(p, r)
        q, ready = self.prepared_api(dict(request_id=str(uuid4()), goal_id=str(self.gid), daily_id=str(self.did),
            effects=[], unlink_link_id=done['link_id']))
        after = self.send_confirmation(q, ready)
        self.assertEqual((after['link_status'], after['current']['reported_total']), ('unlinked', '0.000'))
        old = self.retry_api(p)
        self.assertEqual((old['state'], old['current']['reported_total']), ('HISTORICAL_COMPLETION', '0.000'))


if __name__ == '__main__':
    names = sys.argv[2:] or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    result = original.original.prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Cases(n) for n in names).run(result)
    done = {r['case'] for r in result.rows}
    result.rows.extend(dict(case=n, status='NOT_RUN') for n in names if n not in done)
    counts = {s: sum(r['status'] == s for r in result.rows) for s in ('PASS', 'FAIL', 'ERROR', 'NOT_RUN')}
    report = dict(cases=result.rows, counts=counts, safety=original.original.prior.SAFE,
        scope='ASGI_TESTCLIENT_REAL_COORDINATOR_RAM_NOT_SERVER_BROWSER_NATIVE', automatic_retries=0)
    path = original.original.links.original.ROOT / 'results' / (sys.argv[1] + '.json')
    with path.open('x', encoding='utf8') as f: json.dump(report, f, ensure_ascii=True, indent=2)
    print(json.dumps(dict(counts=counts, safety=report['safety'])))
    raise SystemExit(0 if result.wasSuccessful() else 1)
