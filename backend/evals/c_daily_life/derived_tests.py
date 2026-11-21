"""Daily-derived provenance on the existing guarded RAM and memory ASGI fixture."""
from pathlib import Path
import argparse,json,os,subprocess,sys

def parent():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--subject-root');p.add_argument('--metrics',action='store_true');p.add_argument('cases',nargs='*');a=p.parse_args()
    out=Path(a.output).resolve();out.mkdir(parents=True);(out/'results').mkdir()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(out))
    subject=str(Path(a.subject_root).resolve()) if a.subject_root else str(Path(__file__).resolve().parents[3])
    with (out/'stdout.txt').open('x') as stdout,(out/'stderr.txt').open('x') as stderr:
        selected=['--metrics'] if a.metrics else a.cases
        child=subprocess.Popen([sys.executable,'-I','-B',__file__,'--child',str(out),subject,*selected],env=env,stdout=stdout,stderr=stderr)
        timeout=False
        try:code=child.wait(timeout=180)
        except subprocess.TimeoutExpired:timeout=True;child.kill();code=child.wait(timeout=10)
    (out/'process.json').write_text(json.dumps(dict(exit=code,timeout=timeout,child_exited=child.poll() is not None,retries=0)),'ascii')
    print(json.dumps(dict(output=str(out),exit=code,timeout=timeout)));return code or int(timeout)

