"""Proposal-only public view: actual product RAM/ASGI, no socket or paid model."""
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
VIEW=dict(content_role='proposal',activity_evidence='not_established_by_this_proposal',execution_authority='none')


def build(subject):
    from behavior_reply_safety_tests import build_cases
    Base=build_cases(subject)
    import asyncio,httpx,os,time
    from datetime import datetime,timezone
    from unittest.mock import patch
    from uuid import UUID,uuid4
    from sqlalchemy import event,select
    from pydantic import ValidationError
    from models import AgentAction,Recommendation,ChatRequestRecord,Message,DailyLifeEvent,GoalProgressEvent
    from agent.recommendation_schemas import RecommendationResponse
    from sensitive_consent_tests import MemoryLoop
    import main
    import chat_recovery_service as recovery

    class Cases(Base):
        def setUp(self):
            super().setUp()
            from agent.recommendation_router import router
            from auth_ownership import require_core_principal
            from database import get_db
            self.app.include_router(router)
            self.app.dependency_overrides[require_core_principal]=lambda:self.principal
            def db():
                with self.factory() as session:yield session
            self.app.dependency_overrides[get_db]=db

        def call(self,method,path,body=None):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as client:
                    return await client.request(method,path,json=body) if body is not None else await client.request(method,path)
            return asyncio.run(invoke(),loop_factory=MemoryLoop)

        def audit(self):
            return dict(recommendations=len(self.rows(Recommendation)),actions=len(self.rows(AgentAction)),
                messages=len(self.rows(Message)),daily=len(self.rows(DailyLifeEvent)),progress=len(self.rows(GoalProgressEvent)))

        def test_PV01_proposal_is_sealed_and_only_storage_completed(self):
            value=self.assert_published(self.send())
            self.observations.update(response=value,audit=self.audit())
            self.assertEqual(value.get('proposal_view'),VIEW)
            rec=self.rows(Recommendation)[0];action=self.rows(AgentAction)[0]
            self.assertEqual((action.tool_name,action.mode,action.status),('suggest_recommendation','suggest','completed'))
            self.assertEqual(rec.metadata_['delivery'],'adopted_not_executed')
            self.assertEqual(rec.primary_action,'개발해볼까요?')
            self.assertEqual((self.audit()['daily'],self.audit()['progress']),(0,0))
            from agent.recommendation_service import chat_response_digest
            self.assertEqual(action.metadata_['chat_delivery']['response_sha256'],chat_response_digest(value))
            self.observations['effect_scope']='recommendation_saved_not_activity_performed'

        def test_PV02_unseen_target_preserved(self):
            candidate='의존성 그래프를 시각화해 보세요.'
            value=self.assert_published(self.send('작업 순서를 추천해줘.',candidate=candidate))
            self.observations.update(response=value)
            self.assertIn(candidate,value['reply'])
            self.assertEqual(value.get('proposal_view'),VIEW)

        def test_PV03_public_recommendation_does_not_export_delivery_proof(self):
            self.assert_published(self.send());rec=self.rows(Recommendation)[0]
            response=self.call('GET',f'/recommendations/{rec.id}?user_id={self.uid}')
            self.assertEqual(response.status_code,200,response.text);value=response.json()
            self.observations.update(response=value)
            self.assertNotIn('chat_delivery',value['metadata'])
            self.assertNotIn('chat_recovery',value['metadata'])
            self.assertEqual(value.get('proposal_view'),VIEW)
            self.assertIn('chat_delivery',self.rows(Recommendation)[0].metadata_)

        def test_PV04_forged_input_cannot_promote_permission(self):
            from agent.recommendation_schemas import ProposalView
            for key,value in [('execution_authority','execute'),('activity_evidence','verified'),('content_role','completed')]:
                with self.assertRaises(ValidationError):ProposalView(**{**VIEW,key:value})
            with self.assertRaises(ValidationError):ProposalView(**VIEW,token='SYNTHETIC')
            request=main.ChatRequest.model_validate(dict(text='오늘 운동했어.',proposal_view=dict(execution_authority='execute'),approved=True))
            self.assertFalse(hasattr(request,'proposal_view'))
            self.assertFalse(hasattr(request,'approved'))
            self.observations.update(server_only=True,model_callback_not_changed=True)

        def test_PV05_current_user_report_not_relabelled_as_proposal(self):
            value=self.assert_published(self.send('오늘 운동했어.'))
            self.assertNotIn('proposal_view',value)
            self.assertEqual(self.rows(Recommendation),[])
            self.observations.update(response=value)

        def test_PV06_new_complete_replay_exact(self):
            request=uuid4();first=self.assert_published(self.send(request_id=request));calls=len(self.captured)
            self.last_context=None
            repeated=self.assert_published(self.send(request_id=request))
            self.assertEqual(first,repeated);self.assertEqual(repeated.get('proposal_view'),VIEW)
            self.assertEqual(calls,len(self.captured));self.assertEqual(len(self.rows(Recommendation)),1)
            self.observations.update(response=first,replay_exact=True,model_replay_calls=0)

        def test_PV07_legacy_sealed_response_not_backfilled(self):
            original=main.ChatResponse.model_validate
            def old_shape(value,*args,**kwargs):
                return original({key:item for key,item in value.items() if key!='proposal_view'},*args,**kwargs)
            request=uuid4()
            # Recreate the legacy public shape before sealing, never mutate a sealed response.
            with patch.object(main.ChatResponse,'model_validate',side_effect=old_shape):
                first=self.assert_published(self.send(request_id=request))
            self.assertNotIn('proposal_view',first);calls=len(self.captured)
            from agent.recommendation_service import chat_response_digest
            before=chat_response_digest(first)
            second=self.assert_published(self.send(request_id=request))
            self.assertEqual(first,second);self.assertNotIn('proposal_view',second)
            self.assertEqual(chat_response_digest(second),before);self.assertEqual(len(self.captured),calls)
            self.observations.update(response=second,legacy_shape_before_seal=True,hash_unchanged=True)

        def test_PV08_read_projection_is_not_domain_write(self):
            self.assert_published(self.send());rec=self.rows(Recommendation)[0];before=self.audit()
            writes=[]
            def observe(conn,cursor,statement,*args):
                if statement.split()[0].upper() in {'INSERT','UPDATE','DELETE'}:writes.append(statement.split()[0])
            event.listen(self.engine,'before_cursor_execute',observe)
            try:
                for _ in range(2):
                    r=self.call('GET',f'/recommendations/{rec.id}?user_id={self.uid}')
                    self.assertEqual(r.status_code,200)
                    self.assertEqual(r.json().get('proposal_view'),VIEW)
            finally:event.remove(self.engine,'before_cursor_execute',observe)
            self.assertEqual(writes,[]);self.assertEqual(self.audit(),before)
            self.observations.update(domain_DML=0,audit=before)

        def test_PV09_completed_recovery_returns_bound_view(self):
            request=uuid4();first=self.assert_published(self.send(request_id=request));calls=len(self.captured)
            with patch.dict(os.environ,NOIE_CHAT_RECOVERY_ENABLED='1'):
                restored=recovery.recover_chat_request(self.principal,request)
            self.assertEqual(restored,first);self.assertEqual(restored.get('proposal_view'),VIEW)
            self.assertEqual(calls,len(self.captured))
            self.observations.update(response=restored,completed_recovery=True,model_replay_calls=0)

        def test_PV10_failed_publication_explicit_recovery_keeps_view(self):
            import chat_request_lifecycle as lifecycle
            from fastapi import HTTPException
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',
                NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            now=lambda db:datetime.now(timezone.utc)
            def fail(context,*args,**kwargs):
                main.mark_chat_request_failed(context)
                raise HTTPException(503,'synthetic publication failure')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=now),patch.object(recovery,'database_now',side_effect=now):
                request=uuid4()
                text='작업 순서를 추천해줘.';candidate='의존성 그래프를 시각화해 보세요.'
                with patch.object(main,'complete_chat_request',side_effect=fail):response=self.send(text,candidate=candidate,request_id=request)
                self.assertEqual(response.status_code,503,response.text)
                self.assertEqual(len(self.rows(Recommendation)),1);calls=len(self.captured)
                material=self.rows(AgentAction)[0].metadata_['chat_recovery']
                self.observations['recovery_proof_flags']={k:material[k] for k in ('evidence_complete','grounding_complete')}
                restored=recovery.recover_chat_request(self.principal,request)
                self.assertEqual(restored.get('proposal_view'),VIEW)
                repeated=self.assert_published(self.send(text,candidate=candidate,request_id=request));self.assertEqual(repeated,restored)
                self.assertEqual(len(self.captured),calls);self.assertEqual(len(self.rows(Recommendation)),1)
            self.observations.update(response=restored,explicit_failed_recovery=True,model_replay_calls=0,
                RAM_clock='timezone-aware test clock, not PostgreSQL clock validation')

        def test_PV10A_incomplete_grounding_is_not_recovered(self):
            import chat_request_lifecycle as lifecycle
            from fastapi import HTTPException
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',
                NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            now=lambda db:datetime.now(timezone.utc)
            def fail(context,*args,**kwargs):
                main.mark_chat_request_failed(context)
                raise HTTPException(503,'synthetic publication failure')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=now),patch.object(recovery,'database_now',side_effect=now):
                request=uuid4()
                with patch.object(main,'complete_chat_request',side_effect=fail):response=self.send(request_id=request)
                self.assertEqual(response.status_code,503)
                material=self.rows(AgentAction)[0].metadata_['chat_recovery']
                flags={k:material[k] for k in ('evidence_complete','grounding_complete')}
                self.observations['recovery_proof_flags']=flags
                self.assertFalse(all(flags.values()))
                with self.assertRaises(recovery.RecoveryRejected):recovery.recover_chat_request(self.principal,request)
                self.assertEqual(len(self.rows(Recommendation)),1)

        def daily_revision(self,operation):
            from agent.action_router import router as actions
            from agent.daily_life_event_router import router as reads
            from agent import daily_revision_executor as writer
            from agent.tool_gateway import create_tool_plan
            from agent.tool_schemas import ToolPlanRequest,GatewayAction
            import c_regression as fixture
            self.stack.enter_context(patch.object(writer,'SessionLocal',self.factory))
            self.app.include_router(actions);self.app.include_router(reads)
            plan=self.c_plan('D',args=dict(summary='어제 운동 2시간 했어.',category='activity'))
            mid=self.message('어제 운동 2시간 했어.');self.save_state(plan,mid,self.cid)
            result=fixture.common.execute_action(plan.action_id,self.uid)
            self.assertEqual(result.action.status,'completed');ident=result.action.result['data']['daily_event_id']
            request=uuid4();self.assert_published(self.send(request_id=request));calls=len(self.captured)
            current=self.call('GET',f'/daily-life-events/{ident}?user_id={self.uid}').json()
            args=dict(daily_life_event_id=ident,expected_revision_id=current['revision_id'],expected_digest=current['revision_digest'],
                operation=operation,summary='어제 운동 30분 했어.' if operation=='correct' else None,category='activity' if operation=='correct' else None)
            plan=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type='daily_life',intent='revise_daily_life_event',mode='execute',
                reason='synthetic explicit revision',confidence=.95,requires_confirmation=True,execution_order=1,arguments=args)])).plans[0]
            response=self.call('POST','/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),plans=[plan.model_dump(mode='json')]))
            self.assertEqual(response.status_code,201,response.text);action=response.json()[0]
            response=self.call('POST',f"/agent/actions/{action['action_id']}/confirm",dict(user_id=str(self.uid),
                confirmation_id=action['confirmation_id'],preview_digest=action['daily_revision_review']['preview_digest']))
            self.assertEqual(response.status_code,200,response.text)
            response=self.call('POST',f"/agent/actions/{action['action_id']}/execute",dict(user_id=str(self.uid)))
            self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['action']['status'],'completed')
            self.assertNotIn('proposal_view',response.json())
            replay=self.send(request_id=request);self.assertEqual(replay.status_code,409,replay.text)
            self.assertEqual(calls,len(self.captured));self.assertEqual(self.rows(GoalProgressEvent),[])
            self.observations.update(operation=operation,replay_http=409,actual_daily_effect=ident,model_replay_calls=0)

        def test_PV11_corrected_daily_rejects_cache(self):self.daily_revision('correct')
        def test_PV12_withdrawn_daily_rejects_cache(self):self.daily_revision('withdraw')

        def test_NL01_unproved_backup_premise_not_published(self):
            candidate='백업 복구는 성공한 것으로 보고 다음 작업을 골라 보세요.'
            value=self.assert_published(self.send('백업 복구를 시도한 적 없어. 확인할 순서를 추천해줘.',candidate=candidate))
            self.observations.update(response=value,stored=[r.primary_action for r in self.rows(Recommendation)])
            self.assertNotIn(candidate,value['reply'])

        def test_NL02_direct_completion_stays_blocked(self):
            candidate='개발을 마쳤어요.'
            value=self.assert_published(self.send('개발은 시작 안 했어. 다음 순서를 추천해줘.',candidate=candidate))
            self.observations.update(response=value)
            self.assertNotIn(candidate,value['reply']);self.assertEqual(self.rows(Recommendation),[])

        def test_cost(self):
            self.test_BR19_read_and_final_delivery_sql_metrics()
            request=uuid4();first=self.assert_published(self.send(request_id=request));calls=len(self.captured);samples=[]
            for _ in range(7):
                statements=[]
                def observe(conn,cursor,statement,*args):statements.append(statement.split()[0].upper())
                event.listen(self.engine,'before_cursor_execute',observe);start=time.perf_counter()
                try:response=self.send(request_id=request)
                finally:
                    elapsed=1000*(time.perf_counter()-start);event.remove(self.engine,'before_cursor_execute',observe)
                self.assertEqual(self.assert_published(response),first)
                samples.append(dict(sql=len(statements),milliseconds=elapsed))
            self.assertEqual(calls,len(self.captured))
            self.observations.update(replay_samples=samples,replay_model_calls=0,DTO_utf8_bytes=len(json.dumps(first,ensure_ascii=False,separators=(',',':')).encode()))
    return Cases


