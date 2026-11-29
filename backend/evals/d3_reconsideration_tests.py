"""Active /chat bounded reconsideration; synthetic model output, never live AI."""
import sys
from pathlib import Path


def cases(previous, env):
    from a2_arbitrator_acceptance_product_tests import cases as existing

    def extend(h):
        import json
        import hashlib
        from uuid import UUID, uuid4
        from unittest.mock import patch
        from models import Recommendation, DailyLifeEvent, GoalProgressEvent, AgentAction, Message
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        import lv4_production_service as production

        base = h['base']
        question = '현재 몸 상태와 지난 경험을 참고해서 공부 시작 범위를 추천해줘.'
        actions = ('21분 공부해볼까요?', '9분 공부해볼까요?')
        seed = h['h']['h']['seed']

        def send(c, mode='repair', body=None, expected=200, q=question):
            calls, reviews, decisions, traces = [], [], [], []
            critic, arb, pipeline = CriticSpecialist._run, ArbitratorSpecialist._run, production._run_pipeline

            def review(self, request):
                value = critic(self, request)
                reviews.append(value.model_dump(mode='json'))
                return value

            def decide(self, request):
                value = arb(self, request)
                decisions.append(value.model_dump(mode='json'))
                return value

            def run(*a, **kw):
                value = pipeline(*a, **kw)
                traces.append(getattr(value, '_reconsideration_trace', None))
                return value

            def writer(data):
                attempt = len(calls)
                calls.append(data)
                if mode == 'failure' and attempt:
                    raise RuntimeError('synthetic model unavailable')
                fact = next(x for x in data['review_facts'] if x['source_ref'] == 'memory_0')
                bad = mode != 'normal' and (not attempt or mode in {'repeat', 'still_invalid'})
                proposed = ('17분 공부해볼까요?', '6분 공부해볼까요?') if mode == 'new_candidate' and attempt else actions
                checks = []
                for index, text in enumerate(proposed):
                    missing = bad and (mode != 'independent' or index == 0)
                    checks.append(dict(location='candidate', candidate_index=index, text=text,
                        premise_keys=[f'absent_{index}.source'] if missing else [fact['key']],
                        subject_ref=f'candidate_{index}', predicate='ranking', value='preferred',
                        time_scope='current', basis='conditional'))
                if mode == 'still_invalid' and attempt:
                    checks[0]['premise_keys'] = ['another_absent.source']
                if mode == 'shared':
                    checks = [dict(location='rationale', candidate_index=None,
                        text='현재 목적에 대한 기존 선택 후보입니다.', premise_keys=['absent.shared'],
                        subject_ref='body_source', predicate='cause', value='outcome',
                        time_scope='current', basis='reported', derivation='causal')]
                if mode in {'revoke', 'revoke_retry'} and (mode == 'revoke' or attempt):
                    h['h']['h']['p']['restrict'](c)
                output = dict(needs_action=True, needs_user_input=False, input_question=None,
                    future_work=None, reasoning_checks=checks,
                    actions=[dict(type='recommendation', intent='suggest_recommendation', mode='suggest',
                        reason='Controlled original candidate', confidence=.8, requires_confirmation=False,
                        execution_order=1, arguments=dict(primary_action=proposed[0], alternative_action=proposed[1],
                            rationale='현재 목적에 대한 기존 선택 후보입니다.', confidence=.8, recommendation_kind='tradeoff'))],
                    used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                if mode == 'authority' and attempt:
                    output['actions'][0].update(mode='execute', requires_confirmation=True)
                c.observations.append(dict(synthetic_output=output,
                    output_chars=len(json.dumps(output, ensure_ascii=False))))
                return output

            with base['providers'](c), patch.object(CriticSpecialist, '_run', review), \
                    patch.object(ArbitratorSpecialist, '_run', decide), patch.object(production, '_run_pipeline', side_effect=run):
                value = base['long']['structured'](c, q, writer, body=body, expected=expected, memories=[c.logic_memory])
            c.expected_recommendations = len(c.rows(Recommendation))
            c.assertEqual(c.rows(DailyLifeEvent), [])
            c.assertEqual(c.rows(GoalProgressEvent), [])
            c.observations.append(dict(reconsideration_inputs=calls, critic_results=reviews,
                arbitration_results=decisions, reconsideration_traces=traces, synthetic_model=True))
            return value, calls

        def recovered(c, mode='repair'):
            seed(c)
            value, calls = send(c, mode)
            c.assertEqual(len(calls), 2, 'One initial and one bounded reconsideration call')
            c.assertEqual(len(c.rows(Recommendation)), 1, value)
            c.assertEqual(len([a for a in c.rows(AgentAction) if a.tool_name == 'suggest_recommendation']), 1)
            for text in (('17분 공부해볼까요?', '6분 공부해볼까요?') if mode == 'new_candidate' else actions):
                c.assertIn(text, value['reply'])
            request = calls[1].get('reconsideration')
            c.assertIsNotNone(request, 'Repair bindings must reach the real model adapter')
            c.assertEqual(request['attempt'], 1)
            c.assertEqual(request['execution_authority'], 'none')
            c.assertTrue(request['repairs'])
            c.assertTrue(request['input_sha256'])
            c.assertIn('absent_0.source', str(request))
            return value

        def sufficient(c):
            seed(c)
            value, calls = send(c, 'independent')
            c.assertEqual(len(calls), 1)
            c.assertEqual(len(c.rows(Recommendation)), 1, value)
            c.assertNotIn(actions[0], value['reply'])
            c.assertIn(actions[1], value['reply'])

        def shared(c):
            seed(c)
            value, calls = send(c, 'shared')
            c.assertEqual(len(calls), 1)
            c.assertEqual(len(c.rows(Recommendation)), 1, value)
            for text in actions:
                c.assertIn(text, value['reply'])
            c.assertNotIn('absent.shared', value['reply'])

        def stopped(c, mode):
            seed(c)
            value, calls = send(c, mode)
            c.assertEqual(len(calls), 2)
            c.assertEqual(c.rows(Recommendation), [])
            c.assertIn('보류', value['reply'])
            c.assertNotIn('absent', value['reply'])

        def revoked(c, retry=False):
            seed(c)
            value, calls = send(c, 'revoke_retry' if retry else 'revoke', expected=403)
            c.assertEqual(len(calls), 2 if retry else 1)
            c.assertEqual(c.rows(Recommendation), [])

        def replay(c):
            value = recovered(c)
            before = c.fingerprint()
            again, calls = send(c, body=dict(text=question, conversation_id=str(c.cid), request_id=value['request_id']))
            c.assertEqual(again, value)
            c.assertEqual(calls, [])
            c.assertEqual(c.fingerprint(), before)

        def after_revocation(c):
            value = recovered(c)
            h['h']['h']['p']['restrict'](c)
            before = c.fingerprint()
            send(c, body=dict(text=question, conversation_id=str(c.cid), request_id=value['request_id']), expected=409)
            display = c.call('GET', f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.json()['state'], 'restricted')
            c.assertEqual(c.fingerprint(), before)

        def lost_response(c):
            import main
            seed(c)
            body = dict(text=question, conversation_id=str(c.cid), request_id=str(uuid4()))
            complete = main.complete_chat_request
            def lost(*a, **kw):
                complete(*a, **kw)
                raise main.AuthenticatedOwnershipError()
            with patch.object(main, 'complete_chat_request', side_effect=lost):
                _, calls = send(c, body=body, expected=403)
            c.assertEqual(len(calls), 2)
            c.assertEqual(len(c.rows(Recommendation)), 1)
            before = c.fingerprint()
            value, calls = send(c, body=body)
            c.assertEqual(calls, [])
            c.assertEqual(c.fingerprint(), before)
            for text in actions: c.assertIn(text, value['reply'])
            c.observations.append(dict(fault='exception after real complete_chat_request commit',
                recovery_model_calls=0, duplicate_recommendations=0, database_unchanged=True))

        def current(c):
            seed(c)
            value, calls = send(c, 'normal')
            c.assertEqual(len(calls), 1)
            c.assertEqual(len(c.rows(Recommendation)), 1, value)

        def greeting(c):
            seed(c)
            value, calls = send(c, q='안녕. 오늘 하늘이 예쁘네.')
            c.assertEqual(calls, [])
            c.assertEqual(c.rows(Recommendation), [])

        def authority(c):
            seed(c)
            before = len(c.rows(AgentAction))
            value, calls = send(c, 'authority')
            c.assertEqual(len(calls), 2)
            c.assertEqual(c.rows(Recommendation), [])
            c.assertEqual(len(c.rows(AgentAction)), before)
            c.assertIn('보류', value['reply'])

        def binding(c):
            from agent.lv4.reconsideration import prepare_reconsideration, reconsideration_scope, current_reconsideration
            seed(c)
            results = []
            original = production._run_pipeline
            def inspect(*a, **kw):
                result = original(*a, **kw)
                results.append((result, a[0]))
                return result
            with patch.object(production, '_run_pipeline', side_effect=inspect):
                send(c, 'repeat')
            result, context = results[0]
            request = prepare_reconsideration(result, context)
            c.assertIsNotNone(request)
            with reconsideration_scope(request):
                c.assertEqual(current_reconsideration(question), request)
                with c.assertRaises(ValueError): current_reconsideration('다른 사용자 요청')
                with c.assertRaises(ValueError):
                    with reconsideration_scope(request): pass
            c.assertIsNone(current_reconsideration(question))
            forged = result.model_copy(update={'recommendation_opinion': result.recommendation_opinion.model_copy(
                update={'conclusion': '변경된 원문 또는 후보'})})
            c.assertIsNone(prepare_reconsideration(forged, context))

        def before_retry(c):
            from agent.lv4 import reconsideration
            original = reconsideration.prepare_reconsideration
            seed(c)
            def changed(result, context):
                value = original(result, context)
                if value is not None:
                    h['h']['h']['p']['restrict'](c)
                return value
            with patch.object(reconsideration, 'prepare_reconsideration', side_effect=changed):
                _, calls = send(c, expected=403)
            c.assertEqual(len(calls), 1, 'A newly invalid input must not be sent to a second model call')
            c.assertEqual(c.rows(Recommendation), [])

        def snapshot_changed(c):
            from agent.lv4 import reconsideration
            from models import Memory
            from datetime import timedelta
            original = reconsideration.prepare_reconsideration
            seed(c)
            def changed(result, context):
                value = original(result, context)
                if value is not None:
                    with c.factory() as db:
                        row = db.get(Memory, c.logic_memory.memory_id)
                        row.updated_at += timedelta(seconds=1)
                        db.commit()
                return value
            with patch.object(reconsideration, 'prepare_reconsideration', side_effect=changed):
                _, calls = send(c, expected=403)
            c.assertEqual(len(calls), 1, 'Changed source snapshot must not inherit the previous repair binding')
            c.assertEqual(c.rows(Recommendation), [])

        def snapshot(c):
            seed(c)
            raw = c.engine.raw_connection()
            try: data = raw.driver_connection.serialize()
            finally: raw.close()
            root = env['out'].parent
            (root / 'normal.sqlite').write_bytes(data)
            (root / 'normal.json').write_text(json.dumps(dict(uid=str(c.uid), oid=str(c.oid), cid=str(c.cid),
                memory=c.logic_memory.model_dump(mode='json'), fingerprint=c.fingerprint(),
                sha256=hashlib.sha256(data).hexdigest(), body=dict(text=question, conversation_id=str(c.cid),
                    request_id=str(uuid4()))), ensure_ascii=False, indent=2), 'utf8')

        def paired(c):
            from auth_context import AuthPrincipal
            from memory_schemas import SelectedMemory
            root = env['out'].parent
            data = (root / 'normal.sqlite').read_bytes()
            metadata = json.loads((root / 'normal.json').read_text('utf8'))
            c.assertEqual(hashlib.sha256(data).hexdigest(), metadata['sha256'])
            raw = c.engine.raw_connection()
            try: raw.driver_connection.deserialize(data)
            finally: raw.close()
            c.uid, c.oid, c.cid = map(UUID, (metadata['uid'], metadata['oid'], metadata['cid']))
            c.principal = AuthPrincipal(c.uid)
            c.logic_memory = SelectedMemory.model_validate(metadata['memory'])
            c.assertEqual(c.fingerprint(), metadata['fingerprint'])
            c.observations.append(dict(exact_snapshot=metadata))
            value, calls = send(c, 'normal', body=metadata['body'])
            c.assertEqual(len(calls), 1)
            c.assertEqual(len(c.rows(Recommendation)), 1, value)

        tests = dict(OR01=recovered, OR02=greeting, OR04=sufficient,
            OR05=lambda c: recovered(c, 'new_candidate'), OR06=lambda c: stopped(c, 'still_invalid'),
            OR07=shared, OR08=revoked, OR09=lambda c: stopped(c, 'failure'),
            OR10=lambda c: stopped(c, 'repeat'), OR12=replay, OR13=after_revocation,
            OR14=lambda c: h['tests']['Z06'](c), OR15=lambda c: h['tests']['Z05'](c), ORCONTROL=current,
            ORRACE=lambda c: revoked(c, True), OR11=authority, ORBIND=binding,
            ORBEFORE=before_retry, ORLOSS=lost_response, ORSNAPSHOTCHANGE=snapshot_changed,
            ORSNAPSHOT=snapshot, ORPAIRED=paired)
        if env.get('resumed_extension'):
            return env['resumed_extension'](locals())
        return {k:v for k,v in tests.items() if k not in {'ORSNAPSHOT', 'ORPAIRED'}} if not env['requested'] else tests

    return existing(previous, {**env, 'acceptance_product_extension': extend})


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
