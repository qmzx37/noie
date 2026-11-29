"""Current /chat comparison and provenance phases A/B/C; no actual model call."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_arbitrator_product_tests import cases as existing
    def extend(h):
        import json
        from unittest.mock import patch
        from uuid import uuid4
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,Memory,MemoryEvidence
        from memory_schemas import SelectedMemory
        from memory_use_policy_service import bind_provenance
        base=h['base'];question='현재 피로와 지난 경험을 참고해서 공부 시작 범위를 비교해서 추천해줘.'
        first='16분 공부해볼까요?';second='7분 공부해볼까요?'
        def independent(c):
            text='공부할 때 시작할 범위를 나누어 생각하는 편이 좋아.';source=c.message(text)
            with c.factory() as db:
                m=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(m);db.flush()
                db.add(MemoryEvidence(memory_id=m.id,message_id=source));db.flush();bind_provenance(db,m);db.commit()
                c.logic_memory=SelectedMemory(memory_id=m.id,content=text,relevance=.95,reason='New independent valid report',
                    confidence=.9,evidence_message_ids=frozenset({source}))
            return c.logic_memory
        def send(c,mode='conditional',body=None,expected=200,mutate=None,memories=None):
            reviews=[];decisions=[];review=CriticSpecialist._run;decide=ArbitratorSpecialist._run
            def critic(self,request):
                value=review(self,request);reviews.append(dict(input_chars=len(request.model_dump_json()),output_chars=len(value.model_dump_json()),
                    candidates=len(request.recommendation_opinion.suggested_actions),frames=len(value.claim_reviews)));return value
            def arb(self,request):
                value=decide(self,request);decisions.append(dict(input_chars=len(request.model_dump_json()),output_chars=len(value.model_dump_json())));return value
            def writer(data):
                f=next(x for x in data['review_facts'] if x['source_ref']=='memory_0')
                check=dict(location='candidate',candidate_index=0,text=first,premise_keys=[f['key']],subject_ref='candidate_0',
                    predicate='ranking',value='preferred',time_scope='current',basis='conditional')
                if mode=='failed':check.update(predicate='eligibility',value='failed',basis='reported')
                if mode in {'missing','missing_one'}:check['premise_keys']=['unavailable.source']
                checks=[check]
                if mode=='missing':checks.append({**check,'candidate_index':1,'subject_ref':'candidate_1','text':second})
                if memories and len(memories)>1:
                    other=next(x for x in data['review_facts'] if x['source_ref']=='memory_1')
                    checks.append({**check,'candidate_index':1,'subject_ref':'candidate_1','text':second,'premise_keys':[other['key']]})
                value=dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,
                    reasoning_checks=[] if mode=='normal' else checks,
                    actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Controlled comparison candidate',
                        confidence=.8,requires_confirmation=False,execution_order=1,
                        arguments=dict(primary_action=first,alternative_action=second,rationale='현재 선택을 위한 두 행동 후보입니다.',
                            confidence=.8,recommendation_kind='tradeoff'))],used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                c.observations.append(dict(synthetic_candidate=value))
                if mutate:mutate()
                return value
            with base['providers'](c),patch.object(CriticSpecialist,'_run',critic),patch.object(ArbitratorSpecialist,'_run',arb):
                value=base['long']['structured'](c,question,writer,body=body,expected=expected,memories=memories or [c.logic_memory])
            c.expected_recommendations=len(c.rows(Recommendation))
            c.observations.append(dict(critic_calls=len(reviews),arbitrator_calls=len(decisions),review_sizes=reviews,decision_sizes=decisions))
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            return value
        def published(c,mode='conditional'):
            h['seed'](c);value=send(c,mode)
            rows=c.rows(Recommendation);c.assertEqual(len(rows),1)
            c.assertEqual((rows[0].primary_action,rows[0].alternative_action),(first,second))
            c.assertIn('대안의 비교와 전제',value['reply']);c.assertIn('더 낫다고 확정하지 않고',value['reply'])
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            decision=node['arbitrator_opinion']['resolution'];c.assertTrue(decision['considerations'])
            c.assertEqual(decision['outcome'],'conditional');c.assertEqual(decision['rerun_authority'],'none')
            if mode=='failed':c.assertIn('unknown_as_failure',{r['code'] for r in node['critic_opinion']['risks']})
            return value
        def replay(c):
            value=published(c,'failed');before=c.fingerprint()
            again=send(c,'failed',body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(value,again);c.assertEqual(c.fingerprint(),before)
            last=next(o for o in reversed(c.observations) if 'model_calls' in o);c.assertEqual(last['model_calls'],0)
        def during(c,shared=False):
            h['seed'](c);old=c.logic_memory
            sources=[old]
            if shared:sources.append(independent(c));c.logic_memory=old
            send(c,mutate=lambda:h['p']['restrict'](c),memories=sources,expected=403)
            c.assertEqual(c.rows(Recommendation),[])
            c.observations.append(dict(phase='A',partial_salvage='HOLD',independent_source_supplied=shared,
                reason='Shared model input received private source before revocation; declared refs cannot prove independence'))
        def after(c):
            value=published(c,'failed');h['p']['restrict'](c);before=c.fingerprint()
            send(c,'failed',body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            view=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(view.status_code,200);c.assertEqual(view.json()['state'],'restricted');c.assertEqual(c.fingerprint(),before)
            old=c.logic_memory;fresh=independent(c);new=send(c,'conditional')
            c.assertNotEqual(new['request_id'],value['request_id']);c.assertEqual(len(c.rows(Recommendation)),2)
            c.assertEqual(len(c.rows(Memory)),2);c.assertNotEqual(old.memory_id,fresh.memory_id)
            node=next(o for o in reversed(c.observations) if o.get('model_input'))['model_input'][0]
            c.assertNotIn(old.content,json.dumps(node,ensure_ascii=False));c.assertIn(fresh.content,json.dumps(node,ensure_ascii=False))
            c.assertIn(first,new['reply']);c.assertIn(second,new['reply'])
            c.observations.append(dict(phase_B='old sealed response blocked; never rewritten',phase_C='new request with independently valid source published',
                scope='New source explicitly prepared through existing fixture; no auto new Memory from chat'))
        def missing(c):
            h['seed'](c);value=send(c,'missing');c.assertEqual(c.rows(Recommendation),[])
            c.assertNotIn(first,value['reply']);c.assertIn('보류',value['reply'])
        def normal(c):
            h['seed'](c);value=send(c,'normal');c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertIn(first,value['reply']);c.assertIn(second,value['reply'])
        def one_missing(c):
            h['seed'](c);value=send(c,'missing_one');rows=c.rows(Recommendation)
            c.assertEqual(len(rows),1);c.assertEqual(rows[0].primary_action,second)
            c.assertIsNone(rows[0].alternative_action);c.assertNotIn(first,value['reply'])
        tests=dict(Q01=published,Q02=lambda c:published(c,'failed'),Q03=replay,Q04=during,Q05=after,
            Q06=lambda c:during(c,True),Q07=missing,Q08=normal,Q09=one_missing)
        if env.get('value_product_extension'):return env['value_product_extension'](locals())
        return tests
    return existing(previous,{**env,'arbitrator_product_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
