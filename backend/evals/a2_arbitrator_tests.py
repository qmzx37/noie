"""Bounded arbitration contrasts; real pipeline replay is separate from model judgment."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_critic_perspective_tests import cases as critic_cases
    def extend(h):
        import json
        from datetime import datetime,timedelta,timezone
        from agent.lv4.schemas import AgentOpinion,OpinionEvidence,OpinionRisk,ClaimIssue
        from agent.lv4.critic_context import CriticContext,CriticConstraints
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_context import ArbitratorContext
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from agent.lv4.state_context import StateContext,BodyState
        from agent.lv4.state_specialist import StateSpecialist
        from agent.lv4.recommendation_context import ScheduleContext
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent
        q='공부 범위를 골라볼까?';short='5분 공부해볼까요?';longer='25분 공부해볼까요?'
        now=datetime.now(timezone.utc)
        def opinion(texts=(short,),question=q,extra=(),reason=None,checks=(),confidence=.9):
            return AgentOpinion(agent_name='recommendation',conclusion=texts[0],confidence=confidence,
                evidence=[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=question),*extra],
                suggested_actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',summary=t) for t in texts],
                rationale_for_review=reason,reasoning_checks=checks,candidate_contract='bounded_behavior')
        def process(c,rec,state=None,constraints=None,facts=(),critic=None,question=q):
            if critic is None:critic=CriticSpecialist().run(CriticContext(current_utterance=question,reference_time=now,
                recommendation_opinion=rec,state_opinion=state,relevant_constraints=constraints or CriticConstraints(),semantic_facts=facts))
            context=ArbitratorContext(current_utterance=question,reference_time=now,recommendation_opinion=rec,state_opinion=state,critic_opinion=critic)
            result=ArbitratorSpecialist().run(context)
            c.observations.append(dict(input=context.model_dump(mode='json'),result=result.model_dump(mode='json'),actual_model='NOT_RUN'))
            return result,critic
        def actions(value):return [x.summary.removeprefix('선택 후보: ') for x in value.suggested_actions]
        def resolution(c,value):
            data=getattr(value,'resolution',None);c.assertIsNotNone(data,'Bounded decision and repair outcome required');return data
        def constraints(minutes):return CriticConstraints(schedules=[ScheduleContext(title='회의',start_at=now+timedelta(minutes=minutes),relevance=1)])
        def state():return StateSpecialist().run(StateContext(as_of=now,body=BodyState(fatigue=.1,confidence=.8,observed_at=now)))
        def ar01(c):
            result,_=process(c,opinion());c.assertEqual(actions(result),[short])
        def ar02(c):
            result,_=process(c,opinion(('반드시 성공합니다. 공부해볼까요?',),confidence=.999))
            c.assertEqual(actions(result),[])
        def ar03(c):
            result,_=process(c,opinion((longer,short)),constraints=constraints(12))
            c.assertEqual(actions(result),[short]);c.assertNotIn('시간 범위',result.conclusion)
        def ar04(c):
            result,_=process(c,opinion((short,'10분 공부해볼까요?')))
            c.assertEqual(set(actions(result)),{short,'10분 공부해볼까요?'})
            c.assertEqual(resolution(c,result).outcome,'alternatives')
        def ar05(c):
            text='오늘은 쉬기로 했어.'
            result,_=process(c,opinion(question=text),question=text)
            c.assertEqual(result.result_status,'NO_RECOMMENDATION');c.assertEqual(actions(result),[])
        def ar06(c):
            rec=opinion((longer,short))
            tight,_=process(c,rec,constraints=constraints(12));ample,_=process(c,rec,constraints=constraints(40))
            c.assertEqual(actions(tight),[short]);c.assertEqual(set(actions(ample)),{longer,short})
        def ar07(c):
            rec=opinion();old=CriticSpecialist().run(CriticContext(current_utterance=q,recommendation_opinion=rec))
            changed=opinion(('10분 공부해볼까요?',))
            result,_=process(c,changed,critic=old)
            c.assertEqual(actions(result),[]);c.assertEqual(resolution(c,result).outcome,'hold')
        def ar08(c):
            reason='앞선 관찰이 작업 결과의 원인입니다.'
            f=dict(key='body_source.fatigue',source_ref='body_source',subject_ref='body_source',predicate='fatigue',value='0.1',time_scope='unknown')
            check=dict(location='rationale',candidate_index=None,text=reason,premise_keys=[f['key']],subject_ref='body_source',predicate='cause',
                       value='work_effect',time_scope='unknown',basis='reported',derivation='causal')
            result,_=process(c,opinion(reason=reason,checks=[check]),facts=[f]);c.assertEqual(actions(result),[short])
            c.assertNotIn('원인',result.conclusion)
        def ar09(c):
            s=state();rec=opinion(('몸이 피곤하니 5분 공부해볼까요?',short),extra=s.evidence)
            result,_=process(c,rec,state=s);c.assertEqual(actions(result),[short])
            c.observations.append(dict(scope='Candidate-local semantic premise invalidity, not post-model permission revocation'))
        def ar10(c):
            checks=[dict(location='candidate',candidate_index=i,text=t,premise_keys=['missing.source'],subject_ref='object_0',
                predicate='condition',value='broken',time_scope='current',basis='reported') for i,t in enumerate((short,longer))]
            result,_=process(c,opinion((short,longer),checks=checks))
            c.assertEqual(actions(result),[]);c.assertEqual(resolution(c,result).outcome,'hold')
        def ar11(c):
            first,_=process(c,opinion((longer,short)),constraints=constraints(12))
            second,_=process(c,opinion((short,longer)),constraints=constraints(12))
            c.assertEqual(actions(first),[short]);c.assertEqual(actions(second),[short])
            c.assertEqual(resolution(c,first).selected_candidate_ids,resolution(c,second).selected_candidate_ids)
        def ar12(c):
            from agent.lv4.place_context import PlaceContext,place_summary
            p=PlaceContext(place_name='카페',kind='visit',created_at=now,relevance=1)
            question='카페에서 공부할지, 공부를 준비할지 추천해줘.'
            rec=opinion(('카페를 좋아하니 공부해볼까요?',short),question=question,
                extra=[OpinionEvidence(source_type='place',evidence_ref='place_0',summary=place_summary(p),observed_at=now,relevance=1)])
            result,_=process(c,rec,question=question);c.assertEqual(actions(result),[short])
            f=dict(key='object_0.condition',source_ref='object_0',subject_ref='object_0',predicate='condition',value='working',time_scope='current')
            check=dict(location='candidate',candidate_index=0,text=short,premise_keys=[f['key']],subject_ref='object_0',predicate='condition',
                value='broken',time_scope='current',basis='reported')
            result,_=process(c,opinion((short,longer),checks=[check]),facts=[f]);c.assertEqual(actions(result),[longer])
            c.observations.append(dict(scope='Typed current/corrected projections; not a new full Place/Object correction flow'))
        def ar13(c):
            rec=opinion(('2시간 공부해볼까요?',short),extra=[OpinionEvidence(source_type='memory',evidence_ref='memory_0',summary='지난달 오래 공부한 뒤 피로했어.',relevance=.9)])
            result,_=process(c,rec);c.assertEqual(actions(result),['2시간 공부해볼까요?',short])
            c.assertEqual(resolution(c,result).outcome,'conditional')
        def ar14(c):
            rec=opinion(('확실히 공부해볼까요?',))
            critic=CriticSpecialist().run(CriticContext(current_utterance=q,recommendation_opinion=rec))
            rows=list(critic.claim_reviews);issue=ClaimIssue(code='confidence_overstatement',summary='확정 표현의 근거 미확인',
                evidence_refs=('current',),disposition='revise_expression',direction='불확실성을 보존한 뒤 다시 검토하세요.',
                claim_text=rec.conclusion,required_condition='수정한 표현의 재검토')
            rows[0]=rows[0].model_copy(update={'issues':(issue,)})
            critic=critic.model_copy(update={'claim_reviews':tuple(rows),'risks':[OpinionRisk(code=issue.code,summary=issue.summary)],
                'evidence':[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=q)]})
            result,_=process(c,rec,critic=critic)
            c.assertEqual(actions(result),[]);data=resolution(c,result)
            c.assertEqual(data.outcome,'revise');c.assertTrue(data.repairs)
            c.assertEqual(data.execution_authority,'none');c.assertEqual(data.rerun_authority,'none')
        def contracts(c):
            from pydantic import ValidationError
            from agent.lv4.schemas import DecisionResolution
            result,_=process(c,opinion());data=resolution(c,result).model_dump(mode='json')
            for changes in ({'execution_authority':'execute'},{'rerun_authority':'approved'},
                            {'selected_candidate_ids':['0'*64]},{'outcome':'hold'}):
                with c.assertRaises(ValidationError):DecisionResolution.model_validate({**data,**changes})
            with c.assertRaises(ValidationError):AgentOpinion(agent_name='recommendation',conclusion='후보',confidence=None,resolution=data)
            rec=opinion();review=CriticSpecialist().run(CriticContext(current_utterance=q,recommendation_opinion=rec))
            duplicate=review.model_copy(update={'claim_reviews':(*review.claim_reviews,review.claim_reviews[0])})
            with c.assertRaises(ValidationError):process(c,rec,critic=duplicate)
            # A resolved review is not serialized execution authority.
            source=state().model_copy(update={'confidence':None})
            known=opinion(extra=source.evidence)
            uncertain,_=process(c,known,state=source);c.assertIsNone(uncertain.confidence)
        def legacy(c):
            import unittest,io,run_arbitrator_specialist_tests as module
            result=unittest.TextTestRunner(stream=io.StringIO()).run(unittest.defaultTestLoader.loadTestsFromModule(module))
            details=[dict(test=str(t),trace=trace) for t,trace in result.errors+result.failures]
            c.observations.append(dict(legacy_tests=result.testsRun,details=details))
            c.assertTrue(result.wasSuccessful(),details)
        tests={f'AR{i:02}':fn for i,fn in enumerate((ar01,ar02,ar03,ar04,ar05,ar06,ar07,ar08,ar09,ar10,ar11,ar12,ar13,ar14),1)}
        tests.update(ARCONTRACT=contracts,ARLEGACY=legacy)
        if env.get('arbitrator_extension'):return env['arbitrator_extension'](locals())
        return tests
    return critic_cases(previous,{**env,'perspective_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
