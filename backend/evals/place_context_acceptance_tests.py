"""D-1: source-bound Place contracts on guarded RAM/ASGI, not live-model NLP."""
import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys


def parent():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--subject-root')
    parser.add_argument('cases', nargs='*')
    args = parser.parse_args()
    out = Path(args.output).resolve()
    out.mkdir()
    (out / 'results').mkdir()
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1',
               PYTHONDONTWRITEBYTECODE='1', PYTHONIOENCODING='utf-8', NOIE_C_TEST_OUTPUT=str(out))
    if args.subject_root:
        env['NOIE_D1_SUBJECT_ROOT'] = str(Path(args.subject_root).resolve(strict=True))
    with (out / 'stdout.txt').open('x', encoding='utf8') as stdout, (out / 'stderr.txt').open('x', encoding='utf8') as stderr:
        child = subprocess.Popen([sys.executable, '-I', '-B', __file__, '--child', str(out), *args.cases],
                                 env=env, stdout=stdout, stderr=stderr)
        try:
            code = child.wait(timeout=180)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=10)
            code = 124
    (out / 'process.json').write_text(json.dumps(dict(exit=code, child_exited=child.poll() is not None,
                                                    retries=0)), encoding='utf8')
    print(json.dumps(dict(output=str(out), exit=code)))
    return code


