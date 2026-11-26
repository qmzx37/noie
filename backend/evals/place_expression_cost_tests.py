"""D-1 polite-report regression and real /chat read-cost tracing; no live LLM."""
import json
from pathlib import Path
import sys


def run():
    out, subject, selected = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    sys.path.insert(0, str(subject / 'backend/evals'))
    from proposal_view_tests import build
    Base = build(subject)
    import importlib
    import inspect
    import os
    import traceback
    from contextlib import ExitStack
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from sqlalchemy import event
    import main
    import chat_agent_integration_service as integration
    import lv4_production_service as production
    import relationship_regression as safety
    from auth_ownership import require_core_principal
    from models import Message, PlaceEvent, Recommendation, DailyLifeEvent, GoalProgressEvent
    from agent import place_event_service as places
    from agent.lv4 import read_providers
    from agent.lv4.context_bridge import Lv4ContextBridge
    from agent.lv4.recommendation_specialist import RecommendationDecision
    from agent.recommendation_context import load_recommendation_context
    from agent.recommendation_schemas import RecommendationArguments
    from agent.schemas import OrchestratorResult

    class Cases(Base):
        def setUp(self):
            super().setUp()
            self.stack.enter_context(patch.object(importlib.import_module('agent.record_place_event_executor'), 'SessionLocal', self.factory))
            original = self.app
            self.app = main.app
            self.stack.enter_context(patch.dict(self.app.dependency_overrides, {
                **original.dependency_overrides, require_core_principal: lambda: self.principal,
                main.resolve_auth_principal: lambda: self.principal}))
            self.stack.enter_context(patch.dict(os.environ, NOIE_AUTH_ENABLED='true', NOIE_RATE_LIMIT_ENABLED='false'))
            self.observations = {}

        def record(self, text, name, kind='context'):
            response = self.call('POST', f'/conversations/{self.cid}/messages', dict(role='user', content=text))
            self.assertEqual(response.status_code, 201, response.text)
            mid = UUID(response.json()['id'])
            # Separate source instants, leaving database and record timestamps intact.
            with self.factory() as db:
                db.get(Message, mid).created_at = datetime.now(timezone.utc) - timedelta(minutes=2)
                db.commit()
            candidate = dict(type='place', intent='record_place_event', mode='record', reason='Synthetic routing replay',
                confidence=.95, requires_confirmation=False, execution_order=1,
                arguments=dict(place_name=name, kind=kind, preference=None, occurred_at=None))
            plan = self.call('POST', '/agent/tool-plan', dict(actions=[candidate]))
            self.assertEqual(plan.status_code, 200, plan.text)
            action = self.call('POST', '/agent/actions/plan', dict(user_id=str(self.uid),
                conversation_id=str(self.cid), message_id=str(mid), plans=plan.json()['plans']))
            self.assertEqual(action.status_code, 201, action.text)
            response = self.call('POST', f"/agent/actions/{action.json()[0]['action_id']}/execute", dict(user_id=str(self.uid)))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['action']['status'], 'completed', response.text)
            rid = UUID(response.json()['action']['result']['data']['place_event_id'])
            with self.factory() as db:
                row = db.get(PlaceEvent, rid)
                self.assertEqual((row.user_id, row.message_id, row.place_name), (self.uid, mid, name))
                source = db.get(Message, mid)
                self.observations.setdefault('records', []).append(dict(text=source.content, message=str(mid),
                    place_event=str(rid), kind=row.kind, time=source.created_at.isoformat(), response=response.json()))
            return rid, mid

        def state(self):
            with self.factory() as db:
                state = places.resolve_current_situation(db, self.uid, datetime.now(timezone.utc))
                self.observations.setdefault('states', []).append(state.model_dump(mode='json') if state else None)
                return state

        def test_PE01_polite_current_report(self):
            self.record('지금 도서관에 있어요.', '도서관')
            state = self.state()
            self.assertEqual((state.reason, state.place), ('reported', '도서관'))

        def test_PE02_polite_departure(self):
            self.record('지금 카페에서 공부 중이야.', '카페')
            self.record('이제 카페에서 나왔어요.', '카페')
            state = self.state()
            self.assertEqual((state.reason, state.place, state.last_reported_activity), ('departed', None, '공부'))

        def test_PE03_polite_pending_report_cannot_revive_old_place(self):
            self.record('지금 카페에 있어.', '카페')
            mid = self.message('지금 도서관에 있어요.')
            with self.factory() as db:
                db.get(Message, mid).created_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()
            state = self.state()
            self.assertEqual((state.reason, state.place), ('pending', None))
            now = datetime.now(timezone.utc)
            self.assertEqual(load_recommendation_context(self.uid, now, '카페 갈까?').places, [])
            context = Lv4ContextBridge(read_providers.make_read_providers(session_factory=self.factory)).build(
                user_id=self.uid, current_utterance='카페 갈까?', reference_time=now)
            self.assertEqual(context.context.places, [])

        def test_PE04_inflection_is_not_subject_or_tense_authority(self):
            from agent.place_schemas import explicit_context_statement
            for name in ('공공 도서관', '연구실', '작업실'):
                with self.subTest(name=name):
                    self.assertEqual(explicit_context_statement(f'저는 지금 {name}에 있어요.')['place'], name)
                    self.assertEqual(explicit_context_statement(f'이제 {name}에서 나왔어요.')['place'], name)
            rejected = ['내일 도서관에 있을 거예요.', '어제 도서관에 있었어요.', '친구가 지금 도서관에 있어요.',
                '"지금 도서관에 있어요."', '지금 도서관에 있어요?', '지금 도서관에 안 있어요.',
                '지금 도서관에 있다고 했어요.', '지금 도서관에 있어요. 내일 카페 갈 거예요.']
            self.assertTrue(all(explicit_context_statement(text) is None for text in rejected))
            self.observations['rejected_inputs'] = rejected

        def test_PE05_generalized_forms_use_current_owned_report(self):
            samples = ['현재 도서관에 있어.', '지금 도서관에 도착했어.', '지금 도서관에 있습니다.']
            for text in samples:
                self.record(text, '도서관')
                self.assertEqual((self.state().reason, self.state().place), ('reported', '도서관'))
            self.observations['coverage'] = 'Approved generalization replaces the earlier pending-only coverage expectation; raw sources remain unchanged'

        def test_PE06_chat_polite_source_reaches_followup_context(self):
            text = '저는 지금 연구실에 있어요.'
            routing = OrchestratorResult(needs_action=True, actions=[dict(type='place', intent='record_place_event',
                mode='record', reason='Synthetic classification, not live-model inference', confidence=.95,
                requires_confirmation=False, execution_order=1,
                arguments=dict(place_name='연구실', kind='context', preference=None, occurred_at=None))])
            view = dict(primary_axis=dict(like='Mid', dislike='Low'), emotion_axis={a:'Low' for a in 'FADJCGTR'}, state_summary='합성 상태')
            analysis = dict(input=text, user_view=view, admin_view=dict(primary_axis=dict(like=.4, dislike=.1),
                emotion_axis={a:.1 for a in 'FADJCGTR'}), source='rule_based')
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='false', NOIE_LV4_SHADOW_ENABLED='0'))
                stack.enter_context(patch.object(main, 'analyze_text', return_value=(analysis, 'rule_based')))
                stack.enter_context(patch.object(main, 'generate_chat_reply_with_openai', return_value='현재 보고 내용을 확인했어요.'))
                stack.enter_context(patch.object(main, 'retrieve_relevant_memories_safe', return_value=[]))
                stack.enter_context(patch.object(main, 'prepare_chat_recommendation', integration.prepare_chat_recommendation))
                stack.enter_context(patch.object(integration, 'orchestrate_with_openai', return_value=routing))
                stack.enter_context(patch.object(main, 'run_memory_extraction_background', return_value=None))
                stack.enter_context(patch.object(main, 'run_chat_agent_integration', integration.run_chat_agent_integration))
                stack.enter_context(patch.object(main, 'schedule_shadow', return_value=None))
                response = self.call('POST', '/chat', dict(text=text, request_id=str(uuid4())))
            self.assertEqual(response.status_code, 200, response.text)
            row = self.rows(PlaceEvent)[0]
            self.assertEqual(str(row.message_id), response.json()['user_message_id'])
            self.assertEqual(self.state().place, '연구실')
            self.assertEqual(self.state().basis, 'explicit_user_report')
            # A different, supported place-selection question can use only relevant facts.
            context = Lv4ContextBridge(read_providers.make_read_providers(session_factory=self.factory)).build(
                user_id=self.uid, current_utterance='연구실에 있을까 카페 갈까?', reference_time=datetime.now(timezone.utc))
            self.assertTrue(any(item.place_name == '연구실' for item in context.context.places))
            for model in (Recommendation, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [])
            self.observations.update(response=response.json(), place_event=str(row.id),
                context=context.model_dump(mode='json'), model_mode='Synthetic routing replay')

        def test_PC01_same_request_sessions_and_model_boundaries(self):
            self.record('지금 카페에 있어.', '카페')
            sql, calls, chronology, sessions = [], [], [], []
            def session_id(db):
                if not any(item is db for item in sessions):
                    sessions.append(db)
                return next(i+1 for i, item in enumerate(sessions) if item is db)
            def observe(conn, cursor, statement, *args):
                sql.append(' '.join(statement.split()))
            original = places.resolve_current_situation
            def resolve(db, user, at):
                consumer = inspect.currentframe().f_back.f_code.co_name
                entry = dict(consumer=consumer, session=session_id(db), as_of=at.isoformat(),
                    sequence=len(chronology), query_start=len(sql))
                chronology.append(dict(event='resolver', **entry))
                value = original(db, user, at)
                entry.update(SQL=len(sql)-entry['query_start'], reason=value.reason if value else None)
                calls.append(entry)
                return value
            recommendation = RecommendationArguments(primary_action='카페에서 쉬어볼까요?',
                rationale='직접 보고된 장소만 선택 후보로 참고합니다.', confidence=.7, recommendation_kind='direct')
            def route(text, *args, **kwargs):
                chronology.append(dict(event='synthetic_orchestrator', recommendation_context=bool(kwargs.get('recommendation_context'))))
                return OrchestratorResult(needs_action=True, actions=[dict(type='recommendation', intent='suggest_recommendation',
                    mode='suggest', reason='Synthetic cost probe', confidence=.7, requires_confirmation=False,
                    execution_order=1, arguments=recommendation.model_dump())])
            def reasoner(context, evidence):
                chronology.append(dict(event='synthetic_lv4_reasoner'))
                return RecommendationDecision(recommendation=None, used_evidence_refs=[item.evidence_ref for item in evidence])
            text = '카페 갈까?'
            view = dict(primary_axis=dict(like='Mid', dislike='Low'), emotion_axis={a:'Low' for a in 'FADJCGTR'}, state_summary='합성 상태')
            analysis = dict(input=text, user_view=view, admin_view=dict(primary_axis=dict(like=.4, dislike=.1),
                emotion_axis={a:.1 for a in 'FADJCGTR'}), source='rule_based')
            event.listen(self.engine, 'before_cursor_execute', observe)
            try:
                with ExitStack() as stack:
                    stack.enter_context(patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='true', NOIE_LV4_SHADOW_ENABLED='0'))
                    stack.enter_context(patch.object(places, 'resolve_current_situation', resolve))
                    stack.enter_context(patch.object(read_providers, 'resolve_current_situation', resolve))
                    stack.enter_context(patch.object(main, 'analyze_text', return_value=(analysis, 'rule_based')))
                    stack.enter_context(patch.object(main, 'generate_chat_reply_with_openai', return_value='현재 질문을 확인했어요.'))
                    stack.enter_context(patch.object(main, 'retrieve_relevant_memories_safe', return_value=[]))
                    stack.enter_context(patch.object(main, 'prepare_chat_recommendation', integration.prepare_chat_recommendation))
                    stack.enter_context(patch.object(integration, 'orchestrate_with_openai', side_effect=route))
                    stack.enter_context(patch.object(main, 'run_memory_extraction_background', return_value=None))
                    stack.enter_context(patch.object(main, 'run_chat_agent_integration', integration.run_chat_agent_integration))
                    stack.enter_context(patch.object(main, 'schedule_shadow', return_value=None))
                    stack.enter_context(patch.object(production, 'OpenAIRecommendationAdapter', return_value=reasoner))
                    response = self.call('POST', '/chat', dict(text=text, request_id=str(uuid4())))
            finally:
                event.remove(self.engine, 'before_cursor_execute', observe)
            self.observations.update(http=response.status_code, response=response.json(), resolver_calls=calls,
                chronology=chronology, sql_trace=sql, total_SQL=len(sql), session_count=len(sessions),
                model_mode='Synthetic model callbacks; actual product /chat and readers')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(any(c['consumer'] == 'load_recommendation_context' for c in calls))
            self.assertTrue(any(c['consumer'] == 'read' for c in calls))
            self.assertTrue(any(e['event'] == 'synthetic_lv4_reasoner' for e in chronology))
            self.assertEqual(len({c['session'] for c in calls}), len(calls), 'Trace must distinguish genuinely separate reader sessions')
            for model in (Recommendation, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [])

    available = [name for name in Cases.__dict__ if name.startswith('test_')]
    if any(name not in available for name in selected):
        raise ValueError('Unknown D1 expression/cost case')
    results = []
    for name in selected or sorted(available):
        case, error = Cases(name), None
        try:
            case.setUp()
            getattr(case, name)()
        except Exception:
            error = traceback.format_exc()
        finally:
            if hasattr(case, 'stack'):
                case.tearDown()
                case.doCleanups()
        results.append(dict(id=name, status='FAIL' if error else 'PASS', error=error, observations=case.observations))
        print(name, results[-1]['status'], flush=True)
    unsafe = any(safety.SAFE[key] for key in ('network_attempts', 'subprocess_attempts',
        'non_ram_database_attempts', 'environment_file_attempts', 'paid_calls'))
    (out / 'EVIDENCE.json').write_text(json.dumps(dict(results=results, guards=safety.SAFE, isolation_pass=not unsafe,
        actual_model='NOT_RUN', subject=str(subject)), ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(unsafe or any(item['status'] != 'PASS' for item in results))


if __name__ == '__main__':
    if '--child' in sys.argv:
        raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
