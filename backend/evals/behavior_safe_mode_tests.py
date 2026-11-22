"""Safe-mode contracts on real RAM ASGI; unsupported proposal loss stays a raw failure."""
import ast
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
BAD = '백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.'
TEXT = '백업 복구를 시도한 적 없어. 확인할 순서를 추천해줘.'


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    frozen = (out.parent / 'INPUTS.json').read_bytes()
    inputs = json.loads(frozen)
    source = Path(inputs['baseline_source']).read_bytes()
    if hashlib.sha256(source).hexdigest() != inputs['baseline_source_sha256']:
        raise ValueError('BASELINE_SOURCE_CHANGED')
    from proposal_view_tests import build
    Base = build(subject)
    import os
    import time
    import unittest
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import event, select
    from models import Recommendation, AgentAction, Message, ChatRequestRecord
    import main
    import lv4_production_service as production
    import chat_recovery_service as recovery
    import chat_request_lifecycle as lifecycle
    from agent.recommendation_schemas import PreparedChatRecommendation, RecommendationArguments, RecommendationContext

    # Generate historical RAM fixtures with the actual adopted pre-policy function,
    # not a return-True guard mock and never by modifying a sealed response.
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == '_future_suggest_operation')
    namespace = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), inputs['baseline_source'], 'exec'), production.__dict__, namespace)
    old_future = namespace['_future_suggest_operation']

    class Cases(Base):
        def no_effect(self, response, candidate=BAD):
            value = self.assert_published(response)
            self.observations.update(response=value, audit=self.audit())
            self.assertNotIn(candidate, value['reply'])
            self.assertIn('보류', value['reply'])
            self.assertEqual(self.audit()['recommendations'], 0)
            self.assertEqual(self.audit()['actions'], 0)
            self.assertEqual((self.audit()['daily'], self.audit()['progress']), (0, 0))
            return value

        def historical(self, failed=False):
            request = uuid4()
            with patch.object(production, '_future_suggest_operation', old_future):
                if failed:
                    from fastapi import HTTPException
                    def fail(context, *args, **kwargs):
                        main.mark_chat_request_failed(context)
                        raise HTTPException(503, 'synthetic publication failure')
                    with patch.object(main, 'complete_chat_request', side_effect=fail):
                        response = self.send(TEXT, candidate=BAD, request_id=request)
                    self.assertEqual(response.status_code, 503)
                else:
                    self.assertIn(BAD, self.assert_published(self.send(TEXT, candidate=BAD, request_id=request))['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.last_context = None
            return request

        def historical_material(self):
            with self.factory() as db:
                return {model.__tablename__: [dict(r) for r in db.execute(model.__table__.select()).mappings()]
                    for model in (Recommendation, AgentAction, ChatRequestRecord, Message)}

        def test_SM01_fresh_false_premise_not_published_or_saved(self):
            self.no_effect(self.send(TEXT, candidate=BAD))

        def test_SM02_neutral_duplicate_cannot_reexpose(self):
            request = uuid4()
            first = self.no_effect(self.send(TEXT, candidate=BAD, request_id=request))
            calls = len(self.captured)
            self.last_context = None
            second = self.no_effect(self.send(TEXT, candidate=BAD, request_id=request))
            self.assertEqual(first, second)
            self.assertEqual(len(self.captured), calls)

        def test_SM03_old_complete_cache_rejected_without_rewrite(self):
            request = self.historical()
            before = self.historical_material()
            calls = len(self.captured)
            response = self.send(TEXT, candidate=BAD, request_id=request)
            self.observations.update(http=response.status_code, response=response.json(), stored_rows=1)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertNotIn(BAD, response.text)
            self.assertEqual(len(self.captured), calls)
            self.assertEqual(before, self.historical_material())

        def test_SM04_old_failed_recovery_rejected_without_rewrite(self):
            config = dict(NOIE_CHAT_RECOVERY_ENABLED='1', NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300', NOIE_CHAT_LEASE_ENABLED='1',
                NOIE_CHAT_LEASE_SECONDS='60', NOIE_CHAT_HEARTBEAT_SECONDS='10')
            now = lambda db: datetime.now(timezone.utc)
            with patch.dict(os.environ, config), patch.object(lifecycle, 'database_now', side_effect=now), \
                    patch.object(recovery, 'database_now', side_effect=now):
                request = self.historical(failed=True)
                before = self.historical_material()
                with self.assertRaises(recovery.RecoveryRejected) as raised:
                    recovery.recover_chat_request(self.principal, request)
                self.observations.update(reason=str(raised.exception), stored_rows=1, RAM_clock='aware fixture, not PostgreSQL')
                self.assertEqual(before, self.historical_material())

        def prepare(self, mid, request_id, memories, **kwargs):
            with self.factory() as db:
                text = db.get(Message, mid).content
            args = RecommendationArguments(primary_action=BAD, rationale='현재 선택 후보입니다.', confidence=.7, recommendation_kind='direct')
            prepared = PreparedChatRecommendation(user_id=self.uid, conversation_id=self.last_context.conversation_id,
                message_id=mid, request_id=request_id, source_sha256=hashlib.sha256(text.encode()).hexdigest(),
                arguments=args, confidence=.7, context=RecommendationContext(as_of=datetime.now(timezone.utc)))
            return SimpleNamespace(_prepared_chat_recommendation=prepared), None

        def test_SM05_technical_fallback_cannot_reexpose(self):
            def unavailable():
                error = RuntimeError('synthetic adapter failure')
                error._lv4_boundary = 'OpenAI adapter'
                error._lv4_code = 'adapter_call_failed'
                raise error
            self.no_effect(self.send(TEXT, candidate=BAD, during_model=unavailable, prepare=self.prepare))

        def test_SM06_plain_chat_not_blocked(self):
            replies = []
            for text in ('잠깐 이야기하고 싶어.', '백업 복구를 시도한 적 없어.'):
                value = self.assert_published(self.send(text))
                self.assertEqual(value['reply'], '현재 보고 내용을 확인했어요.')
                self.assertEqual(self.rows(Recommendation), [])
                self.assertEqual(len(self.captured), 0)
                replies.append(value)
            self.observations.update(responses=replies)

        def test_SM07_verified_user_report_ack_preserved(self):
            value = self.assert_published(self.send('오늘 운동했어. 다음은 뭘할까?', candidate='운동했어요.'))
            self.assertIn('운동했다고 말씀하신 보고', value['reply'])
            self.assertNotIn('보류', value['reply'])
            self.assertEqual(self.rows(Recommendation), [])
            self.observations.update(response=value)

        def test_SM08_supported_short_suggest_preserved(self):
            value = self.assert_published(self.send())
            self.assertIn('개발해볼까요?', value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.assertEqual((self.audit()['daily'], self.audit()['progress']), (0, 0))
            record = self.rows(Recommendation)[0]
            before = self.historical_material()
            response = self.call('GET', f'/recommendations/{record.id}?user_id={self.uid}')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['primary_action'], '개발해볼까요?')
            from agent.action_router import router
            self.app.include_router(router)
            action = self.rows(AgentAction)[0]
            self.assertEqual(self.call('GET', f'/agent/actions/{action.action_id}?user_id={self.uid}').status_code, 200)
            self.assertEqual(before, self.historical_material())
            self.observations.update(response=value, audit=self.audit())

        def mutate_receipt(self, owner=False):
            request = uuid4()
            self.assert_published(self.send(request_id=request))
            with self.factory() as db:
                if owner:
                    db.scalar(select(AgentAction)).user_id = self.oid
                else:
                    db.scalar(select(Recommendation)).message_id = self.mid
                db.commit()
            calls = len(self.captured)
            response = self.send(request_id=request)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(len(self.captured), calls)
            self.observations.update(http=response.status_code)

        def test_SM09_foreign_receipt_rejected(self): self.mutate_receipt(True)
        def test_SM10_wrong_target_receipt_rejected(self): self.mutate_receipt()
        def test_SM11_corrected_daily_rejected(self): self.daily_revision('correct')
        def test_SM12_withdrawn_daily_rejected(self): self.daily_revision('withdraw')

        def test_SM13_legacy_origin_cannot_bypass(self):
            with patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='0'):
                self.no_effect(self.send(TEXT, candidate=BAD, prepare=self.prepare))

        def test_SM14_storage_boundary_rejects_before_writes(self):
            # Valid source/context, but an unadmitted new candidate must not reach the writer.
            arguments = RecommendationArguments(primary_action=BAD, rationale='기존 제안을 선택 후보로 정리했습니다. 최종 선택은 사용자에게 있습니다.',
                confidence=.7, recommendation_kind='direct')
            reply = arguments.rationale + '\n- 선택 후보: ' + BAD
            from chat_agent_integration_service import stage_final_chat_recommendation
            observed = {}
            def attempt():
                observed['before'] = self.audit()
                try:
                    stage_final_chat_recommendation(self.last_context, arguments, reply, 'lv4', dict(status='ADOPTED', source='lv4'))
                except Exception as error:
                    observed['error'] = type(error).__name__
                observed['after'] = self.audit()
            response = self.send(during_model=attempt)
            self.observations.update(storage_attempt=observed, final_http=response.status_code)
            self.assertEqual(observed.get('error'), 'ValueError', observed)
            self.assertEqual(observed['before'], observed['after'])

        def test_SM15_old_recommendation_read_cannot_reexpose(self):
            self.historical()
            before = self.historical_material()
            record = self.rows(Recommendation)[0]
            one = self.call('GET', f'/recommendations/{record.id}?user_id={self.uid}')
            listing = self.call('GET', f'/users/{self.uid}/recommendations')
            self.observations.update(detail_http=one.status_code, list_http=listing.status_code,
                detail=one.json(), listing=listing.json())
            self.assertEqual(one.status_code, 404, one.text)
            self.assertEqual(listing.status_code, 200, listing.text)
            self.assertEqual(listing.json(), [])
            self.assertEqual(before, self.historical_material())

        def test_SM16_supported_technical_fallback_preserved(self):
            def prepare(*args, **kwargs):
                routing, text = self.prepare(*args, **kwargs)
                prepared = routing._prepared_chat_recommendation
                routing._prepared_chat_recommendation = prepared.model_copy(update={
                    'arguments': prepared.arguments.model_copy(update={'primary_action': '개발해볼까요?'})})
                return routing, text
            def unavailable():
                error = RuntimeError('synthetic adapter failure')
                error._lv4_boundary = 'OpenAI adapter'
                error._lv4_code = 'adapter_call_failed'
                raise error
            value = self.assert_published(self.send(TEXT, during_model=unavailable, prepare=prepare))
            self.assertIn('개발해볼까요?', value['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.assertEqual(self.rows(Recommendation)[0].metadata_['chat_delivery']['reply_source'], 'lv3')
            self.observations.update(response=value)

        def test_SM17_old_action_read_cannot_reexpose(self):
            self.historical()
            before = self.historical_material()
            from agent.action_router import router
            self.app.include_router(router)
            action = self.rows(AgentAction)[0]
            one = self.call('GET', f'/agent/actions/{action.action_id}?user_id={self.uid}')
            listing = self.call('GET', f'/users/{self.uid}/agent-actions')
            self.observations.update(detail_http=one.status_code, list_http=listing.status_code,
                detail=one.json(), listing=listing.json())
            self.assertEqual(one.status_code, 404, one.text)
            self.assertEqual(listing.status_code, 200, listing.text)
            self.assertEqual(listing.json(), [])
            self.assertEqual(before, self.historical_material())

        def test_cost(self):
            self.test_BR19_read_and_final_delivery_sql_metrics()
            request = uuid4()
            first = self.assert_published(self.send(request_id=request))
            calls = len(self.captured)
            samples = []
            for _ in range(7):
                sql = []
                def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: response = self.send(request_id=request)
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
                self.assertEqual(first, self.assert_published(response))
                samples.append(dict(sql=len(sql), milliseconds=elapsed))
            self.assertEqual(calls, len(self.captured))
            self.observations.update(replay_samples=samples, DTO_utf8_bytes=len(json.dumps(first, ensure_ascii=False, separators=(',', ':')).encode()))

    if group == 'compatibility':
        names = []
        for index, candidate in enumerate(inputs['compatibility'], 1):
            name = f'test_COMP{index:02}'
            def contract(self, candidate=candidate):
                response = self.send('작업 순서를 추천해줘.', candidate=candidate)
                value = self.assert_published(response)
                self.observations.update(candidate=candidate, response=value, audit=self.audit())
                self.assertIn(candidate, value['reply'])
                self.assertEqual([r.primary_action for r in self.rows(Recommendation)], [candidate])
            setattr(Cases, name, contract)
            names.append(name)
    elif group == 'cost': names = ['test_cost']
    elif group == 'storage': names = ['test_SM14_storage_boundary_rejects_before_writes']
    elif group == 'read': names = ['test_SM15_old_recommendation_read_cannot_reexpose']
    elif group == 'action_read': names = ['test_SM17_old_action_read_cannot_reexpose']
    elif group == 'before': names = [f'test_SM{n:02}_' + suffix for n, suffix in [
        (1, 'fresh_false_premise_not_published_or_saved'), (3, 'old_complete_cache_rejected_without_rewrite'),
        (4, 'old_failed_recovery_rejected_without_rewrite'), (5, 'technical_fallback_cannot_reexpose'),
        (13, 'legacy_origin_cannot_bypass'), (14, 'storage_boundary_rejects_before_writes')]]
    else: names = [name for name in Cases.__dict__ if name.startswith('test_SM')]
    rows = []
    for name in names:
        case = Cases(name)
        result = unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        row = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter() - start, observations=getattr(case, 'observations', {}),
            errors=[v for _, v in result.errors + result.failures])
        rows.append(row)
        (out / 'results' / (name + '.json')).write_text(json.dumps(row, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(name, row['status'], flush=True)
    from relationship_regression import SAFE
    import chat_agent_integration_service, agent.recommendation_service, agent.action_service
    summary = dict(group=group, cases=rows, counts={s:sum(r['status']==s for r in rows) for s in ('PASS', 'FAIL', 'ERROR')},
        safety=SAFE, inputs_sha256=hashlib.sha256(frozen).hexdigest(), runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        product_sources=[dict(path=m.__file__, sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest())
            for m in (main, production, recovery, chat_agent_integration_service, agent.recommendation_service, agent.action_service)])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(r['status'] != 'PASS' for r in rows))


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    if '--child' in sys.argv: raise SystemExit(child())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(entrypoint=__file__))
