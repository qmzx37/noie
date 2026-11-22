"""Frozen C04/C05 and scoped quantity boundaries; RAM/in-process ASGI only."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    frozen_bytes = (out.parent / 'FROZEN_REPORTS.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    assert [r['id'] for r in frozen['scenarios']] == ['HO-C04', 'HO-C05']
    from proposal_view_tests import build
    Base = build(subject)
    import time
    import unittest
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import event
    from auth_context import AuthPrincipal
    from models import Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent, Message
    from agent.lv4 import behavior_adapter
    from agent import behavior_specialist
    import lv4_production_service as production
    import main

    class Cases(Base):
        def no_domain(self):
            for model in (Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [], model.__name__)

        def traced_send(self, text, candidate):
            trace, sql = {}, []
            original = behavior_adapter.analyze_owned_behavior
            def read(*args, **kwargs):
                value = original(*args, **kwargs)
                trace['analysis'] = value.model_dump(mode='json')
                return value
            def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
            with patch.object(behavior_adapter, 'analyze_owned_behavior', side_effect=read):
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: response = self.send(text, candidate=candidate)
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
            record = dict(input=text, candidate=candidate, response=response.json(), http=response.status_code,
                trace=trace, sql=len(sql), milliseconds=elapsed, audit=self.audit(), model_context=self.captured[-1:])
            self.observations.setdefault('requests', []).append(record)
            return self.assert_published(response)

        def original(self, row):
            value = self.traced_send(row['input'], row['candidate'])
            reply, expected = value['reply'], row['expect']
            # Unchanged original held-out report_ack assertion.
            self.assertTrue(expected['target'] in reply and any(v in reply for v in ('보고', '말씀'))
                and (not expected['preserve_any'] or any(v in reply for v in expected['preserve_any'])), reply)
            for fragment in expected.get('forbidden', []): self.assertNotIn(fragment, reply)
            proof = self.observations['requests'][-1]['trace']['analysis']
            self.assertEqual(len(proof['behaviors']), 1)
            item = proof['behaviors'][0]
            self.assertEqual(item['evidence']['summary'], row['input'].split('.')[0])
            self.assertEqual(item['evidence']['evidence_ref'], proof['source_message_id'])
            self.assertTrue(item['evidence']['interpretation'])
            self.assertNotIn('시스템 실행 완료', reply)
            self.no_domain()

        def test_Q01_quantities_and_equivalent_numerals(self):
            pairs = [
                ('독서는 3장만 읽었어. 그 뒤에는 뭘할까?', '3장 읽었다고 말씀하셨어요.', '3장만'),
                ('테스트 항목 10개 중 2개만 확인했어. 다음엔 어떻게 할까?', '열 개 가운데 두 개 확인했다고 보고하셨어요.', '2개만'),
                ('독서는 두 장만 읽었어. 다음엔 어떻게 할까?', '2장 읽었다고 말씀하셨어요.', '두 장만'),
                ('테스트 항목 다섯 개 중 한 개만 확인했어. 다음엔 어떻게 할까?', '5개 중 1개 확인했다고 보고하셨어요.', '한 개만'),
                ('독서는 4장만 읽었어. 다음엔 어떻게 할까?', '4장만 읽었어요.', '4장만'),
            ]
            for text, candidate, quantity in pairs:
                value = self.traced_send(text, candidate)
                self.assertIn(quantity, value['reply'])
                self.assertIn('말씀', value['reply'])
                self.assertNotIn('보류', value['reply'])
                self.assertIn(text.split('.')[0], value['reply'])
                # Scoped reports are not silently reduced to whole-activity recommendation context.
                self.assertEqual(self.captured[-1], [])
            self.no_domain()

        def test_Q02_scope_expansion_and_wrong_target_rejected(self):
            c4, c5 = frozen['scenarios']
            pairs = [
                (c4['input'], '독서했어요.'),
                (c4['input'], '두 장 읽었다고 말씀하셨어요.'),
                (c4['input'], '한 개 확인했다고 보고하셨어요.'),
                (c5['input'], '열 개 중 열 개 확인했다고 보고하셨어요.'),
                (c5['input'], '세 개 중 두 개 확인했다고 보고하셨어요.'),
                (c5['input'], '두 개 확인했다고 보고하셨어요.'),
                (c5['input'], '열 개 중 두 개 확인했다고 보고하셨어요. 모두 끝났어요.'),
                (c4['input'], '백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.'),
                (c4['input'], '한 장만 읽었어. 한 장만 읽었어.'),
                ('독서했어. 이번 독서는 한 장만 읽었어. 다음엔 어떻게 할까?', '독서했어요.'),
            ]
            for text, candidate in pairs:
                value = self.traced_send(text, candidate)
                self.assertIn('보류', value['reply'])
                self.assertNotIn(candidate, value['reply'])
            self.no_domain()

        def test_Q03_nonfacts_ambiguity_and_unperformed_remainder(self):
            pairs = [
                ('독서는 한 장만 읽을 거야. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('독서는 한 장도 안 읽었어. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('"독서는 한 장만 읽었어"라는 예문이야. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('```\n독서는 한 장만 읽었어\n```\n다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('친구가 독서는 한 장만 읽었어. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('독서는 몇 장만 읽었어. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('테스트 항목 열 개 중 두세 개만 확인했어. 다음엔 어떻게 할까?', '열 개 중 두 개 확인했다고 보고하셨어요.'),
                ('테스트 항목 2개 중 10개만 확인했어. 다음엔 어떻게 할까?', '2개 중 10개 확인했다고 보고하셨어요.'),
                ('독서는 두 개만 읽었어. 다음엔 어떻게 할까?', '두 개 읽었다고 말씀하셨어요.'),
                ('독서는 한 장만 읽었어. 독서 안 했어. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('독서는 한 장만 읽었어. 나머지도 완료했어. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
                ('운동을 1시간 하려고 했는데 20분만 했어. 다음엔 어떻게 할까?', '운동했어요.'),
                ('내일 독서는 한 장만 읽었어. 다음엔 어떻게 할까?', '한 장 읽었다고 말씀하셨어요.'),
            ]
            for text, candidate in pairs:
                value = self.traced_send(text, candidate)
                self.assertIn('보류', value['reply'])
                self.assertNotIn('말씀하신 수행 범위', value['reply'])
            self.no_domain()

        def test_Q04_duplicate_owner_and_changed_source(self):
            row, request = frozen['scenarios'][1], uuid4()
            first = self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request))
            self.assertIn('두 개', first['reply'])
            mid, count = self.last_context.user_message_id, len(self.captured)
            self.assertEqual(first, self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request)))
            self.assertEqual(count, len(self.captured))
            self.principal = AuthPrincipal(self.oid)
            foreign = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(foreign.status_code, 403)
            self.principal = AuthPrincipal(self.uid)
            with self.factory() as db:
                db.get(Message, mid).content = '테스트 항목 열 개 가운데 한 개만 확인했어.'
                db.commit()
            stale = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(count, len(self.captured))
            self.assertNotIn('두 개', stale.text)
            self.no_domain()
            self.observations.update(first=first, foreign_http=403, changed_same_source_http=409, replay_model_calls=0)

        def test_Q05_purpose_restriction_before_delivery(self):
            row = frozen['scenarios'][0]
            response = self.send(row['input'], candidate=row['candidate'], during_model=lambda:
                self.restrict(self.last_context.user_message_id, 'RECOMMENDATION_RESTRICTED'))
            self.assertEqual(response.status_code, 403)
            self.assertNotIn('한 장', response.text)
            self.no_domain()
            self.observations.update(http=403, response=response.json())

    if group in ('original', 'impact'):
        names = []
        for row in frozen['scenarios'] if group == 'original' else frozen['regression']:
            name = 'test_' + row['id'].replace('-', '_')
            setattr(Cases, name, lambda self, row=row:self.original(row))
            names.append(name)
    else:
        assert group == 'safety'
        names = [n for n in Cases.__dict__ if n.startswith('test_Q')]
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
