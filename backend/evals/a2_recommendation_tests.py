"""Recommendation alternatives: actual RAM/ASGI pipeline, synthetic SDK candidates."""
import sys
from pathlib import Path


def cases(previous, env):
    from d3_joint_tests import object_cases
    def extend(h):
        import json
        from unittest.mock import patch
        from models import Recommendation, DailyLifeEvent, GoalProgressEvent, AgentAction, Message
        from models.thing_report import ThingReport
        from d3_joint_tests import providers
        question='노트북의 사용 경험과 불편 이유를 고려해 수리와 교체 대안을 비교해서 추천해줘.'

        def setup(c, working=False, broken=True):
            c.identity('노트북')
            h['say'](c,'지금 노트북은 내 것이야.')
            h['say'](c,'노트북은 발열 때문에 불편했어.')
            if broken:h['say'](c,'지금 노트북이 고장 났어.')
            if working:h['say'](c,'노트북을 수리했어. 지금 노트북은 정상 작동해.')

        def send(c, text=question, operations=('review_repair','review_replacement'), comparison='alternatives', body=None, expected=200, extra=None):
            def candidate(data):
                refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
                options=[dict(operation=op,place=None,object_ref='object_0',context_refs=[r for r in refs if r not in {'current','object_0'}]) for op in operations]
                if extra:options[0].update(extra)
                plan=dict(version='joint-judgment-v1',choices=options)
                if comparison is not None:plan['comparison']=comparison
                output=dict(needs_action=True,actions=[],needs_user_input=False,input_question=None,future_work=None,
                    used_evidence_refs=refs,joint=plan)
                c.observations.append(dict(synthetic_candidate=output,output_chars=len(json.dumps(output,ensure_ascii=False)),
                    output_bytes=len(json.dumps(output,ensure_ascii=False).encode('utf8')),actual_model='NOT_RUN'))
                return output
            with providers(c):return h['h']['structured'](c,text,candidate,body=body,expected=expected)

        def counts(c):return {m.__name__:len(c.rows(m)) for m in (DailyLifeEvent,GoalProgressEvent,ThingReport)}

        def compare(c):
            setup(c);before=counts(c);value=send(c);c.expected_recommendations=1
            c.assertIn('대안 비교',value['reply']);c.assertIn('수리',value['reply']);c.assertIn('교체',value['reply'])
            c.assertIn('견적',value['reply']);c.assertIn('확인하지',value['reply'])
            row=c.rows(Recommendation)[0]
            c.assertNotEqual(row.primary_action,row.alternative_action);c.assertEqual(before,counts(c))
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            for role in ('recommendation','critic','arbitrator'):
                c.assertEqual(node[role+'_opinion']['result_status'],'OK')
            c.assertTrue(any(e.get('evidence_ref','').startswith('recommendation_rationale_') for e in node['recommendation_opinion']['evidence']))
            trace=json.loads(''.join(r['summary'] for r in node['recommendation_opinion']['risks'] if r['code']=='candidate_comparison'))
            c.assertEqual([r['distinction'] for r in trace],['repair_information','replacement_information'])
            c.assertTrue(all(r['ranking']=='unranked' and r['evidence_refs'] for r in trace))
            fingerprint=c.fingerprint()
            c.assertEqual(send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id'])),value)
            c.assertEqual(c.fingerprint(),fingerprint)
            return value

        def veto(c):
            setup(c);text='노트북의 사용 경험과 불편 이유를 고려해 추천해줘. 교체는 하지 마.'
            value=send(c,text,comparison=None);c.expected_recommendations=1
            c.assertIn('수리',value['reply']);c.assertNotIn('교체 대안을 비교',value['reply'])
            c.assertIsNone(c.rows(Recommendation)[0].alternative_action)

        def duplicate(c):
            setup(c);value=send(c,operations=('review_repair','review_repair'));c.expected_recommendations=1
            c.assertIn('수리',value['reply']);c.assertIsNone(c.rows(Recommendation)[0].alternative_action)
            c.assertNotIn('대안 비교',value['reply'])

        def working(c):
            setup(c,working=True);value=send(c,operations=('review_replacement','continue_use'));c.expected_recommendations=1
            c.assertIn('사용을 이어가며',value['reply']);c.assertNotIn('교체 대안을 비교',value['reply'])
            c.assertIn('현재 정상 작동 보고',value['reply']);c.assertIsNone(c.rows(Recommendation)[0].alternative_action)

        def deferred(c):
            setup(c);h['h']['h']['setup'](c)
            value=send(c,'피곤한 상태와 다가오는 일정, 노트북 사용 경험과 불편 이유를 고려해 교체 결정을 지금 할지 미룰지 추천해줘.',
                operations=('check_use','defer_decision'));c.expected_recommendations=1
            c.assertIn('대안 비교',value['reply']);c.assertIn('결정을 보류',value['reply'])
            c.assertIn('시간',value['reply']);c.assertIn('보고된 부담',value['reply'])

        def unsafe(c):
            setup(c);before=counts(c);actions=len(c.rows(AgentAction))
            value=send(c,extra=dict(external_fact='현재 수리비가 싸고 교체하면 성공해.'))
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(counts(c),before)
            c.assertEqual(len(c.rows(AgentAction)),actions);c.assertNotIn('수리비가 싸',value['reply'])

        def stale(c):
            value=compare(c);row=c.rows(ThingReport)[1]
            with c.factory() as db:db.get(Message,row.message_id).content='이전 경험 원문이 변경됐어.';db.commit()
            before=c.fingerprint()
            send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            response=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual((response.status_code,response.json()['state'],response.json()['reply']),(200,'restricted',None))
            c.assertEqual(c.fingerprint(),before)

        def single(c):
            setup(c);value=send(c,operations=('check_use',),comparison=None);c.expected_recommendations=1
            c.assertIn('구매·교체를 결정하기 전에',value['reply']);c.assertNotIn('대안 비교',value['reply'])
            c.assertIsNone(c.rows(Recommendation)[0].alternative_action)

        def autonomy(c):
            setup(c);value=send(c,'노트북은 당분간 그대로 쓰기로 했어. 추천은 필요 없어.')
            c.assertEqual(c.rows(Recommendation),[])
            c.assertEqual(next(o for o in reversed(c.observations) if 'model_calls' in o)['model_calls'],0)

        def condition_change(c):
            setup(c);ops=('review_replacement','continue_use')
            broken=send(c,operations=ops);c.expected_recommendations=1
            c.assertIn('교체 대안을 비교',broken['reply']);c.assertNotIn('사용을 이어가며',broken['reply'])
            h['say'](c,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
            repaired=send(c,operations=ops);c.expected_recommendations=2
            c.assertIn('사용을 이어가며',repaired['reply']);c.assertNotIn('교체 대안을 비교',repaired['reply'])
            c.observations.append(dict(same_question=question,same_candidates=ops,broken=broken['reply'],repaired=repaired['reply'],
                independent_model_reasoning='NOT_RUN',scope='Source condition changes server eligibility, not fabricated model intelligence'))

        def report_not_command(c):
            setup(c);text='친구는 교체는 하지 마라고 말했어. 노트북 사용 경험과 불편 이유를 고려해 수리와 교체를 비교해서 추천해줘.'
            value=send(c,text);c.expected_recommendations=1
            c.assertIn('대안 비교',value['reply']);c.assertIsNotNone(c.rows(Recommendation)[0].alternative_action)

        def integrated_constraints(c):
            setup(c);h['h']['h']['setup'](c)
            h['h']['goal'](c,text='개발 역량을 높이는 것이 내 장기 목표야.')
            value=send(c,'개발 목표와 피로, 다가오는 일정, 노트북 사용 경험과 불편 이유를 고려해 수리와 교체를 추천해줘.')
            c.expected_recommendations=1
            for phrase in ('대안 비교','과거에 선언한 개발 목표','보고된 부담','예정 일정','가격·사양·고장 원인은 확인하지'):
                c.assertIn(phrase,value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            for role in ('critic','arbitrator'):c.assertEqual(node[role+'_opinion']['result_status'],'OK')

        def all_declined(c):
            setup(c);before=counts(c);actions=len(c.rows(AgentAction))
            value=send(c,'노트북 사용 경험과 불편 이유를 고려해 추천해줘. 수리는 하지 마. 교체는 하지 마.')
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(counts(c),before)
            c.assertEqual(len(c.rows(AgentAction)),actions);c.assertNotIn('선택 후보:',value['reply'])

        def missing(c):
            text='비교 대상은 아직 없어. 둘 중 무엇을 추천해?'
            def candidate(data):return dict(needs_action=False,actions=[],used_evidence_refs=['current'],
                needs_user_input=True,input_question='비교하고 있는 두 선택지가 무엇인가요?',future_work=None)
            value=h['h']['structured'](c,text,candidate)
            c.assertIn('두 선택지',value['reply']);c.assertEqual(c.rows(Recommendation),[])

        def changed_review(c):
            import lv4_production_service as production
            from agent.lv4.schemas import OpinionEvidence
            setup(c);project=production.project_lv4_decision
            def tamper(result,*args,**kw):
                opinion=result.recommendation_opinion
                forged=OpinionEvidence(source_type='opinion',evidence_ref='recommendation_rationale_0',
                    summary='가격과 수리 성공을 보장한다.',interpretation=True)
                opinion=opinion.model_copy(update={'evidence':[*opinion.evidence,forged]})
                return project(result.model_copy(update={'recommendation_opinion':opinion}),*args,**kw)
            before=counts(c);actions=len(c.rows(AgentAction))
            with patch.object(production,'project_lv4_decision',side_effect=tamper):send(c,expected=403)
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(counts(c),before)
            c.assertEqual(len(c.rows(AgentAction)),actions)

        if env.get('recommendation_extension'):return env['recommendation_extension'](locals())
        return dict(R02=single,R03=duplicate,R08=veto,R09=deferred,R10=working,R13=unsafe,R14=compare,R15=stale,R01=autonomy,
            RC01=condition_change,RC02=report_not_command,R04=integrated_constraints,R12=missing,R16=all_declined,RC03=changed_review)
    return object_cases(previous,{**env,'joint_test_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
