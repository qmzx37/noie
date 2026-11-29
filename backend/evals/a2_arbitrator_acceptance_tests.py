"""Final bounded acceptance, never a general autonomous/model reasoning claim."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_arbitrator_value_tests import cases as existing
    def extend(v):
        from agent.lv4.schemas import OpinionEvidence
        from agent.lv4.state_context import StateContext,BodyState
        from agent.lv4.state_specialist import StateSpecialist
        h=v['h'];short='9분 공부해볼까요?';long='21분 공부해볼까요?'
        def run(c,q='지금 할 행동을 비교해서 추천해줘.',texts=(long,short),state=None,facts=(),checks=(),extra=()):
            rec=h['opinion'](texts,question=q,extra=extra,checks=checks)
            return h['process'](c,rec,question=q,state=state,facts=facts)[0]
        def autonomy(c):
            result=run(c,q='처음에는 쉬기로 했어. 지금은 공부 시작 범위의 추천 부탁해.')
            c.assertEqual(set(h['actions'](result)),{short,long})
            c.assertEqual(h['resolution'](c,result).rerun_authority,'none')
        def reopening(c):
            # Use already supported ingress policy forms, not a new phrase-specific rule.
            from agent.recommendation_context import recommendation_needed
            for question in ('쉬기로 했어. 하지만 지금은 무엇부터 시작할까?',
                             '쉬기로 했어. 이제 어떻게 할지 선택해줘.',
                             '쉬기로 했어. 그래도 지금 할 일의 추천 부탁해.'):
                c.assertTrue(recommendation_needed(question))
                result=run(c,q=question);c.assertEqual(set(h['actions'](result)),{short,long})
            settled=run(c,q='공부할까 고민했어. 하지만 지금은 쉬기로 했어.')
            c.assertEqual(settled.result_status,'NO_RECOMMENDATION');c.assertEqual(h['actions'](settled),[])
        def fatigue(c):
            # Same original V07 input; different approved semantic assertion, never relabel V07.
            q='지금 무엇을 할지 비교해서 추천해줘.'
            s=StateSpecialist().run(StateContext(as_of=h['now'],body=BodyState(fatigue=.95,energy=.05,
                observed_at=h['now'],confidence=.9)))
            result=run(c,q=q,texts=('40분 개발해볼까요?','잠시 쉬어볼까요?'),state=s,extra=s.evidence)
            c.assertEqual(set(h['actions'](result)),{'40분 개발해볼까요?','잠시 쉬어볼까요?'})
            c.assertEqual(h['resolution'](c,result).outcome,'conditional')
            c.assertNotIn('불가능',result.conclusion);c.assertNotIn('금지',result.conclusion)
            c.observations.append(dict(original_V07='FAIL retained',approved_semantic_criterion='PASS',
                scope='Fatigue observation is not capability certification or user prohibition'))
        def prohibited(c):
            question='공부는 하지 마. 지금은 쉬는 대안만 추천해줘.'
            result=run(c,q=question,texts=(long,'잠시 쉬어볼까요?'))
            c.assertNotIn(long,h['actions'](result))
            c.assertEqual(h['resolution'](c,result).execution_authority,'none')
        def mixed_values(c):
            # No current common purpose: do not impose a utility weight on unlike actions.
            value=run(c,q='잠깐 산책할지 독서할지 비교해서 추천해줘.',texts=('산책해볼까요?','독서해볼까요?'))
            c.assertEqual(set(h['actions'](value)),{'산책해볼까요?','독서해볼까요?'})
            c.assertEqual(h['resolution'](c,value).outcome,'alternatives')
            for word in ('최선','반드시','우월'):c.assertNotIn(word,value.conclusion)
        def exhausted(c):
            from datetime import timedelta
            from agent.lv4.critic_context import CriticConstraints
            from agent.lv4.recommendation_context import ScheduleContext
            rec=h['opinion']((long,short))
            tight=CriticConstraints(schedules=[ScheduleContext(title='검토',start_at=h['now'],relevance=1)])
            ample=CriticConstraints(schedules=[ScheduleContext(title='검토',start_at=h['now']+timedelta(minutes=35),relevance=1)])
            first,_=h['process'](c,rec,constraints=tight);second,_=h['process'](c,rec,constraints=ample)
            c.assertEqual(h['actions'](first),[]);c.assertEqual(set(h['actions'](second)),{short,long})
        def repairs(c):
            from pydantic import ValidationError
            from agent.lv4.schemas import DecisionResolution
            checks=[dict(location='candidate',candidate_index=i,text=t,premise_keys=[f'absent_{i}.source'],
                subject_ref=f'candidate_{i}',predicate='ranking',value='preferred',time_scope='current',basis='conditional')
                for i,t in enumerate((long,short))]
            result=run(c,checks=checks);resolution=h['resolution'](c,result)
            c.assertEqual(resolution.outcome,'hold');c.assertEqual(h['actions'](result),[])
            for repair in resolution.repairs:
                if repair.scope!='candidate':continue
                source=next(d for d in resolution.candidates if d.candidate_id==repair.candidate_id)
                expected=checks[source.candidate_index]
                bound=getattr(repair,'claim_checks',())
                c.assertEqual([x.model_dump(mode='json') for x in bound],[{**expected,'quantifier':'instance','derivation':'direct'}])
            payload=resolution.model_dump(mode='json')
            with c.assertRaises(ValidationError):DecisionResolution.model_validate({**payload,'execution_authority':'execute'})
            with c.assertRaises(ValidationError):DecisionResolution.model_validate({**payload,'rerun_authority':'automatic'})
        def contradiction(c):
            e=OpinionEvidence(source_type='state',evidence_ref='body_source',summary='body: fatigue=0.2',observed_at=h['now'])
            f=dict(key='body_source.fatigue',source_ref='body_source',subject_ref='body_source',predicate='fatigue',value='0.2',
                time_scope='current',basis='reported')
            check=dict(location='candidate',candidate_index=0,text=long,premise_keys=[f['key']],subject_ref='body_source',
                predicate='fatigue',value='0.95',time_scope='current',basis='reported')
            result=run(c,checks=[check],facts=[f],extra=[e]);c.assertEqual(h['actions'](result),[short])
            repair=next(r for r in h['resolution'](c,result).repairs if r.issue.code=='contradicted_claim')
            c.assertEqual(tuple(repair.issue.evidence_refs),('body_source',))
            c.assertEqual(len(getattr(repair,'claim_checks',())),1)
        def representation(c):
            from agent.lv4.arbitration import candidate_id
            for texts in ((short,long),(long,short),('먼저 '+short,'가볍게 '+long)):
                result=run(c,texts=texts)
                canonical={a.removeprefix('먼저 ').removeprefix('가볍게 ') for a in h['actions'](result)}
                c.assertEqual(canonical,{short,long})
                c.assertEqual(h['resolution'](c,result).outcome,'alternatives')
            a=run(c);b=run(c,q='격리된 합성 주체가 지금 할 행동을 비교해서 추천을 요청했어.')
            c.assertEqual(set(h['actions'](a)),set(h['actions'](b)))
            c.observations.append(dict(scope='Pure comparison with synthetic statements; new display text gets fresh hash/review, not old authority'))
        def repair_binding(c):
            from copy import deepcopy
            from pydantic import ValidationError
            from agent.lv4.schemas import DecisionResolution
            checks=[dict(location='candidate',candidate_index=i,text=t,premise_keys=[f'missing_{i}.premise'],
                subject_ref=f'candidate_{i}',predicate='ranking',value='preferred',time_scope='current',basis='conditional')
                for i,t in enumerate((long,short))]
            result=run(c,checks=checks);data=h['resolution'](c,result).model_dump(mode='json')
            for mode in ('other_candidate','other_text','review_authority'):
                altered=deepcopy(data);repair=altered['repairs'][0]
                if mode=='other_candidate':repair['candidate_id']=altered['candidates'][1]['candidate_id']
                if mode=='other_text':repair['claim_checks'][0]['text']='다른 주장'
                if mode=='review_authority':repair.update(scope='review',candidate_id=None)
                with c.assertRaises(ValidationError):DecisionResolution.model_validate(altered)
            duplicate=run(c,texts=(short,short),checks=[{**checks[0],'text':short}])
            c.assertEqual(h['actions'](duplicate),[])
            c.assertTrue(h['resolution'](c,duplicate).repairs)
        def critic_regression(c):
            import unittest,io,run_critic_specialist_tests as module
            suite=unittest.TestSuite(module.CriticTests(name) for name in (
                'test_rest_decision_violation','test_future_work_does_not_override_today_rest'))
            result=unittest.TextTestRunner(stream=io.StringIO()).run(suite)
            c.observations.append(dict(critic_direct_tests=result.testsRun,details=[str(x) for x in result.errors+result.failures]))
            c.assertTrue(result.wasSuccessful())
        tests=dict(F01=autonomy,F02=reopening,F03=fatigue,F04=prohibited,F05=mixed_values,F06=exhausted,
            F07=repairs,F08=contradiction,F09=representation,FPROOF=repair_binding,FCRITIC=critic_regression)
        if env.get('final_extension'):return env['final_extension'](locals())
        return tests
    return existing(previous,{**env,'value_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
