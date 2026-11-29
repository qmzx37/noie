"""Actual /chat integration for bounded argument review; synthetic model only."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_critic_logic_tests import cases as logic_cases

    def extend(h):
        import json
        from uuid import UUID
        from unittest.mock import patch
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,BodyStateEvent,Message,Memory,MemoryEvidence
        from agent.lv4.critic_specialist import CriticSpecialist
        from d3_joint_tests import providers
        long=h['h']['h']['h']['long']
        q='현재 몸 상태를 참고해서 공부를 짧게 시작할지 추천해줘.'
        good='5분 공부해볼까요?'

        def seed(c):
            import agent.record_body_state_executor as executor
            mid=c.message('현재 피로 정도는 낮아.')
            plans=c.request('/agent/tool-plan',dict(actions=[dict(type='body_state',intent='record_body_state',mode='record',
                reason='Synthetic direct body report',confidence=.95,requires_confirmation=False,execution_order=1,
                arguments=dict(fatigue=.2,confidence=.95))]))['plans']
            row=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(mid),plans=plans),201)[0]
            with patch.object(executor,'SessionLocal',c.factory):
                saved=c.request(f'/agent/actions/{row["action_id"]}/execute',dict(user_id=str(c.uid)))
            c.assertEqual(saved['action']['status'],'completed')
            from memory_schemas import SelectedMemory
            from memory_use_policy_service import bind_provenance
            text='공부 전에 신체 부담을 확인하는 편이 좋아.'
            source=c.message(text)
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='preference',content=text,metadata_={})
                db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=source))
                db.flush();bind_provenance(db,memory);db.commit()
                c.logic_memory=SelectedMemory(memory_id=memory.id,content=text,relevance=.95,reason='Relevant synthetic source',confidence=.9,
                    evidence_message_ids=frozenset({source}))
            c.logic_source=source

        def send(c,mode='cause',body=None,expected=200):
            from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
            adapter_call=OpenAIRecommendationAdapter.__call__
            def traced_adapter(self,*a,**kw):
                try:return adapter_call(self,*a,**kw)
                except Exception:
                    import traceback
                    c.observations.append(dict(synthetic_adapter_error=traceback.format_exc()))
                    raise
            measured=[];original=CriticSpecialist._run
            def counted(self,request):
                value=original(self,request)
                measured.append(dict(candidate_count=len(request.recommendation_opinion.suggested_actions),
                    structured_claim_count=len(getattr(request.recommendation_opinion,'reasoning_checks',())),
                    fact_count=len(getattr(request,'semantic_facts',())),
                    input_chars=len(json.dumps(request.model_dump(mode='json'),ensure_ascii=False)),
                    output_chars=len(json.dumps(value.model_dump(mode='json'),ensure_ascii=False))))
                return value
            def writer(data):
                reason='앞선 관찰이 활동 결과의 원인입니다.' if mode=='cause' else '현재 보고를 참고한 선택 후보입니다.'
                first='앞선 관찰이 활동 결과의 원인이니 공부해볼까요?' if mode=='candidate' else good
                result=dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,
                    actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic argument probe',
                    confidence=.9,requires_confirmation=False,execution_order=1,
                    arguments=dict(primary_action=first,alternative_action=good if mode=='candidate' else None,
                        rationale=reason,confidence=.9,recommendation_kind='tradeoff' if mode=='candidate' else 'direct'))],
                    used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                facts=data.get('review_facts',[])
                if facts:
                    f=next(x for x in facts if x['predicate']==('fatigue' if mode=='valid' else 'source_text'))
                    target='candidate' if mode=='candidate' else 'rationale'
                    check=dict(location=target,candidate_index=0 if target=='candidate' else None,text=first if target=='candidate' else reason,
                        premise_keys=[f['key']],subject_ref=f['subject_ref'],predicate='cause',value='activity_effect',
                        time_scope=f['time_scope'],basis='reported',quantifier='instance',derivation='causal')
                    result['reasoning_checks']=[] if mode=='plain' else [check]
                    if mode=='valid':result['reasoning_checks']=[{**check,'predicate':f['predicate'],'value':f['value'],'derivation':'direct'}]
                c.observations.append(dict(synthetic_output=result,synthetic_output_chars=len(json.dumps(result,ensure_ascii=False))))
                return result
            with providers(c),patch.object(CriticSpecialist,'_run',counted),patch.object(OpenAIRecommendationAdapter,'__call__',traced_adapter):
                value=long['structured'](c,q,writer,body=body,expected=expected,memories=[c.logic_memory])
            c.observations.append(dict(critic_calls=len(measured),critic_sizes=measured))
            if expected==200:
                c.expected_recommendations=1;c.assertEqual(len(c.rows(Recommendation)),1)
                c.assertIn(good,value['reply']);c.assertNotIn('원인',value['reply'])
                c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            return value

        def shared(c):
            seed(c);value=send(c);before=c.fingerprint()
            node=next(x for x in reversed(c.observations) if x.get('pipeline'))['pipeline'][0]['result']
            c.assertIn('unverified_cause',{r['code'] for r in node['critic_opinion']['risks']})
            c.assertEqual(send(c,body=dict(text=q,conversation_id=str(c.cid),request_id=value['request_id'])),value)
            c.assertEqual(c.fingerprint(),before)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.status_code,200);c.assertEqual(display.json()['reply'],value['reply'])

        def independent(c):seed(c);return send(c,'candidate')
        def normal(c):seed(c);return send(c,'valid')
        def plain(c):seed(c);return send(c,'plain')

        def invalidated(c):
            seed(c);value=send(c,'valid')
            with c.factory() as db:
                db.get(Message,c.logic_source).content='앞선 선호 보고를 정정했어.';db.commit()
            before=c.fingerprint()
            send(c,'valid',body=dict(text=q,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.status_code,200);c.assertEqual(display.json()['state'],'restricted')
            c.assertEqual(c.fingerprint(),before)

        def contracts(c):
            from pydantic import ValidationError
            from agent.lv4.schemas import SemanticFact,ReasoningCheck
            with c.assertRaises(ValidationError):SemanticFact.model_validate({**h['fact'](),'relation':'verified_cause'})
            with c.assertRaises(ValidationError):ReasoningCheck.model_validate({**h['assertion'](),'confidence':.99})
            a=h['assertion'](location='candidate',candidate_index=1,text='무관한 문구')
            rec,critic=h['review'](c,[h['fact']()],[a],(good,))
            c.assertIn('unbound_argument',{r.code for r in critic.risks})

        def catalogs(c):
            from agent.lv4.recommendation_context import RecommendationContext
            from agent.lv4.critic_arguments import fact_catalog
            from agent.lv4.schemas import OpinionEvidence
            from datetime import datetime,timezone
            context=RecommendationContext(current_utterance=q,reference_time=datetime.now(timezone.utc))
            data=json.dumps(dict(current=dict(condition='working'),history=[dict(kind='condition',value='broken',scope='past')]))
            rows=[OpinionEvidence(source_type='object',evidence_ref=ref,summary=data) for ref in ('object_0','object_1')]
            facts=fact_catalog(context,rows)
            c.assertEqual({f.subject_ref for f in facts},{'object_0','object_1'})
            c.assertEqual({f.time_scope for f in facts},{'current','past'})
            c.assertFalse(any(f.predicate in {'cause','capacity'} for f in facts))
            c.observations.append(dict(server_catalog=[f.model_dump() for f in facts]))

        def numeric_equivalence(c):
            f=h['fact']();f.update(key='body_source.fatigue',source_ref='body_source',subject_ref='body_source',predicate='fatigue',value='0.2')
            a=h['assertion'](premise_keys=[f['key']],subject_ref='body_source',predicate='fatigue',value='0.20')
            b={**a,'text':'동일한 피로 보고를 다른 소수 표기로 확인했어요.','value':'0.200'}
            _,critic=h['review'](c,[f],[a,b])
            c.assertEqual(critic.risks,[],'Equivalent reported numbers must not become contradictions')

        if env.get('logic_product_extension'):return env['logic_product_extension'](locals())
        return dict(LP01=shared,LP02=independent,LP03=normal,LP04=invalidated,LP05=contracts,LP06=catalogs,LP07=numeric_equivalence,LCOST=plain)
    return logic_cases(previous,{**env,'logic_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
