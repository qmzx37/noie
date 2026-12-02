"""Adapter role isolation and captured real-model candidates; never live inference."""
import json,os,sys
from pathlib import Path


def cases(previous,env):
    from d3_current_utterance_tests import cases as current
    def extend(h):
        from types import SimpleNamespace
        from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter,ORCHESTRATOR_SYSTEM_PROMPT,BASE_ORCHESTRATOR_SYSTEM_PROMPT,CHOICE_CONTRACT
        from agent.lv4.recommendation_context import RecommendationContext
        from agent.lv4.schemas import OpinionEvidence
        from agent.activity_question import ActivityQuestion
        from models import Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Message
        root=Path(os.getenv('NOIE_BOUNDARY_CAPTURE_DIR') or Path(__file__).resolve().parents[2]/'docs/evidence/ad-intelligence-boundary-20261202/raw')
        plan=json.loads((root/'AB_PLAN.json').read_text(encoding='utf8'))
        ab=json.loads((root/'AB_RESULTS.json').read_text(encoding='utf8'))
        cr=json.loads((root/'C_RESULTS.json').read_text(encoding='utf8'))
        old=plan['requests']['B'];payload=json.loads(old['input'][1]['content'])
        question=payload['current_user_utterance']

        def capture(c,text=question,evidence=None):
            requests=[]
            class Client:
                def __init__(self):self.responses=self
                def create(self,**kwargs):
                    requests.append(kwargs)
                    return SimpleNamespace(status='completed',output_text=json.dumps(dict(needs_action=False,actions=[],
                        used_evidence_refs=['current'],needs_user_input=False,input_question=None,future_work=None)))
            context=RecommendationContext(current_utterance=text,reference_time=payload['reference_time'])
            refs=evidence or [OpinionEvidence.model_validate(e) for e in payload['recommendation_evidence']]
            OpenAIRecommendationAdapter(Client())(context,refs)
            c.assertEqual(len(requests),1)
            c.observations.append(dict(scope='captured adapter input only; no model or DB authority',request=requests[0]))
            return dict(requests[0],store=False,service_tier='default')

        def role(c):
            request=capture(c)
            c.assertNotIn('record_relationship_event',request['input'][0]['content'])
            c.assertNotIn('record_body_state',request['input'][0]['content'])
            c.assertIn('Recommendation 후보 생성',request['input'][0]['content'])

        def invariant(c):
            request=capture(c)
            c.assertEqual(request['input'][1:],old['input'][1:])
            for field in ('model','reasoning','max_output_tokens','text','store','service_tier'):c.assertEqual(request[field],old[field])
            suffix=old['input'][0]['content'][len(ORCHESTRATOR_SYSTEM_PROMPT):]
            c.assertTrue(request['input'][0]['content'].endswith(suffix))

        def ordinary(c):
            for domain in (None,'object','place'):
                text='어떤 선택이 좋을까?'
                evidence=[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=text)]
                if domain:
                    summary=(dict(place_name='테스트 도서관',kind='visit',created_at=payload['reference_time']) if domain=='place'
                        else dict(current={},history=[]))
                    evidence.append(OpinionEvidence(source_type=domain,evidence_ref=domain+'_0',summary=json.dumps(summary,ensure_ascii=False)))
                request=capture(c,text,evidence)
                c.assertTrue(request['input'][0]['content'].startswith(ORCHESTRATOR_SYSTEM_PROMPT))

        def policy(c):
            request=capture(c)
            start=BASE_ORCHESTRATOR_SYSTEM_PROMPT.index('Recommendation v0.1:')
            end=BASE_ORCHESTRATOR_SYSTEM_PROMPT.index('Cognitive State v0.1',start)
            c.assertIn(BASE_ORCHESTRATOR_SYSTEM_PROMPT[start:end],request['input'][0]['content'])
            c.assertIn(CHOICE_CONTRACT,request['input'][0]['content'])

        def replay(c,output):
            calls=[]
            def writer(data):calls.append(data);return json.loads(output)
            value=h['structured'](c,question,writer)
            c.assertIn('쉬는',value['reply']);c.assertNotIn('보류',value['reply'])
            c.assertEqual(len(calls),1);c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertEqual(len(c.rows(AgentAction)),1)
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            before=c.fingerprint()
            again=h['structured'](c,question,writer,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(again,value);c.assertEqual(len(calls),1);c.assertEqual(c.fingerprint(),before)
            c.expected_recommendations=1
            c.observations.append(dict(scope='actual /chat with captured Recommendation output, other model boundaries controlled',
                captured_candidate=json.loads(output),response=value,replay_identical=True,new_calls_on_replay=0))

        def tasks(c):
            text='오늘 운동할 거야. 개발할 거야. 작업 순서를 추천해줘.'
            with c.assertRaisesRegex(ValueError,'tasks_already_supplied'):ActivityQuestion(missing='task_list').render(text)
            c.assertEqual(c.rows(Recommendation),[])
            c.observations.append(dict(scope='typed clarification is refused when two supported tasks exist; NOT concrete task-order generation PASS',input=text))

        def original_time(c):
            repo=Path(os.getenv('NOIE_REFERENCE_REPO') or Path(__file__).resolve().parents[2])
            original=json.loads((repo/'docs/evidence/ad-core-four-20261202/raw/LUNA_PRODUCT_RESULTS.json').read_text(encoding='utf8'))
            row=next(r for r in original['cases'] if r['id']=='IC02-C-ACTUAL-NOIE-OUTPUT')['observed']
            answer=row['response']['reply']
            c.assertEqual(next(m['content'] for m in row['after']['messages'] if m['role']=='assistant'),answer)
            c.assertIn('다음 10분',answer);c.assertIn('10분은 옷',answer)
            c.assertEqual(row['after']['counts']['Recommendation'],0)
            c.observations.append(dict(scope='original unsafe time sequence really reached stored ordinary reply; NOT a blocked Lv4 candidate',reply=answer))

        return dict(NB01=role,NB02=invariant,NB03=ordinary,NB04=policy,
            NB05=lambda c:replay(c,ab['outputs']['B']['output']),NB06=lambda c:replay(c,cr['output']),NB07=tasks,NB08=original_time)
    return current(previous,{**env,'current_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
