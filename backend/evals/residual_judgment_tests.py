"""Focused source-bound order, method semantics and read-reference contracts."""
import sys
from pathlib import Path

ORDER='작업은 자료 수집, 분석, 보고서 작성이야. 분석은 자료 수집 뒤에 하고, 보고서는 분석 뒤에 써야 해. 작업 순서를 추천해줘.'
IC02='18시에 출발해야 하고 지금은 17시 45분이야. 친구 답장이 없어서 걱정되지만 오늘은 연락을 더 보내고 싶지 않아. 출발 전 시간을 어떻게 쓸까?'


def unit_suite():
    import unittest
    from agent.task_order_suggest import inventory,validate
    from agent.task_plan import RequestTask,RequestTasks,TaskRuntime,bind_read_spans
    from agent.orchestrator import ORCHESTRATOR_OUTPUT_SCHEMA
    from agent.recommendation_context import recommendation_needed
    from agent.activity_comparison import ActivityTarget
    class Tests(unittest.TestCase):
        def test_order_source_spans_and_dependencies(self):
            data=validate((0,1,2),ORDER)
            self.assertEqual([t['label'] for t in data['tasks']],['자료 수집','분석','보고서 작성'])
            for t in data['tasks']:self.assertEqual(ORDER[t['start']:t['end']],t['label'])
            self.assertEqual([(e['before'],e['after']) for e in data['dependencies']],[(0,1),(1,2)])
        def test_wrong_or_incomplete_permutations(self):
            for refs in ((1,0,2),(0,2,1),(0,0,2),(0,1),(0,1,9)):
                with self.subTest(refs=refs),self.assertRaises(ValueError):validate(refs,ORDER)
        def test_no_list_or_ambiguous_reference(self):
            for q in ('작업 순서를 추천해줘.','작업은 표 정리, 표 제출이야. 표는 표 뒤에 해. 작업 순서를 추천해줘.'):
                self.assertIsNone(inventory(q))
        def test_unseen_task_names(self):
            q='작업은 촬영, 편집, 검토이야. 편집은 촬영 뒤에 하고, 검토는 편집 뒤에 해. 작업 순서를 추천해줘.'
            self.assertEqual([t['label'] for t in validate((0,1,2),q)['tasks']],['촬영','편집','검토'])
        def test_order_numbers_are_strict(self):
            for refs in ([True,1,2],['0',1,2]):
                with self.assertRaises(ValueError):ActivityTarget(category='planning',task_order=refs)
        def test_dependency_names_are_not_substrings_or_hypotheses(self):
            for q in ('작업은 분석, 보고서 작성이야. 보고서는 재분석 뒤에 해. 작업 순서를 추천해줘.',
                    '작업은 분석, 보고서 작성이야. 만약 보고서는 분석 뒤에 하면? 작업 순서를 추천해줘.'):
                self.assertIsNone(inventory(q))
        def test_reference_only_read_binding(self):
            q='노트북의 사용 경험과 불편 이유가 뭐였어?';text='노트북의 사용 경험'
            t=RequestTask(task_id='t1',kind='read',source='object',start=0,end=17,text=text,answer=True)
            p=RequestTasks(version='request-tasks-v2',tasks=(t,))
            result=TaskRuntime(p,None,None,q).validate([])
            self.assertIsNone(result.error);self.assertEqual(result.plan.tasks[0].end,len(text))
            bad=t.model_copy(update={'text':'새로 만든 사물','start':0,'end':17})
            self.assertEqual(TaskRuntime(p.model_copy(update={'tasks':(bad,)}),None,None,q).validate([]).error,'task_source_mismatch')
        def test_ambiguous_and_changes_not_rebound(self):
            t=RequestTask(task_id='t1',kind='read',source='object',start=0,end=1,text='노트북')
            p=RequestTasks(version='request-tasks-v2',tasks=(t,))
            self.assertEqual(bind_read_spans(p,'노트북 그리고 노트북').tasks[0].end,1)
            change=t.model_copy(update={'kind':'change'})
            self.assertEqual(bind_read_spans(p.model_copy(update={'tasks':(change,)}),'노트북을 정정해줘').tasks[0].end,1)
        def test_generation_tool_contract_rejects_unbound_detail(self):
            schema=ORCHESTRATOR_OUTPUT_SCHEMA['properties']['task_plan']['anyOf'][0]
            branches=schema['properties']['tasks']['items']['anyOf']
            detail=next(b['properties'] for b in branches if b['properties']['tool']['enum']==['object_detail'])
            self.assertEqual(detail['result_from']['type'],'string');self.assertEqual(detail['depends_on']['minItems'],1)
            self.assertEqual(detail['kind']['enum'],['read']);self.assertEqual(detail['source']['enum'],['object'])
            root=next(b['properties'] for b in branches if b['properties']['result_from']=={'type':'null'})
            self.assertEqual(root['tool']['enum'],['context'])
        def test_time_use_intent_not_record(self):
            for q in (IC02,'남은 20분을 어떻게 보낼까?','이 시간을 어떻게 활용할까요?'):
                self.assertTrue(recommendation_needed(q),q)
            for q in ('시간을 어떻게 쓸까라는 문장을 읽었어.','출발 전 시간은 쉬기로 했어. 추천은 필요없어.'):
                self.assertFalse(recommendation_needed(q),q)
        def test_public_joint_flag_is_not_temporal_proof(self):
            from datetime import datetime,timezone
            from agent.lv4.critic_specialist import CriticSpecialist
            from agent.lv4.critic_context import CriticContext
            from agent.lv4.schemas import AgentOpinion,OpinionEvidence,OpinionRisk
            from agent.joint_judgment import opinion_stamp
            text='현재 상태에서 무리가 없다면, 5분 동안 출발 전 필요한 준비를 적고 한 가지씩 확인하는 쪽을 제안해요.'
            rec=AgentOpinion(agent_name='recommendation',conclusion=text,confidence=.7,result_status='OK',candidate_contract='joint',
                evidence=[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=IC02)],
                suggested_actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',summary=text)])
            rec=rec.model_copy(update={'risks':[OpinionRisk(code='joint_source_contract',summary=opinion_stamp(rec))]})
            result=CriticSpecialist().run(CriticContext(current_utterance=IC02,reference_time=datetime.now(timezone.utc),recommendation_opinion=rec))
            self.assertIn('insufficient_temporal_info',{r.code for r in result.risks})
    return unittest.defaultTestLoader.loadTestsFromTestCase(Tests)


