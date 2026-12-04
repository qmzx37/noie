"""Source-bound relationship targets; guarded RAM/ASGI, synthetic model only."""
import sys
from pathlib import Path


def cases(previous, env):
    from a2_recommendation_depth_tests import cases as depth_cases

    def extend(depth):
        import json
        import re
        from unittest.mock import patch
        from models import Recommendation, DailyLifeEvent, GoalProgressEvent, Message
        from agent.lv4 import relationship_advice as advice
        from agent.lv4.recommendation_specialist import prepare_evidence
        from agent.lv4.recommendation_context import RecommendationContext, RelationshipContext
        from datetime import datetime, timezone
        h = depth['h']
        structured = h['long']['structured']

        def report(c, label):
            import agent.record_relationship_event_executor as executor
            text = label + '는 내 친구야.'
            with patch.object(executor, 'SessionLocal', c.factory):
                return h['state']['create_action'](c, 'relationship', 'record_relationship_event', dict(records=[dict(
                    person_label=label, identity_kind='named', record_kind='social_relation', relationship_type='friend',
                    meaning_relation_type=None, relationship_statement=text, temporal_scope='current', confidence=.95)]), text, False)

        def send(c, text, body=None, expected=200, calls=None):
            def writer(data):
                if calls is not None:
                    calls.append(data)
                refs = [e['evidence_ref'] for e in data['recommendation_evidence']]
                if not any(r.startswith('relationship_') for r in refs):
                    return dict(needs_action=False, actions=[], used_evidence_refs=['current'], needs_user_input=True,
                        input_question='비교하고 있는 두 선택지가 무엇인가요?', future_work=None)
                target = next(r for r in refs if r.startswith('relationship_'))
                joint = any(e['source_type'] in {'state', 'memory'} for e in data['recommendation_evidence'])
                return dict(profile='relationship-semantic-v1', status='recommend', confidence=.8, clarification=None,
                    rationale=None if joint else '현재 보고된 관계를 참고한 두 선택이며 상대 의도는 미확인입니다.',
                    used_evidence_refs=refs, choices=[
                        dict(candidate_id='primary', kind='greeting', target_ref=target, channel='message', brief=False,
                             low_burden=False, first=False, defer_now=False, review_condition='none'),
                        dict(candidate_id='alternative', kind='postpone', target_ref=target, channel=None, brief=False,
                             low_burden=False, first=False, defer_now=True, review_condition='none')])
            return structured(c, text, writer, body=body, expected=expected) if body else structured(c, text, writer, expected=expected)

        def original(c):
            baseline = globals().get('BASELINE_SUBJECT_SOURCE')
            if baseline:
                namespace = {'re': re}
                exec(compile(baseline, 'captured-baseline-semantic-subject', 'exec'), namespace)
                c.stack.enter_context(patch.object(advice, 'semantic_subject', namespace['semantic_subject']))
            report(c, '민수')
            text = '민수에게 연락할지 잠깐 기다릴지 추천해줘.'
            calls = []
            value = send(c, text, calls=calls)
            c.assertEqual(len(calls), 1)
            c.assertIn('민수에게', value['reply'])
            c.assertIn('기다려', value['reply'])
            c.expected_recommendations = 1
            c.assertEqual(len(c.rows(Recommendation)), 1)
            c.assertEqual(c.rows(DailyLifeEvent), [])
            c.assertEqual(c.rows(GoalProgressEvent), [])
            before = c.fingerprint()
            c.assertEqual(send(c, text, body=dict(text=text, conversation_id=str(c.cid), request_id=value['request_id']), calls=calls), value)
            c.assertEqual(c.fingerprint(), before)
            c.assertEqual(len(calls), 1)
            c.observations.append(dict(original_input=text, assertion='target + two operations + Recommendation1; exact replay model0',
                actual_model='NOT_RUN', reply=value['reply']))

        def diverse(c):
            for label in ('하린', 'Alex', '민수진'):
                report(c, label)
                value = send(c, label + '한테 연락할지 기다릴지 추천해줘.')
                c.assertIn(label + '에게', value['reply'])
            c.expected_recommendations = 3

        def binding(c):
            def context(label, question):
                return RecommendationContext(current_utterance=question, reference_time=datetime.now(timezone.utc),
                    relationships=[RelationshipContext(person_label=label, identity_kind='named', summary=label+'는 내 친구야.',
                        record_kind='social_relation', temporal_scope='current', confidence=.9, relevance=.9)])
            text = '민수에게 연락할지 기다릴지 추천해줘.'
            request = context('민수', text)
            evidence = prepare_evidence(request)
            request._relationship_targets = {'relationship_0': ('민수',)}
            c.assertEqual(advice.semantic_target_refs(request, evidence), {'relationship_0'})
            c.assertNotIn('_relationship_targets', request.model_dump())
            for question in ('민수에게 연락할지 철수에게 연락할지 추천해줘.', '걔에게 연락할지 추천해줘.'):
                request = context('민수', question)
                request._relationship_targets = {'relationship_0': ('민수',)}
                with c.assertRaises(ValueError):
                    advice.semantic_target_refs(request, evidence)
            request = context('민수진', text)
            with c.assertRaises(ValueError):
                advice.semantic_target_refs(request, prepare_evidence(request))
            request = context('민수', text)
            with c.assertRaises(ValueError):
                advice.semantic_target_refs(request, prepare_evidence(request))

        def ambiguous(c):
            report(c, '민수'); report(c, '철수')
            calls = []
            value = send(c, '민수에게 연락할지 철수에게 연락할지 추천해줘.', calls=calls)
            # Provider가 복수 대상을 제외한 경우 일반 확인 호출은 가능하지만 대상 선택은 불가합니다.
            c.assertLessEqual(len(calls), 1)
            for data in calls:
                c.assertFalse(any(e['source_type'] == 'relationship' for e in data['recommendation_evidence']))
            c.assertEqual(c.rows(Recommendation), [])
            c.assertNotIn('선택 후보:', value['reply'])

        def changed(c):
            mid = report(c, '하린')
            text = '하린에게 연락할지 기다릴지 추천해줘.'
            value = send(c, text)
            c.expected_recommendations = 1
            with c.factory() as db:
                from uuid import UUID
                db.get(Message, UUID(str(mid))).content = '원래 관계 보고를 정정했어.'
                db.commit()
            before = c.fingerprint()
            calls = []
            send(c, text, body=dict(text=text, conversation_id=str(c.cid), request_id=value['request_id']), expected=409, calls=calls)
            c.assertEqual(calls, [])
            c.assertEqual(c.fingerprint(), before)

        def object_conditional(c, force_replacement=False):
            from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
            rec = h['h']
            c.identity('업무기기')
            rec['h']['say'](c, '업무기기는 발열 때문에 불편했어.')
            captured = []
            original_adapter = OpenAIRecommendationAdapter.__call__

            def traced(adapter, context, evidence):
                captured.extend(e.model_dump(mode='json') for e in evidence if e.source_type == 'object')
                return original_adapter(adapter, context, evidence)

            before = len(c.rows(DailyLifeEvent))
            operations = ('review_replacement',) if force_replacement else ('check_use', 'defer_decision')
            with patch.object(OpenAIRecommendationAdapter, '__call__', traced):
                value = rec['send'](c, '업무기기를 교체할지 추천해줘.', operations=operations,
                    comparison=None if force_replacement else 'alternatives')
            c.assertEqual(len(captured), 2 if force_replacement else 1)
            data = json.loads(captured[0]['summary'])
            c.assertEqual(data['current'], {})
            c.assertTrue(any(f['kind'] == 'evaluation' and f['scope'] == 'past' for f in data['history']))
            if force_replacement:
                c.assertEqual(c.rows(Recommendation), [])
            else:
                c.expected_recommendations = 1
                row = c.rows(Recommendation)[0]
                c.assertIsNotNone(row.alternative_action)
                c.assertNotEqual(row.primary_action, row.alternative_action)
                c.assertIn('발열', value['reply'])
                c.assertIn('지금도 고장이거나 교체가 필수라고 보지', value['reply'])
            c.assertEqual(len(c.rows(DailyLifeEvent)), before)
            c.observations.append(dict(scope='Conditional expression eligibility, not the original rebind case or actual model judgment',
                captured=captured, reply=value['reply']))

        def place_material(c):
            from agent.place_suggestion import PlaceSuggestion
            subject = Path(__file__).resolve().parents[2]
            record = json.loads((subject/'docs/evidence/ad-residual-disposition-20261202/EVIDENCE.json').read_text(encoding='utf8'))
            rows = record['place']['transmitted_evidence']
            summaries = {e['evidence_ref']: e['summary'] for e in rows if e['source_type'] == 'place'}
            facts = {ref: json.loads(summary) for ref, summary in summaries.items()}
            pref = next(ref for ref, f in facts.items() if f['kind'] == 'preference' and f['preference'] == 'like')
            experience = next(ref for ref, f in facts.items() if f['kind'] == 'visit')
            c.assertEqual(facts[pref]['confirmed_place_label'], facts[experience]['confirmed_place_label'])
            c.assertEqual(facts[pref]['report']['scope'], 'current')
            c.assertEqual(facts[experience]['report']['scope'], 'past')
            c.assertTrue(all(f['report']['purpose'] == '독서' and f['report']['basis'] == 'USER_REPORTED' for f in facts.values()))
            proposal = PlaceSuggestion(version='place-suggestion-v1', purpose='reading', preference_ref=pref, experience_refs=(experience,))
            value = proposal.arguments(summaries)
            c.assertIn(facts[pref]['confirmed_place_label'], value.primary_action)
            c.assertIn(facts[pref]['report']['quote'], value.rationale)
            c.assertIn(facts[experience]['report']['quote'], value.rationale)
            c.observations.append(dict(scope='Captured actual input and current bounded renderer only; not fresh source/DB validation or live intelligence PASS',
                input_refs=[pref, experience], original_actual_candidate=record['place']['actual_model_candidate']))

        return dict(RT01=original, RT02=diverse, RT03=binding, RT04=ambiguous, RT05=changed,
                    RT06=depth['relationship_state'], RT07=object_conditional,
                    RT08=lambda c: object_conditional(c, True), RT09=place_material)

    return depth_cases(previous, {**env, 'depth_extension': extend})


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
