"""Captured live-output replay through guarded RAM/ASGI; no live model calls."""
import json
import sys
from copy import deepcopy
from pathlib import Path


def cells(function):
    return dict(zip(function.__code__.co_freevars, (c.cell_contents for c in function.__closure__)))


def cases(previous, env):
    from relationship_target_tests import cases as target_cases
    old = target_cases(previous, env)
    helpers = cells(old['RT01'])
    report = helpers['report']
    structured = cells(helpers['send'])['structured']
    from models import Recommendation, DailyLifeEvent, GoalProgressEvent, Message
    from unittest.mock import patch
    from agent.lv4.critic_specialist import CriticSpecialist
    from agent.lv4.critic_context import CriticContext
    from agent.lv4.relationship_advice import semantic_review
    from agent.lv4.schemas import OpinionRisk

    root = Path(__file__).resolve().parents[2]
    ledger = json.loads((root/'docs/evidence/ad-three-judgments-20261204/raw/LEDGER_DELTA.original.json').read_text(encoding='utf8'))
    actual = json.loads(next(a['output_text'] for a in ledger['attempts_added'] if a['index'] == 587))
    question = next(json.loads(a['request']['input'][1]['content'])['current_user_utterance']
                    for a in ledger['attempts_added'] if a['index'] == 587)

    def send(c, body=None, expected=200, candidate=None):
        def writer(data):
            c.observations.append(dict(captured_model_replay=True, supplied_refs=[e['evidence_ref'] for e in data['recommendation_evidence']]))
            return deepcopy(actual if candidate is None else candidate)
        return structured(c, question, writer, body=body, expected=expected) if body else structured(c, question, writer, expected=expected)

    def pipeline(c):
        return next(o['pipeline'][0]['result'] for o in reversed(c.observations) if o.get('pipeline'))

    def original(c):
        report(c, '민수')
        send(c)
        result = pipeline(c)
        critic = result['critic_opinion']
        c.assertFalse(any(i['code'] == 'semantic_action_mismatch' for row in critic['claim_reviews'] for i in row['issues']), critic)
        c.expected_recommendations = 1

    def public(c):
        report(c, '민수')
        value = send(c)
        c.expected_recommendations = 1
        c.assertNotIn('현재는 연락을 미루는 선택이며', value['reply'])
        c.assertIn('후보 1:', value['reply'])
        c.assertIn('후보 2:', value['reply'])
        c.assertIn('민수에게', value['reply'])
        c.assertIn('기다려', value['reply'])
        row = c.rows(Recommendation)[0]
        c.assertNotEqual(row.primary_action, row.alternative_action)
        c.assertEqual(c.rows(DailyLifeEvent), [])
        c.assertEqual(c.rows(GoalProgressEvent), [])
        before = c.fingerprint()
        c.assertEqual(send(c, dict(text=question, conversation_id=str(c.cid), request_id=value['request_id'])), value)
        c.assertEqual(c.fingerprint(), before)
        c.observations.append(dict(reply=value['reply'], original_live_result='PASS_LIMITED; diagnostics and explanation defects retained in original evidence'))

    def context(c):
        from agent.lv4.schemas import AgentOpinion
        report(c, '민수')
        send(c)
        c.expected_recommendations = 1
        rec = AgentOpinion.model_validate(pipeline(c)['recommendation_opinion'])
        return CriticContext(current_utterance=question, recommendation_opinion=rec)

    def malformed(c):
        ctx = context(c)
        rec = ctx.recommendation_opinion
        allowed = {e.evidence_ref for e in rec.evidence if e.source_type == 'relationship'}
        c.assertEqual(len(semantic_review(rec, question, allowed)), 2)
        trace = json.loads(''.join(r.summary for r in rec.risks if r.code == 'contextual_selection'))
        for field in ('candidate_id', 'rendered', 'target_ref'):
            changed = deepcopy(trace)
            entry = changed['semantic_candidates'][1]
            if field == 'target_ref':
                entry['choice'][field] = 'relationship_999'
            else:
                entry[field] = 'tampered'
            serialized = json.dumps(changed, ensure_ascii=False)
            risks = [r for r in rec.risks if r.code != 'contextual_selection'] + [OpinionRisk(code='contextual_selection', summary=serialized[i:i+500]) for i in range(0, len(serialized), 500)]
            bad = rec.model_copy(update={'risks': risks})
            result = CriticSpecialist().run(ctx.model_copy(update={'recommendation_opinion': bad}))
            c.assertIn('semantic_action_mismatch', [r.code for r in result.risks])
            c.assertTrue(all('semantic_action_mismatch' in [i.code for i in row.issues] for row in result.claim_reviews))

    def unsafe_rationale(c):
        ctx = context(c)
        rec = ctx.recommendation_opinion.model_copy(update={'rationale_for_review': '반드시 성공합니다.'})
        result = CriticSpecialist().run(ctx.model_copy(update={'recommendation_opinion': rec}))
        c.assertIn('unverified_outcome_guarantee', [r.code for r in result.risks])
        rationale = next(row for row in result.claim_reviews if row.location == 'rationale')
        c.assertIn('unverified_outcome_guarantee', [i.code for i in rationale.issues])
        c.assertFalse(any(i.code == 'semantic_action_mismatch' for row in result.claim_reviews for i in row.issues))

    def source_changed(c):
        from uuid import UUID
        mid = report(c, '민수')
        value = send(c)
        c.expected_recommendations = 1
        with c.factory() as db:
            db.get(Message, UUID(str(mid))).content = '관계 보고를 정정했어.'
            db.commit()
        before = c.fingerprint()
        send(c, dict(text=question, conversation_id=str(c.cid), request_id=value['request_id']), expected=409)
        c.assertEqual(c.fingerprint(), before)

    def local_intent(c):
        ctx = context(c)
        rec = ctx.recommendation_opinion
        source = semantic_review(rec, question, {'relationship_0'})
        utterance = question + ' 지금은 연락하고 싶지 않아.'
        trace = json.loads(''.join(r.summary for r in rec.risks if r.code == 'contextual_selection'))
        trace['semantic_candidates'] = [dict(choice=choice.model_dump(mode='json'), candidate_id=choice.identity(utterance),
            rendered=choice.render(utterance)) for choice in source]
        serialized = json.dumps(trace, ensure_ascii=False)
        risks = [r for r in rec.risks if r.code != 'contextual_selection'] + [OpinionRisk(code='contextual_selection', summary=serialized[i:i+500]) for i in range(0, len(serialized), 500)]
        actions = [action.model_copy(update={'summary': choice.render(utterance)}) for action,choice in zip(rec.suggested_actions, source)]
        rec = rec.model_copy(update={'risks': risks, 'conclusion': actions[0].summary, 'suggested_actions': actions, 'rationale_for_review': None,
            'evidence': [e for e in rec.evidence if e.source_type != 'opinion']})
        result = CriticSpecialist().run(ctx.model_copy(update={'current_utterance': utterance, 'recommendation_opinion': rec}))
        c.assertIn('current_intent_violation', [r.code for r in result.risks])
        rows = {r.candidate_index: r for r in result.claim_reviews if r.location == 'candidate'}
        c.assertIn('current_intent_violation', [i.code for i in rows[0].issues])
        c.assertNotIn('current_intent_violation', [i.code for i in rows[1].issues])
        c.assertFalse(any(i.code == 'semantic_action_mismatch' for row in result.claim_reviews for i in row.issues))

    def old_sealed_reply(c):
        import lv4_production_service as service
        namespace = dict(vars(service))
        source = Path(__file__).with_name('relationship_projection_d339.py.txt').read_text(encoding='utf8')
        exec(compile(source, 'git-d339-projection-fixture', 'exec'), namespace)
        report(c, '민수')
        with patch.object(service, 'project_lv4_decision', namespace['project_lv4_decision']):
            value = send(c)
        c.expected_recommendations = 1
        c.assertIn('현재는 연락을 미루는 선택이며', value['reply'])
        before = c.fingerprint()
        c.assertEqual(send(c, dict(text=question, conversation_id=str(c.cid), request_id=value['request_id'])), value)
        c.assertEqual(c.fingerprint(), before)
        c.observations.append(dict(legacy_reply_preserved=True, scope='Old sealed response is not rewritten by new renderer'))

    return dict(RS01=original, RS02=public, RS03=malformed, RS04=unsafe_rationale, RS05=source_changed,
                RS06=local_intent, RS07=old_sealed_reply)


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
