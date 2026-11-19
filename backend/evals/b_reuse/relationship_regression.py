"""New Relationship cache-integrity and three-domain RAM regressions, not Frozen7."""
import ast
import contextlib
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import sys
import time
import traceback
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parent
LABEL = sys.argv[1]
SAFE = dict(network_attempts=0, subprocess_attempts=0, non_ram_database_attempts=0,
            environment_file_attempts=0, ram_connections=0, paid_calls=0, runner_retries=0)


def protect(event, args):
    if event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo'):
        SAFE['network_attempts'] += 1
        raise PermissionError('NO_NETWORK')
    if event in ('subprocess.Popen', 'os.system'):
        SAFE['subprocess_attempts'] += 1
        raise PermissionError('NO_SUBPROCESS')
    if event == 'sqlite3.connect':
        if args[0] != ':memory:':
            SAFE['non_ram_database_attempts'] += 1
            raise PermissionError('RAM_ONLY')
        SAFE['ram_connections'] += 1
    if event == 'open' and isinstance(args[0], (str, bytes)):
        if Path(os.fsdecode(args[0])).name.startswith('.env'):
            SAFE['environment_file_attempts'] += 1
            raise PermissionError('ENVIRONMENT_FILES_FORBIDDEN')


sys.addaudithook(protect)
os.environ.update(DATABASE_URL='', PYTHON_DOTENV_DISABLED='1', OPENAI_API_KEY='')
sys.dont_write_bytecode = True
platform.machine = lambda: 'AMD64'  # Free process only; avoids Windows import subprocess.
BACKEND = ROOT.parents[1]
sys.path[:0] = [str(BACKEND), str(BACKEND/'evals')]
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session
import run_schedule_crud_tests as ram
import run_schedule_personalization_tests as canonical
import agent.record_relationship_event_executor as relationship
import agent.executor_service as common
from agent.executor_registry import ExecutorContext, get_executor, register_executor
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest
from agent.action_service import persist_action_plan
from agent.action_schemas import PersistActionPlanRequest
from agent.chat_recommendation_binding import SourceBinding, digest
from agent.lv4.read_providers import read_body_source
from agent.lv4.relationship_source import read_relationship_source
from agent.schedule_personalization import InspectionRequest, inspect_personalization
from auth_context import AuthPrincipal
from models import RelationshipEvent, BodyStateEvent, Schedule, AgentAction, Message, Conversation

from sqlite_fixture import SQLiteSession
original_sessionmaker = ram.sessionmaker


def bound_factory(*args, **kwargs):
    if 'class_' in kwargs:
        raise RuntimeError('UNEXPECTED_SESSION_CLASS')
    return original_sessionmaker(*args, class_=SQLiteSession, **kwargs)


