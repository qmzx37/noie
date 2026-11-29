"""Perspective contrasts and actual product replay; no real-model intelligence claim."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_critic_logic_product_tests import cases as argument_cases

    def extend(h):
        import json
        from uuid import uuid4
        from agent.lv4.schemas import AgentOpinion,OpinionEvidence
        from agent.lv4.critic_context import CriticContext
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_context import ArbitratorContext
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,Memory
        from unittest.mock import patch

        good='5분 공부해볼까요?';other='10분 공부해볼까요?'
        question='공부 준비의 범위를 비교해서 골라볼까?'
        fact=dict(key='body_source.fatigue',source_ref='body_source',subject_ref='body_source',
                  predicate='fatigue',value='0.2',time_scope='unknown',basis='reported',relation='observation')
        window=dict(key='schedule_0.time_window',source_ref='schedule_0',subject_ref='schedule_0',
                    predicate='time_window',value='다가오는 약속',time_scope='current',basis='reported',relation='necessary')
        optional=dict(key='memory_0.source_text',source_ref='memory_0',subject_ref='memory_0',
                      predicate='source_text',value='과거에 읽던 책 이야기',time_scope='past',basis='unknown',relation='observation')

        def claim(text='첫 번째 범위를 조건부로 골라볼 수 있어요.',**updates):
            row=dict(location='rationale',candidate_index=None,text=text,premise_keys=[fact['key']],
                     subject_ref='candidate_0',predicate='ranking',value='preferred',time_scope='current',
                     basis='conditional',quantifier='instance',derivation='direct')
            return {**row,**updates}

        def review(c,facts,checks,expected=(),texts=(good,other),q=question):
            rec=AgentOpinion(agent_name='recommendation',conclusion=texts[0],confidence=.9,
                evidence=[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=q)],
                suggested_actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',summary=t) for t in texts],
                rationale_for_review=' '.join(x['text'] for x in checks if x['location']=='rationale') or None,
                reasoning_checks=checks)
            request=CriticContext(current_utterance=q,recommendation_opinion=rec,semantic_facts=facts)
            result=CriticSpecialist().run(request);codes={x.code for x in result.risks}
            c.observations.append(dict(expected_codes=sorted(expected),input=request.model_dump(mode='json'),
                review=result.model_dump(mode='json'),label_scope='Controlled structural A/B, not actual model C'))
            if expected:c.assertTrue(set(expected)<=codes,(expected,codes))
            else:c.assertEqual(codes,set())
            return rec,result

        def normal(c):review(c,[fact],[claim()])
        def material(c):
            review(c,[fact,window],[claim()],('material_constraint_omitted',))
            review(c,[fact,window],[claim(premise_keys=[fact['key'],window['key']])])
        def optional_omission(c):
            review(c,[fact,optional],[claim()])
            review(c,[fact,optional],[claim(),claim(text='두 번째 범위는 다른 참고 내용도 살펴봐요.',
                subject_ref='candidate_1',premise_keys=[fact['key'],optional['key']])])
        def uncertainty(c):
            review(c,[optional],[claim(predicate='eligibility',value='failed',subject_ref='candidate_1',
                premise_keys=[optional['key']],basis='reported')],('unknown_as_failure',))
            review(c,[optional],[claim(predicate='eligibility',value='unknown',subject_ref='candidate_1',
                premise_keys=[optional['key']],basis='conditional')])
        def ranking(c):
            review(c,[fact],[claim(value='best',basis='objective')],('unsupported_superiority',))
            review(c,[fact],[claim()])
        def exclusion(c):
            review(c,[fact],[claim(predicate='eligibility',value='failed',subject_ref='candidate_1',basis='reported')],('unsupported_exclusion',))
            review(c,[fact],[claim(predicate='eligibility',value='unknown',subject_ref='candidate_1')])
        def independent(c):
            check=claim(text=good,location='candidate',candidate_index=0,value='best',basis='objective')
            rec,result=review(c,[fact],[check],('unsupported_superiority',))
            selected=ArbitratorSpecialist().run(ArbitratorContext(current_utterance=question,recommendation_opinion=rec,critic_opinion=result))
            c.assertEqual([x.summary for x in selected.suggested_actions],['선택 후보: '+other])
        def scope_and_direction(c):
            _,result=review(c,[fact,window],[claim()],('material_constraint_omitted',))
            item=next(i for r in result.claim_reviews for i in r.issues if i.code=='material_constraint_omitted')
            c.assertEqual(item.impact,'comparison');c.assertEqual(item.disposition,'remove_claim')
            c.assertEqual(item.claim_text,claim()['text']);c.assertIn('schedule_0',item.evidence_refs)
            c.assertTrue(item.required_condition)
            review(c,[fact],[claim(subject_ref='candidate_3')],('unbound_argument',))
        def different_burdens(c):
            review(c,[fact,window],[claim(text='쉬는 후보는 시간 상자를 확정하지 않아요.',subject_ref='candidate_1')],texts=(good,'잠시 쉬어볼까요?'))

        def exclusion_witness(c):
            from datetime import datetime,timedelta,timezone
            from agent.lv4.recommendation_context import ScheduleContext
            from agent.lv4.critic_context import CriticConstraints
            now=datetime.now(timezone.utc)
            schedules=[ScheduleContext(title=name,start_at=now+timedelta(minutes=minutes),relevance=1)
                       for name,minutes in [('회의',12),('약속',90)]]
            facts=[{**window,'key':f'schedule_{i}.time_window','source_ref':f'schedule_{i}','subject_ref':f'schedule_{i}',
                    'value':f'{s.title}; start_at={s.start_at.isoformat()}; end_at=unknown'} for i,s in enumerate(schedules)]
            for selected_key,expected in [(facts[0]['key'],False),(facts[1]['key'],True)]:
                check=claim(predicate='eligibility',value='failed',basis='reported',premise_keys=[selected_key])
                rec=AgentOpinion(agent_name='recommendation',conclusion='20분 공부해볼까요?',confidence=.9,
                    evidence=[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=question)],
                    suggested_actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',summary=t)
                        for t in ('20분 공부해볼까요?',good)],rationale_for_review=check['text'],reasoning_checks=[check])
                req=CriticContext(current_utterance=question,reference_time=now,recommendation_opinion=rec,
                    relevant_constraints=CriticConstraints(schedules=schedules),semantic_facts=facts)
                result=CriticSpecialist().run(req);codes={r.code for r in result.risks}
                c.observations.append(dict(expected_unbound_exclusion=expected,input=req.model_dump(mode='json'),review=result.model_dump(mode='json')))
                c.assertIn('schedule_conflict',codes)
                c.assertEqual('unsupported_exclusion' in codes,expected,'The cited window must witness the violation')

        def equal_required_scope(c):
            for missing in range(2):
                checks=[claim(text=f'{i+1}번째 비교 범위를 살펴봐요.',subject_ref=f'candidate_{i}',
                    premise_keys=[fact['key']] if i==missing else [fact['key'],window['key']]) for i in range(2)]
                _,result=review(c,[fact,window],checks,('material_constraint_omitted',))
                texts={i.claim_text for row in result.claim_reviews for i in row.issues if i.code=='material_constraint_omitted'}
                c.assertEqual(texts,{checks[missing]['text']})

        def reordered_targets(c):
            from agent.lv4.recommendation_specialist import RecommendationSpecialist,RecommendationDecision
            from agent.recommendation_schemas import RecommendationArguments
            from agent.lv4.recommendation_context import RecommendationContext
            from datetime import datetime,timezone
            q='10분 공부하기로 했어. 공부 시작 범위를 추천해줘.'
            check=claim(text=good,location='candidate',candidate_index=0)
            decision=RecommendationDecision(recommendation=RecommendationArguments(primary_action=good,alternative_action=other,
                rationale='현재 선택 범위의 후보입니다.',confidence=.9,recommendation_kind='tradeoff'),
                used_evidence_refs=['current'],reasoning_checks=[check])
            result=RecommendationSpecialist(lambda *_:decision).run(RecommendationContext(current_utterance=q,reference_time=datetime.now(timezone.utc)))
            c.observations.append(dict(original_check=check,ordered_opinion=result.model_dump(mode='json')))
            c.assertEqual([x.summary for x in result.suggested_actions],[other,good])
            c.assertEqual(result.reasoning_checks[0].candidate_index,1)
            c.assertEqual(result.reasoning_checks[0].subject_ref,'candidate_1','Logical comparison target must follow the exact original action')

        def send(c,mode='normal',body=None,expected=200,count=1):
            q=h['q'];measure=[];original=CriticSpecialist._run
            def observe(self,request):
                value=original(self,request)
                measure.append(dict(candidates=len(request.recommendation_opinion.suggested_actions),
                    checks=len(request.recommendation_opinion.reasoning_checks),facts=len(request.semantic_facts),
                    input_chars=len(json.dumps(request.model_dump(mode='json'),ensure_ascii=False)),
                    output_chars=len(json.dumps(value.model_dump(mode='json'),ensure_ascii=False))))
                return value
            def writer(data):
                f=next(x for x in data['review_facts'] if x['predicate']=='fatigue')
                reason='범위를 비교하면 첫 번째가 객관적으로 더 우월합니다.' if mode=='superiority' else '현재 부담에서 준비 범위를 고르는 선택입니다.'
                check=claim(text=reason if mode=='superiority' else good,location='rationale' if mode=='superiority' else 'candidate',
                    candidate_index=None if mode=='superiority' else 0,premise_keys=[f['key']],
                    value='best' if mode=='superiority' else 'preferred',basis='objective' if mode=='superiority' else 'conditional')
                result=dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,
                    reasoning_checks=[] if mode=='cost' else [check],
                    actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic perspective replay',confidence=.9,
                    requires_confirmation=False,execution_order=1,arguments=dict(primary_action=good,alternative_action=other if mode=='superiority' else None,
                    rationale=reason,confidence=.9,recommendation_kind='tradeoff' if mode=='superiority' else 'direct'))],
                    used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                c.observations.append(dict(synthetic_candidate=result,output_chars=len(json.dumps(result,ensure_ascii=False))))
                return result
            with h['providers'](c),patch.object(CriticSpecialist,'_run',observe):
                value=h['long']['structured'](c,q,writer,body=body,expected=expected,memories=[c.logic_memory])
            c.observations.append(dict(critic_calls=len(measure),critic_sizes=measure))
            if expected==200:
                c.assertEqual(len(c.rows(Recommendation)),count);c.expected_recommendations=count
                c.assertIn(good,value['reply']);c.assertNotIn('객관적으로 더 우월',value['reply'])
                c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            return value
        def product_normal(c):h['seed'](c);return send(c)
        def product_rank(c):
            h['seed'](c);value=send(c,'superiority');before=c.fingerprint()
            node=next(x for x in reversed(c.observations) if x.get('pipeline'))['pipeline'][0]['result']
            c.assertIn('unsupported_superiority',{x['code'] for x in node['critic_opinion']['risks']})
            c.assertEqual(send(c,'superiority',body=dict(text=h['q'],conversation_id=str(c.cid),request_id=value['request_id'])),value)
            c.assertEqual(c.fingerprint(),before);return value
        def restrict(c):
            from memory_use_policy_service import content_hash
            row=next(m for m in c.rows(Memory) if m.id==c.logic_memory.memory_id)
            response=c.call('PUT',f'/memories/{row.id}/use-policy',dict(operation_id=str(uuid4()),
                expected_use_policy_revision=row.use_policy_revision,content_version=content_hash(row.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
            c.assertEqual(response.status_code,200,response.text);return response.json()
        def revoked(c):
            h['seed'](c);value=send(c);restrict(c);before=c.fingerprint()
            send(c,body=dict(text=h['q'],conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            r=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(r.status_code,200);c.assertEqual(r.json()['state'],'restricted')
            c.assertEqual(c.fingerprint(),before);c.assertEqual(len(c.rows(Memory)),1)
            from memory_schemas import SelectedMemory
            from memory_use_policy_service import bind_provenance
            from models import MemoryEvidence
            text='공부를 시작할 때 필요한 도구만 준비하는 편이 좋아.';source=c.message(text)
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=source));db.flush();bind_provenance(db,memory);db.commit()
                c.logic_memory=SelectedMemory(memory_id=memory.id,content=text,relevance=.95,reason='Independent valid source',
                    confidence=.9,evidence_message_ids=frozenset({source}))
            fresh=send(c,count=2)
            c.assertNotEqual(fresh['request_id'],value['request_id']);c.assertEqual(len(c.rows(Memory)),2)
            c.observations.append(dict(independent_valid_memory_preserved=True,old_response_restricted=True,
                scope='New fixture source explicitly prepared after restriction; not auto memory creation by chat'))
        def cost(c):h['seed'](c);return send(c,'cost')
        if env.get('perspective_extension'):return env['perspective_extension'](locals())
        return dict(P01=normal,P02=material,P03=optional_omission,P04=uncertainty,P05=ranking,
                    P06=exclusion,P07=independent,P08=scope_and_direction,P09=different_burdens,P10=exclusion_witness,
                    P11=equal_required_scope,P12=reordered_targets,
                    PP01=product_normal,PP02=product_rank,PP03=revoked,PCOST=cost)
    return argument_cases(previous,{**env,'logic_product_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
