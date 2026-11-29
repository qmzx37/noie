"""Profile retry contracts through active RAM/ASGI; controlled model outputs only."""
import sys
from pathlib import Path


def cases(previous, env):
    from d3_joint_tests import object_cases

    def extend(h):
        import json
        from uuid import uuid4
        from unittest.mock import patch
        from contextlib import ExitStack
        from models import Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent, Memory
        from agent.lv4.state_specialist import StateSpecialist
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from agent.lv4 import reconsideration
        from d3_joint_tests import providers
        import lv4_production_service as production

        question = h['q']

        def send(c, memory, mode='repair', body=None, expected=200, fault=None, q=None):
            calls, stages, traces = [], [], []
            pipeline = production._run_pipeline
            state, critic, arbitrator = StateSpecialist._run, CriticSpecialist._run, ArbitratorSpecialist._run
            def counted_state(self, request):
                stages.append('state')
                return state(self, request)
            def counted_critic(self, request):
                stages.append('critic')
                value = critic(self, request)
                if fault == 'critic' and len(calls) == 2:
                    from agent.lv4.schemas import OpinionRisk
                    value = value.model_copy(update={'risks': [OpinionRisk(code='unverified_completion', summary='Controlled review rejection')]})
                return value
            def counted_arbitrator(self, request):
                stages.append('arbitrator')
                value = arbitrator(self, request)
                if fault == 'arbitrator' and len(calls) == 2:
                    value = value.model_copy(update={'result_status': 'NEEDS_INPUT', 'needs_user_input': True,
                        'suggested_actions': [], 'conclusion': '기존 행동 후보를 지지할 근거를 확인해볼까요?'})
                return value
            def inspect(*a, **kw):
                value = pipeline(*a, **kw)
                traces.append(getattr(value, '_reconsideration_trace', None))
                return value
            def writer(data):
                attempt = len(calls)
                calls.append(data)
                if attempt and mode == 'failure': raise RuntimeError('controlled model failure')
                refs = [e['evidence_ref'] for e in data['recommendation_evidence']]
                extra = [ref for ref in refs if ref not in {'current', 'object_0'}]
                if mode.startswith('question'):
                    return dict(needs_action=False, actions=[], needs_user_input=True, input_question=None,
                        future_work=None, used_evidence_refs=['current', 'object_0'],
                        object_question=dict(purpose='replacement_check' if attempt or mode=='question_normal' else 'condition_check', object_ref='object_0'))
                if mode == 'future':
                    return dict(needs_action=True, actions=[], needs_user_input=False, input_question=None,
                        used_evidence_refs=['current'], future_work=dict(version='future-work-v1', operation='visualize',
                            target_category='dependency_relations', scope='generic'))
                good = dict(operation='check_use', place=None, object_ref='object_0', context_refs=extra)
                bad = {**good, 'operation': 'review_replacement'}
                choices = [good] if mode == 'normal' or (attempt and mode not in {'repeat', 'invalid'}) else [bad]
                if mode == 'independent': choices = [bad, good]
                if mode == 'two' and not attempt: choices = [bad, {**bad, 'operation': 'review_repair'}]
                value = dict(needs_action=True, actions=[], needs_user_input=False, input_question=None,
                    future_work=None, used_evidence_refs=refs,
                    joint=dict(version='joint-judgment-v1', choices=choices))
                if mode == 'profile_switch' and attempt:
                    value.update(needs_action=False, needs_user_input=True, joint=None,
                        object_question=dict(purpose='replacement_check', object_ref='object_0'))
                    value['used_evidence_refs'] = ['current', 'object_0']
                if mode == 'authority' and attempt:
                    value['joint']['choices'][0]['execution_authority'] = 'approved'
                if mode == 'multi_envelope':
                    value['object_question'] = dict(purpose='replacement_check', object_ref='object_0')
                c.observations.append(dict(synthetic_profile_output=value))
                return value
            with ExitStack() as stack:
                stack.enter_context(providers(c))
                stack.enter_context(patch.object(StateSpecialist, '_run', counted_state))
                stack.enter_context(patch.object(CriticSpecialist, '_run', counted_critic))
                stack.enter_context(patch.object(ArbitratorSpecialist, '_run', counted_arbitrator))
                stack.enter_context(patch.object(production, '_run_pipeline', side_effect=inspect))
                if fault == 'guard':
                    def reject_guard(*a, **kw):
                        stages.append('guard')
                        raise ValueError('controlled guard failure')
                    stack.enter_context(patch.object(production, 'validate_suggest_arguments', side_effect=reject_guard))
                value = h['h']['structured'](c, q or question, writer, body=body,
                    memories=[memory] if memory is not None else [], expected=expected)
            c.expected_recommendations = len(c.rows(Recommendation))
            c.observations.append(dict(profile_inputs=calls, stages=stages, reconsideration=traces))
            return value, calls, stages

        def setup(c):
            memory = h['setup'](c)
            c.profile_domain_before = [len(c.rows(m)) for m in (DailyLifeEvent, GoalProgressEvent)]
            return memory

        def saved(c, mode='repair'):
            memory = setup(c)
            value, calls, stages = send(c, memory, mode)
            c.assertEqual(len(calls), 1 if mode in {'normal', 'independent'} else 2)
            c.assertEqual(len(c.rows(Recommendation)), 1, value)
            c.assertIn('발열', value['reply'])
            c.assertIn('구매·교체를 결정하기 전에', value['reply'])
            c.assertNotIn('수리 가능 여부와 교체 대안', value['reply'])
            c.assertEqual([len(c.rows(m)) for m in (DailyLifeEvent, GoalProgressEvent)], c.profile_domain_before)
            if len(calls) == 2:
                binding = calls[1].get('reconsideration')
                c.assertIsNotNone(binding)
                c.assertEqual(binding['profile'], 'joint-judgment-v1')
                c.assertEqual(binding['execution_authority'], 'none')
                c.assertEqual(binding['attempt'], 1)
                c.assertTrue(binding['repairs'])
            return memory, value, calls, stages

        def efficient(c):
            _, _, _, stages = saved(c)
            c.assertEqual(stages.count('state'), 1, 'Unchanged State must not be recomputed for a profile retry')
            c.assertEqual(stages.count('critic'), 2)
            c.assertEqual(stages.count('arbitrator'), 2)

        def snapshot_change(c):
            from datetime import timedelta
            memory = setup(c)
            prepare = reconsideration.prepare_reconsideration
            def changed(result, context):
                value = prepare(result, context)
                if value is not None:
                    with c.factory() as db:
                        row = db.get(Memory, memory.memory_id)
                        row.updated_at += timedelta(seconds=1)
                        db.commit()
                return value
            with patch.object(reconsideration, 'prepare_reconsideration', side_effect=changed):
                _, calls, _ = send(c, memory, expected=403)
            c.assertEqual(len(calls), 1)
            c.assertEqual(c.rows(Recommendation), [])

        def blocked(c, mode='invalid', fault=None, expected=200):
            memory = setup(c)
            before = len(c.rows(AgentAction))
            value, calls, stages = send(c, memory, mode, fault=fault, expected=expected)
            c.assertEqual(len(calls), 2)
            c.assertEqual(c.rows(Recommendation), [], value)
            c.assertEqual(len(c.rows(AgentAction)), before)
            c.assertEqual([len(c.rows(m)) for m in (DailyLifeEvent, GoalProgressEvent)], c.profile_domain_before)
            if fault == 'guard': c.assertIn('guard', stages)

        def replay(c, lost=False):
            import main
            memory = setup(c)
            body = dict(text=question, conversation_id=str(c.cid), request_id=str(uuid4()))
            complete = main.complete_chat_request
            def fail(*a, **kw):
                complete(*a, **kw)
                raise main.AuthenticatedOwnershipError()
            with patch.object(main, 'complete_chat_request', side_effect=fail if lost else complete):
                first, calls, _ = send(c, memory, body=body, expected=403 if lost else 200)
            c.assertEqual(len(calls), 2)
            c.assertEqual(len(c.rows(Recommendation)), 1)
            before = c.fingerprint()
            value, calls, _ = send(c, memory, body=body)
            if not lost: c.assertEqual(value, first)
            c.assertEqual(calls, [])
            c.assertEqual(c.fingerprint(), before)
            c.assertEqual([len(c.rows(m)) for m in (DailyLifeEvent, GoalProgressEvent)], c.profile_domain_before)

        def object_question(c, normal=False):
            setup(c)
            before = len(c.rows(AgentAction))
            value, calls, stages = send(c, None, 'question_normal' if normal else 'question',
                q='노트북의 사용 경험과 불편 이유를 바탕으로 교체할지 추천해줘.')
            c.assertEqual(len(calls), 1 if normal else 2)
            c.assertIn('발열', value['reply'])
            c.assertIn('지금도 적용되는지', value['reply'])
            c.assertEqual(c.rows(Recommendation), [])
            c.assertEqual(len(c.rows(AgentAction)), before)

        def multiple_envelopes(c):
            memory = setup(c)
            before = len(c.rows(AgentAction))
            _, calls, _ = send(c, memory, 'multi_envelope')
            c.assertEqual(len(calls), 1)
            c.assertEqual(c.rows(Recommendation), [])
            c.assertEqual(len(c.rows(AgentAction)), before)

        def future(c):
            value, calls, _ = send(c, None, 'future', q='작업 순서를 추천해줘.')
            c.assertEqual(len(calls), 1)
            c.assertIn('의존 관계를 그래프', value['reply'])
            c.assertEqual(len(c.rows(Recommendation)), 1)

        def relationship(c):
            memory, writer = h['h']['relationship'](c, setup_only=True)
            value = h['h']['structured'](c,
                '지금 피곤해. 그 친구에게 연락할지 내 대화 선호도 고려해서 추천해줘.', writer, memories=[memory])
            c.expected_recommendations = 1
            c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertIn('초안',value['reply'])
            measured = next(o for o in reversed(c.observations) if 'model_calls' in o)
            c.assertEqual(measured['model_calls'],1)

        def relationship_independent(c):
            h['h']['relationship'](c, setup_only=True)
            calls=[]
            def candidate(data):
                attempt=len(calls);calls.append(data)
                refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
                target=next(r for r in refs if r.startswith('relationship_'))
                value=dict(profile='relationship-semantic-v1',status='recommend',used_evidence_refs=refs,
                    choices=[dict(candidate_id='primary',kind='draft',target_ref=target,channel='message',brief=True,
                        low_burden=True,first=False,defer_now=False,review_condition='none')],
                    rationale='그 친구는 지금 화가 나서 연락을 기다리고 있어.' if not attempt else '현재 연락 여부를 사용자가 선택할 후보입니다.',
                    confidence=.8,clarification=None)
                c.observations.append(dict(relationship_output=value,relationship_input=data))
                return value
            value=h['h']['structured'](c,'그 친구에게 연락할지 추천해줘.',candidate,memories=[])
            c.expected_recommendations=len(c.rows(Recommendation))
            c.assertEqual(len(calls),1, 'A valid server-owned draft must not trigger an unnecessary generation')
            c.assertIn('초안',value['reply'])
            c.assertNotIn('기다리고 있어',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertNotIn('기다리고 있어',c.rows(Recommendation)[0].rationale)

        def budget(c):
            from resource_budget import model_budget_scope, reserve_reconsideration
            with model_budget_scope():
                c.assertTrue(reserve_reconsideration())
                with model_budget_scope(): c.assertFalse(reserve_reconsideration())
            c.observations.append(dict(scope='shared request budget primitive, not independent DB concurrency', extra_generation_limit=1))

        def snapshot(c):
            import hashlib
            memory = setup(c)
            raw = c.engine.raw_connection()
            try: data = raw.driver_connection.serialize()
            finally: raw.close()
            root = env['out'].parent
            (root/'profile-normal.sqlite').write_bytes(data)
            (root/'profile-normal.json').write_text(json.dumps(dict(uid=str(c.uid), oid=str(c.oid), cid=str(c.cid),
                memory=memory.model_dump(mode='json'), fingerprint=c.fingerprint(), sha256=hashlib.sha256(data).hexdigest(),
                body=dict(text=question, conversation_id=str(c.cid), request_id=str(uuid4()))),ensure_ascii=False,indent=2),'utf8')

        def paired(c):
            import hashlib
            from uuid import UUID
            from memory_schemas import SelectedMemory
            from auth_context import AuthPrincipal
            root = env['out'].parent
            data = (root/'profile-normal.sqlite').read_bytes()
            meta = json.loads((root/'profile-normal.json').read_text('utf8'))
            c.assertEqual(hashlib.sha256(data).hexdigest(),meta['sha256'])
            raw = c.engine.raw_connection()
            try: raw.driver_connection.deserialize(data)
            finally: raw.close()
            c.uid,c.oid,c.cid = map(UUID,(meta['uid'],meta['oid'],meta['cid']))
            c.principal = AuthPrincipal(c.uid)
            c.assertEqual(c.fingerprint(),meta['fingerprint'])
            memory = SelectedMemory.model_validate(meta['memory'])
            c.observations.append(dict(exact_snapshot=meta))
            value,calls,_ = send(c,memory,'normal',body=meta['body'])
            c.assertEqual(len(calls),1)
            c.assertEqual(len(c.rows(Recommendation)),1,value)

        tests = dict(PR01=lambda c: saved(c, 'normal'), PR02=lambda c: saved(c, 'independent'),
            PR03=saved, PR04=efficient, PR05=snapshot_change, PR06=blocked,
            PR07=lambda c: blocked(c, 'authority'), PR08=lambda c: saved(c, 'two'),
            PR09=lambda c: saved(c, 'independent'), PR10=replay,
            PRCRITIC=lambda c: blocked(c, 'repair', fault='critic', expected=403), PRARBITRATOR=lambda c: blocked(c, 'repair', fault='arbitrator'),
            PRGUARD=lambda c: blocked(c, 'repair', fault='guard'),
            PRSWITCH=lambda c: blocked(c, 'profile_switch'), PRFAIL=lambda c: blocked(c, 'failure'),
            PRREPEAT=lambda c: blocked(c, 'repeat'), PRLOSS=lambda c: replay(c, True),
            PQ01=object_question, PQ00=lambda c:object_question(c,True), PFUTURE=future, PRREL=relationship,
            PRRELVALID=relationship_independent, PRBUDGET=budget,
            PRMULTI=multiple_envelopes, PRSNAPSHOT=snapshot, PRPAIRED=paired)
        if env.get('profile_extension'): return env['profile_extension'](locals())
        return tests if env['requested'] else {key:tests[key] for key in [f'PR{i:02}' for i in range(1,11)]}

    return object_cases(previous, {**env, 'joint_test_extension': extend})


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
