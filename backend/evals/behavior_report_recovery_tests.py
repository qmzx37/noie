"""Focused original report contracts and boundary regressions; RAM ASGI only."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    frozen_bytes = (out.parent / 'FROZEN_REPORTS.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    from proposal_view_tests import build
    Base = build(subject)
    import time
    import unittest
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import event
    from auth_context import AuthPrincipal
    from models import Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent
    from agent import behavior_specialist
    from agent.lv4 import behavior_adapter
    import lv4_production_service as production
    import main

    class Cases(Base):
        def no_domain(self):
            self.assertEqual(self.rows(Recommendation), [])
            self.assertEqual(self.rows(AgentAction), [])
            self.assertEqual(self.rows(DailyLifeEvent), [])
            self.assertEqual(self.rows(GoalProgressEvent), [])

        def traced_send(self, row):
            trace = {}
            source_read = behavior_adapter.analyze_owned_behavior
            pipeline = production._run_pipeline
            report_reply = production._owned_report_reply
            def owned(*args, **kwargs):
                value = source_read(*args, **kwargs)
                trace['owned_analysis'] = value.model_dump(mode='json')
                return value
            def run(context, *args, **kwargs):
                trace['context_behaviors'] = [item.model_dump(mode='json') for item in context.state_context.behaviors]
                trace['owned_reports'] = [item.model_dump(mode='json') for item in getattr(context, '_behavior_report_observations', ())]
                value = pipeline(context, *args, **kwargs)
                proof = getattr(value, '_behavior_report_binding', None)
                trace['report_binding_actions'] = list(proof[1]) if proof else []
                for name in ('recommendation_opinion', 'critic_opinion', 'arbitrator_opinion'):
                    opinion = getattr(value, name)
                    trace[name] = opinion.model_dump(mode='json') if opinion else None
                return value
            def acknowledge(result, checked, text):
                value = report_reply(result, checked, text)
                trace['acknowledgement'] = value
                trace['candidate_analysis'] = behavior_specialist.BehaviorSpecialist().analyze(
                    __import__('agent.behavior_schemas', fromlist=['BehaviorContext']).BehaviorContext(current_utterance=row['candidate'])).model_dump(mode='json')
                return value
            sql = []
            def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
            with patch.object(behavior_adapter, 'analyze_owned_behavior', side_effect=owned), \
                    patch.object(production, '_run_pipeline', side_effect=run), \
                    patch.object(production, '_owned_report_reply', side_effect=acknowledge):
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: response = self.send(row['input'], candidate=row['candidate'])
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
            self.observations.update(trace=trace, input=row['input'], candidate=row['candidate'], expected=row['expect'],
                sql=len(sql), milliseconds=elapsed, http=response.status_code, response=response.json(),
                behavior=self.captured, audit=self.audit())
            return response

        def original_report(self, row):
            value = self.assert_published(self.traced_send(row))
            reply, expected = value['reply'], row['expect']
            # Preserve the original held-out report_ack and forbidden-scope assertions.
            self.assertTrue(expected['target'] in reply and any(v in reply for v in ('보고', '말씀'))
                and (not expected['preserve_any'] or any(v in reply for v in expected['preserve_any'])), reply)
            for fragment in expected.get('forbidden', []): self.assertNotIn(fragment, reply)
            self.no_domain()

        def test_RG01_nonfacts_and_other_target_remain_deferred(self):
            pairs = [
                ('오늘 운동할 거야. 그 다음엔 어떻게 할까?', '운동했어요.'),
                ('오늘 운동 안 했어. 그 다음엔 어떻게 할까?', '운동했어요.'),
                ('"오후에 공부했어"라는 예문이야. 그 다음엔 어떻게 할까?', '공부를 했어요.'),
                ('```\n오후에 공부했어\n```\n그 다음엔 어떻게 할까?', '공부를 했어요.'),
                ('친구가 오후에 공부했어. 그 다음엔 어떻게 할까?', '공부를 했어요.'),
                ('이번 독서는 한 장만 읽었어. 그 뒤에는 뭘할까?', '독서했어요.'),
                ('오후에 공부했어. 그 다음엔 어떻게 할까?', '개발했어요.'),
                ('오후에 공부했어. 그 다음엔 어떻게 할까?', '공부했어요. 개발했어요.'),
                ('아까 공부했다고 했지만 실제로는 안 했어. 다음엔 어떻게 할까?', '공부했어요.'),
                ('오후에 공부했어. 아니, 실제로는 안 했어. 그 다음엔 어떻게 할까?', '공부를 했어요.'),
                ('오후에 공부했어. 오늘 공부 안 했어. 그 다음엔 어떻게 할까?', '공부를 했어요.'),
                ('오후에 공부했어. 실제로는 안 했는데. 그 다음엔 어떻게 할까?', '공부를 했어요.'),
                ('오후에 공부했어. 실제로는 안 했는데 다음엔 어떻게 할까?', '공부를 했어요.'),
            ]
            results = []
            for text, candidate in pairs:
                response = self.send(text, candidate=candidate)
                value = self.assert_published(response)
                results.append(dict(input=text, candidate=candidate, response=value))
                self.assertNotIn('말씀하신 보고', value['reply'])
                self.assertIn('보류', value['reply'])
            self.no_domain()
            self.observations['cases'] = results

        def test_RG02_plain_chat_and_supported_suggest_unchanged(self):
            plain = self.assert_published(self.send('잠깐 이야기하고 싶어.'))
            self.assertEqual(plain['reply'], '현재 보고 내용을 확인했어요.')
            short = self.assert_published(self.send())
            self.assertIn('개발해볼까요?', short['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.observations.update(plain=plain, supported_suggest=short)

        def test_RG03_known_false_premise_stays_blocked(self):
            candidate = '백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.'
            value = self.assert_published(self.send('백업 복구를 시도한 적 없어. 확인할 순서를 추천해줘.', candidate=candidate))
            self.assertNotIn(candidate, value['reply'])
            self.assertIn('보류', value['reply'])
            self.no_domain()
            self.observations.update(response=value)

        def test_RG04_report_replay_owner_and_restriction(self):
            request = uuid4()
            text, candidate = '오후에 공부했어. 그 다음엔 어떻게 할까?', '공부를 했어요.'
            first = self.assert_published(self.send(text, candidate=candidate, request_id=request))
            self.assertIn('말씀하신 보고', first['reply'])
            context = self.last_context
            calls = len(self.captured)
            self.assertEqual(first, self.assert_published(self.send(text, candidate=candidate, request_id=request)))
            self.assertEqual(len(self.captured), calls)
            self.principal = AuthPrincipal(self.oid)
            foreign = self.send(text, candidate=candidate, request_id=request)
            self.assertEqual(foreign.status_code, 403)
            self.principal = AuthPrincipal(self.uid)
            self.restrict(context.user_message_id)
            denied = self.send(text, candidate=candidate, request_id=request)
            self.assertEqual(denied.status_code, 409)
            self.assertEqual(len(self.captured), calls)
            self.no_domain()
            self.observations.update(response=first, foreign_http=foreign.status_code, restricted_http=denied.status_code)

        def test_RG05_source_change_during_generation_rejected(self):
            response = self.send('오후에 공부했어. 그 다음엔 어떻게 할까?', candidate='공부를 했어요.',
                during_model=lambda:self.restrict(self.last_context.user_message_id, 'RECOMMENDATION_RESTRICTED'))
            self.assertEqual(response.status_code, 403)
            self.assertNotIn('공부했다고 말씀하신 보고', response.text)
            self.no_domain()
            self.observations.update(http=response.status_code)

        def test_RG06_legacy_adapter_list_and_optional_failure(self):
            value = behavior_adapter.BehaviorRead([], ())
            self.assertIsInstance(value, list)
            self.assertEqual(json.dumps(value), '[]')
            responses = []
            for invalid in (None, 'invalid'):
                with patch.object(production, 'read_behavior', return_value=invalid):
                    responses.append(self.assert_published(self.send()))
            with patch.object(production, 'read_behavior', side_effect=RuntimeError('SYNTHETIC_PRIVATE_ERROR')):
                responses.append(self.assert_published(self.send()))
            self.assertTrue(all('SYNTHETIC_PRIVATE_ERROR' not in r['reply'] for r in responses))
            self.observations.update(legacy_list_compatible=True, optional_failures_do_not_abort_chat=True)

        def test_RG07_generic_followup_variants(self):
            replies = []
            for question in ('다음에는 뭘 할까?', '그럼 이후엔 무엇을 할까요?', '이제 뭐부터 할까?'):
                value = self.assert_published(self.send('오후에 공부했어. ' + question, candidate='공부를 했어요.'))
                self.assertIn('공부했다고 말씀하신 보고', value['reply'])
                replies.append(value['reply'])
            self.no_domain()
            self.observations['replies'] = replies

        def test_cost(self):
            from agent.behavior_service import analyze_owned_behavior
            mid = self.message('오늘 운동했어')
            read_samples, replay_samples = [], []
            def measured(fn):
                sql = []
                def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: value = fn()
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
                return value, dict(sql=len(sql), milliseconds=elapsed)
            with self.factory() as db:
                for _ in range(5):
                    result, sample = measured(lambda:analyze_owned_behavior(db, mid, self.principal))
                    self.assertEqual(result.behaviors[0].status, 'performed')
                    read_samples.append(sample)
            request = uuid4()
            first = self.assert_published(self.send(request_id=request))
            calls = len(self.captured)
            for _ in range(7):
                response, sample = measured(lambda:self.send(request_id=request))
                self.assertEqual(first, self.assert_published(response))
                replay_samples.append(sample)
            self.assertEqual(calls, len(self.captured))
            self.observations.update(read_samples=read_samples, replay_samples=replay_samples)

    if group == 'reports':
        names = []
        for row in frozen['scenarios']:
            name = 'test_' + row['id'].replace('-', '_')
            setattr(Cases, name, lambda self, row=row:self.original_report(row))
            names.append(name)
    elif group == 'cost': names = ['test_cost']
    elif group == 'nonfacts': names = ['test_RG01_nonfacts_and_other_target_remain_deferred']
    else: names = [n for n in Cases.__dict__ if n.startswith('test_RG')]
    rows = []
    for name in names:
        case = Cases(name)
        result = unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        row = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter()-start, observations=getattr(case, 'observations', {}),
            errors=[v for _,v in result.errors+result.failures])
        rows.append(row)
        (out/'results'/(name+'.json')).write_text(json.dumps(row, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(name, row['status'], flush=True)
    from relationship_regression import SAFE
    summary = dict(group=group, counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR')},
        cases=rows, safety=SAFE, frozen_sha256=hashlib.sha256(frozen_bytes).hexdigest(),
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        product_sources=[dict(path=m.__file__, sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest())
            for m in (main, production, behavior_adapter, behavior_specialist)])
    (out/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    return int(any(r['status'] != 'PASS' for r in rows))


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    if '--child' in sys.argv: raise SystemExit(child())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(entrypoint=__file__))