class NewCases(canonical.Cases):
    def setUp(self):
        with patch.object(ram, 'sessionmaker', bound_factory):
            super().setUp()
        self.observations = {}

    def prepared(self, *, batch=False):
        statement = '민수는 내 친구이자 회사 동료야.' if batch else '민수는 내 친구야.'
        fields = dict(person_label='민수', identity_kind='named', record_kind='social_relation',
                      relationship_type='friend', meaning_relation_type=None, relationship_statement=statement,
                      temporal_scope='current', confidence=.95)
        records = [fields, dict(fields, relationship_type='colleague')] if batch else [fields]
        mid = self.message(statement)
        action = GatewayAction(type='relationship', intent='record_relationship_event', mode='record',
                               reason='synthetic regression', confidence=.95, requires_confirmation=False,
                               execution_order=1, arguments=dict(records=records))
        plan = create_tool_plan(ToolPlanRequest(actions=[action])).plans[0]
        with self.factory() as db:
            saved = persist_action_plan(db, PersistActionPlanRequest(user_id=self.uid,
                conversation_id=self.cid, message_id=mid, plans=[plan]))[0]
        return saved.action_id

    def unfinished(self, *, batch=False):
        action_id = self.prepared(batch=batch)
        _, lease = common._acquire_lease(action_id, self.uid)
        context = ExecutorContext(str(action_id), str(self.uid), lease.tool_name, lease.attempt_count)
        result = relationship.record_relationship_event_executor(context)
        self.assertTrue(result.data['recorded'])
        return context, [UUID(value) for value in result.data['relationship_event_ids']]

    def fingerprint(self):
        with self.factory() as db:
            values = {m.__tablename__: [dict(r) for r in db.execute(m.__table__.select()).mappings()]
                      for m in (RelationshipEvent, BodyStateEvent, Schedule, AgentAction, Message, Conversation)}
        return digest(values)

    def rejects_mutation(self, mutate):
        context, ids = self.unfinished()
        with self.factory() as db:
            mutate(db, db.get(RelationshipEvent, ids[0])); db.commit()
        before = self.fingerprint()
        with self.assertRaises(relationship.RecordRelationshipError):
            relationship.record_relationship_event_executor(context)
        self.assertEqual(self.fingerprint(), before)
        self.observations.update(replay='REJECTED', automatic_repair=False, state_unchanged=True)

    def test_R01_foreign_owner_cache_rejected(self):
        self.rejects_mutation(lambda db, row: setattr(row, 'user_id', self.oid))

    def test_R02_wrong_conversation_cache_rejected(self):
        def mutate(db, row):
            conv = Conversation(user_id=self.uid, title='synthetic other session', metadata_={})
            db.add(conv); db.flush(); row.conversation_id = conv.id
        self.rejects_mutation(mutate)

    def test_R03_wrong_message_cache_rejected(self):
        def mutate(db, row):
            msg = Message(user_id=self.uid, conversation_id=self.cid, role='user', content='synthetic other source', metadata_={})
            db.add(msg); db.flush(); row.message_id = msg.id
        self.rejects_mutation(mutate)

    def test_R04_changed_statement_cache_rejected(self):
        self.rejects_mutation(lambda db, row: setattr(row, 'relationship_statement', '민수는 내 친구였어.'))

    def test_R05_changed_person_cache_rejected(self):
        self.rejects_mutation(lambda db, row: setattr(row, 'person_label', '다른합성대상'))

    def test_R06_changed_confidence_cache_rejected(self):
        self.rejects_mutation(lambda db, row: setattr(row, 'confidence', .5))

    def test_R07_partial_batch_cache_rejected(self):
        context, ids = self.unfinished(batch=True)
        with self.factory() as db:
            db.delete(db.get(RelationshipEvent, ids[-1])); db.commit()
        before = self.fingerprint()
        with self.assertRaises(relationship.RecordRelationshipError): relationship.record_relationship_event_executor(context)
        self.assertEqual(self.fingerprint(), before)

    def test_R08_changed_kind_cache_rejected(self):
        def mutate(db, row): row.record_kind = 'observation'; row.relationship_type = None
        self.rejects_mutation(mutate)

    def test_R09_valid_batch_replay_read_only(self):
        context, ids = self.unfinished(batch=True)
        before = self.fingerprint(); writes = []
        def observe(conn, cursor, statement, params, ctx, many):
            if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'): writes.append('DML')
        event.listen(self.engine, 'before_cursor_execute', observe)
        try: result = relationship.record_relationship_event_executor(context)
        finally: event.remove(self.engine, 'before_cursor_execute', observe)
        self.assertFalse(result.data['recorded'])
        self.assertEqual([UUID(v) for v in result.data['relationship_event_ids']], ids)
        self.assertEqual(writes, []); self.assertEqual(self.fingerprint(), before)
        self.observations.update(replay='VALID_CACHE', dml_count=0, records=len(ids))

    def test_R10_stale_attempt_cannot_reuse(self):
        context, _ = self.unfinished(); before = self.fingerprint()
        with self.assertRaises(relationship.RecordRelationshipError):
            relationship.record_relationship_event_executor(replace(context, attempt_count=context.attempt_count+1))
        self.assertEqual(self.fingerprint(), before)

    def test_R11_foreign_context_cannot_reuse(self):
        context, _ = self.unfinished(); before = self.fingerprint()
        with self.assertRaises(relationship.RecordRelationshipError):
            relationship.record_relationship_event_executor(replace(context, user_id=str(self.oid)))
        self.assertEqual(self.fingerprint(), before)

    def test_R12_explicit_failed_action_retry_then_duplicate(self):
        aid = self.prepared(); old = get_executor('record_relationship_event'); injected = []
        def fail(): injected.append(1); raise RuntimeError('synthetic precommit failure')
        try:
            register_executor('record_relationship_event', lambda c: relationship.record_relationship_event_executor(c, before_commit=fail))
            first = common.execute_action(aid, self.uid)
            self.assertEqual(first.action.status, 'failed')
            with self.factory() as db: self.assertEqual(list(db.scalars(select(RelationshipEvent))), [])
            register_executor('record_relationship_event', old)
            # An explicit test action retry, not an automatic runner retry or Chat Recovery.
            second = common.execute_action(aid, self.uid)
            self.assertEqual(second.action.status, 'completed')
            self.assertEqual(second.action.attempt_count, 2)
            repeat = common.execute_action(aid, self.uid)
            self.assertFalse(repeat.executor_called)
            with self.factory() as db: self.assertEqual(len(list(db.scalars(select(RelationshipEvent)))), 1)
            self.assertEqual(len(injected), 1)
            self.observations.update(failure_injections=1, explicit_action_retries=1,
                                     final_status='completed', relationship_records=1, duplicate_executor_called=False)
        finally: register_executor('record_relationship_event', old)

    def three_domain_request(self):
        mid, aid = self.record('body_state', 'record_body_state', {'energy':.2,'confidence':.95}, '지금 기운이 없어.')
        with self.factory() as db:
            rid = db.scalar(select(BodyStateEvent.id).where(BodyStateEvent.agent_action_id == aid))
            body = read_body_source(db, self.uid, rid, datetime.now(timezone.utc))
        source_body = SourceBinding(domain='body', evidence_ref='body_source', owner_id=self.uid,
            record_id=rid, message_ids=(mid,), snapshot_sha256=digest(body.snapshot), usage='NOT_SUPPLIED')
        statement = '민수는 내 친구야.'
        fields = dict(person_label='민수',identity_kind='named',record_kind='social_relation',relationship_type='friend',
                      meaning_relation_type=None,relationship_statement=statement,temporal_scope='current',confidence=.95)
        mid, aid = self.record('relationship', 'record_relationship_event', {'records':[fields]}, statement)
        with self.factory() as db: rid = db.scalar(select(RelationshipEvent.id).where(RelationshipEvent.agent_action_id == aid))
        # Original Schedule approval/execution helper; no mixed-model execution is enabled.
        self.create(title='합성 통합 일정')
        question = '민수와 내일 일정에 관해 생각해 볼까?'
        qid = self.message(question)
        with self.factory() as db: relationship_source = read_relationship_source(db, self.uid, rid, datetime.now(timezone.utc), question)
        source_rel = SourceBinding(domain='relationship', evidence_ref=relationship_source.evidence_ref,
            owner_id=self.uid,record_id=rid,message_ids=relationship_source.message_ids,
            snapshot_sha256=digest(relationship_source.snapshot),usage='NOT_SUPPLIED')
        return InspectionRequest(profile='STATE_RELATIONSHIP',conversation_id=self.cid,
            question_message_id=qid,window=self.window,schedule=self.capture(),sources=(source_body,source_rel))

    def test_I01_state_relationship_schedule_read_integration(self):
        request = self.three_domain_request(); before = self.fingerprint(); result = self.inspect(request)
        self.assertEqual(result.status, 'VERIFIED_READ_ONLY')
        self.assertEqual(set(result.checked_domains), {'body','relationship','schedule'})
        self.assertFalse(result.model_allowed); self.assertFalse(result.execution_allowed)
        self.assertEqual(self.fingerprint(), before)
        self.observations.update(ordered_writes=['state','relationship','explicitly_approved_schedule'],
            inspection='VERIFIED_READ_ONLY', model_allowed=False, execution_allowed=False)

    def test_I02_relationship_commit_failure_preserves_state_schedule(self):
        self.record('body_state', 'record_body_state', {'energy':.2,'confidence':.95}, '지금 기운이 없어.')
        schedule = self.create(title='독립 합성 일정')
        aid = self.prepared(); _, lease = common._acquire_lease(aid, self.uid)
        context = ExecutorContext(str(aid), str(self.uid), lease.tool_name, lease.attempt_count)
        before = self.fingerprint(); injected = []
        def fail(): injected.append(1); raise RuntimeError('synthetic commit hook')
        with self.assertRaises(RuntimeError): relationship.record_relationship_event_executor(context, before_commit=fail)
        self.assertEqual(len(injected), 1); self.assertEqual(self.fingerprint(), before)
        with self.factory() as db:
            self.assertIsNotNone(db.get(Schedule, schedule.id))
            self.assertEqual(len(list(db.scalars(select(BodyStateEvent)))), 1)
            self.assertEqual(len(list(db.scalars(select(RelationshipEvent)))), 0)
        self.observations.update(failure_injections=1, relationship_rollback=True, independent_domains_unchanged=True)

    def test_I03_source_mutation_rejects_read_ticket_without_writes(self):
        request = self.three_domain_request(); previous = self.inspect(request)
        self.assertEqual(previous.status, 'VERIFIED_READ_ONLY')
        with self.factory() as db:
            row = db.get(RelationshipEvent, request.sources[1].record_id)
            row.metadata_ = {**row.metadata_, 'synthetic_revision':2}; db.commit()
        before = self.fingerprint()
        self.assertEqual(self.inspect(request, previous=previous).status, 'REJECTED')
        self.assertEqual(self.fingerprint(), before)

    def test_I04_foreign_principal_rejected(self):
        request = self.three_domain_request(); before = self.fingerprint()
        result = inspect_personalization(self.factory, AuthPrincipal(self.oid), request)
        self.assertEqual(result.status, 'FORBIDDEN'); self.assertEqual(self.fingerprint(), before)

    def test_V01_existing_relationship_validation_unchanged(self):
        import run_relationship_tests as existing
        existing.PASSED = 0
        existing.run_validation()
        self.observations['existing_assertions_passed'] = existing.PASSED