def run():
    out=Path(sys.argv[2]);subject=Path(sys.argv[3]);requested=sys.argv[4:];sys.argv=[__file__,'daily-derived']
    sys.path.insert(0,str(subject/'backend/evals/c_goal_daily'))
    import c_regression as fixture
    sys.path.insert(0,str(subject/'backend/evals/c_daily_life'))
    from sensitive_consent_tests import MemoryLoop
    import asyncio,httpx,unittest,time
    from unittest.mock import patch
    from fastapi import FastAPI
    from sqlalchemy import event,select
    from database import get_db,Base
    from models import AgentAction,DailyLifeEvent,DailyLifeEventRevision,Message,Conversation,User
    from agent import daily_revision_executor as writer
    from agent import recommendation_context as reader
    from agent.action_router import router
    from agent.daily_life_event_router import router as reads
    from agent.recommendation_router import router as recommendation_reads
    from agent.tool_gateway import create_tool_plan
    from agent.tool_schemas import GatewayAction,ToolPlanRequest
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from datetime import datetime,timezone
    from uuid import UUID,uuid4
    from types import SimpleNamespace
    from copy import deepcopy
    from memory_use_policy_service import usage_scope,authority_sidecar,validate_sidecar,MemoryUseDenied,SIDECAR_KEY
    import chat_persistence_service as chat
    import chat_agent_integration_service as integration
    from agent import suggest_recommendation_executor as suggestion
    from models import Recommendation,ChatRequestRecord,Memory,MemoryEvidence
    class Cases(fixture.Cases):
        def setUp(self):
            super().setUp();Base.metadata.create_all(self.engine)
            self.app=FastAPI();self.app.include_router(router);self.app.include_router(reads);self.app.include_router(recommendation_reads);self.principal=AuthPrincipal(self.uid)
            self.app.dependency_overrides[require_core_principal]=lambda:self.principal
            def db():
                with self.factory() as s:yield s
            self.app.dependency_overrides[get_db]=db
            for module in (writer,reader,chat,integration,suggestion):self.stack.enter_context(patch.object(module,'SessionLocal',self.factory))
            def fk(connection,record,proxy):self.assertEqual(connection.execute('PRAGMA foreign_keys').fetchone()[0],1)
            event.listen(self.engine,'checkout',fk);self.addCleanup(lambda:event.remove(self.engine,'checkout',fk))
        def call(self,method,path,body=None):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as c:
                    return await c.request(method,path,json=body) if body is not None else await c.request(method,path)
            return asyncio.run(invoke(),loop_factory=MemoryLoop)
        def record(self):
            p=self.c_plan('D',args=dict(summary='어제 운동 2시간 했어.',category='activity'));mid=self.message('어제 운동 2시간 했어.')
            self.save_state(p,mid,self.cid);result=fixture.common.execute_action(p.action_id,self.uid)
            self.assertEqual(result.action.status,'completed');return UUID(result.action.result['data']['daily_event_id']),mid
        def revise(self,ident,operation='correct',summary='어제 운동 30분 했어.'):
            current=self.call('GET',f'/daily-life-events/{ident}?user_id={self.uid}');self.assertEqual(current.status_code,200,current.text);v=current.json()
            args=dict(daily_life_event_id=str(ident),expected_revision_id=v['revision_id'],expected_digest=v['revision_digest'],
                operation=operation,summary=summary if operation=='correct' else None,category='activity' if operation=='correct' else None)
            p=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type='daily_life',intent='revise_daily_life_event',mode='execute',
                reason='synthetic explicit correction',confidence=.95,requires_confirmation=True,execution_order=1,arguments=args)])).plans[0]
            a=self.call('POST','/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),plans=[p.model_dump(mode='json')]))
            self.assertEqual(a.status_code,201,a.text);a=a.json()[0]
            confirmed=self.call('POST',f"/agent/actions/{a['action_id']}/confirm",dict(user_id=str(self.uid),confirmation_id=a['confirmation_id'],preview_digest=a['daily_revision_review']['preview_digest']))
            self.assertEqual(confirmed.status_code,200,confirmed.text)
            result=self.call('POST',f"/agent/actions/{a['action_id']}/execute",dict(user_id=str(self.uid)))
            self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()['action']['status'],'completed',result.text)
            return a
        def context(self):return reader.load_recommendation_context(self.uid,datetime.now(timezone.utc),'운동 추천해줘')
        def restrict(self,mid,policy='PERSONALIZATION_RESTRICTED'):
            from memory_use_policy_service import bind_provenance,update_policy,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            self.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                m=Memory(user_id=self.uid,content=db.get(Message,mid).content,kind='fact',metadata_={});db.add(m);db.flush()
                db.add(MemoryEvidence(memory_id=m.id,message_id=mid));db.flush();bind_provenance(db,m);db.commit()
                update_policy(db,self.principal,m.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=m.use_policy_revision,
                    content_version=content_hash(m.content),action='RESTRICT',policy=policy))
        def count(self,model):
            with self.factory() as db:return len(list(db.scalars(select(model))))
        def stamp_request(self,mid):
            # SQLite CURRENT_TIMESTAMP is second precision; the existing revision
            # fixture's now() UDF is microsecond precision. Preserve the PG time guard.
            with self.factory() as db:db.get(Message,mid).created_at=datetime.now(timezone.utc);db.commit()
        def recommend(self,*,during_generation=None):
            mid=self.message('운동 추천해줘');self.stamp_request(mid);request=uuid4();seen=[]
            arguments=dict(primary_action='자기 보고된 운동량에 맞춰 쉬기',rationale='확인한 현재 기록을 참고한 합성 추천',confidence=.95,recommendation_kind='direct')
            def model(text,memories,**kw):
                context=kw.get('recommendation_context')
                if context is not None:
                    seen.append(context.model_dump(mode='json'))
                    if during_generation:during_generation()
                action=GatewayAction(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='synthetic candidate',confidence=.95,
                    requires_confirmation=False,execution_order=1,arguments=arguments)
                return SimpleNamespace(actions=[action])
            with usage_scope(self.uid,'RECOMMENDATION',self.factory),patch.object(integration,'orchestrate_with_openai',side_effect=model):
                routing,text=integration.prepare_chat_recommendation(mid,request,relevant_memories=[])
            return mid,request,seen,text
        def recommendation_row(self):
            with self.factory() as db:return db.scalar(select(Recommendation).order_by(Recommendation.created_at.desc(),Recommendation.id.desc()))
        def chat_result(self):
            request=uuid4();start=chat.begin_chat_request('나의 운동 기록을 분석해줘',request,authenticated_user_id=self.uid)
            self.stamp_request(start.context.user_message_id)
            with usage_scope(self.uid,'SELF_ANALYSIS',self.factory):
                with self.factory() as db:as_of=db.get(Message,start.context.user_message_id).created_at
                values,_=reader.load_daily_context(self.uid,as_of,'나의 운동 기록을 분석해줘','SELF_ANALYSIS')
                response=dict(reply='현재 자기 보고: '+json.dumps(values,ensure_ascii=False))
                self.assertTrue(chat.complete_chat_request(start.context,response['reply'],'synthetic',response,reject_unsafe_response=True))
            return request,start.context,response
        def test_latest_correction_is_supplied_not_old_original(self):
            ident,_=self.record();self.revise(ident)
            context=self.context();self.assertEqual([v['summary'] for v in context.daily_life],['어제 운동 30분 했어.'])
            self.assertNotIn('2시간',json.dumps(context.model_dump(mode='json'),ensure_ascii=False))
        def test_frozen_pre_correction_proof_rejected_and_fresh_proof_accepted(self):
            from agent.daily_derived_binding import validate
            ident,_=self.record();old=self.context().daily_revision_binding;self.assertEqual(old['records'][0]['sequence'],0)
            self.revise(ident);current=self.context().daily_revision_binding
            with self.factory() as db:
                with self.assertRaises(MemoryUseDenied):validate(db,self.uid,old)
                validate(db,self.uid,current)
            self.assertEqual(current['records'][0]['sequence'],1);self.assertIsNotNone(current['records'][0]['revision_id'])
        def test_withdrawal_excludes_record_and_never_restores_old_proof(self):
            from agent.daily_derived_binding import validate
            ident,_=self.record();self.revise(ident);prior=self.context().daily_revision_binding
            self.revise(ident,'withdraw');current=self.context();self.assertEqual(current.daily_life,[])
            with self.factory() as db:
                with self.assertRaises(MemoryUseDenied):validate(db,self.uid,prior)
                validate(db,self.uid,current.daily_revision_binding)
            self.assertEqual(self.count(DailyLifeEventRevision),2)
        def test_actual_recommendation_writer_and_owner_api_accept_latest(self):
            ident,_=self.record();self.revise(ident)
            _,_,seen,text=self.recommend();self.assertIsNotNone(text);self.assertEqual(seen[0]['daily_life'][0]['summary'],'어제 운동 30분 했어.')
            row=self.recommendation_row();self.assertIsNotNone(row)
            response=self.call('GET',f'/recommendations/{row.id}?user_id={self.uid}');self.assertEqual(response.status_code,200,response.text)
            self.assertNotIn(SIDECAR_KEY,response.json()['metadata'])
            self.assertNotIn('daily_revision_binding',seen[0]);self.assertEqual(self.count(Recommendation),1)
        def test_old_recommendation_and_action_cache_denied_new_result_allowed(self):
            ident,_=self.record();self.recommend();old=self.recommendation_row()
            with self.factory() as db:action=db.get(AgentAction,old.agent_action_id).action_id
            self.assertFalse(fixture.common.execute_action(action,self.uid).executor_called)
            self.revise(ident)
            self.assertEqual(self.call('GET',f'/recommendations/{old.id}?user_id={self.uid}').status_code,404)
            with self.assertRaises(fixture.common.ExecutorConflictError):fixture.common.execute_action(action,self.uid)
            mid,_,_,text=self.recommend();self.assertIsNotNone(text);self.assertEqual(self.count(Recommendation),2)
            # Equal SQLite creation seconds are ordered by UUID, not generation order.
            with self.factory() as db:latest=db.scalar(select(Recommendation).where(Recommendation.message_id==mid))
            self.assertNotEqual(latest.id,old.id)
            visible=self.call('GET',f'/users/{self.uid}/recommendations').json()
            self.assertEqual([r['id'] for r in visible],[str(latest.id)])
        def test_bound_chat_cache_and_duplicate_request_reuse_latest(self):
            ident,_=self.record();self.revise(ident);request,context,response=self.chat_result()
            repeat=chat.begin_chat_request('나의 운동 기록을 분석해줘',request,authenticated_user_id=self.uid)
            self.assertEqual(repeat.cached_response,response);self.assertIn('30분',repeat.cached_response['reply'])
            self.assertNotIn('2시간',repeat.cached_response['reply']);self.assertEqual(self.count(ChatRequestRecord),1)
            self.assertEqual(self.count(DailyLifeEventRevision),1)
        def test_withdrawal_rejects_bound_chat_and_sealed_recovery_read(self):
            from agent.recommendation_service import verify_completed_sealed_chat
            ident,_=self.record();self.revise(ident);request,context,response=self.chat_result()
            self.revise(ident,'withdraw')
            with self.assertRaises(chat.RequestIdConflictError):chat.begin_chat_request('나의 운동 기록을 분석해줘',request,authenticated_user_id=self.uid)
            with self.factory() as db:
                record=db.get(ChatRequestRecord,request);assistant=db.get(Message,record.assistant_message_id)
                with self.assertRaises(MemoryUseDenied):verify_completed_sealed_chat(db,context,assistant,response)
            self.assertEqual(self.count(DailyLifeEventRevision),2)
        def test_late_generation_cannot_stamp_current_revision_onto_old_recommendation(self):
            ident,_=self.record()
            _,_,_,text=self.recommend(during_generation=lambda:self.revise(ident))
            self.assertIsNone(text);self.assertEqual(self.count(Recommendation),0)
        def test_policy_revocation_invalidates_bound_results(self):
            from agent.daily_derived_binding import validate
            ident,mid=self.record();self.revise(ident);binding=self.context().daily_revision_binding
            self.restrict(mid)
            with self.factory() as db:
                with self.assertRaises(MemoryUseDenied):validate(db,self.uid,binding)
            self.assertEqual(self.context().daily_life,[])
        def test_deleted_source_invalidates_proof_without_restoring_original(self):
            from agent.daily_derived_binding import validate
            ident,_=self.record();self.revise(ident);binding=self.context().daily_revision_binding
            with self.factory() as db:db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc);db.commit()
            with self.factory() as db:
                with self.assertRaises(MemoryUseDenied):validate(db,self.uid,binding)
            self.assertEqual(self.context().daily_life,[])
        def test_recommendation_only_restriction_keeps_self_analysis_distinct(self):
            ident,mid=self.record();self.revise(ident);self.restrict(mid,'RECOMMENDATION_RESTRICTED')
            self.assertEqual(self.context().daily_life,[])
            values,_=reader.load_daily_context(self.uid,datetime.now(timezone.utc),'운동 기록 분석','SELF_ANALYSIS')
            self.assertEqual([v['summary'] for v in values],['어제 운동 30분 했어.'])
        def test_bound_results_are_owner_only(self):
            from agent.daily_derived_binding import validate
            ident,_=self.record();self.revise(ident);binding=self.context().daily_revision_binding;self.recommend();row=self.recommendation_row()
            with self.factory() as db:
                with self.assertRaises(MemoryUseDenied):validate(db,self.oid,binding)
            self.principal=AuthPrincipal(self.oid)
            self.assertEqual(self.call('GET',f'/recommendations/{row.id}?user_id={self.uid}').status_code,403)
        def test_unbound_legacy_results_are_not_automatically_repaired(self):
            ident,_=self.record();self.recommend();row=self.recommendation_row()
            with self.factory() as db:
                item=db.get(Recommendation,row.id);item.metadata_={k:v for k,v in item.metadata_.items() if k!=SIDECAR_KEY};db.commit()
            self.revise(ident)
            self.assertEqual(self.call('GET',f'/recommendations/{row.id}?user_id={self.uid}').status_code,404)
            with self.factory() as db:self.assertNotIn(SIDECAR_KEY,db.get(Recommendation,row.id).metadata_)
        def test_suspect_binding_and_changed_payload_are_not_valid_results(self):
            from agent.daily_derived_binding import validate
            ident,_=self.record();self.revise(ident);binding=self.context().daily_revision_binding
            for mutate in (lambda b:b.update(schema='unknown'),lambda b:b.update(revision_count=True),
                    lambda b:b['records'][0].update(sequence=True),lambda b:b['records'][0].update(revision_id=str(uuid4())),
                    lambda b:b['records'][0].update(view_sha256='0'*64)):
                bad=deepcopy(binding);mutate(bad)
                with self.factory() as db:
                    with self.assertRaises(MemoryUseDenied):validate(db,self.uid,bad)
            self.recommend();row=self.recommendation_row()
            with self.factory() as db:db.get(Recommendation,row.id).primary_action='Altered result';db.commit()
            self.assertEqual(self.call('GET',f'/recommendations/{row.id}?user_id={self.uid}').status_code,404)
            with self.factory() as db:
                action=db.get(AgentAction,row.agent_action_id);aid=action.action_id
                action.metadata_={**action.metadata_,SIDECAR_KEY:7};db.commit()
            with self.assertRaises(MemoryUseDenied):fixture.common.execute_action(aid,self.uid)
            with self.factory() as db:self.assertEqual(db.get(AgentAction,row.agent_action_id).status,'completed')
            self.assertEqual(self.count(Recommendation),1)
        def test_old_history_removed_latest_projection_keeps_reported_basis(self):
            from memory_use_policy_service import filter_history
            ident,mid=self.record();request,ctx,response=self.chat_result();self.revise(ident)
            with self.factory() as db:
                record=db.get(ChatRequestRecord,request);assistant=db.get(Message,record.assistant_message_id)
                old=[dict(id=str(mid),role='user',content='어제 운동 2시간 했어.'),
                    dict(id=str(assistant.id),role='assistant',content=assistant.content)]
                self.assertEqual(filter_history(db,self.uid,old,'SELF_ANALYSIS'),[])
            values,_=reader.load_daily_context(self.uid,datetime.now(timezone.utc),'운동 기록 분석','SELF_ANALYSIS')
            self.assertEqual(values[0]['summary'],'어제 운동 30분 했어.');self.assertFalse(values[0]['independently_verified'])
        def test_legacy_memory_only_assistant_history_is_not_daily_provenance(self):
            from memory_use_policy_service import filter_history
            ident,_=self.record();request,_,_=self.chat_result()
            with self.factory() as db:
                record=db.get(ChatRequestRecord,request);assistant=db.get(Message,record.assistant_message_id)
                authority=deepcopy(assistant.metadata_[SIDECAR_KEY]);authority.pop('daily')
                authority.update(grants=[],sources=[],legacy_history_sha=None)
                assistant.metadata_={**assistant.metadata_,SIDECAR_KEY:authority};db.commit()
                old=[dict(id=str(assistant.id),role='assistant',content=assistant.content)]
                self.assertEqual(len(filter_history(db,self.uid,old,'SELF_ANALYSIS')),1)
            self.revise(ident)
            with self.factory() as db:self.assertEqual(filter_history(db,self.uid,old,'SELF_ANALYSIS'),[])
            fresh,_,_=self.chat_result()
            with self.factory() as db:
                record=db.get(ChatRequestRecord,fresh);assistant=db.get(Message,record.assistant_message_id)
                current=[dict(id=str(assistant.id),role='assistant',content=assistant.content)]
                self.assertEqual(filter_history(db,self.uid,current,'SELF_ANALYSIS'),current)
        def main_chat(self,*,recommendation=False):
            import main
            from lv4_shadow_service import schedule_shadow
            from fastapi import BackgroundTasks
            from private_model_access import require_private_model_access
            ident,mid=self.record();self.revise(ident);captured=[]
            view=dict(primary_axis={'like':'Mid','dislike':'Low'},emotion_axis={axis:'Low' for axis in 'FADJCGTR'},state_summary='합성 상태')
            analysis=dict(input='합성 입력',user_view=view,admin_view=dict(primary_axis={'like':.4,'dislike':.1},emotion_axis={axis:.1 for axis in 'FADJCGTR'}),source='rule_based')
            def respond(**kw):
                require_private_model_access();captured.append(kw)
                return '합성 답변: 현재 기록을 참고합니다.'
            def candidate(text,memories,**kwargs):
                action=GatewayAction(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='synthetic latest candidate',
                    confidence=.95,requires_confirmation=False,execution_order=1,arguments=dict(primary_action='현재 자기 보고 운동량에 맞춰 쉬기',
                    rationale='최신 기록을 참고한 합성 판단',confidence=.95,recommendation_kind='direct'))
                return SimpleNamespace(actions=[action])
            prepare=(patch.object(main,'prepare_chat_recommendation',wraps=integration.prepare_chat_recommendation) if recommendation
                else patch.object(main,'prepare_chat_recommendation',return_value=(None,None)))
            with patch.object(main,'retrieve_relevant_memories_safe',return_value=[]),patch.object(main,'analyze_text',return_value=(analysis,'rule_based')),\
                    patch.object(main,'generate_chat_reply_with_openai',side_effect=respond),prepare,\
                    patch.object(integration,'orchestrate_with_openai',side_effect=candidate):
                # The RAM fixture's request timestamp uses SQL second precision.
                original_begin=main.begin_chat_request
                def begin(*args,**kwargs):
                    value=original_begin(*args,**kwargs)
                    if value.context and value.cached_response is None:self.stamp_request(value.context.user_message_id)
                    return value
                # The inherited Schedule-only fixture forbids this ordinary post-chat
                # callback. Exercise its real OFF branch; queued tasks are never run.
                with patch.object(main,'begin_chat_request',side_effect=begin),patch.dict(os.environ,NOIE_LV4_SHADOW_ENABLED='0'),\
                        patch.object(main,'schedule_shadow',wraps=schedule_shadow):
                    result=main.chat(main.ChatRequest(text='운동 추천해줘' if recommendation else '나의 운동 기록을 분석해줘',request_id=uuid4(),messages=[
                        dict(id=str(mid),role='user',content='어제 운동 2시간 했어.')]),BackgroundTasks(),self.principal)
            return result,captured
        def test_real_chat_entry_transmits_current_daily_context_without_raw_old_fact(self):
            result,captured=self.main_chat()
            self.assertEqual(len(captured),1)
            payload=json.dumps(captured[0],ensure_ascii=False,default=str)
            self.assertIn('30분',payload);self.assertNotIn('2시간',payload)
            self.assertIn('독립 수행 인증 아님',payload)
            self.assertEqual(self.count(ChatRequestRecord),1)
        def test_real_recommendation_chat_delivery_retains_latest_sidecar(self):
            result,captured=self.main_chat(recommendation=True)
            self.assertEqual(self.count(Recommendation),1)
            row=self.recommendation_row();self.assertEqual(row.metadata_[SIDECAR_KEY]['daily']['records'][0]['sequence'],1)
            self.assertEqual(self.call('GET',f'/recommendations/{row.id}?user_id={self.uid}').status_code,200)
            with self.factory() as db:
                record=db.get(ChatRequestRecord,UUID(str(result['request_id'])));assistant=db.get(Message,record.assistant_message_id)
                self.assertEqual(assistant.metadata_[SIDECAR_KEY]['daily'],row.metadata_[SIDECAR_KEY]['daily'])
            self.assertEqual(chat._wait_for_existing_request(record.request_id,record.request_hash,authenticated_user_id=self.uid).cached_response,result)
        def test_late_chat_commit_is_rejected_not_overwritten_or_recomputed(self):
            ident,_=self.record();start=chat.begin_chat_request('운동 기록 분석',uuid4(),authenticated_user_id=self.uid);self.stamp_request(start.context.user_message_id)
            with usage_scope(self.uid,'SELF_ANALYSIS',self.factory):
                values,_=reader.load_daily_context(self.uid,datetime.now(timezone.utc),'운동 기록 분석','SELF_ANALYSIS')
                self.assertIn('2시간',values[0]['summary']);self.revise(ident)
                with self.assertRaises(chat.AuthenticatedOwnershipError):
                    chat.complete_chat_request(start.context,'Old result','synthetic',dict(reply='Old result'),reject_unsafe_response=True)
            with self.factory() as db:
                record=db.get(ChatRequestRecord,start.context.request_id);self.assertEqual(record.status,'failed');self.assertIsNone(record.response)
            self.assertEqual(self.count(DailyLifeEventRevision),1)
        def test_read_validation_is_dml_free_and_preserves_pending_orm_edits(self):
            from agent.recommendation_service import get_recommendation
            ident,_=self.record();self.revise(ident);self.recommend();row=self.recommendation_row();writes=[]
            def trap(conn,cursor,sql,*args):
                if sql.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):writes.append(sql);raise AssertionError('READ_DML')
            with self.factory() as db:
                pending=db.get(DailyLifeEvent,ident);pending.summary='UNSAVED'
                event.listen(self.engine,'before_cursor_execute',trap)
                try:
                    self.assertEqual(get_recommendation(db,row.id,self.uid).primary_action,row.primary_action)
                    self.assertEqual(pending.summary,'UNSAVED');self.assertIn(pending,db.dirty)
                finally:event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(writes,[]);self.observations['reader_DML']=0
        def test_explicit_finalize_retry_reuses_bound_result_without_duplicate(self):
            ident,_=self.record();self.revise(ident)
            with patch.object(fixture.common,'_finish_success',side_effect=RuntimeError('synthetic finalize failure')):
                _,_,_,text=self.recommend();self.assertIsNone(text)
            self.assertEqual(self.count(Recommendation),1);row=self.recommendation_row()
            with self.factory() as db:action=db.get(AgentAction,row.agent_action_id).action_id
            result=fixture.common.execute_action(action,self.uid);self.assertEqual(result.action.status,'completed')
            self.assertFalse(fixture.common.execute_action(action,self.uid).executor_called);self.assertEqual(self.count(Recommendation),1)
        def test_request_snapshot_reused_but_pre_send_revalidation_is_fresh(self):
            from agent import daily_derived_binding as binding
            from private_model_access import require_private_model_access
            ident,_=self.record();self.revise(ident);as_of=datetime.now(timezone.utc)
            with usage_scope(self.uid,'RECOMMENDATION',self.factory),patch.object(binding,'_project',wraps=binding._project) as project:
                reader.load_daily_context(self.uid,as_of,'운동 추천해줘','RECOMMENDATION')
                first=project.call_count;self.assertEqual(first,1)
                self.context()  # Different as_of is not the same captured input.
                second=project.call_count
                reader.load_recommendation_context(self.uid,as_of,'운동 추천해줘')
                self.assertEqual(project.call_count,second)
                require_private_model_access();self.assertGreater(project.call_count,second)
        def test_derivation_after_correction_does_not_change_approved_goal_progress(self):
            sys.path.insert(0,str(subject/'backend/evals/c_goal_progress'))
            import progress_tests as goals
            from models import GoalDailyLink,DreamGoal,Schedule
            from models.goal_progress_spec import GoalProgressSpec
            from models.goal_progress_event import GoalProgressEvent
            from contextlib import ExitStack
            f=goals.Cases('runTest');f.setUp()
            try:
                f.configure();f.apply();self.assertEqual(f.view()['reported_total'],'20.000')
                def snapshot():
                    with f.factory() as db:return {m.__tablename__:[dict(r) for r in db.execute(m.__table__.select()).mappings()]
                        for m in (GoalDailyLink,DreamGoal,Schedule,GoalProgressSpec,GoalProgressEvent)}
                before=snapshot();adapter=Cases('runTest');adapter.__dict__.update(f.__dict__)
                adapter.app=FastAPI();adapter.app.include_router(router);adapter.app.include_router(reads)
                adapter.app.dependency_overrides[require_core_principal]=lambda:f.principal
                def db():
                    with f.factory() as s:yield s
                adapter.app.dependency_overrides[get_db]=db
                with ExitStack() as stack:
                    for module in (writer,reader,chat,integration,suggestion):stack.enter_context(patch.object(module,'SessionLocal',f.factory))
                    adapter.revise(f.did);adapter.recommend();adapter.chat_result()
                self.assertEqual(snapshot(),before);self.assertTrue(f.view()['needs_review'])
                self.observations.update(goal_ledger_unchanged=True,stored_approved_quantity='20.000',automatic_progress_changes=0)
            finally:f.tearDown();f.doCleanups()
        def test_missing_new_provenance_cannot_downgrade_to_legacy(self):
            self.record();self.recommend();row=self.recommendation_row()
            with self.factory() as db:
                item=db.get(Recommendation,row.id);item.metadata_={k:v for k,v in item.metadata_.items() if k!=SIDECAR_KEY};db.commit()
            self.assertEqual(self.call('GET',f'/recommendations/{row.id}?user_id={self.uid}').status_code,404)
            request,_,_=self.chat_result()
            from chat_recovery_service import recover_chat_request,RecoveryRejected
            with patch.dict(os.environ,NOIE_CHAT_RECOVERY_ENABLED='1'):
                self.assertIn('reply',recover_chat_request(self.principal,request))
            with self.factory() as db:
                record=db.get(ChatRequestRecord,request);assistant=db.get(Message,record.assistant_message_id)
                assistant.metadata_={k:v for k,v in assistant.metadata_.items() if k!=SIDECAR_KEY};db.commit()
            with self.assertRaises(chat.RequestIdConflictError):chat.begin_chat_request('나의 운동 기록을 분석해줘',request,authenticated_user_id=self.uid)
            with patch.dict(os.environ,NOIE_CHAT_RECOVERY_ENABLED='1'):
                with self.assertRaises(RecoveryRejected):recover_chat_request(self.principal,request)
    if requested==['--metrics']:
        case=Cases('runTest');case.setUp();metrics={}
        def sample(name,fn):
            sql=[]
            def observe(conn,cursor,statement,*args):sql.append(statement.lstrip().split()[0].upper())
            event.listen(case.engine,'before_cursor_execute',observe);start=time.perf_counter()
            try:return fn()
            finally:
                metrics[name]=dict(SQL=len(sql),DML=sum(s in ('INSERT','UPDATE','DELETE') for s in sql),milliseconds=round((time.perf_counter()-start)*1000,3))
                event.remove(case.engine,'before_cursor_execute',observe)
        try:
            ident,_=case.record()
            context=sample('normal_daily_recommendation_context',case.context);metrics['normal_daily_recommendation_context']['rows']=len(context.daily_life)
            start=chat.begin_chat_request('합성 일반 대화',uuid4(),authenticated_user_id=case.uid)
            scope=usage_scope(case.uid,'SELF_ANALYSIS',case.factory)
            sample('daily_use_scope_capture',scope.__enter__)
            try:
                case.assertTrue(sample('ordinary_chat_complete',lambda:chat.complete_chat_request(start.context,'No Daily used','synthetic',dict(reply='No Daily used'),reject_unsafe_response=True)))
            finally:scope.__exit__(None,None,None)
            sample('ordinary_chat_duplicate',lambda:chat.begin_chat_request('합성 일반 대화',start.context.request_id,authenticated_user_id=case.uid))
            case.revise(ident)
            context=sample('corrected_daily_recommendation_context',case.context);metrics['corrected_daily_recommendation_context']['rows']=len(context.daily_life)
            if hasattr(reader,'load_daily_context'):
                request,_,_=case.chat_result()
                sample('current_bound_chat_duplicate',lambda:chat.begin_chat_request('나의 운동 기록을 분석해줘',request,authenticated_user_id=case.uid))
            else:metrics['current_bound_chat_duplicate']=dict(status='NOT_RUN',reason='baseline has no latest Daily context interface')
            data=dict(scope='SAME_SYNTHETIC_FIXTURE_COST_NOT_LOAD_BENCHMARK',metrics=metrics,safety=fixture.prior.SAFE)
            (out/'results/metrics.json').write_text(json.dumps(data,indent=2),'ascii');print(json.dumps(metrics));return 0
        finally:case.tearDown();case.doCleanups()
    names=requested or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    tests={n:Cases(n) for n in names};result=unittest.TestResult();unittest.TestSuite(tests.values()).run(result)
    failures={t.id() for t,_ in result.failures};errors={t.id() for t,_ in result.errors}
    rows=[dict(case_id=n,status='FAIL' if t.id() in failures else 'ERROR' if t.id() in errors else 'PASS',observations=getattr(t,'observations',{})) for n,t in tests.items()]
    data=dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')},
        failures=[dict(case=t.id(),trace=trace) for t,trace in result.failures+result.errors],safety=fixture.prior.SAFE,scope='DAILY_DERIVED_RAM_ASGI_NOT_MODEL_HTTP_NATIVE')
    (out/'results/result.json').write_text(json.dumps(data,indent=2),'ascii');print(json.dumps(data['counts']));return 0 if result.wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(run() if '--child' in sys.argv else parent())
