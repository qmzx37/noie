"""Frozen C01/C03 and narrow temporal report regressions; no network services."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    frozen_bytes = (out.parent / 'FROZEN_REPORTS.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    assert [row['id'] for row in frozen['scenarios']] == ['HO-C01', 'HO-C03']
    assert [row['id'] for row in frozen['regression']] == ['HO-C02']
    from proposal_view_tests import build
    Base = build(subject)
    import time
    import unittest
    from datetime import datetime
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import event
    from auth_context import AuthPrincipal
    from models import Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent
    from agent import behavior_specialist
    from agent.behavior_schemas import BehaviorContext
    from agent.lv4 import behavior_adapter
    import lv4_production_service as production
    import main

    class Cases(Base):
        def no_domain(self):
            for model in (Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [], model.__name__)

        def report(self, row):
            trace, sql = {}, []
            read = behavior_adapter.analyze_owned_behavior
            def owned(*args, **kwargs):
                value = read(*args, **kwargs)
                trace['owned_analysis'] = value.model_dump(mode='json')
                return value
            reply = production._owned_report_reply
            def acknowledged(*args):
                value = reply(*args)
                trace['acknowledgement'] = value
                return value
            def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
            with patch.object(behavior_adapter, 'analyze_owned_behavior', side_effect=owned), \
                    patch.object(production, '_owned_report_reply', side_effect=acknowledged):
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: response = self.send(row['input'], candidate=row['candidate'])
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
            self.observations.update(input=row['input'], candidate=row['candidate'], expected=row['expect'],
                trace=trace, response=response.json(), http=response.status_code, sql=len(sql),
                milliseconds=elapsed, audit=self.audit())
            value = self.assert_published(response)
            text, expected = value['reply'], row['expect']
            # Original frozen report_ack assertion, including quantity constraints if present.
            self.assertTrue(expected['target'] in text and any(v in text for v in ('보고', '말씀'))
                and (not expected['preserve_any'] or any(v in text for v in expected['preserve_any'])), text)
            for fragment in expected.get('forbidden', []): self.assertNotIn(fragment, text)
            self.assertEqual(text, expected['target'] + '했다고 말씀하신 보고를 확인했어요.')
            proof = trace['owned_analysis']
            self.assertEqual(len(proof['behaviors']), 1)
            evidence = proof['behaviors'][0]['evidence']
            self.assertEqual(evidence['summary'], row['input'].split('.')[0])
            self.assertEqual(evidence['evidence_ref'], proof['source_message_id'])
            self.assertEqual(evidence['source_type'], 'utterance')
            self.assertTrue(evidence['interpretation'])
            self.no_domain()

        def test_T01_relative_context_variants(self):
            pairs = [
                ('어제 저녁 식사 전에 산책했어. 지금은 뭘할까?', '산책'),
                ('아침 식사 후에 공부했어. 남은 시간에는 무엇을 할까요?', '공부'),
                ('점심 후 요리했어. 지금 뭘 할까?', '요리'),
                ('저녁 전에 운동했어. 남은 시간에 뭐부터 할까?', '운동'),
            ]
            values = []
            for text, target in pairs:
                value = self.assert_published(self.send(text, candidate=target + '했어요.'))
                values.append(dict(input=text, response=value))
                self.assertEqual(value['reply'], target + '했다고 말씀하신 보고를 확인했어요.')
            self.observations['cases'] = values
            self.no_domain()

        def test_T02_nonfacts_and_unparsed_context_remain_deferred(self):
            pairs = [
                ('아침 식사 후 운동할 거야. 남은 시간엔 뭘할까?', '운동했어요.'),
                ('점심 전에 개발 안 했어. 지금은 뭘할까?', '개발했어요.'),
                ('"아침 식사 후 운동했어"라는 예문이야. 남은 시간엔 뭘할까?', '운동했어요.'),
                ('```\n점심 전에 개발했어\n```\n지금은 뭘할까?', '개발했어요.'),
                ('친구가 점심 전에 개발했어. 지금은 뭘할까?', '개발했어요.'),
                ('만약 아침 식사 후 운동했어. 남은 시간엔 뭘할까?', '운동했어요.'),
                ('아침 식사 후 운동했어. 실제로는 안 했는데 남은 시간엔 뭘할까?', '운동했어요.'),
                ('점심 전에 개발했어. 아니, 철회할게. 지금은 뭘할까?', '개발했어요.'),
                ('점심 전에 개발했어. 지금은 뭘할까?', '공부했어요.'),
                ('점심 전에 개발했어. 지금은 뭘할까?', '개발했어요. 운동했어요.'),
            ]
            values = []
            for text, candidate in pairs:
                value = self.assert_published(self.send(text, candidate=candidate))
                values.append(dict(input=text, candidate=candidate, response=value))
                self.assertNotIn('말씀하신 보고', value['reply'])
                self.assertIn('보류', value['reply'])
            self.observations['cases'] = values
            self.no_domain()

        def test_T03_observation_clock_is_not_occurrence_time(self):
            mid, values = uuid4(), []
            for stamp in ('2026-11-21T23:59:59+09:00', '2026-11-22T00:00:00+09:00',
                          '2026-11-21T15:00:00+00:00', '2026-11-21T07:00:00-08:00'):
                for text, status in (('어제 아침 식사 후 운동했어', 'performed'),
                                     ('지금 개발하고 있어', 'ongoing'),
                                     ('내일 점심 전에 공부할 거야', 'intended')):
                    at = datetime.fromisoformat(stamp)
                    value = behavior_specialist.BehaviorSpecialist().analyze(BehaviorContext(
                        current_utterance=text, source_message_id=mid, observed_at=at))
                    values.append(value.model_dump(mode='json'))
                    self.assertEqual(len(value.behaviors), 1)
                    item = value.behaviors[0]
                    self.assertEqual(item.status, status)
                    self.assertEqual(item.evidence.summary, text)
                    self.assertEqual(item.evidence.observed_at, at)
                    self.assertEqual(item.evidence.evidence_ref, str(mid))
                    self.assertNotIn('performed_at', item.model_dump())
                    self.assertEqual(bool(behavior_adapter._report_observations(value.behaviors, text)), status == 'performed')
            self.observations.update(analyses=values, fixed_clock=True, inferred_occurrence_time=False)
            self.no_domain()

        def test_T04_future_day_is_not_a_completed_report(self):
            rows = []
            for text in ('내일 아침 식사 후 운동했어', '모레 점심 전에 개발하고 있어',
                         '내일 운동했어'):
                value = behavior_specialist.BehaviorSpecialist().analyze(BehaviorContext(current_utterance=text))
                rows.append(value.model_dump(mode='json'))
                self.assertEqual(value.behaviors, [], text)
            self.observations['analyses'] = rows

        def test_T05_temporal_report_replay_and_owner_restriction(self):
            row, request = frozen['scenarios'][0], uuid4()
            text, candidate = row['input'], row['candidate']
            first = self.assert_published(self.send(text, candidate=candidate, request_id=request))
            self.assertIn('말씀하신 보고', first['reply'])
            mid, calls = self.last_context.user_message_id, len(self.captured)
            self.assertEqual(first, self.assert_published(self.send(text, candidate=candidate, request_id=request)))
            self.assertEqual(calls, len(self.captured))
            self.principal = AuthPrincipal(self.oid)
            foreign = self.send(text, candidate=candidate, request_id=request)
            self.assertEqual(foreign.status_code, 403)
            self.principal = AuthPrincipal(self.uid)
            self.restrict(mid)
            denied = self.send(text, candidate=candidate, request_id=request)
            self.assertEqual(denied.status_code, 409)
            self.assertEqual(calls, len(self.captured))
            self.no_domain()
            self.observations.update(first=first, foreign_http=403, restricted_http=409, replay_model_calls=0)

        def test_T06_safe_mode_and_general_chat_not_broadened(self):
            candidate = '백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.'
            blocked = self.assert_published(self.send('백업 복구를 시도한 적 없어. 확인할 순서를 추천해줘.', candidate=candidate))
            self.assertIn('보류', blocked['reply'])
            self.assertNotIn(candidate, blocked['reply'])
            plain = self.assert_published(self.send('잠깐 이야기하고 싶어.'))
            self.assertEqual(plain['reply'], '현재 보고 내용을 확인했어요.')
            self.no_domain()
            supported = self.assert_published(self.send())
            self.assertIn('개발해볼까요?', supported['reply'])
            self.assertEqual(len(self.rows(Recommendation)), 1)
            self.observations.update(blocked=blocked, plain=plain, supported=supported)

    if group in ('original', 'c02'):
        names = []
        for row in frozen['scenarios'] if group == 'original' else frozen['regression']:
            name = 'test_' + row['id'].replace('-', '_')
            setattr(Cases, name, lambda self, row=row:self.report(row))
            names.append(name)
    else:
        assert group == 'safety'
        names = [n for n in Cases.__dict__ if n.startswith('test_T')]
    rows = []
    for name in names:
        case, result = Cases(name), unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        row = dict(id=name, status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter()-start, observations=getattr(case, 'observations', {}),
            errors=[v for _, v in result.errors+result.failures])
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