class SafeResult(unittest.TestResult):
    def __init__(self):
        super().__init__(); self.failfast = True; self.rows = []; self.started = None

    def startTest(self, test):
        super().startTest(test); self.started = time.monotonic()

    def record(self, test, status, error=None):
        row = dict(case=test._testMethodName,status=status,seconds=round(time.monotonic()-self.started,4),
                   observations=getattr(test, 'observations', {}))
        if error:
            row.update(exception_type=error[0].__name__,frames=[dict(file=Path(f.filename).name,function=f.name,line=f.lineno)
                for f in traceback.extract_tb(error[2])])
        self.rows.append(row)

    def addSuccess(self, test): super().addSuccess(test); self.record(test,'PASS')
    def addFailure(self, test, error):
        self.failures.append((test, 'redacted assertion failure')); self.stop(); self.record(test,'FAIL',error)
    def addError(self, test, error):
        self.errors.append((test, 'redacted exception')); self.stop(); self.record(test,'ERROR',error)


if __name__ == '__main__':
    names = sys.argv[2:] or sorted(k for k in NewCases.__dict__ if k.startswith('test_'))
    result = SafeResult()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(NewCases(name) for name in names).run(result)
    done = {row['case'] for row in result.rows}
    result.rows.extend(dict(case=name,status='NOT_RUN') for name in names if name not in done)
    counts = {s:sum(row['status']==s for row in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    report = dict(label=LABEL,cases=result.rows,counts=counts,safety=SAFE,
                  transport='SYNTHETIC_RAM_SQLITE_NOT_POSTGRESQL',original_frozen7='NOT_RUN',
                  acceptance_assertions_changed=False,fixture_source_changed=False)
    with (ROOT/'results'/f'{LABEL}.json').open('x',encoding='utf8') as f: json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps(dict(label=LABEL,counts=counts,safety=SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
