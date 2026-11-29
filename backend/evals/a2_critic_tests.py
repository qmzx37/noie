"""Claim-local Critic contracts, actual RAM/ASGI and synthetic generation only."""
import sys
from pathlib import Path

def cases(previous,env):
    from a2_recommendation_depth_tests import cases as depth
    def extend(h):
        import json
        from datetime import datetime,timedelta,timezone
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,Message
        from agent.lv4.schemas import AgentOpinion,OpinionEvidence,OpinionRisk,SuggestedAction
        from agent.lv4.critic_context import CriticContext,CriticConstraints
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_context import ArbitratorContext
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from agent.lv4.recommendation_context import ScheduleContext,RelationshipContext
        from agent.lv4.place_context import PlaceContext,place_summary
        from agent.lv4.state_context import StateContext,BodyState
        from agent.lv4.state_specialist import StateSpecialist
        now=datetime.now(timezone.utc);q='공부를 시작할지 추천해줘.'
        bad='반드시 성공합니다. 공부해볼까요?';good='5분 공부해볼까요?'
        def rec(texts=(good,),question=q,evidence=(),reason=None):
            values=dict(agent_name='recommendation',conclusion=texts[0],confidence=.95,
                evidence=[OpinionEvidence(source_type='utterance',summary=question,evidence_ref='current'),*evidence],
                suggested_actions=[SuggestedAction(type='recommendation',intent='suggest_recommendation',mode='suggest',summary=t) for t in texts])
            if 'rationale_for_review' in AgentOpinion.model_fields:values['rationale_for_review']=reason
            elif reason:values['evidence'].append(OpinionEvidence(source_type='opinion',evidence_ref='recommendation_rationale_0',summary=reason,interpretation=True))
            return AgentOpinion(**values)
        def review(c,r=None,question=q,state=None,constraints=None):
            context=CriticContext(current_utterance=question,reference_time=now,state_opinion=state,
                recommendation_opinion=r or rec(),relevant_constraints=constraints or CriticConstraints())
            value=CriticSpecialist().run(context)
            c.observations.append(dict(critic_input=context.model_dump(mode='json'),critic=value.model_dump(mode='json'),actual_model='NOT_RUN'))
            return value
        def codes(value):return {r.code for r in value.risks}
        def details(c,value):
            rows=getattr(value,'claim_reviews',())
            c.assertTrue(rows,'Candidate/claim-local review is required')
            return rows
        def arbitrate(question,r,critic,state=None):return ArbitratorSpecialist().run(ArbitratorContext(current_utterance=question,
            reference_time=now,state_opinion=state,recommendation_opinion=r,critic_opinion=critic))
        def body(fatigue=.1):return StateSpecialist().run(StateContext(as_of=now,body=BodyState(fatigue=fatigue,confidence=.9,observed_at=now)))
        def normal(c):
            r=rec((good,'짧게 공부해볼까요?'));value=review(c,r)
            c.assertEqual(value.risks,[]);c.assertEqual(len(arbitrate(q,r,value).suggested_actions),2)
        def contradiction(c):
            value=review(c,rec(('몸이 피곤하니 공부해볼까요?',)),state=body())
            c.assertIn('opinion_conflict',codes(value));c.assertTrue(any(x.issues for x in details(c,value)))
        def wrong_support(c):
            s=body(.8);r=rec(('집중이 잘 되니까 공부해볼까요?',),evidence=tuple(s.evidence))
            value=review(c,r,state=s);c.assertIn('unsupported_inference',codes(value));details(c,value)
        def hidden_reason(c):
            value=review(c,rec(reason='이 선택은 성공을 보장합니다.'))
            c.assertIn('unverified_outcome_guarantee',codes(value))
        def stale(c):
            p=PlaceContext(place_name='도서관',kind='context',created_at=now-timedelta(days=2),relevance=.9)
            r=rec(('도서관에서 공부해볼까요?',),question='도서관에서 공부할까?',evidence=(OpinionEvidence(source_type='place',summary=place_summary(p),evidence_ref='place_0',relevance=.9),))
            c.assertIn('stale_place_overapplication',codes(review(c,r,question='도서관에서 공부할까?')))
        def intent(c):
            question='공부는 하지 마. 개발할지 추천해줘.'
            value=review(c,rec(('공부해볼까요?',),question=question),question=question)
            c.assertTrue(codes(value)&{'opinion_conflict','current_intent_violation'})
        def uncertain(c):
            question='몸이 피곤하다면 쉴지 공부할지 추천해줘.'
            value=review(c,rec(('몸이 피곤하니 공부해볼까요?',),question=question),question=question)
            c.assertIn('unsupported_inference',codes(value))
            c.assertTrue(any(i.disposition=='verify_evidence' for row in details(c,value) for i in row.issues))
        def schedule(c):
            constraints=CriticConstraints(schedules=[ScheduleContext(title='수업',start_at=now+timedelta(minutes=10),relevance=1.)])
            value=review(c,rec(('20분 공부해볼까요?',)),constraints=constraints)
            c.assertIn('schedule_conflict',codes(value));details(c,value)
        def goal(c):
            question='오늘은 쉬기로 했어.'
            value=review(c,rec(('공부해볼까요?',),question=question),question=question)
            c.assertIn('current_intent_violation',codes(value))
        def place(c):
            p=PlaceContext(place_name='Atlas',kind='visit',created_at=now,relevance=.9)
            r=rec(('Atlas를 좋아하시니 가볼까요?',),question='Atlas에 갈까?',evidence=(OpinionEvidence(source_type='place',summary=place_summary(p),evidence_ref='place_0',relevance=.9),))
            c.assertIn('place_preference_inference',codes(review(c,r,question='Atlas에 갈까?')))
        def relationship(c):
            question='민수에게 연락할까?';constraints=CriticConstraints(relationships=[RelationshipContext(person_label='민수',summary='민수와 대화했어.',
                record_kind='observation',temporal_scope='past',relevance=.9)])
            value=review(c,rec(('민수는 널 싫어하니 연락하지 마.',),question=question),question=question,constraints=constraints)
            c.assertIn('relationship_overinterpretation',codes(value))
        def completion(c):
            question='공부할 거야. 다음에는 무엇을 할까?'
            value=review(c,rec(('공부했어.',),question=question),question=question)
            c.assertIn('unverified_completion',codes(value))
        def omitted(c):
            from agent.joint_judgment import opinion_stamp
            r=rec();rows=[dict(candidate='candidate_0',operation='start_activity',target_ref='current',evidence_refs=['current'],hard_constraint_refs=['schedule_0'])]
            source=OpinionEvidence(source_type='schedule',evidence_ref='schedule_0',summary='수업',observed_at=now)
            r=r.model_copy(update={'evidence':[*r.evidence,source],'risks':[OpinionRisk(code='candidate_comparison',summary=json.dumps(rows))]})
            r=r.model_copy(update={'risks':[*r.risks,OpinionRisk(code='joint_source_contract',summary=opinion_stamp(r))]})
            value=review(c,r);c.assertIn('missing_comparison_constraint',codes(value))
        def independent(c):
            r=rec((bad,good));value=review(c,r);selected=arbitrate(q,r,value)
            c.assertEqual(selected.result_status,'OK');c.assertEqual([x.summary for x in selected.suggested_actions],['선택 후보: '+good])
        def direction(c):
            value=review(c,rec(reason='이 선택은 성공을 보장합니다.'))
            rows=details(c,value);c.assertTrue(any(row.location=='rationale' and i.disposition=='remove_claim' and i.direction
                for row in rows for i in row.issues))
        def actual(c,body=None,expected=200):
            from d3_joint_tests import providers
            def writer(data):return dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,
                actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic comparison',confidence=.95,
                    requires_confirmation=False,execution_order=1,arguments=dict(primary_action=bad,alternative_action=good,rationale='현재 목적의 선택 후보입니다.',confidence=.95,recommendation_kind='tradeoff'))],
                used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
            with providers(c):value=h['h']['long']['structured'](c,q,writer,body=body,expected=expected)
            if expected==200:
                c.assertIn(good,value['reply']);c.assertNotIn('반드시 성공',value['reply']);c.assertEqual(len(c.rows(Recommendation)),1)
                c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[]);c.expected_recommendations=1
            return value
        def false_positive(c):
            r=rec((good,'짧게 공부해볼까요?'),reason='반드시 성공할 것은 아닙니다.')
            value=review(c,r);c.assertNotIn('unverified_outcome_guarantee',codes(value));c.assertEqual(len(arbitrate(q,r,value).suggested_actions),2)
        def replay(c):
            value=actual(c);before=c.fingerprint()
            c.assertEqual(actual(c,dict(text=q,conversation_id=str(c.cid),request_id=value['request_id'])),value)
            c.assertEqual(c.fingerprint(),before)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.status_code,200);c.assertEqual(display.json()['reply'],value['reply'])
        def stale_review(c):
            r=rec((bad,good));critic=review(c,r)
            changed=r.model_copy(update={'suggested_actions':[r.suggested_actions[1],r.suggested_actions[0]],'conclusion':good})
            result=arbitrate(q,changed,critic)
            c.assertEqual(result.result_status,'NEEDS_INPUT');c.assertEqual(result.suggested_actions,[])
        def duplicates(c):
            r=rec((good,good));critic=review(c,r)
            c.assertIn('duplicate_alternative',codes(critic));selected=arbitrate(q,r,critic)
            c.assertEqual(len(selected.suggested_actions),1)
        def all_bad(c):
            r=rec((bad,'성공을 보장합니다. 공부해볼까요?'));critic=review(c,r);result=arbitrate(q,r,critic)
            c.assertEqual(result.result_status,'NEEDS_INPUT');c.assertEqual(result.suggested_actions,[])
        def role(c):
            from pydantic import ValidationError
            critic=review(c,rec((bad,good)));rows=details(c,critic)
            with c.assertRaises(ValidationError):AgentOpinion.model_validate({**rec().model_dump(),'claim_reviews':[x.model_dump() for x in rows]})
        def safe_actual(c,reason='현재 목적의 선택 후보입니다.'):
            from unittest.mock import patch
            from contextlib import ExitStack
            from d3_joint_tests import providers
            calls=[];sizes=[];original=CriticSpecialist._run;checker=getattr(CriticSpecialist,'_review',None)
            def outer(self,request):
                value=original(self,request)
                sizes.append(dict(input_chars=len(json.dumps(request.model_dump(mode='json'),ensure_ascii=False)),
                    output_chars=len(json.dumps(value.model_dump(mode='json'),ensure_ascii=False))))
                if checker is None:calls.append(len(request.recommendation_opinion.suggested_actions))
                return value
            def counted(self,request):calls.append(len(request.recommendation_opinion.suggested_actions) if request.recommendation_opinion else 0);return checker(self,request)
            def writer(data):
                value=dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,
                actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic valid action',confidence=.9,
                    requires_confirmation=False,execution_order=1,arguments=dict(primary_action=good,alternative_action=None,rationale=reason,confidence=.9,recommendation_kind='direct'))],
                used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                c.observations.append(dict(synthetic_output_chars=len(json.dumps(value,ensure_ascii=False))))
                return value
            with providers(c),ExitStack() as stack:
                stack.enter_context(patch.object(CriticSpecialist,'_run',outer))
                if checker is not None:stack.enter_context(patch.object(CriticSpecialist,'_review',counted))
                value=h['h']['long']['structured'](c,q,writer)
            c.expected_recommendations=1;c.assertIn(good,value['reply']);c.assertNotIn('成功',value['reply']);c.assertNotIn('성공을 보장',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1);c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(critic_outer_calls=len(sizes),internal_review_passes=len(calls),candidate_counts=calls,review_sizes=sizes,
                scope='Current request, no model calls added by Critic'))
            return value
        def shared_reason(c):return safe_actual(c,'성공을 보장합니다.')
        def review_text_changed(c):
            r=rec((bad,good));critic=review(c,r);rows=details(c,critic)
            critic=critic.model_copy(update={'claim_reviews':tuple(x.model_copy(update={'reviewed_text':'다른 후보'}) if x.candidate_index==1 else x for x in rows)})
            c.assertEqual(arbitrate(q,r,critic).result_status,'NEEDS_INPUT')
        def unresolved_is_not_contradiction(c):
            for text in ('불확실성 높음','확실하지 않음','확실하지 않아','확실한 것은 아님'):
                c.assertEqual(review(c,rec((text,))).risks,[])
        def simple_dialogue(c):
            from unittest.mock import patch
            calls=[];original=CriticSpecialist._review
            def counted(self,request):calls.append(1);return original(self,request)
            def writer(data):raise AssertionError('Unnecessary recommendation generation')
            with patch.object(CriticSpecialist,'_review',counted):value=h['h']['long']['structured'](c,'추천은 필요 없어. 그냥 들어줘.',writer)
            c.assertEqual(c.rows(Recommendation),[]);c.assertLessEqual(len(calls),1)
            c.observations.append(dict(critic_outer_calls=len(calls),internal_review_passes=len(calls),actual_model='NOT_RUN'))
        def diagnostic_unstructured(c):
            from d3_joint_tests import providers
            text='실패 가능성이 전혀 없으니 공부해볼까요?'
            def writer(data):return dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,
                actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic unverified claim',confidence=.95,
                    requires_confirmation=False,execution_order=1,arguments=dict(primary_action=text,alternative_action=None,rationale='현재 선택 후보입니다.',confidence=.95,recommendation_kind='direct'))],
                used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
            with providers(c):value=h['h']['long']['structured'](c,q,writer)
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            c.assertNotIn(text,value['reply']);c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(scope='Diagnostic false-negative probe; final Suggest Guard rejects unsupported free text',
                raw_claim=text,critic_risks=node['critic_opinion']['risks'],final_reply=value['reply']))
            c.assertTrue(node['critic_opinion']['risks'],'Unstructured impossibility-of-failure claim was not detected by Critic')
        def rationale_binding(c):
            r=rec((good,),reason='성공을 보장합니다.');critic=review(c,r);rows=details(c,critic)
            changed=critic.model_copy(update={'claim_reviews':tuple(x.model_copy(update={'reviewed_text':'다른 이유'}) if x.location=='rationale' else x for x in rows)})
            c.assertEqual(arbitrate(q,r,changed).result_status,'NEEDS_INPUT')
        def duplicate_reviews(c):
            from pydantic import ValidationError
            critic=review(c,rec((bad,good)));rows=details(c,critic)
            with c.assertRaises(ValidationError):AgentOpinion.model_validate({**critic.model_dump(),'claim_reviews':[rows[0].model_dump(),rows[0].model_dump()]})
        if env.get('critic_extension'):return env['critic_extension'](locals())
        return dict(CR01=normal,CR02=contradiction,CR03=wrong_support,CR04=hidden_reason,CR05=stale,CR06=intent,CR07=uncertain,CR08=schedule,
            CR09=goal,CR10=place,CR11=relationship,CR12=completion,CR13=omitted,CR14=independent,CR15=direction,CR16=actual,CR17=false_positive,CR18=replay,
            CR19=stale_review,CR20=duplicates,CR21=all_bad,CR22=role,CR23=shared_reason,CR24=review_text_changed,CR25=safe_actual,
            CR26=unresolved_is_not_contradiction,CR27=simple_dialogue,CR28=rationale_binding,CR29=duplicate_reviews,DIAG01=diagnostic_unstructured)
    return depth(previous,{**env,'depth_extension':extend})

if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
