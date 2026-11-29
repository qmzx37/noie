"""Independent comparison contrasts: controlled candidates, not independent model judgment."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_arbitrator_tests import cases as existing
    def extend(h):
        from datetime import datetime,timedelta,timezone
        from agent.lv4.schemas import OpinionEvidence
        from agent.lv4.critic_context import CriticConstraints
        from agent.lv4.recommendation_context import ScheduleContext
        from agent.lv4.state_context import StateContext,BodyState
        from agent.lv4.state_specialist import StateSpecialist
        q='개발 시작 범위를 비교해서 제안해줘.'
        small='8분 개발해볼까요?';large='18분 개발해볼까요?'
        source=OpinionEvidence(source_type='memory',evidence_ref='memory_0',summary='짧게 개발을 시작했던 경험',relevance=.9)
        fact=dict(key='memory_0.source_text',source_ref='memory_0',subject_ref='memory_0',predicate='source_text',
            value=source.summary,time_scope='unknown',basis='unknown')
        def check(text=large,index=0,**updates):
            base=dict(location='candidate',candidate_index=index,text=text,premise_keys=[fact['key']],
                subject_ref=f'candidate_{index}',predicate='ranking',value='preferred',time_scope='current',basis='conditional')
            return {**base,**updates}
        def run(c,texts=(large,small),checks=(),facts=(fact,),confidence=.8,constraints=None,question=q,extra=(source,),state=None):
            rec=h['opinion'](texts,question=question,checks=checks,extra=extra,confidence=confidence)
            return h['process'](c,rec,question=question,facts=facts,constraints=constraints,state=state)[0]
        def considerations(c,result):
            data=h['resolution'](c,result);value=getattr(data,'considerations',())
            c.assertTrue(value,'Reviewed comparison condition must survive the final decision');return value
        def timebox(minutes):return CriticConstraints(schedules=[ScheduleContext(title='면담',
            start_at=h['now']+timedelta(minutes=minutes),relevance=1)])
        def conditional(c):
            result=run(c,checks=[check()]);c.assertEqual(set(h['actions'](result)),{small,large})
            c.assertEqual(h['resolution'](c,result).outcome,'conditional')
            row=considerations(c,result)[0];c.assertEqual(tuple(row.evidence_refs),('memory_0',))
            c.assertEqual(row.check.predicate,'ranking');c.assertEqual(row.status,'conditional')
        def unknown(c):
            result=run(c,checks=[check(predicate='eligibility',value='failed',basis='reported')])
            c.assertEqual(set(h['actions'](result)),{small,large},'Unknown eligibility is not failure of an atomic action')
            c.assertEqual(h['resolution'](c,result).outcome,'conditional')
            c.assertIn('unknown_as_failure',{r.issue.code for r in h['resolution'](c,result).repairs})
        def hard(c):
            result=run(c,checks=[check(predicate='eligibility',value='failed',basis='reported')],constraints=timebox(12))
            c.assertEqual(h['actions'](result),[small],'Hard time witness must not become an adjustable comparison preference')
        def confidence(c):
            for score in (.03,.999):
                result=run(c,checks=[check(predicate='eligibility',value='failed',basis='reported')],confidence=score)
                c.assertEqual(set(h['actions'](result)),{small,large})
                invalid=run(c,texts=('개발하면 반드시 성공합니다.',small),confidence=score)
                c.assertEqual(h['actions'](invalid),[small])
        def intent(c):
            result=run(c,question='장기적으로 개발 실력을 키우려 해. 하지만 오늘은 쉬기로 했어.')
            c.assertEqual(result.result_status,'NO_RECOMMENDATION');c.assertEqual(h['actions'](result),[])
        def window(c):
            first=run(c,constraints=timebox(12));second=run(c,constraints=timebox(26))
            c.assertEqual(h['actions'](first),[small]);c.assertEqual(set(h['actions'](second)),{small,large})
        def state(c):
            question='지금 무엇을 할지 비교해서 추천해줘.'
            outcomes=[]
            for fatigue in (.1,.95):
                s=StateSpecialist().run(StateContext(as_of=h['now'],body=BodyState(fatigue=fatigue,energy=1-fatigue,
                    observed_at=h['now'],confidence=.9)))
                value=run(c,texts=('40분 개발해볼까요?','잠시 쉬어볼까요?'),question=question,extra=s.evidence,state=s,facts=())
                outcomes.append(h['actions'](value))
            c.assertIn('40분 개발해볼까요?',outcomes[0]);c.assertNotIn('40분 개발해볼까요?',outcomes[1])
            c.assertIn('잠시 쉬어볼까요?',outcomes[1])
        def order(c):
            first=run(c,checks=[check()])
            second=run(c,texts=(small,large),checks=[check(index=1)])
            c.assertEqual(set(h['actions'](first)),set(h['actions'](second)))
            a=considerations(c,first)[0];b=considerations(c,second)[0]
            c.assertEqual(a.candidate_id,b.candidate_id)
            # An unrelated input fact does not provide a new value criterion.
            unrelated={**fact,'key':'memory_1.source_text','source_ref':'memory_1','subject_ref':'memory_1','value':'별개의 과거 관찰'}
            third=run(c,checks=[check()],facts=(fact,unrelated))
            c.assertEqual(set(h['actions'](third)),set(h['actions'](first)))
        def missing(c):
            checks=[check(text=t,index=i) for i,t in enumerate((large,small))]
            value=run(c,checks=checks,facts=());c.assertEqual(h['actions'](value),[])
            c.assertEqual(h['resolution'](c,value).outcome,'hold')
        def hypothesis(c):
            base=dict(location='candidate',candidate_index=0,text=large,premise_keys=['body_source.fatigue'],
                subject_ref='body_source',predicate='fatigue',value='0.9',time_scope='current',basis='conditional')
            f=dict(key='body_source.fatigue',source_ref='body_source',subject_ref='body_source',predicate='fatigue',
                value='0.1',time_scope='current',basis='reported')
            e=OpinionEvidence(source_type='state',evidence_ref='body_source',summary='body: fatigue=0.1',observed_at=h['now'])
            conditional=run(c,checks=[base],facts=(f,),extra=(e,))
            actual=run(c,checks=[{**base,'basis':'reported'}],facts=(f,),extra=(e,))
            c.assertEqual(set(h['actions'](conditional)),{small,large});c.assertEqual(h['resolution'](c,conditional).outcome,'conditional')
            c.assertEqual(h['actions'](actual),[small]);c.assertTrue(considerations(c,conditional))
        def no_rerun(c):
            value=run(c,texts=('개발하면 반드시 성공합니다.',small))
            c.assertEqual(h['actions'](value),[small]);data=h['resolution'](c,value)
            c.assertEqual(data.rerun_authority,'none');c.assertEqual(data.execution_authority,'none')
            invalid=run(c,texts=('개발하면 반드시 성공합니다.','개발을 실행 완료했어요.'))
            c.assertEqual(h['actions'](invalid),[]);c.assertEqual(h['resolution'](c,invalid).outcome,'reconsider')
        def subject(c):
            results=[]
            for statement in (q,'격리된 합성 작업 주체가 개발 시작 범위를 비교하려고 해.'):
                value=run(c,checks=[check()],question=statement);results.append(set(h['actions'](value)))
                c.assertEqual(h['resolution'](c,value).execution_authority,'none')
            c.assertEqual(*results)
            c.observations.append(dict(scope='Pure judgment DTO on two synthetic statements; no SELF instance/data/authority created'))
        def same_goal_state(c):
            for fatigue,expected in ((.1,{small,'40분 개발해볼까요?'}),(.95,{small})):
                s=StateSpecialist().run(StateContext(as_of=h['now'],body=BodyState(fatigue=fatigue,energy=1-fatigue,
                    observed_at=h['now'],confidence=.9)))
                result=run(c,texts=('40분 개발해볼까요?',small),question=q,extra=s.evidence,state=s,facts=())
                c.assertEqual(set(h['actions'](result)),expected)
        def proof_contract(c):
            from pydantic import ValidationError
            from agent.lv4.schemas import ClaimReview,DecisionResolution
            from agent.lv4.critic_specialist import CriticSpecialist
            from agent.lv4.critic_context import CriticContext
            from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
            from agent.lv4.arbitrator_context import ArbitratorContext
            rec=h['opinion']((large,small),question=q,extra=(source,),checks=[check()])
            critic=CriticSpecialist().run(CriticContext(current_utterance=q,recommendation_opinion=rec,semantic_facts=[fact]))
            row=critic.claim_reviews[0];data=row.model_dump(mode='json')
            bad={**data,'reviewed_arguments':[{'check':{**check(),'candidate_index':1},'evidence_refs':['memory_0']}]}
            with c.assertRaises(ValidationError):ClaimReview.model_validate(bad)
            proof=row.reviewed_arguments[0].model_copy(update={'evidence_refs':('another_user_memory',)})
            forged=row.model_copy(update={'reviewed_arguments':(proof,)})
            critic=critic.model_copy(update={'claim_reviews':(forged,*critic.claim_reviews[1:])})
            held=ArbitratorSpecialist().run(ArbitratorContext(current_utterance=q,recommendation_opinion=rec,critic_opinion=critic))
            c.assertEqual(h['actions'](held),[])
            value=run(c,checks=[check()]);payload=h['resolution'](c,value).model_dump(mode='json')
            with c.assertRaises(ValidationError):DecisionResolution.model_validate({**payload,'execution_authority':'execute'})
            with c.assertRaises(ValidationError):DecisionResolution.model_validate({**payload,'rerun_authority':'approved'})
        tests={f'V{i:02}':fn for i,fn in enumerate((conditional,unknown,hard,confidence,intent,window,state,order,missing,hypothesis,no_rerun,subject),1)}
        tests['V13']=same_goal_state
        tests['VPROOF']=proof_contract
        if env.get('value_extension'):return env['value_extension'](locals())
        return tests
    return existing(previous,{**env,'arbitrator_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