def run():
    out = Path(sys.argv[2])
    requested = sys.argv[3:]
    subject = Path(os.environ.get('NOIE_D1_SUBJECT_ROOT', Path(__file__).resolve().parents[2]))
    sys.path.insert(0, str(subject / 'backend/evals'))
    from proposal_view_tests import build
    Base = build(subject)
    from contextlib import ExitStack
    from datetime import datetime, timedelta, timezone
    import hashlib
    import time
    import traceback
    import unittest
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from sqlalchemy import select, event
    import database
    import main
    import chat_agent_integration_service as integration
    import relationship_regression as safety
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from models import AgentAction, Message, PlaceEvent, Recommendation, DailyLifeEvent, GoalProgressEvent
    from agent.place_event_service import resolve_current_situation
    from agent.recommendation_context import load_recommendation_context
    from agent.lv4.read_providers import make_read_providers
    from agent.lv4.context_bridge import Lv4ContextBridge
    from agent.schemas import OrchestratorResult

    class Cases(Base):
        def setUp(self):
            super().setUp()
            writer = importlib.import_module('agent.record_place_event_executor')
            self.stack.enter_context(patch.object(writer, 'SessionLocal', self.factory))
            self.stack.enter_context(patch.dict(os.environ, NOIE_AUTH_ENABLED='true', NOIE_RATE_LIMIT_ENABLED='false'))
            original = self.app
            self.app = main.app
            self.stack.enter_context(patch.dict(main.app.dependency_overrides, {
                **original.dependency_overrides, require_core_principal: lambda: self.principal,
                main.resolve_auth_principal: lambda: self.principal}))
            self.now = datetime.now(timezone.utc)
            self.tick = 0
            self.observations = {}

        def fingerprint(self):
            with self.factory() as db:
                values = {table.name: sorted([dict(r) for r in db.execute(table.select()).mappings()],
                                            key=lambda r: str(r.get('id', '')))
                          for table in database.Base.metadata.sorted_tables}
            return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()

        def measured(self, name, function):
            sql = []
            def observe(conn, cursor, statement, *args):
                sql.append(' '.join(statement.split()))
            event.listen(self.engine, 'before_cursor_execute', observe)
            start = time.perf_counter()
            try:
                return function()
            finally:
                event.remove(self.engine, 'before_cursor_execute', observe)
                self.observations.setdefault('costs', []).append(dict(name=name, SQL=len(sql),
                    DML=sum(s.split()[0].upper() in {'INSERT', 'UPDATE', 'DELETE'} for s in sql),
                    milliseconds=round((time.perf_counter()-start)*1000, 3), trace=sql))

        def record(self, text, name, kind='context', preference=None, *, age=10):
            mid = self.call('POST', f'/conversations/{self.cid}/messages', dict(role='user', content=text)).json()['id']
            self.tick += 1
            with self.factory() as db:
                source = db.get(Message, UUID(mid))
                source.created_at = self.now - timedelta(minutes=age, seconds=50-self.tick)
                db.commit()
            candidate = dict(type='place', intent='record_place_event', mode='record', reason='Synthetic explicit report',
                confidence=.95, requires_confirmation=False, execution_order=1,
                arguments=dict(place_name=name, kind=kind, preference=preference, occurred_at=None))
            planned = self.call('POST', '/agent/tool-plan', dict(actions=[candidate]))
            self.assertEqual(planned.status_code, 200, planned.text)
            plan = planned.json()['plans'][0]
            saved = self.call('POST', '/agent/actions/plan', dict(user_id=str(self.uid),
                conversation_id=str(self.cid), message_id=mid, plans=[plan]))
            self.assertEqual(saved.status_code, 201, saved.text)
            action = saved.json()[0]
            response = self.call('POST', f"/agent/actions/{action['action_id']}/execute", dict(user_id=str(self.uid)))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['action']['status'], 'completed', response.text)
            # Read after the real commit; do not query with a pre-commit as_of.
            self.now = datetime.now(timezone.utc)
            result_id = UUID(response.json()['action']['result']['data']['place_event_id'])
            with self.factory() as db:
                row = db.get(PlaceEvent, result_id)
                self.assertIsNotNone(row)
                self.assertEqual((row.user_id, row.message_id), (self.uid, UUID(mid)))
            self.observations.setdefault('records', []).append(dict(text=text, action=action['action_id'],
                message=mid, place_event=str(row.id), kind=kind, response=response.json()))
            return row, action, UUID(mid)

        def state(self):
            with self.factory() as db:
                value = resolve_current_situation(db, self.uid, self.now)
            self.observations['state'] = value.model_dump(mode='json') if value else None
            return value

        def contexts(self, question='카페 갈까?'):
            before = self.fingerprint()
            legacy = self.measured('recommendation_context', lambda: load_recommendation_context(self.uid, self.now, question))
            bridge = self.measured('lv4_context', lambda: Lv4ContextBridge(make_read_providers(session_factory=self.factory)).build(
                user_id=self.uid, current_utterance=question, reference_time=self.now))
            self.assertEqual(self.fingerprint(), before, 'Readers must not change stored facts')
            self.observations.update(legacy=legacy.model_dump(mode='json'), lv4=bridge.model_dump(mode='json'))
            return legacy.places, bridge.context.places

        def test_T01_new_report_does_not_resurrect_relevant_old_place(self):
            self.record('지금 카페에 있어.', '카페', age=20)
            self.record('지금 도서관에 있어.', '도서관', age=5)
            self.assertEqual(self.state().place, '도서관')
            for rows in self.contexts():
                self.assertFalse(any((r.get('place_name') if isinstance(r, dict) else r.place_name) == '카페' for r in rows))

        def test_T02_departure_suppresses_old_current_context(self):
            self.record('지금 카페에서 공부 중이야.', '카페', age=20)
            self.record('이제 카페에서 나왔어.', '카페', age=5)
            self.assertEqual(self.state().reason, 'departed')
            for rows in self.contexts():
                self.assertFalse(rows)

        def test_T03_context_expiry(self):
            self.record('지금 카페에 있어.', '카페', age=121)
            self.assertIsNotNone(self.state())
            self.assertEqual(self.state().reason, 'expired')
            for rows in self.contexts():
                self.assertFalse(rows)

        def test_T04_departure_does_not_attribute_other_place_activity(self):
            self.record('지금 카페에서 공부 중이야.', '카페', age=20)
            self.record('지금 도서관에 있어.', '도서관', age=10)
            self.record('이제 도서관에서 나왔어.', '도서관', age=5)
            state = self.state()
            self.assertEqual(state.reason, 'departed')
            self.assertIsNone(state.last_reported_activity)

        def test_T05_pending_source_blocks_previous_place(self):
            self.record('지금 카페에 있어.', '카페', age=20)
            mid = self.message('지금 도서관에 있어.')
            with self.factory() as db:
                db.get(Message, mid).created_at = self.now - timedelta(minutes=1)
                db.commit()
            self.assertEqual(self.state().reason, 'pending')
            for rows in self.contexts():
                self.assertFalse(rows)

        def test_T06_preference_is_not_visit_or_current_position(self):
            self.record('카페는 좋아.', '카페', 'preference', 'like')
            self.record('도서관은 싫어.', '도서관', 'preference', 'dislike')
            self.record('어제 카페 다녀왔어.', '카페', 'visit')
            self.assertIsNone(self.state())
            for rows in self.contexts('카페 갈까 도서관 갈까?'):
                self.assertTrue(rows)
                preferences = {r['preference'] if isinstance(r, dict) else r.preference for r in rows}
                self.assertTrue({'like', 'dislike'}.issubset(preferences))
                for row in rows:
                    value = row if isinstance(row, dict) else row.model_dump()
                    if value['kind'] == 'visit':
                        self.assertIsNone(value['preference'])

        def test_T07_owner_and_invalid_read_no_writes(self):
            row, action, _ = self.record('오늘 카페 갔어.', '카페', 'visit')
            before = self.fingerprint()
            owner = self.call('GET', f'/place-events/{row.id}?user_id={self.uid}')
            self.assertEqual(owner.status_code, 200)
            self.assertEqual(owner.json()['id'], str(row.id))
            self.principal = AuthPrincipal(self.oid)
            self.assertEqual(self.call('GET', f'/place-events/{row.id}?user_id={self.uid}').status_code, 403)
            self.assertEqual(self.call('GET', f'/place-events/{row.id}?user_id={self.oid}').status_code, 404)
            self.assertEqual(self.call('GET', f'/place-events/{uuid4()}?user_id={self.oid}').status_code, 404)
            self.assertEqual(self.fingerprint(), before)

        def test_T08_replay_preserves_row_and_source(self):
            row, action, mid = self.record('오늘 카페 갔어.', '카페', 'visit')
            before = self.fingerprint()
            response = self.measured('completed_replay', lambda: self.call('POST',
                f"/agent/actions/{action['action_id']}/execute", dict(user_id=str(self.uid))))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertFalse(response.json()['executor_called'])
            self.assertEqual(self.fingerprint(), before)
            self.assertEqual((row.user_id, row.message_id), (self.uid, mid))
            self.assertEqual(len(self.rows(PlaceEvent)), 1)

        def test_T09_same_time_conflicting_reports_fail_closed(self):
            _, _, first = self.record('지금 카페에 있어.', '카페')
            _, _, second = self.record('지금 도서관에 있어.', '도서관')
            with self.factory() as db:
                db.get(Message, second).created_at = db.get(Message, first).created_at
                db.commit()
            self.assertEqual(self.state().reason, 'ambiguous_order')
            for rows in self.contexts():
                self.assertFalse(rows)

        def test_T10_source_restriction_does_not_revive_old_place(self):
            self.record('지금 카페에 있어.', '카페', age=20)
            _, _, mid = self.record('지금 도서관에 있어.', '도서관', age=5)
            from memory_use_policy_service import bind_provenance, update_policy, content_hash
            from memory_schemas import MemoryUsePolicyRequest
            from models import Memory, MemoryEvidence
            self.stack.enter_context(patch.dict(os.environ, NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                memory = Memory(user_id=self.uid, content=db.get(Message, mid).content, kind='fact', metadata_={})
                db.add(memory); db.flush()
                db.add(MemoryEvidence(memory_id=memory.id, message_id=mid)); db.flush()
                bind_provenance(db, memory); db.commit()
                update_policy(db, self.principal, memory.id, MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=memory.use_policy_revision, content_version=content_hash(memory.content),
                    action='RESTRICT', policy='PERSONALIZATION_RESTRICTED'))
            for rows in self.contexts():
                self.assertFalse(rows)

        def test_T11_current_place_evidence_and_binding_revalidated(self):
            row, _, mid = self.record('지금 카페에서 공부 중이야.', '카페')
            from agent.lv4.recommendation_context import RecommendationContext
            from agent.lv4.recommendation_specialist import prepare_evidence
            from agent.lv4.read_providers import read_evidence_links
            from agent.chat_recommendation_binding import SourceBinding, _source_snapshot, digest
            context = Lv4ContextBridge(make_read_providers(session_factory=self.factory)).build(
                user_id=self.uid, current_utterance='카페 갈까?', reference_time=self.now).context
            evidence = prepare_evidence(RecommendationContext(current_utterance='카페 갈까?',
                reference_time=self.now, places=context.places))
            evidence = [item for item in evidence if item.source_type == 'place']
            self.assertEqual(len(evidence), 1)
            links = read_evidence_links(session_factory=self.factory, user_id=self.uid, memories=[],
                evidence=evidence, reference_time=self.now, question='카페 갈까?')
            self.assertEqual(links[0].record_id, row.id)
            self.assertEqual(links[0].message_ids, (mid,))
            self.assertEqual(links[0].validity, 'VERIFIED_SOURCE')
            binding = SourceBinding(domain='place', evidence_ref=evidence[0].evidence_ref,
                owner_id=self.uid, record_id=row.id, message_ids=(mid,), snapshot_sha256=digest(links[0].snapshot),
                usage='SUPPLIED_TO_ADAPTER')
            with self.factory() as db:
                self.assertTrue(_source_snapshot(db, binding, self.now))
            self.record('지금 도서관에 있어.', '도서관', age=1)
            with self.factory() as db, self.assertRaises(ValueError):
                _source_snapshot(db, binding, self.now)
            self.observations.update(verified_record=str(row.id), verified_message=str(mid),
                old_binding_rejected=True, model_payload=evidence[0].model_dump(mode='json'))
            payload = json.loads(evidence[0].summary)
            self.assertFalse({'id', 'message_id', 'user_id', 'metadata', 'latitude', 'longitude'} & set(payload))

        def test_T12_changed_source_and_foreign_context_fail_closed(self):
            _, _, mid = self.record('지금 카페에 있어.', '카페')
            with self.factory() as db:
                db.get(Message, mid).content = '지금 도서관에 있어.'
                db.commit()
            self.assertEqual(self.state().reason, 'pending')
            for rows in self.contexts():
                self.assertFalse(rows)
            with self.factory() as db:
                self.assertIsNone(resolve_current_situation(db, self.oid, self.now))
            self.observations['mutation_scope'] = 'RAM source-integrity fault; not a new Place correction API'

        def test_T13_departure_preserves_same_stay_activity_only(self):
            self.record('지금 카페에서 공부 중이야.', '카페', age=20)
            self.record('이제 카페에서 나왔어.', '카페', age=5)
            self.assertEqual(self.state().last_reported_activity, '공부')
            self.assertIsNone(self.state().place)

        def test_T14_place_failure_is_rolled_back_and_retry_reuses_action(self):
            from agent.executor_registry import get_executor, register_executor
            writer = importlib.import_module('agent.record_place_event_executor')
            original = get_executor('record_place_event')
            def fail():
                raise RuntimeError('Synthetic Place precommit failure')
            def injected(context):
                return writer.record_place_event_executor(context, before_commit=fail)
            register_executor('record_place_event', injected)
            try:
                self.chat('오늘 카페 갔어.', dict(place_name='카페', kind='visit', preference=None, occurred_at=None))
                self.assertEqual(len(self.rows(PlaceEvent)), 0)
                action = self.rows(AgentAction)[0]
                self.assertEqual(action.status, 'failed')
            finally:
                register_executor('record_place_event', original)
            response = self.call('POST', f'/agent/actions/{action.action_id}/execute', dict(user_id=str(self.uid)))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['action']['status'], 'completed')
            self.assertEqual(len(self.rows(PlaceEvent)), 1)
            self.assertEqual(len(self.rows(AgentAction)), 1)
            self.assertEqual(len(self.rows(DailyLifeEvent)), 0)
            self.assertEqual(len(self.rows(GoalProgressEvent)), 0)
            self.observations['retry'] = response.json()

        def test_T15_existing_context_parser_does_not_infer_ambiguous_sources(self):
            from agent.place_schemas import explicit_context_statement
            valid = ['지금 카페에 있어.', '나는 지금 카페에 있어.', '지금 카페에서 공부 중이야.']
            invalid = ['내일 카페 갈 거야.', '어제 카페 다녀왔어.', '친구가 지금 카페에 있어.',
                       '"지금 카페에 있어."', '지금 카페에 있어?', '카페는 안 갔어.']
            self.assertTrue(all(explicit_context_statement(t) is not None for t in valid))
            self.assertTrue(all(explicit_context_statement(t) is None for t in invalid))
            self.observations.update(valid=valid, invalid=invalid, scope='Existing bounded resolver grammar, not general NLP')

        def test_T16_recommendation_reasoner_receives_place_evidence(self):
            self.record('지금 카페에 있어.', '카페')
            from agent.lv4.recommendation_specialist import RecommendationDecision
            from agent.recommendation_schemas import RecommendationArguments
            from evals.run_collaboration_pipeline_tests import pipeline
            received = []
            def fake(context, evidence):
                received.extend(evidence)
                return RecommendationDecision(recommendation=RecommendationArguments(
                    primary_action='카페를 후보로 살펴볼까요?', rationale='직접 보고된 장소만 참고합니다.',
                    confidence=.6, recommendation_kind='direct'),
                    used_evidence_refs=[item.evidence_ref for item in evidence][:12])
            context = Lv4ContextBridge(make_read_providers(session_factory=self.factory)).build(
                user_id=self.uid, current_utterance='카페 갈까?', reference_time=self.now).context
            before = self.fingerprint()
            result = pipeline(fake)[0].run(context)
            self.assertEqual(result.pipeline_status, 'COMPLETED')
            self.assertTrue(any(item.source_type == 'place' for item in received))
            self.assertEqual(self.fingerprint(), before)
            self.observations.update(pipeline=result.model_dump(mode='json'), model='Deterministic reasoner, not live model')

        def chat(self, text, arguments=None, request_id=None):
            actions = [] if arguments is None else [dict(type='place', intent='record_place_event', mode='record',
                reason='Synthetic model classification', confidence=.95, requires_confirmation=False,
                execution_order=1, arguments=arguments)]
            routing = OrchestratorResult(needs_action=bool(actions), actions=actions)
            view = dict(primary_axis=dict(like='Mid', dislike='Low'), emotion_axis={a:'Low' for a in 'FADJCGTR'}, state_summary='합성 상태')
            analysis = dict(input=text, user_view=view, admin_view=dict(primary_axis=dict(like=.4, dislike=.1),
                emotion_axis={a:.1 for a in 'FADJCGTR'}), source='rule_based')
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='false', NOIE_LV4_SHADOW_ENABLED='0'))
                stack.enter_context(patch.object(main, 'retrieve_relevant_memories_safe', return_value=[]))
                stack.enter_context(patch.object(main, 'analyze_text', return_value=(analysis, 'rule_based')))
                stack.enter_context(patch.object(main, 'generate_chat_reply_with_openai', return_value='보고한 내용을 확인했어요.'))
                stack.enter_context(patch.object(main, 'prepare_chat_recommendation', integration.prepare_chat_recommendation))
                stack.enter_context(patch.object(integration, 'orchestrate_with_openai', return_value=routing))
                stack.enter_context(patch.object(integration, 'retrieve_relevant_memories_safe', return_value=[]))
                stack.enter_context(patch.object(main, 'run_memory_extraction_background', return_value=None))
                stack.enter_context(patch.object(main, 'run_chat_agent_integration', integration.run_chat_agent_integration))
                stack.enter_context(patch.object(main, 'schedule_shadow', return_value=None))
                response = self.call('POST', '/chat', dict(text=text, request_id=str(request_id or uuid4())))
            self.observations.setdefault('chat', []).append(dict(input=text, model_mode='synthetic routing replay',
                arguments=arguments, http=response.status_code, response=response.json(), places=len(self.rows(PlaceEvent))))
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        def test_C01_chat_records_exact_source_and_replay(self):
            request = uuid4()
            args = dict(place_name='카페', kind='context', preference=None, occurred_at=None)
            first = self.chat('지금 카페에 있어.', args, request)
            self.assertEqual(len(self.rows(PlaceEvent)), 1)
            row = self.rows(PlaceEvent)[0]
            self.assertEqual(str(row.message_id), first['user_message_id'])
            before = self.fingerprint()
            self.assertEqual(self.chat('지금 카페에 있어.', args, request), first)
            self.assertEqual(self.fingerprint(), before)
            self.assertEqual(len(self.rows(Recommendation)), 0)
            self.assertEqual(len(self.rows(DailyLifeEvent)), 0)
            self.assertEqual(len(self.rows(GoalProgressEvent)), 0)

        def test_C02_semantic_replay_matrix_not_model_classification(self):
            samples = [('어제 도서관에 다녀왔어.', '도서관', 'visit', None),
                ('도서관을 방문했어.', '도서관', 'visit', None),
                ('지금 카페에서 공부 중이야.', '카페', 'context', None),
                ('카페가 좋아.', '카페', 'preference', 'like'),
                ('카페는 싫어.', '카페', 'preference', 'dislike'),
                ('내일 도서관 갈 거야.', None, None, None), ('카페 안 갔어.', None, None, None),
                ('친구가 카페 갔대.', None, None, None), ('카페에 갔어?', None, None, None),
                ('카페라는 단어를 읽었어.', None, None, None), ('거기 갔어.', None, None, None),
                ('"카페 갔어"라는 예문이야.', None, None, None),
                ('어제 도서관 갔고 내일 카페 갈 거야.', '도서관', 'visit', None)]
            for text, name, kind, preference in samples:
                before = len(self.rows(PlaceEvent))
                args = None if name is None else dict(place_name=name, kind=kind, preference=preference, occurred_at=None)
                with self.subTest(text=text):
                    self.chat(text, args)
                    self.assertEqual(len(self.rows(PlaceEvent)), before + int(args is not None))
            for model in (Recommendation, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [])

        def test_V01_existing_place_argument_contract(self):
            from run_place_tests import run_validation
            run_validation()

        def assert_no_other_domain_writes(self):
            for model in (Recommendation, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [])

        def test_L01_multiple_past_places_bind_only_current_source(self):
            text = '어제 작업실에 있었어. 아까 카페에 있었어. 현재 도서관에 있어.'
            response = self.chat(text, dict(place_name='도서관', kind='context', preference=None, occurred_at=None))
            rows = self.rows(PlaceEvent)
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0].place_name, rows[0].kind, str(rows[0].message_id)),
                             ('도서관', 'context', response['user_message_id']))
            self.now = datetime.now(timezone.utc)
            self.assertEqual(self.state().place, '도서관')
            # A location mention alone does not authorize recommendation context reads.
            for places in self.contexts('작업실 카페 도서관 중 어디에 있을까?'):
                self.assertEqual(places, [])
            for places in self.contexts('카페 갈까 도서관 갈까?'):
                self.assertEqual([r['place_name'] if isinstance(r, dict) else r.place_name for r in places], ['도서관'])
            self.assert_no_other_domain_writes()

        def test_L02_past_visit_and_future_plan_do_not_move_current_place(self):
            self.record('지금 연구실에 있어.', '연구실')
            text = '어제 도서관에 있었어. 내일 카페에 있을 거야.'
            response = self.chat(text, dict(place_name='도서관', kind='visit', preference=None, occurred_at=None))
            self.now = datetime.now(timezone.utc)
            self.assertEqual(self.state().place, '연구실')
            rows = self.rows(PlaceEvent)
            self.assertEqual(sorted((r.place_name, r.kind) for r in rows), [('도서관', 'visit'), ('연구실', 'context')])
            visit = next(r for r in rows if r.kind == 'visit')
            self.assertEqual(str(visit.message_id), response['user_message_id'])
            self.assertIsNone(visit.occurred_at)
            self.assertIsNone(visit.preference)
            self.assert_no_other_domain_writes()

        def test_L03_followup_reference_does_not_invent_a_new_report(self):
            original, _, mid = self.record('지금 도서관에 있어.', '도서관')
            before = self.state().model_dump(mode='json')
            texts = ['거기에 도착했어.', '거기는 지금 어때?', '현재 카페에 있다면 좋겠어.',
                     '친구가 지금 카페에 있어.', '"현재 카페에 있어."라는 예문이야.']
            for text in texts:
                self.chat(text)
                self.now = datetime.now(timezone.utc)
                self.assertEqual(self.state().model_dump(mode='json'), before, text)
                self.assertEqual([(r.id, r.message_id) for r in self.rows(PlaceEvent)], [(original.id, mid)])
            self.observations['reference_scope'] = 'Previous explicit report retained; no new deictic target inferred'
            self.assert_no_other_domain_writes()

        def test_L04_preference_followup_is_not_current_location(self):
            self.record('지금 도서관에 있어.', '도서관')
            response = self.chat('카페는 좋아.', dict(place_name='카페', kind='preference', preference='like', occurred_at=None))
            self.now = datetime.now(timezone.utc)
            self.assertEqual(self.state().place, '도서관')
            rows = self.rows(PlaceEvent)
            self.assertEqual(len(rows), 2)
            preference = next(r for r in rows if r.kind == 'preference')
            self.assertEqual((preference.place_name, preference.preference, str(preference.message_id)),
                             ('카페', 'like', response['user_message_id']))
            for places in self.contexts('카페 갈까 도서관에 있을까?'):
                values = [r if isinstance(r, dict) else r.model_dump() for r in places]
                self.assertTrue(any(r['kind'] == 'preference' and r['place_name'] == '카페' and r['preference'] == 'like' for r in values))
                self.assertTrue(any(r['kind'] == 'context' and r['place_name'] == '도서관' for r in values))
            self.assert_no_other_domain_writes()

        def test_R01_existing_place_bridge_and_critic_regressions(self):
            from run_context_bridge_tests import BridgeTests
            names = ['test_empty_place', 'test_place_limit', 'test_non_place_question_skips_provider',
                'test_old_irrelevant_place', 'test_explicit_named_place', 'test_pipeline_place_integration',
                'test_pipeline_without_place', 'test_place_schema_invalid', 'test_old_place_critic',
                'test_explicit_preference_critic_pass', 'test_critic_place_boundaries']
            suite = unittest.TestSuite(BridgeTests(name) for name in names)
            result = unittest.TestResult()
            suite.run(result)
            self.observations.update(cases=names, failures=result.failures, errors=result.errors,
                tests_run=result.testsRun)
            self.assertTrue(result.wasSuccessful(), str(result.failures + result.errors))

    available = [name for name in Cases.__dict__ if name.startswith('test_')]
    if any(name not in available for name in requested):
        raise ValueError('Only explicitly defined D-1 cases may be selected')
    names = requested or sorted(available)
    results = []
    for name in names:
        case = Cases(name)
        started = time.perf_counter()
        failure = None
        try:
            case.setUp()
            getattr(case, name)()
        except Exception:
            failure = traceback.format_exc()
        finally:
            if hasattr(case, 'stack'):
                try:
                    case.tearDown()
                    case.doCleanups()
                except Exception:
                    failure = (failure or '') + traceback.format_exc()
        results.append(dict(id=name, status='FAIL' if failure else 'PASS', error=failure,
                            observations=case.observations, milliseconds=round((time.perf_counter()-started)*1000, 3)))
        print(name, results[-1]['status'], flush=True)
    payload = dict(subject=str(subject), results=results, guards=safety.SAFE, actual_model='NOT_RUN',
                   semantic_classification='Synthetic routing replay only; live Orchestrator NLP is NOT_RUN')
    (out / 'EVIDENCE.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(row['status'] != 'PASS' for row in results))


if __name__ == '__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent())
