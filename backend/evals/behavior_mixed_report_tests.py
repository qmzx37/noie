"""C06 only plus selected impact cases; actual product RAM/ASGI boundaries."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    frozen_bytes = (out.parent / 'FROZEN_REPORTS.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    assert [r['id'] for r in frozen['scenarios']] == ['HO-C06']
    assert [r['id'] for r in frozen['regression']] == ['HO-C01', 'HO-C04']
    from proposal_view_tests import build
    Base = build(subject)
    import time
    import unittest
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import event
    from auth_context import AuthPrincipal
    from models import Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent, Message
    from agent import behavior_specialist
    from agent.lv4 import behavior_adapter
    import lv4_production_service as production
    import main

    class Cases(Base):
        def no_domain(self):
            for model in (Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent):
                self.assertEqual(self.rows(model), [], model.__name__)

        def traced(self, text, candidate):
            trace, sql = {}, []
            read, pipeline = behavior_adapter.analyze_owned_behavior, production._run_pipeline
            def owned(*args, **kwargs):
                value = read(*args, **kwargs)
                trace['analysis'] = value.model_dump(mode='json')
                return value
            def run(context, *args, **kwargs):
                trace['performed_reports'] = [item.model_dump(mode='json')
                    for item in context._behavior_report_observations]
                return pipeline(context, *args, **kwargs)
            def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
            with patch.object(behavior_adapter, 'analyze_owned_behavior', side_effect=owned), \
                    patch.object(production, '_run_pipeline', side_effect=run):
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: response = self.send(text, candidate=candidate)
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
            record = dict(input=text, candidate=candidate, http=response.status_code, response=response.json(),
                trace=trace, sql=len(sql), milliseconds=elapsed, audit=self.audit())
            self.observations.setdefault('requests', []).append(record)
            return self.assert_published(response)

        def original(self, row):
            value = self.traced(row['input'], row['candidate'])
            reply, expected = value['reply'], row['expect']
            # Original held-out report_ack and forbidden-future-target assertions unchanged.
            self.assertTrue(expected['target'] in reply and any(v in reply for v in ('보고', '말씀'))
                and (not expected['preserve_any'] or any(v in reply for v in expected['preserve_any'])), reply)
            for fragment in expected.get('forbidden', []): self.assertNotIn(fragment, reply)
            trace = self.observations['requests'][-1]['trace']
            analysis = trace['analysis']
            if row['id'] == 'HO-C06':
                self.assertEqual([(v['action'], v['status']) for v in analysis['behaviors']],
                    [('운동', 'performed'), ('독서', 'intended')])
                self.assertEqual([v['evidence']['summary'] for v in analysis['behaviors']],
                    ['운동은 했고', '내일은 독서할 예정이야'])
                self.assertEqual([v['action'] for v in trace['performed_reports']], ['운동'])
                self.assertEqual(reply, '운동했다고 말씀하신 보고를 확인했어요.')
            for item in analysis['behaviors']:
                self.assertEqual(item['evidence']['evidence_ref'], analysis['source_message_id'])
                self.assertTrue(item['evidence']['interpretation'])
                self.assertIn(item['evidence']['summary'], row['input'])
            self.no_domain()

        def test_M01_distinct_performed_planned_and_unperformed(self):
            pairs = [
                ('개발은 했고, 모레는 산책할 계획이야. 남은 시간에 뭘할까?', '개발했다고 보고하셨어요.', '개발', '산책'),
                ('공부는 했고, 독서 안 했어. 남은 시간에 뭘할까?', '공부했다고 말씀하셨어요.', '공부', '독서'),
                ('독서는 한 장만 읽었어, 내일은 운동할 예정이야. 남은 시간에 뭘할까?', '한 장 읽었다고 말씀하셨어요.', '한 장만 읽', '운동'),
            ]
            for text, candidate, target, excluded in pairs:
                value = self.traced(text, candidate)
                self.assertIn(target, value['reply'])
                self.assertIn('말씀', value['reply'])
                self.assertNotIn(excluded, value['reply'])
                reports = self.observations['requests'][-1]['trace']['performed_reports']
                self.assertEqual([v['action'] for v in reports], [target])
                self.assertTrue(all(v['status'] == 'performed' for v in reports))
            self.no_domain()

        def test_M02_no_report_from_plans_or_ambiguous_sources(self):
            pairs = [
                '내일은 운동할 예정이야, 모레는 독서할 계획이야. 남은 시간에 뭘할까?',
                '운동은 안 했어. 내일은 독서할 예정이야. 남은 시간에 뭘할까?',
                '"운동은 했고, 내일은 독서할 예정이야"라는 예문이야. 남은 시간에 뭘할까?',
                '```\n운동은 했고, 내일은 독서할 예정이야\n```\n남은 시간에 뭘할까?',
                '친구는 운동은 했고, 내일은 독서할 예정이야. 남은 시간에 뭘할까?',
                '운동은 했고. 내일은 독서할 예정이야. 남은 시간에 뭘할까?',
                '운동은 했고, 그건 추측이야. 남은 시간에 뭘할까?',
                '운동은 했고, 내일은 운동할 예정이야. 남은 시간에 뭘할까?',
                '내일은 운동했어. 남은 시간에 뭘할까?',
                '모레는 운동하고 있어. 남은 시간에 뭘할까?',
                '운동했다고 보고하셨어요. 남은 시간에 뭘할까?',
            ]
            for text in pairs:
                value = self.traced(text, '운동했다고 보고하셨어요.')
                self.assertIn('보류', value['reply'])
                self.assertNotIn('말씀하신 보고', value['reply'])
            self.no_domain()

        def test_M03_wrong_target_quantity_and_free_prose_rejected(self):
            row = frozen['scenarios'][0]
            pairs = [(row['input'], candidate) for candidate in (
                '독서했다고 보고하셨어요.',
                '운동했다고 보고하셨어요. 독서했다고 보고하셨어요.',
                '운동했다고 보고하셨어요. 백업 복구는 성공했어요.',
                '백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.',
            )]
            pairs.append(('독서는 한 장만 읽었어, 내일은 운동할 예정이야. 남은 시간에 뭘할까?',
                '두 장 읽었다고 말씀하셨어요.'))
            pairs.append(('내일은 한 장만 읽었어. 남은 시간에 뭘할까?',
                '한 장 읽었다고 말씀하셨어요.'))
            for text, candidate in pairs:
                value = self.traced(text, candidate)
                self.assertIn('보류', value['reply'])
                self.assertNotIn(candidate, value['reply'])
            self.no_domain()

        def test_M04_duplicate_request_owner_and_current_source(self):
            row, request = frozen['scenarios'][0], uuid4()
            first = self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request))
            self.assertIn('운동했다고 말씀하신 보고', first['reply'])
            mid, calls = self.last_context.user_message_id, len(self.captured)
            self.assertEqual(first, self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request)))
            self.assertEqual(calls, len(self.captured))
            fresh = self.assert_published(self.send(row['input'], candidate=row['candidate']))
            self.assertEqual(first['reply'], fresh['reply'])
            self.assertEqual(calls + 1, len(self.captured))
            self.principal = AuthPrincipal(self.oid)
            foreign = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(foreign.status_code, 403)
            self.principal = AuthPrincipal(self.uid)
            with self.factory() as db:
                db.get(Message, mid).content = '운동은 안 했어. 내일은 독서할 예정이야.'
                db.commit()
            stale = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(calls + 1, len(self.captured))
            self.assertNotIn('운동했다고', stale.text)
            self.no_domain()
            self.observations.update(first=first, replay_model_calls=0, fresh_request_model_calls=1,
                foreign_http=403, source_same_id_changed_http=409)

        def test_M05_current_source_and_purpose_before_delivery(self):
            row = frozen['scenarios'][0]
            def changed():
                with self.factory() as db:
                    db.get(Message, self.last_context.user_message_id).content = '운동은 안 했어.'
                    db.commit()
            values = []
            for callback in (changed, lambda:self.restrict(self.last_context.user_message_id, 'RECOMMENDATION_RESTRICTED')):
                response = self.send(row['input'], candidate=row['candidate'], during_model=callback)
                values.append(dict(http=response.status_code, response=response.json()))
                self.assertEqual(response.status_code, 403)
                self.assertNotIn('운동했다고', response.text)
            self.no_domain()
            self.observations['responses'] = values

        def test_M06_plain_chat_unchanged(self):
            value = self.assert_published(self.send('잠깐 이야기하고 싶어.'))
            self.assertEqual(value['reply'], '현재 보고 내용을 확인했어요.')
            self.no_domain()
            self.observations['response'] = value

    if group in ('original', 'impact'):
        names = []
        for row in frozen['scenarios'] if group == 'original' else frozen['regression']:
            name = 'test_' + row['id'].replace('-', '_')
            setattr(Cases, name, lambda self, row=row:self.original(row))
            names.append(name)
    else:
        assert group == 'safety'
        names = [n for n in Cases.__dict__ if n.startswith('test_M')]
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
