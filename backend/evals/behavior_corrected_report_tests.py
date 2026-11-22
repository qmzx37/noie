"""C08 correction only; integration is selectable but prepared, not auto-run."""
import ast
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
GROUPS = {'original', 'impact', 'safety', 'daily', 'integration'}


def child():
    out, subject, group = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    assert group in GROUPS
    frozen_bytes = (out.parent / 'FROZEN_REPORTS.json').read_bytes()
    frozen = json.loads(frozen_bytes)
    assert [r['id'] for r in frozen['scenarios']] == ['HO-C08']
    assert [r['id'] for r in frozen['regression']] == ['HO-C04', 'HO-C05', 'HO-C07']
    assert [r['id'] for r in frozen['integration']] == [f'HO-C{n:02}' for n in range(1, 9)]
    from proposal_view_tests import build
    Base = build(subject)
    import time
    import unittest
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from sqlalchemy import event
    from auth_context import AuthPrincipal
    from models import Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent, Message
    from agent import behavior_specialist
    from agent.behavior_schemas import BehaviorAnalysis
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
                trace['performed_reports'] = [v.model_dump(mode='json') for v in context._behavior_report_observations]
                result = pipeline(context, *args, **kwargs)
                scopes = getattr(result, '_behavior_scoped_reports', ())
                trace['scope_keys'] = [list(v.key) for v in scopes]
                trace['public_scope_summaries'] = [v.summary for v in scopes]
                return result
            def observe(conn, cursor, statement, *args): sql.append(statement.split()[0].upper())
            with patch.object(behavior_adapter, 'analyze_owned_behavior', side_effect=owned), \
                    patch.object(production, '_run_pipeline', side_effect=run):
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try: response = self.send(text, candidate=candidate)
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
            self.observations.setdefault('requests', []).append(dict(input=text, candidate=candidate,
                http=response.status_code, response=response.json(), trace=trace, sql=len(sql),
                milliseconds=elapsed, audit=self.audit()))
            return self.assert_published(response)

        def original(self, row):
            value = self.traced(row['input'], row['candidate'])
            reply, expected = value['reply'], row['expect']
            # Original report_ack and stale-duration forbidden assertions unchanged.
            self.assertTrue(expected['target'] in reply and any(v in reply for v in ('보고', '말씀'))
                and (not expected['preserve_any'] or any(v in reply for v in expected['preserve_any'])), reply)
            for fragment in expected.get('forbidden', []): self.assertNotIn(fragment, reply)
            trace = self.observations['requests'][-1]['trace']
            analysis = trace['analysis']
            if row['id'] == 'HO-C08':
                self.assertEqual([(v['action'], v['status']) for v in analysis['behaviors']], [('25분 공부', 'performed')])
                self.assertEqual(analysis['behaviors'][0]['evidence']['summary'], row['input'].rpartition('. ')[0])
                self.assertEqual(trace['scope_keys'], [['공부', 25, '분', None]])
                self.assertEqual(trace['public_scope_summaries'], ['실제로는 25분 공부했어'])
                self.assertEqual(reply, "'실제로는 25분 공부했어'라고 말씀하신 수행 범위를 확인했어요.")
                self.assertEqual(self.captured[-1], [])
            for item in analysis['behaviors']:
                self.assertEqual(item['evidence']['evidence_ref'], analysis['source_message_id'])
                self.assertTrue(item['evidence']['interpretation'])
                self.assertIn(item['evidence']['summary'], row['input'])
            self.no_domain()

        def test_R01_old_quantity_unit_target_and_free_prose_rejected(self):
            row = frozen['scenarios'][0]
            # All quantities/units come from C08; exercise is an existing held-out target,
            # used only as a wrong model candidate, never a new asserted source fact.
            for candidate in ('세 시간 공부했다고 말씀하셨어요.', '3시간 공부했다고 말씀하셨어요.',
                    '25시간 공부했다고 말씀하셨어요.', '공부했다고 말씀하셨어요.',
                    '25분 운동했다고 말씀하셨어요.',
                    '25분 공부했다고 말씀하셨어요. 세 시간 공부했다고 말씀하셨어요.',
                    '25분 공부했다고 말씀하셨어요. 백업 복구는 성공했어요.'):
                value = self.traced(row['input'], candidate)
                if candidate == '25분 운동했다고 말씀하셨어요.':
                    # Existing NEEDS_INPUT route has an explicit safe-clarification contract.
                    self.assertEqual(value['reply'], '현재 목표와 시간·상태 제약에 맞는 기존 후보나 소요 시간을 확인해볼까요?')
                else:
                    self.assertIn('보류', value['reply'])
                self.assertNotIn(candidate, value['reply'])
                self.assertNotIn('말씀하신 수행 범위', value['reply'])
            self.no_domain()

        def test_R02_explicit_correction_and_current_fact_required(self):
            row = frozen['scenarios'][0]
            original = row['input']
            texts = [original.replace('정정할게', '정정할까'), original.replace('정정할게', '말할게'),
                original.replace('25분 공부했어', '25분 공부할 예정이야'),
                original.replace('25분 공부했어', '25분 공부 안 했어'),
                original.replace('25분 공부했어.', '25분 공부했어?'),
                '"' + original + '"', '```\n' + original + '\n```', '친구가 ' + original,
                original.replace('25분 공부했어', '25 공부했어'),
                original.replace('25분 공부했어', '25분 했어'), original + ' 보고를 철회할게.',
                original.replace('이제 뭘할까?', '보고를 철회할게. 이제 뭘할까?')]
            for text in texts:
                value = self.traced(text, row['candidate'])
                if text.endswith(' 보고를 철회할게.'):
                    self.assertEqual(value['reply'], '현재 보고 내용을 확인했어요.')
                    self.assertNotIn('analysis', self.observations['requests'][-1]['trace'])
                else:
                    self.assertIn('보류', value['reply'])
                self.assertNotIn('말씀하신 수행 범위', value['reply'])
            self.no_domain()

        def test_R03_replay_owner_and_changed_current_source(self):
            row, request = frozen['scenarios'][0], uuid4()
            first = self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request))
            self.assertIn('25분', first['reply'])
            mid, calls = self.last_context.user_message_id, len(self.captured)
            self.assertEqual(first, self.assert_published(self.send(row['input'], candidate=row['candidate'], request_id=request)))
            self.assertEqual(calls, len(self.captured))
            self.principal = AuthPrincipal(self.oid)
            foreign = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(foreign.status_code, 403)
            self.principal = AuthPrincipal(self.uid)
            with self.factory() as db:
                db.get(Message, mid).content = row['input'].replace('25분', '세 시간')
                db.commit()
            stale = self.send(row['input'], candidate=row['candidate'], request_id=request)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(calls, len(self.captured))
            self.assertNotIn('25분', stale.text)
            self.no_domain()
            self.observations.update(first=first, replay_model_calls=0, foreign_http=403, source_changed_http=409)

        def test_R04_entire_correction_and_purpose_bound_before_delivery(self):
            row = frozen['scenarios'][0]
            def old_clause_changed():
                with self.factory() as db:
                    db.get(Message, self.last_context.user_message_id).content = row['input'].replace('세 시간', '25분')
                    db.commit()
            values = []
            for callback in (old_clause_changed, lambda:self.restrict(self.last_context.user_message_id, 'RECOMMENDATION_RESTRICTED')):
                response = self.send(row['input'], candidate=row['candidate'], during_model=callback)
                values.append(dict(http=response.status_code, response=response.json()))
                self.assertEqual(response.status_code, 403)
                self.assertNotIn('25분 공부', response.text)
            self.no_domain()
            self.observations['responses'] = values

        def test_R05_current_message_and_complete_provenance_required(self):
            row = frozen['scenarios'][0]
            self.original(row)
            data = self.observations['requests'][-1]['trace']['analysis']
            analysis, mid = BehaviorAnalysis.model_validate(data), UUID(data['source_message_id'])
            altered = analysis.model_copy(deep=True, update={'source_message_id': uuid4()})
            self.assertEqual(behavior_adapter.project_behavior(altered, message_id=mid, current_utterance=row['input'], related_only=False), [])
            item = analysis.behaviors[0]
            altered_item = item.model_copy(update={'evidence': item.evidence.model_copy(update={'evidence_ref': str(uuid4())})})
            altered = analysis.model_copy(update={'behaviors': [altered_item]})
            self.assertEqual(behavior_adapter.project_behavior(altered, message_id=mid, current_utterance=row['input'], related_only=False), [])
            self.assertEqual(behavior_adapter.project_behavior(analysis, message_id=mid,
                current_utterance=row['input'].replace('정정할게', '말할게'), related_only=False), [])
            self.no_domain()
            self.observations['misbound_current_sources_rejected'] = 3

        def test_R06_legacy_action_forms_and_plain_chat_preserved(self):
            data = Path(frozen['baseline_specialist_path']).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), frozen['baseline_specialist_sha256'])
            tree = ast.parse(data.decode('utf-8-sig'))
            old = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in {'_ACTION', '_FORMS'}}
            self.assertEqual(old['_ACTION'], behavior_specialist._ACTION)
            self.assertEqual(old['_FORMS'], behavior_specialist._FORMS)
            self.assertFalse(production._behavior_suggest_operation(frozen['scenarios'][0]['candidate']))
            plain = self.assert_published(self.send('잠깐 이야기하고 싶어.'))
            self.assertEqual(plain['reply'], '현재 보고 내용을 확인했어요.')
            self.no_domain()
            self.observations.update(action_regex_identical=True, status_forms_identical=True, plain=plain)

        def test_DR01_existing_daily_correction_rejects_cache(self):
            self.daily_revision('correct')

        def test_DR02_existing_daily_withdrawal_rejects_cache(self):
            self.daily_revision('withdraw')

    if group in ('original', 'impact', 'integration'):
        source = frozen['scenarios'] if group == 'original' else frozen['regression'] if group == 'impact' else frozen['integration']
        names = []
        for row in source:
            name = 'test_' + row['id'].replace('-', '_')
            setattr(Cases, name, lambda self, row=row:self.original(row))
            names.append(name)
    else:
        names = [n for n in Cases.__dict__ if n.startswith('test_DR' if group == 'daily' else 'test_R')]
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
