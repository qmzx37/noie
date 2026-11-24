"""Source-bound historical response restoration: real RAM ASGI, no network."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def child():
    out, subject = Path(sys.argv[2]), Path(sys.argv[3])
    requested = sys.argv[5:]
    # Reuse the frozen pre-safe-mode producer only while creating historical rows.
    old = Path(sys.argv[4])
    inputs = json.loads((old / 'INPUTS.json').read_bytes())
    source = Path(inputs['baseline_source']).read_bytes()
    assert hashlib.sha256(source).hexdigest() == inputs['baseline_source_sha256']
    from proposal_view_tests import build
    Base = build(subject)
    import unittest
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from sqlalchemy import event, inspect
    from models import Recommendation, AgentAction, ChatRequestRecord, Message, Conversation, DailyLifeEvent, GoalProgressEvent
    from auth_context import AuthPrincipal
    import lv4_production_service as production
    import main
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == '_future_suggest_operation')
    namespace = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), inputs['baseline_source'], 'exec'), production.__dict__, namespace)

    class Cases(Base):
        def snapshot(self):
            with self.factory() as db:
                return {m.__tablename__: [dict(r) for r in db.execute(m.__table__.select()).mappings()]
                        for m in (Recommendation, AgentAction, ChatRequestRecord, Message, Conversation, DailyLifeEvent, GoalProgressEvent)}

        def seed(self, kind):
            text, candidate = {
                'COMP01': ('작업 순서를 추천해줘.', inputs['compatibility'][0]),
                'short': ('오늘 운동했어. 운동할까 개발할까?', '개발해볼까요?'),
                'plain': ('잠깐 이야기하고 싶어.', '개발해볼까요?'),
                'report': ('오후에 공부했어. 그 다음엔 어떻게 할까?', '공부를 했어요.'),
            }[kind]
            validate = main.ChatResponse.model_validate
            def historic_shape(value, *args, **kwargs):
                return validate({k: v for k, v in value.items() if k != 'proposal_view'}, *args, **kwargs)
            request = uuid4()
            with patch.object(main.ChatResponse, 'model_validate', side_effect=historic_shape):
                if kind == 'COMP01':
                    with patch.object(production, '_future_suggest_operation', namespace['_future_suggest_operation']):
                        value = self.assert_published(self.send(text, candidate=candidate, request_id=request))
                else:
                    value = self.assert_published(self.send(text, candidate=candidate, request_id=request))
            self.assertNotIn('proposal_view', value)
            with self.factory() as db:
                record = db.get(ChatRequestRecord, request)
                metadata = db.get(Message, record.assistant_message_id).metadata_
            self.observations.update(kind=kind, seed=value, input=text, candidate=candidate,
                                     assistant_metadata=metadata, request_id=str(request))
            return value

        def lookup(self, value=None, principal=None, conversation=None):
            value = value or self.observations['seed']
            if principal is not None: self.principal = AuthPrincipal(principal)
            path = f"/recommendations/display?conversation_id={conversation or value['conversation_id']}&message_id={value['user_message_id']}"
            statements = []
            def count(conn, cursor, statement, *args): statements.append(statement.split()[0].upper())
            event.listen(self.engine, 'before_cursor_execute', count)
            try: response = self.call('GET', path)
            finally: event.remove(self.engine, 'before_cursor_execute', count)
            self.observations.setdefault('lookups', []).append(dict(path=path, status=response.status_code, body=response.json(), sql=len(statements), dml=[s for s in statements if s in {'INSERT', 'UPDATE', 'DELETE'}]))
            self.assertFalse(self.observations['lookups'][-1]['dml'])
            return response

        def check_read(self, expected_role, expected_state):
            before, calls = self.snapshot(), len(self.captured)
            response = self.lookup()
            self.observations.update(before=before, after=self.snapshot())
            self.assertEqual(before, self.snapshot())
            self.assertEqual(calls, len(self.captured))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['state'], expected_state)
            self.assertEqual(response.json()['content_role'], expected_role)
            self.assertEqual(response.json()['reply'], self.observations['seed']['reply'] if expected_state == 'allowed' else None)

        def test_M01_markerless_COMP01_and_replay(self):
            self.seed('COMP01')
            self.check_read('proposal', 'restricted')
            before = self.snapshot()
            calls = len(self.captured)
            r = self.send(self.observations['input'], candidate=self.observations['candidate'], request_id=UUID(self.observations['request_id']))
            self.observations['replay'] = dict(status=r.status_code, body=r.json())
            self.assertEqual(r.status_code, 409)
            self.assertNotIn(self.observations['candidate'], r.text)
            self.assertEqual(before, self.snapshot())
            self.assertEqual(calls, len(self.captured))

        def test_M02_markerless_short(self):
            self.seed('short'); self.check_read('proposal', 'allowed')

        def test_M03_markerless_plain(self):
            self.seed('plain'); self.check_read('response', 'allowed')

        def test_M04_markerless_report(self):
            self.seed('report'); self.check_read('response', 'allowed')
            self.assertIn('말씀하신 보고', self.observations['seed']['reply'])

        def test_M05_no_candidates_without_positive_decision(self):
            self.seed('plain')
            with self.factory() as db:
                record = db.get(ChatRequestRecord, UUID(self.observations['request_id']))
                assistant = db.get(Message, record.assistant_message_id)
                assistant.metadata_ = {k: v for k, v in assistant.metadata_.items() if k != 'recommendation_decision'}
                db.commit()
            before = self.snapshot()
            self.assertEqual(self.lookup().status_code, 409)
            self.assertEqual(before, self.snapshot())

        def test_M06_multiple_not_ordinary(self):
            self.seed('short')
            with self.factory() as db:
                action, = self.rows(AgentAction); rec, = self.rows(Recommendation)
                a = copy.deepcopy({c.key: getattr(action, c.key) for c in inspect(AgentAction).column_attrs})
                a.update(id=uuid4(), action_id=uuid4(), idempotency_key=str(uuid4()))
                db.add(AgentAction(**a))
                r = copy.deepcopy({c.key: getattr(rec, c.key) for c in inspect(Recommendation).column_attrs})
                r.update(id=uuid4(), agent_action_id=a['id']); db.add(Recommendation(**r)); db.commit()
            before = self.snapshot()
            self.assertEqual(self.lookup().status_code, 409)
            self.assertEqual(before, self.snapshot())

        def test_M07_owner_conversation_and_response_binding(self):
            value = self.seed('plain')
            self.assertEqual(self.lookup(principal=self.oid).status_code, 404)
            self.principal = AuthPrincipal(self.uid)
            cid = uuid4()
            with self.factory() as db:
                db.add(Conversation(id=cid, user_id=self.uid, title='synthetic-other')); db.commit()
            self.assertEqual(self.lookup(conversation=cid).status_code, 404)
            with self.factory() as db:
                record = db.get(ChatRequestRecord, UUID(value['request_id']))
                record.response = {**record.response, 'reply': 'SYNTHETIC_CHANGED_PRIVATE'}; db.commit()
            before = self.snapshot()
            r = self.lookup(); self.assertEqual(r.status_code, 409)
            self.assertNotIn('SYNTHETIC_CHANGED_PRIVATE', r.text)
            self.assertEqual(before, self.snapshot())

        def test_M08_source_restriction(self):
            self.seed('report')
            self.restrict(self.last_context.user_message_id)
            before = self.snapshot()
            r = self.lookup(); self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()['state'], 'restricted'); self.assertIsNone(r.json()['reply'])
            self.assertEqual(before, self.snapshot())

        def test_M09_source_changed(self):
            value = self.seed('report')
            with self.factory() as db:
                db.get(Message, UUID(value['user_message_id'])).content = 'SYNTHETIC_CHANGED'; db.commit()
            before = self.snapshot()
            self.assertEqual(self.lookup().status_code, 409)
            self.assertEqual(before, self.snapshot())

        def test_M10_zero_candidates_with_adopted_or_unknown_decision(self):
            self.seed('plain')
            for decision in ({'status': 'ADOPTED', 'source': 'lv4'}, {'status': 'UNKNOWN', 'source': 'lv4'}):
                with self.factory() as db:
                    record = db.get(ChatRequestRecord, UUID(self.observations['request_id']))
                    assistant = db.get(Message, record.assistant_message_id)
                    assistant.metadata_ = {**assistant.metadata_, 'recommendation_decision': decision}; db.commit()
                before = self.snapshot()
                self.assertEqual(self.lookup().status_code, 409)
                self.assertEqual(before, self.snapshot())

        def test_M11_current_action_must_remain_completed(self):
            self.seed('short')
            with self.factory() as db:
                db.get(AgentAction, self.rows(AgentAction)[0].id).status = 'failed'; db.commit()
            before = self.snapshot()
            response = self.lookup()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['state'], 'restricted')
            self.assertIsNone(response.json()['reply'])
            self.assertEqual(before, self.snapshot())

        def stale_daily_report(self, operation):
            send = self.send
            with patch.object(self, 'send', side_effect=lambda **kwargs: send('오후에 공부했어. 그 다음엔 어떻게 할까?', candidate='공부를 했어요.', **kwargs)):
                self.daily_revision(operation)
            record, = self.rows(ChatRequestRecord)
            self.observations['seed'] = record.response
            before = self.snapshot()
            response = self.lookup()
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['state'], 'restricted')
            self.assertEqual(response.json()['content_role'], 'response')
            self.assertIsNone(response.json()['reply'])
            self.assertEqual(before, self.snapshot())

        def test_M12_corrected_daily_report_not_reused(self):
            self.stale_daily_report('correct')

        def test_M13_withdrawn_daily_report_not_reused(self):
            self.stale_daily_report('withdraw')

        def test_M14_unchanged_read_and_replay_cost(self):
            import time
            from agent.behavior_service import analyze_owned_behavior
            value = self.seed('short')
            mid = self.message('오늘 운동했어')
            calls = len(self.captured)
            samples = []
            with self.factory() as db:
                for name, work in (
                    ('behavior', lambda: analyze_owned_behavior(db, mid, self.principal)),
                    ('replay', lambda: self.send(self.observations['input'], candidate=self.observations['candidate'], request_id=UUID(value['request_id']))),
                ):
                    for _ in range(5):
                        statements = []
                        def count(conn, cursor, statement, *args): statements.append(statement.split()[0].upper())
                        event.listen(self.engine, 'before_cursor_execute', count)
                        start = time.perf_counter()
                        try: result = work()
                        finally:
                            elapsed = 1000 * (time.perf_counter() - start)
                            event.remove(self.engine, 'before_cursor_execute', count)
                        samples.append(dict(path=name, sql=len(statements), milliseconds=elapsed))
                        if name == 'replay': self.assertEqual(result.json(), value)
            self.assertEqual(calls, len(self.captured))
            self.assertEqual({v['sql'] for v in samples if v['path'] == 'behavior'}, {3})
            self.assertEqual({v['sql'] for v in samples if v['path'] == 'replay'}, {13})
            self.observations['samples'] = samples

        def test_M15_ordinary_requires_persisted_authority(self):
            self.seed('plain')
            from memory_use_policy_service import SIDECAR_KEY
            with self.factory() as db:
                record = db.get(ChatRequestRecord, UUID(self.observations['request_id']))
                assistant = db.get(Message, record.assistant_message_id)
                assistant.metadata_ = {k: v for k, v in assistant.metadata_.items() if k != SIDECAR_KEY}
                db.commit()
            before = self.snapshot()
            self.assertEqual(self.lookup().status_code, 409)
            self.assertEqual(before, self.snapshot())

    rows = []
    names = requested or sorted(n for n in Cases.__dict__ if n.startswith('test_M'))
    assert len(names) == len(set(names)) and all(n in Cases.__dict__ and n.startswith('test_M') for n in names)
    for name in names:
        case, result = Cases(name), unittest.TestResult(); case.run(result)
        row = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
                   observations=getattr(case, 'observations', {}), errors=[v for _, v in result.errors + result.failures])
        rows.append(row)
        (out/'results'/(name+'.json')).write_text(json.dumps(row, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(name, row['status'], flush=True)
    (out/'summary.json').write_text(json.dumps(dict(cases=rows), ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(r['status'] != 'PASS' for r in rows))


if __name__ == '__main__':
    if '--child' in sys.argv: raise SystemExit(child())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(entrypoint=__file__))