def cases(previous,env):
    from core_semantic_tests import cases as core
    def extend(h):
        from models import Recommendation
        def order_candidate(data,refs=(0,1,2)):
            value=h['candidate'](data,'planning',('start_activity',),5)
            choice=value['joint']['choices'][0]
            choice.update(operation='order_tasks',activity=dict(category='planning',minutes=None,task_order=list(refs)))
            return value
        def ordered(c):
            value,_,_=h['send'](c,ORDER,writer=order_candidate)
            c.assertIn('자료 수집 → 분석 → 보고서 작성',value['reply']);c.assertIn('선행 조건',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
            before=c.fingerprint()
            again,calls,_=h['send'](c,ORDER,writer=None,body=dict(text=ORDER,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(again,value);c.assertEqual(calls,[]);c.assertEqual(c.fingerprint(),before)
        def rejected(c):
            value,_,_=h['send'](c,ORDER,writer=lambda d:order_candidate(d,(1,0,2)))
            c.assertIn('보류',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def methods(c):
            def writer(data):
                c.assertIn('문장을 직접',data['activity_method_contracts']['writing']['start_activity'])
                c.assertIn('수정 기준',data['activity_method_contracts']['writing']['prepare_activity'])
                return h['candidate'](data,'writing',('start_activity','prepare_activity'),5)
            value,_,_=h['send'](c,'오늘은 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?',writer=writer)
            c.assertEqual(value['reply'].count('선택 후보:'),2);c.assertEqual(len(c.rows(Recommendation)),1)
        def time_compare(c):
            value,_,_=h['send'](c,IC02,writer=lambda d:h['candidate'](d,'departure',('prepare_activity','rest_now'),5))
            c.assertEqual(value['reply'].count('선택 후보:'),2);c.assertNotIn('보류',value['reply'])
            c.assertEqual(len(c.rows(Recommendation)),1)
        def selected_memory(c):
            memories,_=h['memory'](c,'그 후 사용자는 출발 직전에는 실내에서 짧게 준비하고 싶다고 보고했다.')
            other,_=h['memory'](c,'친구의 의도나 현재 상황에 관한 검증된 정보는 없다.')
            def writer(data):
                value=h['candidate'](data,'departure',('start_activity','prepare_activity'),10)
                selected=next(e['evidence_ref'] for e in data['recommendation_evidence'] if '실내에서' in e['summary'])
                value['used_evidence_refs']=['current',selected]
                for choice in value['joint']['choices']:choice['context_refs']=[selected]
                return value
            value,_,_=h['send'](c,IC02,writer=writer,memories=memories+other)
            c.assertEqual(value['reply'].count('선택 후보:'),2);c.assertNotIn('보류',value['reply'])
            c.assertNotIn('친구의 의도나',value['reply']);c.assertEqual(len(c.rows(Recommendation)),1)
        def false_used_claim(c):
            memories,_=h['memory'](c,'친구의 의도나 현재 상황에 관한 검증된 정보는 없다.')
            def writer(data):
                value=h['candidate'](data,'departure',('start_activity',),5)
                value['joint']['choices'][0]['context_refs']=[]
                return value
            value,_,_=h['send'](c,IC02,writer=writer,memories=memories)
            c.assertIn('보류',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        return {**h['tests'],'RJ01':ordered,'RJ02':rejected,'RJ03':methods,'RJ04':time_compare,
            'RJ05':selected_memory,'RJ06':false_used_claim}
    return core(previous,{**env,'semantic_extension':extend})


if __name__=='__main__':
    if '--unit' in sys.argv:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        import unittest
        result=unittest.TextTestRunner(verbosity=2).run(unit_suite());raise SystemExit(not result.wasSuccessful())
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
