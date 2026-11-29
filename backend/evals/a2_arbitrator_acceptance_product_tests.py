"""Actual /chat reconsideration/repair binding. Synthetic model boundary only."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_arbitrator_value_product_tests import cases as existing
    def extend(h):
        import json
        from unittest.mock import patch
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from agent.lv4.critic_specialist import CriticSpecialist
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent
        plain='지금은 현재 몸 상태를 참고해서 공부 시작 범위의 추천 부탁해.'
        question='처음에는 쉬기로 했어. '+plain
        first='21분 공부해볼까요?';second='9분 공부해볼까요?'
        base=h['base']
        def send(c,q=question,mode='conditional',body=None,expected=200):
            sizes=[];reviews=[];run=ArbitratorSpecialist._run;review=CriticSpecialist._run
            def arb(self,request):
                value=run(self,request);sizes.append(dict(input_chars=len(request.model_dump_json()),output_chars=len(value.model_dump_json())));return value
            def critic(self,request):
                value=review(self,request);reviews.append(dict(candidates=len(request.recommendation_opinion.suggested_actions),
                    frames=len(value.claim_reviews)));return value
            def writer(data):
                fact=next(f for f in data['review_facts'] if f['source_ref']=='memory_0')
                checks=[dict(location='candidate',candidate_index=i,text=t,
                    premise_keys=[f'absent_{i}.source'] if mode=='missing' else [fact['key']],subject_ref=f'candidate_{i}',
                    predicate='ranking',value='preferred',time_scope='current',basis='conditional') for i,t in enumerate((first,second))]
                output=dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,reasoning_checks=checks,
                    actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic reconsidered choice',
                        confidence=.8,requires_confirmation=False,execution_order=1,arguments=dict(primary_action=first,
                        alternative_action=second,rationale='현재 다시 요청한 선택 범위의 후보입니다.',confidence=.8,recommendation_kind='tradeoff'))],
                    used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                c.observations.append(dict(synthetic_candidate=output));return output
            with base['providers'](c),patch.object(ArbitratorSpecialist,'_run',arb),patch.object(CriticSpecialist,'_run',critic):
                value=base['long']['structured'](c,q,writer,body=body,expected=expected,memories=[c.logic_memory])
            c.expected_recommendations=len(c.rows(Recommendation))
            c.observations.append(dict(arbitrator_calls=len(sizes),decision_sizes=sizes,critic_calls=len(reviews),review_counts=reviews))
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            return value
        def published(c,q=question):
            h['h']['seed'](c);value=send(c,q=q)
            rows=c.rows(Recommendation);c.assertEqual(len(rows),1,value)
            c.assertEqual((rows[0].primary_action,rows[0].alternative_action),(first,second))
            c.assertIn(first,value['reply']);c.assertIn(second,value['reply'])
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            c.assertNotIn('current_intent_violation',{r['code'] for r in node['critic_opinion']['risks']})
            c.assertEqual(node['arbitrator_opinion']['resolution']['outcome'],'conditional')
            return value
        def replay(c):
            value=published(c);before=c.fingerprint()
            again=send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(again,value);c.assertEqual(c.fingerprint(),before)
            c.assertEqual(next(o for o in reversed(c.observations) if 'model_calls' in o)['model_calls'],0)
        def repair(c):
            h['h']['seed'](c);value=send(c,q=plain,mode='missing')
            c.assertEqual(c.rows(Recommendation),[]);c.assertIn('보류',value['reply'])
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            decision=node['arbitrator_opinion']['resolution'];c.assertEqual(decision['outcome'],'hold')
            for row in decision['repairs']:
                i=next(d['candidate_index'] for d in decision['candidates'] if d['candidate_id']==row['candidate_id'])
                checks=row.get('claim_checks',[]);c.assertEqual(len(checks),1)
                c.assertEqual(checks[0]['premise_keys'],[f'absent_{i}.source'])
            c.assertEqual(decision['execution_authority'],'none');c.assertEqual(decision['rerun_authority'],'none')
        def settled(c):
            h['h']['seed'](c);value=send(c,q='공부할까 고민했어. 지금은 쉬기로 했어.')
            c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(next(o for o in reversed(c.observations) if 'model_calls' in o)['model_calls'],0)
        def restricted(c):
            value=published(c);h['h']['p']['restrict'](c);before=c.fingerprint()
            send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            response=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(response.status_code,200);c.assertEqual(response.json()['state'],'restricted');c.assertEqual(c.fingerprint(),before)
            h['independent'](c);fresh=send(c)
            c.assertNotEqual(fresh['request_id'],value['request_id']);c.assertEqual(len(c.rows(Recommendation)),2)
            c.assertIn(first,fresh['reply']);c.assertIn(second,fresh['reply'])
        tests=dict(Z01=published,Z02=replay,Z03=repair,Z04=lambda c:published(c,plain),Z05=settled,Z06=restricted)
        if env.get('acceptance_product_extension'):return env['acceptance_product_extension'](locals())
        return tests
    return existing(previous,{**env,'value_product_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
