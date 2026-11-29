"""Independent argument contrasts; structured replay is not model intelligence."""
import sys
from pathlib import Path


def cases(previous, env):
    from a2_critic_tests import cases as critic_cases

    def extend(h):
        import json
        from agent.lv4.schemas import AgentOpinion, OpinionEvidence
        from agent.lv4.critic_context import CriticContext
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_context import ArbitratorContext
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist

        question = '공부를 시작할지 추천해줘.'
        good = '5분 공부해볼까요?'

        def fact(**changes):
            return dict(key='object_0.condition', source_ref='object_0', subject_ref='object_0',
                        predicate='condition', value='working', time_scope='current',
                        basis='reported', relation='observation', **changes)

        def assertion(text='현재 상태를 보고했어요.', **changes):
            data = dict(location='rationale', candidate_index=None, text=text,
                        premise_keys=['object_0.condition'], subject_ref='object_0',
                        predicate='condition', value='working', time_scope='current',
                        basis='reported', quantifier='instance', derivation='direct')
            return {**data, **changes}

        def review(c, facts, assertions, texts=(good,)):
            reason=' '.join(a['text'] for a in assertions if a['location']=='rationale') or None
            fields=dict(agent_name='recommendation', conclusion=texts[0], confidence=.9,
                        evidence=[OpinionEvidence(source_type='utterance', evidence_ref='current', summary=question)],
                        suggested_actions=[dict(type='recommendation', intent='suggest_recommendation', mode='suggest', summary=t) for t in texts],
                        rationale_for_review=reason)
            if 'reasoning_checks' in AgentOpinion.model_fields:fields['reasoning_checks']=assertions
            rec=AgentOpinion(**fields)
            args=dict(current_utterance=question, recommendation_opinion=rec)
            if 'semantic_facts' in CriticContext.model_fields:args['semantic_facts']=facts
            context=CriticContext(**args)
            value=CriticSpecialist().run(context)
            c.observations.append(dict(structured_input=context.model_dump(mode='json'),
                                       review=value.model_dump(mode='json'), expected_kind='A/B; not C'))
            return rec, value

        def check(c, facts, a, expected=None):
            _,value=review(c,facts,[a]); codes={r.code for r in value.risks}
            if expected:c.assertIn(expected,codes)
            else:c.assertEqual(codes,set())
            return value

        def missing_contradiction(c):
            check(c,[],assertion(), 'missing_premise')
            value=check(c,[fact()],assertion(value='broken'),'contradicted_claim')
            c.assertNotIn('missing_premise',{r.code for r in value.risks})

        def same_source(c):
            check(c,[fact()],assertion())
            check(c,[fact()],assertion(predicate='capacity',value='high'),'non_entailing_evidence')

        def necessary(c):
            f=fact();f.update(key='schedule_0.window',source_ref='schedule_0',subject_ref='current',predicate='time_window',value='600',relation='necessary')
            a=assertion(premise_keys=[f['key']],subject_ref='current',predicate='capacity',value='sufficient',derivation='sufficiency')
            check(c,[f],a,'necessary_not_sufficient')
            check(c,[f],{**a,'basis':'conditional'})

        def generalize(c):
            check(c,[fact()],assertion(quantifier='universal'),'unsupported_generalization')
            check(c,[fact()],assertion())

        def ranking(c):
            check(c,[fact()],assertion(derivation='exclusion',predicate='best',value='true'),'unsupported_best')

        def time_scope(c):
            f=fact();f['time_scope']='past'
            check(c,[f],assertion(),'temporal_expansion')
            check(c,[f],assertion(time_scope='past'))

        def causality(c):
            for relation in ('observation','sequence','interpretation'):
                f=fact();f['relation']=relation
                a=assertion(derivation='causal',predicate='cause',value='temperature')
                check(c,[f],a,'unverified_cause')
                check(c,[f],{**a,'basis':'hypothesis'})

        def inconsistent(c):
            a=assertion();b=assertion(text='같은 시점 상태는 다르게 단정해요.',value='broken')
            _,value=review(c,[fact()],[a,b])
            c.assertIn('inconsistent_claims',{r.code for r in value.risks})

        def subjective(c):
            f=fact();f.update(key='place_0.preference',source_ref='place_0',subject_ref='place_0',predicate='preference',value='like')
            a=assertion(premise_keys=[f['key']],subject_ref='place_0',predicate='preference',value='like')
            check(c,[f],a)
            check(c,[f],{**a,'basis':'objective'},'report_as_objective')

        def conditional(c):
            f=fact();f['basis']='conditional'
            check(c,[f],assertion(),'conditional_promotion')
            check(c,[f],assertion(basis='conditional'))

        def changed_subject(c):
            check(c,[fact()],assertion(subject_ref='object_1'),'wrong_claim_subject')
            a=assertion();a['premise_keys']=['invented.report']
            check(c,[fact()],a,'missing_premise')

        def independent(c):
            bad='뜨거워서 고장이 났으니 공부해볼까요?'
            a=assertion(text=bad,location='candidate',candidate_index=0,derivation='causal',predicate='cause',value='heat')
            rec,value=review(c,[fact()],[a],(bad,good))
            selected=ArbitratorSpecialist().run(ArbitratorContext(current_utterance=question,recommendation_opinion=rec,critic_opinion=value))
            c.assertEqual([x.summary for x in selected.suggested_actions],['선택 후보: '+good])
            c.assertIn('unverified_cause',{r.code for r in value.risks})

        def direction(c):
            value=check(c,[fact()],assertion(derivation='causal',predicate='cause',value='heat'),'unverified_cause')
            items=[i for row in value.claim_reviews for i in row.issues if i.code=='unverified_cause']
            c.assertTrue(items);i=items[0]
            c.assertEqual(i.claim_text,'현재 상태를 보고했어요.')
            c.assertIn('object_0',i.evidence_refs);c.assertTrue(i.required_condition)
            c.assertNotIn('거짓',i.direction)

        selected=dict(LS01=missing_contradiction,LS02=same_source,LS03=necessary,LS04=generalize,
                      LS05=ranking,LS06=time_scope,LS07=causality,LS08=inconsistent,
                      LS09=subjective,LS10=conditional,LS11=changed_subject,LS12=independent,LS13=direction)
        if env.get('logic_extension'):return env['logic_extension'](locals())
        return selected

    return critic_cases(previous,{**env,'critic_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
