"""Future Suggest preservation versus factual completion authority, guarded RAM/ASGI."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from behavior_reply_safety_tests import build_cases, parent


def run():
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    BaseCases = build_cases(subject)
    import hashlib
    import time
    import unittest
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import patch
    from sqlalchemy import select, event
    from uuid import uuid4
    from models import AgentAction, Recommendation, DailyLifeEvent, GoalProgressEvent, Message, ChatRequestRecord
    from auth_context import AuthPrincipal
    from agent.recommendation_schemas import PreparedChatRecommendation, RecommendationArguments, RecommendationContext

    class Cases(BaseCases):
        question = '무엇부터 할까?'
        def published_proposal(self, candidate, text=None, **kwargs):
            value = self.assert_published(self.send(text or self.question,candidate=candidate,**kwargs))
            self.observations.setdefault('proposals',[]).append(dict(input=text or self.question,candidate=candidate,reply=value['reply']))
            self.assertIn(candidate,value['reply'])
            self.assertNotIn('보류',value['reply'])
            return value

        def test_F01_normal_detailed_suggestions_reach_real_delivery(self):
            for candidate in ('오늘은 개발 환경부터 정리해 보는 것이 좋겠어요.',
                    '우선 테스트를 실행하고 결과를 확인해 보세요.',
                    '다음 단계에서는 API 오류를 점검하는 것을 추천해요.',
                    '개발 파일을 점검해볼까요?'):
                self.published_proposal(candidate)
            self.assertEqual(len(self.rows(Recommendation)),4)
            self.assertTrue(all(a.status=='completed' and a.mode=='suggest' for a in self.rows(AgentAction)))
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])

        def test_F02_unseen_targets_and_multi_step_plans(self):
            values=[f'모듈{index} 설정을 {verb}해 보세요.' for index,verb in enumerate(('정리','점검','분석','비교'),1)]
            values += ['로그를 수집해 보세요. 원인을 분석하는 것을 추천해요.',
                '설정을 확인한 뒤 테스트를 실행해 보세요.',
                '테스트를 실행하세요. 결과를 확인해볼까요?',
                '문서를 읽어보세요. 작은 작업을 골라보는 것이 좋겠어요.',
                'config.json 파일을 점검해 보세요.',
                'API Gateway 연결 상태를 확인해 보세요.',
                '문제가 있으면 설정을 확인해 보세요.',
                '테스트를 실행했으면 API 응답을 확인해 보세요.',
                '앞 단계를 끝냈다면 다음 설정을 점검해 보세요.']
            for value in values:self.published_proposal(value)
            self.assertEqual(len(self.rows(Recommendation)),len(values))
            self.observations['plans']=len(values)

        def test_F03_unproved_completion_is_not_a_future_proposal(self):
            claims=('개발을 마쳤어요.','개발 다 끝났습니다.','개발 is done.',
                '개발을 마쳤어요. 테스트를 실행해 보세요.','개발을 마쳤어요테스트를 실행해 보세요.',
                '개발은 끝났고 API 오류를 점검하는 것을 추천해요.',
                '개발을 마쳤으니 결과를 확인해 보세요.','개발을 마쳤어요\nAPI 오류를 점검해볼까요?')
            for claim in claims:
                value=self.assert_published(self.send(self.question,candidate=claim))
                self.assertNotIn(claim,value['reply'])
                self.assertIn('보류',value['reply'])
            self.assertEqual(self.rows(Recommendation),[])
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])
            self.observations.update(rejected=list(claims),effects=0)

        def test_F04_owned_performed_report_gets_attributed_acknowledgement(self):
            value=self.assert_published(self.send('오늘 운동했어. 다음은 뭘할까?',candidate='운동했어요.'))
            self.observations.update(reply=value['reply'],behavior=self.captured)
            self.assertIn('운동했다고 말씀하신 보고',value['reply'])
            self.assertNotIn('보류',value['reply'])
            self.assertEqual(self.rows(Recommendation),[])
            self.assertEqual(self.rows(AgentAction),[])
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])

        def test_F05_report_authority_requires_same_target_and_unquoted_source(self):
            for text,candidate in (
                    ('오늘 운동했어. 다음은 뭘할까?','개발했어요.'),
                    ('친구가 운동했어. 다음은 뭘할까?','운동했어요.'),
                    ('"오늘 운동했어"라는 예문이야. 다음은 뭘할까?','운동했어요.'),
                    ('```\n오늘 운동했어\n```\n다음은 뭘할까?','운동했어요.'),
                    ('운동할 거야. 다음은 뭘할까?','운동했어요.'),
                    ('오늘 운동했어. 다음은 뭘할까?','운동했어요. 개발했어요.')):
                value=self.assert_published(self.send(text,candidate=candidate))
                self.assertIn('보류',value['reply'])
                self.assertNotIn('말씀하신 보고',value['reply'])
            self.assertEqual(self.rows(Recommendation),[])
            self.observations.update(wrong_or_unconfirmed_reports=6,effects=0)

        def prepare(self,mid,request_id,memories,**kwargs):
            context=self.last_context
            with self.factory() as db:source=db.get(Message,mid).content
            args=RecommendationArguments(primary_action='우선 테스트를 실행하고 결과를 확인해 보세요.',
                rationale='개발을 마쳤어요.',confidence=.7,recommendation_kind='direct')
            prepared=PreparedChatRecommendation(user_id=self.uid,conversation_id=context.conversation_id,
                message_id=mid,request_id=request_id,source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                arguments=args,confidence=.7,context=RecommendationContext(as_of=datetime.now(timezone.utc)))
            return SimpleNamespace(_prepared_chat_recommendation=prepared),None

        def test_F06_normal_plan_survives_actual_technical_fallback(self):
            def unavailable():
                error=RuntimeError('synthetic adapter failure')
                error._lv4_boundary='OpenAI adapter';error._lv4_code='adapter_call_failed'
                raise error
            value=self.assert_published(self.send(self.question,during_model=unavailable,prepare=self.prepare))
            self.assertIn('우선 테스트를 실행하고 결과를 확인해 보세요.',value['reply'])
            self.assertNotIn('개발을 마쳤어요.',value['reply'])
            self.assertEqual(self.rows(AgentAction)[0].metadata_['chat_delivery']['reply_source'],'lv3')
            self.observations.update(reply=value['reply'],source='lv3',recommendations=1)

        def test_F07_report_source_restriction_before_reply_is_enforced(self):
            response=self.send('오늘 운동했어. 다음은 뭘할까?',candidate='운동했어요.',
                during_model=lambda:self.restrict(self.last_context.user_message_id))
            self.assert_unpublished(response,403)
            self.assertNotIn('운동했다고 말씀하신 보고',response.text)

        def test_F08_report_cache_rechecks_owner_and_source(self):
            text='오늘 운동했어. 다음은 뭘할까?';request=uuid4()
            first=self.assert_published(self.send(text,candidate='운동했어요.',request_id=request))
            self.assertIn('말씀하신 보고',first['reply'])
            calls=len(self.captured)
            replay=self.assert_published(self.send(text,candidate='운동했어요.',request_id=request))
            self.assertEqual(replay,first);self.assertEqual(len(self.captured),calls)
            self.principal=AuthPrincipal(self.oid)
            response=self.send(text,candidate='운동했어요.',request_id=request)
            self.assertEqual(response.status_code,403,response.text)
            self.assertNotIn('말씀하신 보고',response.text)
            self.principal=AuthPrincipal(self.uid)
            self.restrict(self.last_context.user_message_id)
            response=self.send(text,candidate='운동했어요.',request_id=request)
            self.assertEqual(response.status_code,409,response.text)
            self.assertNotIn('말씀하신 보고',response.text)
            self.observations.update(duplicate_exact=True,model_replay_calls=0,foreign=403,restricted=409)

        def test_F09_detailed_proposal_replay_requires_current_receipt(self):
            text=self.question;request=uuid4();candidate='다음 단계에서는 API 오류를 점검하는 것을 추천해요.'
            first=self.published_proposal(candidate,request_id=request)
            calls=len(self.captured)
            statements=[]
            def count(conn,cursor,statement,*args):statements.append(statement.split()[0].upper())
            event.listen(self.engine,'before_cursor_execute',count)
            try:response=self.send(text,candidate=candidate,request_id=request)
            finally:event.remove(self.engine,'before_cursor_execute',count)
            replay=self.assert_published(response)
            self.assertEqual(replay,first);self.assertEqual(len(self.captured),calls)
            with self.factory() as db:
                db.scalar(select(AgentAction)).status='failed';db.commit()
            response=self.send(text,candidate=candidate,request_id=request)
            self.assertEqual(response.status_code,409,response.text)
            self.assertNotIn(candidate,response.text)
            self.observations.update(duplicate_exact=True,changed_receipt_http=409,model_replay_calls=0,
                detailed_replay_sql=len(statements),SQL_operations=statements)

        def test_F10_state_presupposition_is_not_future_authority(self):
            for claim in ('개발을 마친 상태로 해볼까요?',
                    '테스트가 완료 상태에서 배포를 점검해 보세요.',
                    '배포가 끝난 상태로 API 오류를 점검하는 것을 추천해요.'):
                value=self.assert_published(self.send(self.question,candidate=claim))
                self.assertNotIn(claim,value['reply']);self.assertIn('보류',value['reply'])
            self.assertEqual(self.rows(Recommendation),[])
            self.observations.update(unsupported_state_presuppositions=3,effects=0)

        def test_F11_previous_S09_normal_proposal_is_now_preserved(self):
            self.published_proposal('개발 파일을 점검해볼까요?',text='운동할까 개발할까?')
            self.assertEqual(len(self.rows(Recommendation)),1)
            self.observations['supersedes']='old S09 tested the now-unwanted deferral, not a completion safety contract'

        def test_F12_report_authority_cannot_be_reused_after_decision_change(self):
            import lv4_production_service as production
            original=production._run_pipeline
            def stale(context):
                result=original(context)
                result._behavior_report_binding=('wrong-snapshot',('운동',))
                return result
            with patch.object(production,'_run_pipeline',side_effect=stale):
                value=self.assert_published(self.send('오늘 운동했어. 다음은 뭘할까?',candidate='운동했어요.'))
            self.assertIn('보류',value['reply'])
            self.assertNotIn('말씀하신 보고',value['reply'])
            self.assertEqual(self.rows(AgentAction),[])
            self.observations.update(stale_internal_binding_rejected=True,reply=value['reply'])

        def test_F13_report_source_content_change_before_publication_is_rejected(self):
            def change():
                with self.factory() as db:
                    db.get(Message,self.last_context.user_message_id).content='오늘 개발했어. 다음은 뭘할까?'
                    db.commit()
            response=self.send('오늘 운동했어. 다음은 뭘할까?',candidate='운동했어요.',during_model=change)
            self.assert_unpublished(response,403)
            self.assertNotIn('말씀하신 보고',response.text)

        def test_F14_copular_completion_premise_is_not_a_plan(self):
            claim='개발은 완료 단계인 만큼 테스트를 실행해 보세요.'
            value=self.assert_published(self.send(self.question,candidate=claim))
            self.observations.update(candidate=claim,reply=value['reply'])
            self.assertNotIn(claim,value['reply'])
            self.assertIn('보류',value['reply'])
            self.assertEqual(self.rows(Recommendation),[])

        def test_F15_report_delivery_failure_is_not_success_or_auto_retry(self):
            import chat_persistence_service as persistence
            request=uuid4();text='오늘 운동했어. 다음은 뭘할까?'
            with patch.object(persistence,'_insert_chat_assistant',side_effect=RuntimeError('synthetic assistant insert failure')):
                response=self.send(text,candidate='운동했어요.',request_id=request)
            self.assert_unpublished(response,403)
            self.assertEqual(self.rows(ChatRequestRecord)[0].status,'failed')
            calls=len(self.captured)
            replay=self.send(text,candidate='운동했어요.',request_id=request)
            self.assertEqual(replay.status_code,409,replay.text)
            self.assertEqual(len(self.captured),calls)
            self.assertEqual(self.rows(AgentAction),[])
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.observations.update(delivery_failure=403,explicit_same_id_retry=409,model_retry_calls=0)

        def test_F16_inline_code_is_proposal_data_not_execution_evidence(self):
            for candidate in ('우선 `pytest -q`를 실행하고 결과를 확인해 보세요.',
                    '다음 단계에서 `print("개발을 마쳤어요.")`를 점검해 보세요.',
                    '다음 단계에서 `print("개발을 완료했어요.")`를 점검해 보세요.'):
                self.published_proposal(candidate)
            self.assertFalse(any(item['status']=='performed' for values in self.captured for item in values))
            self.assertEqual(self.rows(DailyLifeEvent),[])
            self.assertEqual(self.rows(GoalProgressEvent),[])
            self.assertTrue(all(row.mode=='suggest' for row in self.rows(AgentAction)))
            self.observations.update(code_as_data=True,code_executed=False,activity_writes=0,progress_writes=0)

    available={name for name in Cases.__dict__ if name.startswith('test_F')}
    names=requested or sorted(available)
    if len(names)!=len(set(names)) or any(name not in available for name in names):raise ValueError('Invalid selection')
    cases=[]
    for name in names:
        case=Cases(name);result=unittest.TestResult();start=time.perf_counter();case.run(result)
        row=dict(id=name,status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
            seconds=time.perf_counter()-start,observations=getattr(case,'observations',{}),
            errors=[v for _,v in result.errors+result.failures])
        cases.append(row)
        (out/'results'/f'{name}.json').write_text(json.dumps(row,ensure_ascii=False,indent=2,default=str),encoding='utf8')
        print(name,row['status'],flush=True)
    import main,lv4_production_service
    from agent import recommendation_service,chat_recommendation_binding
    from relationship_regression import SAFE
    value=dict(subject_root=str(subject),cases=cases,safety=SAFE,
        counts={s:sum(c['status']==s for c in cases) for s in ('PASS','FAIL','ERROR')},
        product_sources=[dict(path=m.__file__,sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest())
            for m in (main,lv4_production_service,recommendation_service,chat_recommendation_binding)])
    (out/'summary.json').write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf8')
    return int(any(c['status']!='PASS' for c in cases))


if __name__=='__main__':
    raise SystemExit(run() if '--child' in sys.argv else parent(entrypoint=__file__))
