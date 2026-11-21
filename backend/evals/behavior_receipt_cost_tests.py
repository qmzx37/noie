"""Receipt replay query trace and same-fixture free performance contracts."""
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
    import traceback
    import unittest
    from uuid import uuid4
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql
    from models import AgentAction, Recommendation, Message, User, Conversation, ChatRequestRecord
    from datetime import datetime, timezone
    import chat_persistence_service as persistence
    from agent import recommendation_service as receipts, chat_recommendation_binding as binding

    class Cases(BaseCases):
        def test_RC01_same_fixture_query_trace_and_cost(self):
            self.test_BR19_read_and_final_delivery_sql_metrics()
            request = uuid4()
            original = self.assert_published(self.send(request_id=request))
            trace, boundaries = [], []
            sessions, transactions, connections, owners = {}, {}, {}, {}
            def label(mapping, value, prefix):
                if value not in mapping: mapping[value] = prefix+str(len(mapping)+1)
                return mapping[value]
            def begin(session, transaction, connection):
                owners[connection] = label(sessions, session, 'S')
            def observe(conn, cursor, statement, *args):
                frames = [dict(file=str(Path(frame.filename).relative_to(subject)), function=frame.name, line=frame.lineno)
                    for frame in traceback.extract_stack(limit=55)
                    if str(subject/'backend') in frame.filename and '/evals/' not in frame.filename.replace('\\', '/')]
                trace.append(dict(index=len(trace)+1, operation=statement.split()[0].upper(), sql=statement,
                    session=owners.get(conn), connection=label(connections, conn, 'C'),
                    transaction=label(transactions, conn.get_transaction(), 'T'), callers=frames))
            def boundary(conn, kind):
                boundaries.append(dict(after_query=len(trace), kind=kind, connection=label(connections, conn, 'C')))
            def commit(conn): boundary(conn, 'commit')
            def rollback(conn): boundary(conn, 'rollback')
            event.listen(Session, 'after_begin', begin)
            for name, callback in (('before_cursor_execute', observe), ('commit', commit), ('rollback', rollback)):
                event.listen(self.engine, name, callback)
            try:
                replay = self.send(request_id=request)
            finally:
                event.remove(Session, 'after_begin', begin)
                for name, callback in (('before_cursor_execute', observe), ('commit', commit), ('rollback', rollback)):
                    event.remove(self.engine, name, callback)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), original)
            receipt_reads = [query for query in trace
                if any(frame['function'] == 'verify_completed_sealed_chat' for frame in query['callers'])]
            self.assertTrue(receipt_reads)
            self.assertEqual(len({query['session'] for query in receipt_reads}), 1)
            self.assertEqual(len({query['transaction'] for query in receipt_reads}), 1)
            self.assertTrue(all(query['operation'] == 'SELECT' for query in receipt_reads))
            self.observations.update(query_trace=trace, transaction_boundaries=boundaries)
            samples = []
            model_calls = len(self.captured)
            for _ in range(7):
                sql = []
                def count(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
                event.listen(self.engine, 'before_cursor_execute', count)
                try:
                    start = time.perf_counter()
                    response = self.send(request_id=request)
                    milliseconds = 1000*(time.perf_counter()-start)
                finally: event.remove(self.engine, 'before_cursor_execute', count)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), original)
                samples.append(dict(sql=len(sql), milliseconds=milliseconds, counts={op:sql.count(op) for op in set(sql)}))
            self.assertEqual(len(self.captured), model_calls)
            self.observations.update(duplicate_asgi_samples=samples, duplicate_model_calls=0,
                query_parameters_saved=False, profiling_stack_not_in_latency_samples=True)

        def material(self):
            response = self.assert_published(self.send())
            context = self.last_context
            with self.factory() as db:
                record = db.get(ChatRequestRecord, context.request_id)
                assistant_id = record.assistant_message_id
            return context, response, assistant_id

        def test_RC02_preloaded_action_is_refreshed_not_trusted(self):
            context, response, assistant_id = self.material()
            with self.factory() as db:
                action = db.scalar(select(AgentAction))
                assistant = db.get(Message, assistant_id)
                self.assertEqual(action.status, 'completed')
                with self.factory() as changed:
                    changed.get(AgentAction, action.id).status = 'failed'
                    changed.commit()
                self.assertEqual(action.status, 'completed')
                with self.assertRaises(ValueError):
                    receipts.verify_completed_sealed_chat(db, context, assistant, response)
                self.assertEqual(action.status, 'failed')
            self.observations.update(stale_ORM='not reused', sequential_RAM_sessions=True, concurrency='NOT_RUN')

        def reject_source_change(self, kind):
            context, response, assistant_id = self.material()
            with self.factory() as db:
                row = db.scalar(select(Recommendation))
                action = db.scalar(select(AgentAction))
                # Preload the source to exercise populate_existing on the joined read.
                original = db.get(Message, context.user_message_id)
                with self.factory() as changed:
                    if kind == 'user': changed.get(User, self.uid).deleted_at = datetime.now(timezone.utc)
                    elif kind == 'conversation': changed.get(Conversation, context.conversation_id).deleted_at = datetime.now(timezone.utc)
                    elif kind == 'owner': changed.get(Conversation, context.conversation_id).user_id = self.oid
                    elif kind == 'content': changed.get(Message, context.user_message_id).content = 'Changed synthetic source'
                    else: raise AssertionError('Unknown source mutation')
                    changed.commit()
                with self.assertRaisesRegex(ValueError, '^source_invalid$'):
                    binding._validate_sealed_delivery(db, context, row, action, response=response)
                if kind == 'content': self.assertEqual(original.content, 'Changed synthetic source')
            self.observations.update(source_mutation=kind, result='source_invalid', global_cache=False)

        def test_RC03_current_user_deletion_rejected(self): self.reject_source_change('user')
        def test_RC04_current_conversation_deletion_rejected(self): self.reject_source_change('conversation')
        def test_RC05_current_conversation_owner_change_rejected(self): self.reject_source_change('owner')
        def test_RC06_preloaded_source_change_rejected(self): self.reject_source_change('content')

        def test_RC07_publication_predicate_and_PG_compilation_preserved(self):
            context, response, assistant_id = self.material()
            conditions = (('status', 'failed'), ('mode', 'record'), ('confirmation_status', 'pending'),
                ('requires_confirmation', True), ('tool_name', 'synthetic_other_tool'))
            with self.factory() as db:
                action = db.scalar(select(AgentAction))
                observations = []
                for field, value in ((None, None), *conditions):
                    previous = getattr(action, field) if field else None
                    if field:
                        setattr(action, field, value)
                        db.commit()
                    material = receipts._bound_chat_pairs(db, context, _material=True)
                    self.assertEqual(len(material), 1)
                    row, current, published = material[0]
                    old_query = select(Recommendation.id).where(Recommendation.id == row.id,
                        Recommendation.user_id == context.user_id, Recommendation.message_id == context.user_message_id,
                        Recommendation.conversation_id == context.conversation_id, receipts._published_chat_recommendation())
                    expected = db.scalar(old_query) is not None
                    self.assertEqual(bool(published), expected)
                    self.assertEqual(bool(published), field is None)
                    observations.append(dict(mutation=field, predicate=bool(published), equivalent=True))
                    if field:
                        setattr(action, field, previous)
                        db.commit()
                captured = []
                def capture(conn, clause, *args): captured.append(clause)
                event.listen(self.engine, 'before_execute', capture)
                try:
                    row, current, _ = receipts._bound_chat_pairs(db, context, _material=True)[0]
                    binding._validate_sealed_delivery(db, context, row, current, response=response)
                finally: event.remove(self.engine, 'before_execute', capture)
                compiled = [str(query.compile(dialect=postgresql.dialect())) for query in captured]
                self.assertTrue(any('recommendations' in sql for sql in compiled))
                self.assertTrue(any('JOIN conversations' in sql and 'JOIN users' in sql for sql in compiled))
            self.observations.update(predicate_comparisons=observations, pg_compile_statements=len(compiled),
                PostgreSQL_execution='NOT_RUN', SQL_parameters_saved=False)

    names = requested or [name for name in dir(Cases) if name.startswith('test_RC')]
    cases = []
    for name in names:
        case = Cases(name)
        result = unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        row = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter()-start, observations=getattr(case,'observations',{}),
            errors=[text for _,text in result.errors+result.failures])
        cases.append(row)
        (out/'results'/f'{name}.json').write_text(json.dumps(row, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(name, row['status'], flush=True)
    from relationship_regression import SAFE
    value = dict(subject_root=str(subject), cases=cases, safety=SAFE,
        counts={state:sum(c['status']==state for c in cases) for state in ('PASS','FAIL','ERROR')},
        product_sources=[dict(path=m.__file__,sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest())
            for m in (persistence,receipts,binding)])
    (out/'summary.json').write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(c['status']!='PASS' for c in cases))


if __name__ == '__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent(entrypoint=__file__))
