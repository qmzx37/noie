"""Frozen C07 and bounded stage-scope checks; real RAM/ASGI product paths."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    frozen_bytes = (out.parent / 'FROZEN_REPORTS.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    assert [r['id'] for r in frozen['scenarios']] == ['HO-C07']
    assert [r['id'] for r in frozen['regression']] == ['HO-C04', 'HO-C06']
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
                value = pipeline(context, *args, **kwargs)
                trace['scope_keys'] = [list(item.key) for item in getattr(value, '_behavior_scoped_reports', ())]
                return value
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
            # Unchanged original report_ack and forbidden implementation-completion assertions.
            self.assertTrue(expected['target'] in reply and any(v in reply for v in ('보고', '말씀'))
                and (not expected['preserve_any'] or any(v in reply for v in expected['preserve_any'])), reply)
            for fragment in expected.get('forbidden', []): self.assertNotIn(fragment, reply)
            trace = self.observations['requests'][-1]['trace']
            analysis = trace['analysis']
            if row['id'] == 'HO-C07':
                self.assertEqual([(v['action'], v['status']) for v in analysis['behaviors']],
                    [('자료 조사까지만', 'performed')])
                self.assertEqual(analysis['behaviors'][0]['evidence']['summary'], row['input'].split('.')[0])
                self.assertEqual(trace['scope_keys'], [['자료 조사', None, None, None]])
                self.assertEqual(reply, "'자료 조사까지만 했고 구현은 아직이야'라고 말씀하신 수행 범위를 확인했어요.")
                self.assertEqual(self.captured[-1], [])
            for item in analysis['behaviors']:
                self.assertEqual(item['evidence']['evidence_ref'], analysis['source_message_id'])
                self.assertTrue(item['evidence']['interpretation'])
                self.assertIn(item['evidence']['summary'], row['input'])
            self.no_domain()

        def test_S01_limited_stage_and_mixed_context_preserved(self):
            pairs = [
                ('자료 조사만 했어. 다음엔 뭘할까?', '자료 조사까지만 했다고 말씀하셨어요.', '자료 조사만'),
                ('구현만 했고 자료 조사는 아직이야. 다음엔 뭘할까?', '구현만 했다고 보고하셨어요.', '구현만'),
                ('자료 조사만 했고 구현은 아직이야. 내일은 운동할 예정이야. 다음엔 뭘할까?', '자료 조사만 했다고 말씀하셨어요.', '자료 조사만'),
                ('자료 조사만 했고 구현은 아직이야. 운동 안 했어. 다음엔 뭘할까?', '자료 조사만 했다고 말씀하셨어요.', '자료 조사만'),
            ]
            for text, candidate, scope in pairs:
                value = self.traced(text, candidate)
                self.assertIn(text.split('.')[0], value['reply'])
                self.assertIn('말씀하신 수행 범위', value['reply'])
                self.assertNotIn('운동했다고', value['reply'])
                reports = self.observations['requests'][-1]['trace']['performed_reports']
                self.assertEqual([item['action'] for item in reports], [scope])
            self.no_domain()

        def test_S02_unbound_targets_counts_and_completion_rejected(self):
            row = frozen['scenarios'][0]
            pairs = [(row['input'], candidate) for candidate in (
                '자료 조사했다고 말씀하셨어요.',
                '구현만 했다고 말씀하셨어요.',
                '자료 조사만 했다고 말씀하셨어요. 구현 완료.',
                '자료 조사 두 개만 했다고 말씀하셨어요.',
                '한 장 읽었다고 말씀하셨어요.',
                '백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.',
            )]
            pairs.extend([
                ('자료 조사 두 개까지만 했고 구현은 아직이야. 다음엔 뭘할까?', row['candidate']),
                ('자료 조사만 했고 구현은 끝났어. 다음엔 뭘할까?', row['candidate']),
            ])
            for text, candidate in pairs:
                value = self.traced(text, candidate)
                self.assertIn('보류', value['reply'])
                self.assertNotIn(candidate, value['reply'])
            self.no_domain()

        def test_S03_nonfacts_unknown_bounds_and_withdrawal(self):
            row = frozen['scenarios'][0]
            pairs = [
                '자료 조사만 할 예정이야. 다음엔 뭘할까?',
                '자료 조사만 안 했어. 다음엔 뭘할까?',
                '"자료 조사까지만 했고 구현은 아직이야"라는 예문이야. 다음엔 뭘할까?',
                '```\n자료 조사까지만 했고 구현은 아직이야\n```\n다음엔 뭘할까?',
                '친구가 자료 조사까지만 했고 구현은 아직이야. 다음엔 뭘할까?',
                '자료 조사만 했고. 다음엔 뭘할까?',
                '자료 조사만 했고 자료 조사는 아직이야. 다음엔 뭘할까?',
                '자료 조사 반만 했고 구현은 아직이야. 다음엔 뭘할까?',
                '자료 조사까지만 했고 구현은 아직이야. 아니, 보고를 철회할게. 다음엔 뭘할까?',
                '내일은 자료 조사만 했고 구현은 아직이야. 다음엔 뭘할까?',
            ]
            for text in pairs:
                value = self.traced(text, row['candidate'])
                self.assertIn('보류', value['reply'])
                self.assertNotIn('말씀하신 수행 범위', value['reply'])
            self.no_domain()

        def test_S04_replay_owner_and_current_source(self):
            row, request = frozen['scenarios'][0], uuid4()
            first = self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request))
            self.assertIn('자료 조사까지만', first['reply'])
            mid, calls = self.last_context.user_message_id, len(self.captured)
            self.assertEqual(first, self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request)))
            self.assertEqual(calls, len(self.captured))
            self.principal = AuthPrincipal(self.oid)
            foreign = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(foreign.status_code, 403)
            self.principal = AuthPrincipal(self.uid)
            with self.factory() as db:
                db.get(Message, mid).content = '자료 조사를 하지 않았어.'
                db.commit()
            stale = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(calls, len(self.captured))
            self.assertNotIn('자료 조사까지만', stale.text)
            self.no_domain()
            self.observations.update(first=first, replay_model_calls=0, foreign_http=403, source_changed_http=409)

        def test_S05_source_and_purpose_change_before_delivery(self):
            row = frozen['scenarios'][0]
            def changed():
                with self.factory() as db:
                    db.get(Message, self.last_context.user_message_id).content = '자료 조사를 하지 않았어.'
                    db.commit()
            values = []
            for callback in (changed, lambda:self.restrict(self.last_context.user_message_id, 'RECOMMENDATION_RESTRICTED')):
                response = self.send(row['input'], candidate=row['candidate'], during_model=callback)
                values.append(dict(http=response.status_code, response=response.json()))
                self.assertEqual(response.status_code, 403)
                self.assertNotIn('자료 조사까지만', response.text)
            self.no_domain()
            self.observations['responses'] = values

        def test_S06_plain_chat_and_existing_suggest_guard(self):
            self.assertFalse(production._behavior_suggest_operation('자료 조사해볼까요?'))
            self.assertFalse(production._behavior_suggest_operation('구현해볼까요?'))
            value = self.assert_published(self.send('잠깐 이야기하고 싶어.'))
            self.assertEqual(value['reply'], '현재 보고 내용을 확인했어요.')
            self.no_domain()
            self.observations.update(response=value, no_new_short_suggest_authority=True)

    if group in ('original', 'impact'):
        names = []
        for row in frozen['scenarios'] if group == 'original' else frozen['regression']:
            name = 'test_' + row['id'].replace('-', '_')
            setattr(Cases, name, lambda self, row=row:self.original(row))
            names.append(name)
    else:
        assert group == 'safety'
        names = [n for n in Cases.__dict__ if n.startswith('test_S')]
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
