"""Bounded semantic expression contracts; RAM/ASGI with controlled model output."""
import sys
from pathlib import Path


def cases(previous,env):
    from d3_current_utterance_tests import cases as current
    def extend(h):
        import json
        from unittest.mock import patch
        from models import Recommendation,Memory,MemoryEvidence,Message
        from memory_schemas import SelectedMemory
        from memory_use_policy_service import bind_provenance
        from agent.activity_question import ActivityQuestion
        import agent.joint_judgment as joint_module
        from agent.lv4.schemas import OpinionEvidence
        def send(c,*args,**kwargs):
            import lv4_production_service as production
            from models import AgentAction,DailyLifeEvent,GoalProgressEvent,Activity,ThingReport,PlaceEvent
            from contextlib import ExitStack
            text=args[0];writer=kwargs.pop('writer',None);memories=kwargs.pop('memories',())
            body=kwargs.pop('body',None);expected=kwargs.pop('expected',200)
            calls=[];roles=[]
            before={m.__name__:len(c.rows(m)) for m in (Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Memory,Activity,ThingReport,PlaceEvent)}
            run=production._run_pipeline
            def observed(*a,**kw):
                result=run(*a,**kw)
                diagnostic=result._failure_diagnostic
                c.observations.append(dict(pipeline=result.model_dump(mode='json'),
                    complete=production._evidence_complete(result,result) if result.recommendation_opinion is not None else False,
                    diagnostic=diagnostic.model_dump(mode='json') if hasattr(diagnostic,'model_dump') else str(diagnostic)))
                return result
            def generate(data):
                c.assertIsNotNone(writer,'completed replay must not invoke the model')
                value=writer(data);calls.append(dict(input=data,output=value));return value
            with patch.object(production,'_run_pipeline',side_effect=observed):
                response=h['structured'](c,text,generate,body=body,memories=list(memories),expected=expected)
            after={m.__name__:len(c.rows(m)) for m in (Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Memory,Activity,ThingReport,PlaceEvent)}
            for m in (DailyLifeEvent,GoalProgressEvent,Memory,Activity,ThingReport,PlaceEvent):c.assertEqual(before[m.__name__],after[m.__name__])
            c.assertEqual(after['AgentAction']-before['AgentAction'],after['Recommendation']-before['Recommendation'])
            c.expected_recommendations=after['Recommendation']
            c.observations.append(dict(current_utterance=text,candidates=calls,before=before,after=after,response=response,
                scope='normal /chat; controlled model; no synthetic compound graph'))
            return response,calls,None
        state='지금 피곤하고 출발까지 10분 남았어. 개발을 시작할지 잠깐 쉴지 추천해줘.'
        writing='새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?'
        order='작업 순서를 추천해줘.'

        def candidate(data,category='development',ops=('rest_now','start_activity'),minutes=5,omit=False):
            refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
            choices=[dict(operation=op,place=None,object_ref=None,activity=dict(category=category,
                minutes=None if op in {'rest_now','defer_activity'} else minutes),
                context_refs=[] if omit else [r for r in refs if r!='current']) for op in ops]
            return dict(needs_action=True,actions=[],used_evidence_refs=refs,needs_user_input=False,input_question=None,
                future_work=None,joint=dict(version='joint-judgment-v1',choices=choices,comparison='alternatives' if len(choices)>1 else None))
        def question(data):
            return dict(needs_action=False,actions=[],used_evidence_refs=['current'],needs_user_input=True,
                input_question=None,future_work=None,activity_question=dict(missing='task_list'))
        def memory(c,text='사용자는 조용한 공간에서 글을 쓰는 것을 선호한다고 명시했다. 도서관의 현재 혼잡도나 영업시간은 확인되지 않았다.'):
            mid=c.message(text)
            with c.factory() as db:
                row=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(row);db.flush()
                db.add(MemoryEvidence(memory_id=row.id,message_id=mid));db.flush();bind_provenance(db,row);db.commit();ident=row.id
            return [SelectedMemory(memory_id=ident,content=text,relevance=.95,confidence=.95,reason='Related source-bound writing preference',evidence_message_ids=frozenset({mid}))],mid
        def historical_method(c):
            text='원고를 다듬을 때 문장부터 고치면 전체 흐름을 놓쳐 다시 고치는 일이 많았어. 전체 구성과 수정 기준을 먼저 살폈을 때 덜 헤맸어.'
            memories,mid=memory(c,text)
            def choose(data):
                c.assertEqual([e['summary'] for e in data['recommendation_evidence'] if e['source_type']=='memory'],[text])
                return candidate(data,'writing',('prepare_activity','start_activity'),5)
            value,_,_=send(c,writing,writer=choose,memories=memories)
            c.assertIn('전체 구성',value['reply']);c.assertIn('당시 사용자 보고',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)

        def schema(c):
            c.assertTrue(hasattr(joint_module,'output_schema'),'generation schema lacks target coupling')
            s=joint_module.output_schema([OpinionEvidence(source_type='utterance',evidence_ref='current',summary=state)],{'development'})
            branches=s['$defs']['JointOption']['anyOf']
            rest=next(b for b in branches if 'rest_now' in b['properties']['operation']['enum'])
            c.assertEqual(rest['properties']['activity']['type'],'object')
            c.assertEqual(rest['properties']['activity']['properties']['minutes'],{'type':'null'})
            c.assertEqual(rest['properties']['context_refs']['maxItems'],0)
            value,calls,_=send(c,state,writer=candidate)
            c.assertIn('쉬는',value['reply']);c.assertEqual(len(calls),1)
            c.assertEqual(len(c.rows(Recommendation)),1)
        def malformed(c):
            def writer(data):
                v=candidate(data);v['joint']['choices'][0]['activity']=None;return v
            value,calls,_=send(c,state,writer=writer)
            c.assertIn('보류',value['reply']);c.assertEqual(len(calls),1);c.assertEqual(c.rows(Recommendation),[])
        def clarify(c):
            value,calls,_=send(c,order,writer=question)
            c.assertNotIn('보류',value['reply'])
            c.assertEqual(value['reply'],ActivityQuestion(missing='task_list').render(order))
            c.assertEqual(len(calls),1);c.assertEqual(c.rows(Recommendation),[])
        def forged(c):
            def writer(data):
                v=question(data);v.pop('activity_question');v['input_question']=ActivityQuestion(missing='task_list').render(order);return v
            value,_,_=send(c,order,writer=writer)
            c.assertIn('보류',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def supplied_tasks(c):
            text='작업은 자료 수집, 분석, 보고서 작성이야. 분석은 자료 수집 뒤에 하고, 보고서는 분석 뒤에 써야 해. 작업 순서를 추천해줘.'
            with c.assertRaisesRegex(ValueError,'activity_question_tasks_already_supplied'):
                ActivityQuestion(missing='task_list').render(text)
            value,_,_=send(c,text,writer=question)
            c.assertNotEqual(value['reply'],ActivityQuestion(missing='task_list').render(order))
            c.assertIn('보류',value['reply'])
            c.assertEqual(c.rows(Recommendation),[])
        def writing_flow(c,replay=False):
            memories,mid=memory(c)
            value,calls,_=send(c,writing,writer=lambda data:candidate(data,'writing',('start_activity','prepare_activity'),20),memories=memories)
            c.assertIn('원고',value['reply']);c.assertIn('조용한 공간',value['reply'])
            c.assertIn('당시 사용자 보고',value['reply']);c.assertEqual(len(calls),1)
            c.assertEqual(len(c.rows(Recommendation)),1)
            if replay:
                before=c.fingerprint()
                again,models,_=send(c,writing,body=dict(text=writing,conversation_id=str(c.cid),request_id=value['request_id']))
                c.assertEqual(again,value);c.assertEqual(models,[]);c.assertEqual(c.fingerprint(),before)
            return value,mid
        def omitted(c):
            memories,_=memory(c)
            value,calls,_=send(c,writing,writer=lambda data:candidate(data,'writing',('start_activity','prepare_activity'),20,True),memories=memories)
            c.assertNotIn('선택 후보:',value['reply']);c.assertEqual(c.rows(Recommendation),[]);c.assertLessEqual(len(calls),2)
        def unknown(c):
            def writer(data):
                v=candidate(data,'writing',('start_activity',),5)
                v['joint']['choices'][0]['context_refs']=['memory_0'];return v
            value,_,_=send(c,writing,writer=writer)
            c.assertIn('보류',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def wrong(c):
            value,_,_=send(c,state,writer=lambda data:candidate(data,'writing',('start_activity',),5))
            c.assertIn('보류',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def time(c):
            value,calls,_=send(c,state,writer=lambda data:candidate(data,ops=('start_activity',),minutes=60))
            c.assertNotIn('선택 후보:',value['reply']);c.assertEqual(c.rows(Recommendation),[]);c.assertLessEqual(len(calls),2)
        def scope(c):
            with c.assertRaises(ValueError):ActivityQuestion(missing='task_list').render('도서관에 다녀왔어.')
            value,_,_=send(c,order,writer=lambda data:candidate(data,'planning',('prepare_activity',),5))
            c.assertIn('순서',value['reply']);c.assertNotIn('보류',value['reply'])
        def stale(c):
            value,mid=writing_flow(c)
            with c.factory() as db:
                source=db.get(Message,mid);source.content+=' 원문 정정';db.commit()
            before=c.fingerprint()
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.json()['state'],'restricted');c.assertEqual(c.fingerprint(),before)
        def tamper(c):
            import lv4_production_service as production
            run=production._run_pipeline
            def changed(*a,**kw):
                result=run(*a,**kw)
                return result.model_copy(update={'arbitrator_opinion':result.arbitrator_opinion.model_copy(update={'conclusion':'복구를 성공적으로 완료했어요.'})})
            with patch.object(production,'_run_pipeline',side_effect=changed):
                value,_,_=send(c,order,writer=question,expected=403)
            c.assertEqual(c.rows(Recommendation),[])
        def clauses(c):
            from agent.activity_comparison import categories
            for text in ('새 장비는 사지 않고 오늘은 문장을 편집하고 싶어. 방법을 추천해줘.',
                    '기존 물건은 바꾸지 않고 저는 원고를 다듬고 싶어요. 방법을 추천해줘.'):
                c.assertIn('writing',categories(text))
            for text in ('친구는 새 장비를 사지 않고 오늘은 원고를 다듬고 싶어.',
                    '민수는 장비를 사지 않고 오늘은 원고를 다듬고 싶어.'):
                c.assertNotIn('writing',categories(text))
        def declined(c):
            text='새 장비는 사지 않고 오늘은 원고 편집하지마. 뭘 할지 추천해줘.'
            value,_,_=send(c,text,writer=lambda data:candidate(data,'writing',('start_activity',),5))
            c.assertNotIn('선택 후보:',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def target_refs(c):
            s=joint_module.output_schema([OpinionEvidence(source_type='object',evidence_ref='object_0',summary='user report'),
                OpinionEvidence(source_type='object',evidence_ref='object_7',summary='unsupported runtime target')],set())
            branch=s['$defs']['JointOption']['anyOf'][0]
            c.assertEqual(branch['properties']['object_ref']['enum'],['object_0'])
        def reading_not_editing(c):
            from agent.activity_comparison import categories
            text='오늘은 글을 읽기만 하고 싶어. 어떤 방법이 좋을까?'
            c.assertNotIn('writing',categories(text))
            value,_,_=send(c,text,writer=lambda data:candidate(data,'writing',('start_activity',),5))
            c.assertNotIn('선택 후보:',value['reply']);c.assertEqual(c.rows(Recommendation),[])

        tests={**h['tests'],'SF01':schema,'SF02':malformed,'SF03':clarify,'SF04':forged,'SF05':writing_flow,
            'SF06':omitted,'SF07':unknown,'SF08':wrong,'SF09':time,'SF10':scope,'SF11':stale,'SF12':tamper,
            'SF13':lambda c:writing_flow(c,True),'SF14':clauses,'SF15':declined,'SF16':target_refs,'SF17':reading_not_editing,
            'SF18':supplied_tasks,'SF19':historical_method}
        extension=env.get('semantic_extension')
        return extension(dict(tests=tests,send=send,candidate=candidate,memory=memory,question=question)) if extension else tests
    return current(previous,{**env,'current_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
