"""Daily-only read/reuse contracts on the existing guarded RAM SQLite fixtures."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys


def parent():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('cases', nargs='*')
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True)
    (root / 'results').mkdir()
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1', NOIE_C_TEST_OUTPUT=str(root))
    with (root / 'stdout.txt').open('x') as out, (root / 'stderr.txt').open('x') as err:
        process = subprocess.Popen([sys.executable, '-I', '-u', '-B', __file__, '--child', str(root), *args.cases], env=env, stdout=out, stderr=err)
        timeout = False
        try:
            code = process.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timeout = True
            process.kill()
            code = process.wait(timeout=10)
    state = dict(exit=code, timeout=timeout, child_exited=process.poll() is not None, retries=0)
    (root / 'process.json').write_text(json.dumps(state), encoding='ascii')
    print(json.dumps(dict(output=str(root), **state)))
    return code or int(timeout)


def child():
    root = Path(sys.argv[2])
    requested = sys.argv[3:]
    sys.argv = [__file__, 'daily-read']
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'c_goal_daily'))
    import c_regression as fixture
    import hashlib
    import unittest
    from datetime import datetime, timezone
    from uuid import uuid4
    from unittest.mock import patch
    from sqlalchemy import event, inspect, select
    from sqlalchemy.exc import OperationalError
    from fastapi import HTTPException
    from auth_context import AuthPrincipal
    from models import AgentAction, Conversation, DailyLifeEvent, Message, User
    from agent import daily_life_event_service as service
    from agent.daily_life_event_router import get_daily_life_event_by_id, get_user_daily_life_events
    from agent.daily_life_event_schemas import DailyLifeEventResponse

    class Cases(fixture.Cases):
        def daily(self, **kwargs):
            return self.c_row('D', completed=True, **kwargs)

        def read(self, ident, owner=None):
            with self.factory() as db:
                return service.get_daily_life_event(db, ident, owner or self.uid)

        def listing(self, owner=None, limit=50):
            with self.factory() as db:
                return service.list_daily_life_events(db, owner or self.uid, limit)

        def denied(self, ident):
            with self.assertRaises(service.DailyLifeEventNotFoundError):
                self.read(ident)
            self.assertNotIn(ident, [row.id for row in self.listing()])

        def all_data(self):
            from database import Base
            with self.factory() as db:
                rows = {n: sorted(json.dumps(dict(r), sort_keys=True, default=str) for r in db.execute(Base.metadata.tables[n].select()).mappings()) for n in sorted(inspect(self.engine).get_table_names())}
            return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()

        def test_normal_and_nullable_contract(self):
            for nullable in (False, True):
                plan, mid, _, ident = self.daily(nullable=nullable)
                row = self.read(ident)
                view = DailyLifeEventResponse.model_validate(row)
                self.assertEqual(view.message_id, mid)
                self.assertEqual(view.source, 'orchestrator')
                self.assertEqual(view.summary, 'Reported exercise')
                self.assertEqual(view.metadata['extractor_version'], 'daily-life-v1')
                self.assertIn(ident, [r.id for r in self.listing()])

        def test_wrong_action_owner_denied(self):
            _, _, _, ident = self.daily()
            with self.factory() as db:
                row = db.get(DailyLifeEvent, ident)
                db.get(AgentAction, row.agent_action_id).user_id = self.oid
                db.commit()
            self.denied(ident)

        def test_changed_record_payload_denied(self):
            for field, value in [('summary', 'Invented completed event'), ('category', 'invented')]:
                _, _, _, ident = self.daily()
                with self.factory() as db:
                    setattr(db.get(DailyLifeEvent, ident), field, value)
                    db.commit()
                self.denied(ident)

        def test_deleted_source_conversation_denied(self):
            _, _, _, ident = self.daily()
            with self.factory() as db:
                db.get(Conversation, self.cid).deleted_at = datetime.now(timezone.utc)
                db.commit()
            self.denied(ident)

        def test_foreign_source_and_author_denied(self):
            for kind in ('message', 'author', 'role', 'conversation'):
                _, mid, _, ident = self.daily()
                with self.factory() as db:
                    row = db.get(DailyLifeEvent, ident)
                    if kind == 'message':
                        conv = Conversation(user_id=self.oid)
                        db.add(conv)
                        db.flush()
                        msg = Message(user_id=self.oid, conversation_id=conv.id, role='user', content='Foreign synthetic source')
                        db.add(msg)
                        db.flush()
                        row.message_id = msg.id
                    elif kind == 'author':
                        db.get(Message, mid).user_id = self.oid
                    elif kind == 'role':
                        db.get(Message, mid).role = 'assistant'
                    else:
                        conv = Conversation(user_id=self.oid)
                        db.add(conv)
                        db.flush()
                        row.conversation_id = conv.id
                    db.commit()
                self.denied(ident)

        def test_action_source_and_classification_denied(self):
            for field, value in [('message_id', None), ('tool_name', 'record_dream_goal'), ('mode', 'execute')]:
                _, _, _, ident = self.daily()
                with self.factory() as db:
                    row = db.get(DailyLifeEvent, ident)
                    setattr(db.get(AgentAction, row.agent_action_id), field, value)
                    db.commit()
                self.denied(ident)

        def test_deleted_owner_rechecked_on_get_and_list(self):
            _, _, _, ident = self.daily()
            self.assertEqual(self.read(ident).id, ident)
            with self.factory() as db:
                db.get(User, self.uid).deleted_at = datetime.now(timezone.utc)
                db.commit()
            with self.assertRaises(service.DailyLifeEventNotFoundError):
                self.read(ident)
            with self.assertRaises(service.DailyLifeEventNotFoundError):
                self.listing()

        def test_read_does_not_autoflush_or_write(self):
            _, _, _, ident = self.daily()
            before = self.all_data()
            writes = []
            def trap(conn, cursor, statement, params, context, many):
                if statement.lstrip().split()[0].upper() in {'INSERT', 'UPDATE', 'DELETE'}:
                    writes.append(statement)
                    raise AssertionError('DAILY_READ_DML')
            event.listen(self.engine, 'before_cursor_execute', trap)
            try:
                with self.factory() as db:
                    db.add(Message(user_id=self.uid, conversation_id=self.cid, role='user', content='Pending synthetic'))
                    self.assertEqual(service.get_daily_life_event(db, ident, self.uid).id, ident)
                    self.assertIn(ident, [r.id for r in service.list_daily_life_events(db, self.uid, 50)])
                    db.rollback()
            finally:
                event.remove(self.engine, 'before_cursor_execute', trap)
            self.assertEqual(writes, [])
            self.assertEqual(before, self.all_data())

        def test_owner_switch_and_request_replay(self):
            plan, _, _, ident = self.daily()
            before = self.all_data()
            for _ in range(2):
                self.assertEqual(self.read(ident).id, ident)
                self.assertEqual([r.id for r in self.listing()], [ident])
            with self.assertRaises(service.DailyLifeEventNotFoundError):
                self.read(ident, self.oid)
            self.assertEqual(self.listing(self.oid), [])
            with self.factory() as db:
                self.assertEqual(get_daily_life_event_by_id(ident, user_id=self.uid, principal=AuthPrincipal(self.uid), db=db).id, ident)
                with self.assertRaises(HTTPException) as error:
                    get_user_daily_life_events(self.uid, limit=50, principal=AuthPrincipal(self.oid), db=db)
                self.assertEqual(error.exception.status_code, 403)
            self.assertEqual(before, self.all_data())

        def test_domain_commit_before_finalize_remains_readable(self):
            _, _, _, ident = self.c_row('D', completed=False)
            self.assertEqual(self.read(ident).id, ident)
            self.assertEqual([r.id for r in self.listing()], [ident])

        def test_stable_order_limit_and_invalid_rows_not_repaired(self):
            ids = [self.daily(nullable=True)[3] for _ in range(3)]
            stamp = datetime(2026, 11, 20, 23, 59, tzinfo=timezone.utc)
            with self.factory() as db:
                for ident in ids:
                    db.get(DailyLifeEvent, ident).created_at = stamp
                db.commit()
            self.assertEqual([r.id for r in self.listing(limit=2)], sorted(ids, reverse=True)[:2])
            with self.factory() as db:
                db.get(DailyLifeEvent, max(ids)).summary = 'tampered'
                db.commit()
            before = self.all_data()
            self.assertNotIn(max(ids), [r.id for r in self.listing(limit=2)])
            self.assertEqual(before, self.all_data())

        def test_database_failure_and_explicit_read_retry(self):
            _, _, _, ident = self.daily()
            with self.factory() as db:
                with patch.object(db, 'scalar', side_effect=OperationalError('synthetic', None, RuntimeError('synthetic-private'))):
                    with self.assertRaises(service.DailyLifeEventDatabaseError):
                        service.get_daily_life_event(db, ident, self.uid)
            with self.factory() as db:
                with patch.object(db, 'execute', side_effect=OperationalError('synthetic', None, RuntimeError('synthetic-private'))):
                    with self.assertRaises(service.DailyLifeEventDatabaseError):
                        service.list_daily_life_events(db, self.uid, 50)
            self.assertEqual(self.read(ident).id, ident)

        def test_reused_session_does_not_restore_stale_record(self):
            _, _, _, ident = self.daily()
            with self.factory() as db:
                old = service.get_daily_life_event(db, ident, self.uid)
                with self.factory() as writer:
                    writer.get(DailyLifeEvent, ident).summary = 'Changed persisted payload'
                    writer.commit()
                with self.assertRaises(service.DailyLifeEventNotFoundError):
                    service.get_daily_life_event(db, ident, self.uid)
                self.assertNotIn(ident, [r.id for r in service.list_daily_life_events(db, self.uid, 50)])
                self.assertEqual(old.summary, 'Reported exercise')

        def test_pending_edits_are_neither_exposed_nor_discarded(self):
            _, _, _, ident = self.daily()
            with self.factory() as db:
                pending = db.get(DailyLifeEvent, ident)
                pending.summary = 'Uncommitted pending edit'
                action = db.get(AgentAction, pending.agent_action_id)
                action.arguments = {**action.arguments, 'summary': 'Uncommitted action edit'}
                result = service.get_daily_life_event(db, ident, self.uid)
                self.assertEqual(result.summary, 'Reported exercise')
                self.assertEqual(pending.summary, 'Uncommitted pending edit')
                self.assertIn(pending, db.dirty)
                self.assertEqual(action.arguments['summary'], 'Uncommitted action edit')
                self.assertIn(action, db.dirty)
                db.rollback()

        def test_daily_write_does_not_authorize_goal_or_schedule(self):
            forbidden = []
            def trap(conn, cursor, statement, params, context, many):
                lowered = statement.lower()
                if lowered.lstrip().split()[0] in {'insert', 'update', 'delete'} and any(
                        n in lowered for n in ('dream_goals', 'goal_daily_links', 'goal_progress_', 'schedules')):
                    forbidden.append(statement)
                    raise AssertionError('DAILY_CROSS_DOMAIN_WRITE')
            event.listen(self.engine, 'before_cursor_execute', trap)
            try:
                plan, _, _, ident = self.daily()
                self.assertEqual(self.read(ident).id, ident)
                self.assertFalse(fixture.common.execute_action(plan.action_id, self.uid).executor_called)
            finally:
                event.remove(self.engine, 'before_cursor_execute', trap)
            self.assertEqual(forbidden, [])

    names = requested or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    tests = {n: Cases(n) for n in names}
    result = unittest.TestResult()
    unittest.TestSuite(tests.values()).run(result)
    failures = {getattr(t, 'test_case', t).id() for t, _ in result.failures}
    errors = {t.id() for t, _ in result.errors}
    skipped = {t.id() for t, _ in result.skipped}
    rows = [dict(case_id=n, status='FAIL' if t.id() in failures else 'ERROR' if t.id() in errors else 'NOT_RUN' if t.id() in skipped else 'PASS') for n, t in tests.items()]
    data = dict(cases=rows, counts={s: sum(r['status'] == s for r in rows) for s in ('PASS', 'FAIL', 'ERROR', 'NOT_RUN')},
                safety=fixture.prior.SAFE, failures=[dict(case=t.id(), trace=trace) for t, trace in result.failures + result.errors],
                scope='DAILY_ONLY_RAM_NOT_NATIVE', actual_servers=0, actual_browsers=0)
    (root / 'results' / 'result.json').write_text(json.dumps(data, indent=2), encoding='ascii')
    print(json.dumps(data['counts']))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(child() if '--child' in sys.argv else parent())