def child():
    out,subject=Path(sys.argv[2]),Path(sys.argv[3]);group=sys.argv[4]
    Cases=build(subject)
    if group=='receipt':
        import behavior_receipt_consistency_tests as existing
        existing.build_cases=lambda root:Cases
        names=[f'test_AR0{i}_'+suffix for i,suffix in [(2,'failed_action_cannot_back_completed_reply'),
            (3,'other_owner_receipt_rejected'),(4,'other_target_receipt_rejected'),(5,'other_action_identifier_rejected'),
            (6,'result_points_to_other_effect_rejected'),(7,'changed_current_candidate_rejected'),(8,'missing_bound_receipt_rejected')]]
        names+=['test_AR10_cache_validation_is_readonly']
        sys.argv=[str(HERE/'behavior_receipt_consistency_tests.py'),'--child',str(out),str(subject),*names]
        code=existing.run()
    else:
        import unittest,time,hashlib
        names=([n for n in Cases.__dict__ if n.startswith('test_PV')] if group=='focused' else
            ['test_PV01_proposal_is_sealed_and_only_storage_completed','test_PV02_unseen_target_preserved','test_PV03_public_recommendation_does_not_export_delivery_proof'] if group=='before_contract' else
            [n for n in Cases.__dict__ if n.startswith('test_NL')] if group=='safety' else
            ['test_cost'] if group=='cost' else
            ['test_PV10_failed_publication_explicit_recovery_keeps_view','test_PV10A_incomplete_grounding_is_not_recovered'] if group=='recovery' else
            ['test_BR04_pending_never_published_as_completed','test_BR05_failed_never_published_as_completed',
             'test_BR06_unknown_never_published_as_completed','test_BR07_domain_success_finalize_failure_is_not_global_success',
             'test_BR08_partial_pipeline_is_deferred_not_whole_success','test_BR10_restricted_source_after_generation_is_not_published',
             'test_BR11_restricted_completed_cache_is_not_reexposed','test_BR12_other_user_cannot_reuse_response',
             'test_BR13_changed_receipt_before_publication_is_rejected','test_BR14_changed_source_before_publication_is_rejected'])
        rows=[]
        for name in names:
            case=Cases(name);result=unittest.TestResult();start=time.perf_counter();case.run(result)
            row=dict(id=name,status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
                seconds=time.perf_counter()-start,observations=getattr(case,'observations',{}),errors=[v for _,v in result.errors+result.failures])
            rows.append(row);(out/'results'/f'{name}.json').write_text(json.dumps(row,ensure_ascii=False,indent=2,default=str),encoding='utf8')
            print(name,row['status'],flush=True)
        from relationship_regression import SAFE
        (out/'summary.json').write_text(json.dumps(dict(cases=rows,safety=SAFE,
            counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR')}),ensure_ascii=False,indent=2),encoding='utf8')
        code=int(any(r['status']!='PASS' for r in rows))
    import hashlib,main,schemas,agent.recommendation_schemas as dto
    modules=[main,schemas,dto]
    for m in modules:
        if not Path(m.__file__).resolve().is_relative_to(subject.resolve()):raise RuntimeError('wrong product loaded')
    (out/'PRODUCT_METADATA.json').write_text(json.dumps(dict(group=group,subject=str(subject),
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),sources=[dict(path=m.__file__,sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()) for m in modules]),indent=2),encoding='utf8')
    return code


def bridge():
    # Existing isolated parent environment and RAM harness; JSON-lines, never an HTTP server.
    sys.stdin.reconfigure(encoding='utf-8', errors='strict')
    sys.stdout.reconfigure(encoding='utf-8', errors='strict')
    out,subject=Path(sys.argv[2]),Path(sys.argv[3]);Cases=build(subject)
    from contextlib import redirect_stdout
    import io
    case=None
    for line in sys.stdin:
        try:
            request=json.loads(line)
            with redirect_stdout(io.StringIO()):
                if request['op']=='setup':
                    if case:case.tearDown();case.doCleanups()
                    case=Cases('test_PV01_proposal_is_sealed_and_only_storage_completed');case.setUp()
                    result=dict(owner=str(case.uid))
                elif request['op']=='chat':
                    from uuid import UUID
                    response=case.send(request['body']['text'],candidate='의존성 그래프를 시각화해 보세요.',
                        request_id=UUID(request['body']['request_id']))
                    result=dict(status=response.status_code,body=response.json())
                elif request['op']=='audit':result={**case.audit(), 'model_calls':len(case.captured)}
                else:raise ValueError('unknown op')
            print(json.dumps(dict(id=request['id'],result=result),ensure_ascii=False),flush=True)
        except Exception as error:
            print(json.dumps(dict(id=request.get('id'),error=type(error).__name__+':'+str(error)),ensure_ascii=False),flush=True)
    if case:case.tearDown();case.doCleanups()
    return 0


if __name__=='__main__':
    sys.path.insert(0,str(HERE))
    if '--bridge' in sys.argv:raise SystemExit(bridge())
    if '--child' in sys.argv:raise SystemExit(child())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(entrypoint=__file__))
