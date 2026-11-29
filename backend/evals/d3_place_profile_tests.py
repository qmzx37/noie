"""Existing Place/joint profile recovery on actual RAM/ASGI, synthetic generation."""
import sys
from pathlib import Path


def cases(env):
    from d3_joint_tests import place_cases

    def extend(h):
        import json
        from types import SimpleNamespace
        from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
        from models import Recommendation, DailyLifeEvent, GoalProgressEvent

        def flow(c, profile='joint'):
            if profile in {'joint', 'mixed'}: h['setup'](c)
            else: env['flow'](c)
            if profile == 'mixed': h['seed_object'](c)
            before = [len(c.rows(m)) for m in (DailyLifeEvent, GoalProgressEvent)]
            calls = []
            def create(**kw):
                data = json.loads(kw['input'][1]['content'])
                attempt = len(calls)
                calls.append(data)
                rows = data['recommendation_evidence']
                refs = [e['evidence_ref'] for e in rows]
                places = [e for e in rows if e['source_type'] == 'place']
                pref = next(e['evidence_ref'] for e in places if json.loads(e['summary'])['kind'] == 'preference')
                visits = [e['evidence_ref'] for e in places if json.loads(e['summary'])['kind'] == 'visit']
                value = dict(needs_action=True, actions=[], needs_user_input=False, input_question=None,
                    future_work=None, used_evidence_refs=refs)
                choice = dict(version='place-suggestion-v1', purpose='reading', preference_ref=pref, experience_refs=visits)
                if profile == 'suggestion':
                    if not attempt: choice['experience_refs'] = []
                    value.update(place_suggestion=choice, used_evidence_refs=['current', *([pref]+visits if attempt else [pref])])
                elif profile == 'question':
                    value.update(needs_action=False, needs_user_input=True,
                        place_question=dict(purpose='reading' if attempt else 'study', preference_ref=pref, experience_ref=visits[0]))
                else:
                    extra = [e['evidence_ref'] for e in rows if e['source_type'] not in {'utterance','place','object'}]
                    options = [dict(operation='defer_place' if attempt else 'consider_place', place=choice,
                        object_ref=None, context_refs=extra)]
                    if profile == 'mixed': options.append(dict(operation='check_use' if attempt else 'continue_use',
                        place=None, object_ref='object_0', context_refs=extra))
                    value['joint'] = dict(version='joint-judgment-v1', choices=options)
                c.observations.append(dict(profile_output=value))
                return SimpleNamespace(status='completed', output_text=json.dumps(value, ensure_ascii=False))
            adapter = OpenAIRecommendationAdapter(client=SimpleNamespace(responses=SimpleNamespace(create=create)))
            text = ('피곤한 상태와 다가오는 일정을 고려해 독서할 장소와 노트북 사용 경험 및 불편 이유를 함께 고려해 구매나 교체를 추천해줘.'
                if profile=='mixed' else h['original'] if profile=='joint' else '독서할 장소를 추천해줘.')
            value = c.recommend(text, reasoner=adapter)
            c.assertEqual(len(calls), 2)
            c.assertEqual(calls[1]['reconsideration']['profile'],
                {'suggestion':'place-suggestion-v1','question':'place_question'}.get(profile,'joint-judgment-v1'))
            c.assertIn('사람이 많아 불편', value['reply'])
            if profile == 'question':
                c.assertIn('지금도 이 선호를 적용', value['reply'])
                c.assertEqual(c.rows(Recommendation), [])
            else:
                c.assertIn('독서해 보는 것을 제안', value['reply'])
                c.assertEqual(len(c.rows(Recommendation)), 1)
            if profile == 'mixed': c.assertIn('구매·교체를 결정하기 전에', value['reply'])
            c.assertEqual([len(c.rows(m)) for m in (DailyLifeEvent, GoalProgressEvent)], before)
            c.observations.append(dict(model_calls=len(calls), model_inputs=calls, final_reply=value['reply'],
                scope='actual /chat and persistence, controlled structured candidates'))
        return dict(PPL01=flow, PPL02=lambda c:flow(c,'suggestion'),
            PPL03=lambda c:flow(c,'question'), PRMIX=lambda c:flow(c,'mixed'))

    return place_cases({**env, 'joint_place_extension': extend})


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from place_suggestion_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
