"""Daily sensitive-event consent through real Action routes, guarded RAM only."""
from pathlib import Path
import argparse,json,os,subprocess,sys
import asyncio,selectors,time

# Reuse the existing card_api_tests memory-only ASGI loop; keep the network Guard intact.
class MemorySelector(selectors.BaseSelector):
    def register(self,*args,**kwargs):raise AssertionError('ASGI_DESCRIPTOR_FORBIDDEN')
    def unregister(self,*args,**kwargs):raise AssertionError('ASGI_DESCRIPTOR_FORBIDDEN')
    def get_map(self):return {}
    def select(self,timeout=None):
        time.sleep(min(.001,timeout) if timeout is not None else .001);return []
class MemoryLoop(asyncio.SelectorEventLoop):
    def __init__(self):super().__init__(MemorySelector())
    def _make_self_pipe(self):pass
    def _close_self_pipe(self):pass
    def _write_to_self(self):pass

def parent():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('cases',nargs='*');args=p.parse_args()
    root=Path(args.output).resolve();root.mkdir(parents=True);(root/'results').mkdir()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(root))
    with (root/'stdout.txt').open('x') as out,(root/'stderr.txt').open('x') as err:
        child=subprocess.Popen([sys.executable,'-I','-B',__file__,'--child',str(root),*args.cases],env=env,stdout=out,stderr=err)
        timeout=False
        try:code=child.wait(timeout=180)
        except subprocess.TimeoutExpired:timeout=True;child.kill();code=child.wait(timeout=10)
    (root/'process.json').write_text(json.dumps(dict(exit=code,timeout=timeout,child_exited=child.poll() is not None,retries=0)),'ascii')
    print(json.dumps(dict(output=str(root),exit=code,timeout=timeout)));return code or int(timeout)

def run():
    root=Path(sys.argv[2]);requested=sys.argv[3:];sys.argv=[__file__,'sensitive-consent']
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'c_goal_daily'))
    import c_regression as fixture
    import asyncio,unittest,httpx
    from fastapi import FastAPI
    from sqlalchemy import select,event
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from database import get_db
    from agent.action_router import router
    from agent.daily_life_event_router import router as read_router
    from models import AgentAction,DailyLifeEvent,Message,Conversation,Memory,MemoryEvidence
    from datetime import datetime,timedelta,timezone
    from uuid import UUID,uuid4
    from unittest.mock import patch
    class Cases(fixture.Cases):
        def setUp(self):
            super().setUp();self.app=FastAPI();self.app.include_router(router);self.app.include_router(read_router)
            self.principal=AuthPrincipal(self.uid)
            self.app.dependency_overrides[require_core_principal]=lambda:self.principal
            def db():
                with self.factory() as s:yield s
            self.app.dependency_overrides[get_db]=db
        def call(self,method,path,body=None):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as c:
                    return await c.request(method,path,json=body) if body is not None else await c.request(method,path)
            return asyncio.run(invoke(),loop_factory=MemoryLoop)
        def candidate(self,text='오늘 친구랑 싸웠어.',summary='친구와 다툰 최근 사건',*,message_id=None):
            p=self.c_plan('D',args=dict(summary=summary,category=None));mid=self.message(text) if message_id is None else message_id
            r=self.call('POST','/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),message_id=str(mid),plans=[p.model_dump(mode='json')]))
            self.assertEqual(r.status_code,201,r.text);return r.json()[0],mid
        def rows(self):
            with self.factory() as db:return list(db.scalars(select(DailyLifeEvent)).all())
        def approve(self,a):
            return self.call('POST',f"/agent/actions/{a['action_id']}/confirm",dict(user_id=str(self.uid),confirmation_id=a['confirmation_id'],preview_digest=a['daily_confirmation']['preview_digest']))
        def execute(self,a):
            return self.call('POST',f"/agent/actions/{a['action_id']}/execute",dict(user_id=str(self.uid)))
        def action(self,db,a):return db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(a['action_id'])))
        def restrict(self,mid):
            from memory_use_policy_service import bind_provenance,update_policy,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            self.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                m=Memory(user_id=self.uid,content=db.get(Message,mid).content,kind='fact',metadata_={});db.add(m);db.flush()
                db.add(MemoryEvidence(memory_id=m.id,message_id=mid));db.flush();bind_provenance(db,m);db.commit()
                update_policy(db,AuthPrincipal(self.uid),m.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=m.use_policy_revision,content_version=content_hash(m.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        def test_confirmed_sensitive_storage_and_receipt(self):
            a,_=self.candidate();self.assertEqual(a['status'],'pending_confirmation')
            self.assertEqual(a['daily_confirmation']['prompt'],'최근 사건을 저장할까요?');self.assertEqual(self.rows(),[])
            self.assertEqual(self.execute(a).status_code,409);self.assertEqual(self.rows(),[])
            self.assertEqual(self.approve(a).status_code,200)
            done=self.execute(a);self.assertEqual(done.status_code,200,done.text)
            self.assertEqual(done.json()['action']['status'],'completed');self.assertEqual(len(self.rows()),1)
            again=self.execute(a);self.assertEqual(again.status_code,200);self.assertFalse(again.json()['executor_called'])
            self.assertEqual(len(self.rows()),1)
        def test_server_review_does_not_persist_source_copy(self):
            a,mid=self.candidate();self.assertEqual(a['daily_confirmation']['source_text'],'오늘 친구랑 싸웠어.')
            with self.factory() as db:
                meta=self.action(db,a).metadata_
                self.assertEqual(set(meta),{'gateway_implemented','policy_messages','daily_registration_source_v1'})
                self.assertNotIn(db.get(Message,mid).content,json.dumps(meta,ensure_ascii=False))
        def test_modified_arguments_invalidate_displayed_review(self):
            a,_=self.candidate()
            with self.factory() as db:self.action(db,a).arguments={'summary':'A different event','category':None};db.commit()
            self.assertEqual(self.approve(a).status_code,409);self.assertEqual(self.execute(a).status_code,409)
            self.assertEqual(self.rows(),[])
        def test_sensitive_requery_is_owner_only_and_has_no_dml(self):
            a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            done=self.execute(a).json();ident=done['action']['result']['data']['daily_event_id'];dml=[]
            def trap(conn,cursor,sql,*args):
                if sql.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):dml.append(sql);raise AssertionError('READ_DML')
            event.listen(self.engine,'before_cursor_execute',trap)
            try:
                result=self.call('GET',f'/daily-life-events/{ident}?user_id={self.uid}')
                self.assertEqual(result.status_code,200);self.assertEqual(result.json()['summary'],a['arguments']['summary'])
                self.principal=AuthPrincipal(self.oid)
                self.assertEqual(self.call('GET',f'/daily-life-events/{ident}?user_id={self.uid}').status_code,403)
            finally:event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(dml,[])
        def test_completed_sensitive_receipt_survives_review_expiry(self):
            a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            with self.factory() as db:self.action(db,a).created_at=datetime.now(timezone.utc)-timedelta(minutes=16);db.commit()
            self.assertFalse(self.execute(a).json()['executor_called']);self.assertEqual(len(self.rows()),1)
        def test_decline_and_absence_never_save(self):
            a,_=self.candidate();self.assertEqual(self.rows(),[])
            rejected=self.call('POST',f"/agent/actions/{a['action_id']}/reject",dict(user_id=str(self.uid),confirmation_id=a['confirmation_id']))
            self.assertEqual(rejected.status_code,200);self.assertEqual(rejected.json()['status'],'rejected')
            self.assertEqual(self.execute(a).status_code,409);self.assertEqual(self.approve(a).status_code,409)
            self.assertEqual(self.rows(),[])
        def test_rejecting_completed_action_is_not_daily_withdrawal(self):
            a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            before=[(str(row.id),row.summary,row.category) for row in self.rows()]
            response=self.call('POST',f"/agent/actions/{a['action_id']}/reject",dict(user_id=str(self.uid),confirmation_id=a['confirmation_id']))
            self.assertEqual(response.status_code,409)
            self.assertEqual([(str(row.id),row.summary,row.category) for row in self.rows()],before)
            self.assertFalse(self.execute(a).json()['executor_called'])
            self.assertEqual(len(self.rows()),1)
        def test_changed_source_before_approval_requires_review(self):
            a,mid=self.candidate()
            with self.factory() as db:db.get(Message,mid).content='오늘 독서했어.';db.commit()
            self.assertEqual(self.approve(a).status_code,409);self.assertEqual(self.rows(),[])
            with self.factory() as db:self.assertEqual(self.action(db,a).status,'pending_confirmation')
        def test_self_sensitive_class_requires_and_accepts_exact_consent(self):
            a,_=self.candidate('나는 당뇨 진단을 받았어.','내가 보고한 진단 사건')
            self.assertEqual(a['status'],'pending_confirmation');self.assertEqual(self.execute(a).status_code,409)
            self.assertEqual(self.rows(),[]);self.assertEqual(self.approve(a).status_code,200)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed');self.assertEqual(len(self.rows()),1)
        def test_third_party_sensitive_information_stays_denied(self):
            a,_=self.candidate('친구가 당뇨 진단을 받았어. 오늘 싸웠어.')
            self.assertEqual(self.approve(a).status_code,409);self.assertEqual(self.rows(),[])
        def test_changed_source_after_approval_cannot_write(self):
            a,mid=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            with self.factory() as db:db.get(Message,mid).content='오늘 친구랑 다퉜어.';db.commit()
            r=self.execute(a);self.assertEqual(r.status_code,200);self.assertEqual(r.json()['action']['status'],'failed')
            self.assertEqual(self.rows(),[])
        def test_cross_owner_and_no_principal_cannot_approve(self):
            a,_=self.candidate();self.principal=AuthPrincipal(self.oid)
            self.assertEqual(self.approve(a).status_code,403)
            self.principal=None;self.assertEqual(self.approve(a).status_code,403)
            self.assertEqual(self.rows(),[])
        def test_confirmed_action_still_requires_principal_for_execution(self):
            a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            self.principal=None;self.assertEqual(self.execute(a).status_code,409)
            self.assertEqual(self.rows(),[])
            self.principal=AuthPrincipal(self.oid);self.assertEqual(self.execute(a).status_code,403)
            self.assertEqual(self.rows(),[])
        def test_anonymous_registration_cannot_read_sensitive_review(self):
            self.principal=None
            plan=self.c_plan('D');mid=self.message('오늘 친구랑 싸웠어.')
            r=self.call('POST','/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),message_id=str(mid),plans=[plan.model_dump(mode='json')]))
            self.assertEqual(r.status_code,401)
            with self.factory() as db:self.assertIsNone(db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id)))
        def test_wrong_review_and_untrusted_flag_do_not_approve(self):
            a,_=self.candidate();body=dict(user_id=str(self.uid),confirmation_id=a['confirmation_id'],preview_digest='0'*64)
            self.assertEqual(self.call('POST',f"/agent/actions/{a['action_id']}/confirm",body).status_code,409)
            body.update(preview_digest=a['daily_confirmation']['preview_digest'],approved=True)
            self.assertEqual(self.call('POST',f"/agent/actions/{a['action_id']}/confirm",body).status_code,422)
            self.assertEqual(self.execute(a).status_code,409);self.assertEqual(self.rows(),[])
        def test_duplicate_approval_and_plan_do_not_duplicate(self):
            a,mid=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            self.assertEqual(self.approve(a).status_code,409)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            self.assertFalse(self.execute(a).json()['executor_called']);self.assertEqual(len(self.rows()),1)
            p=self.c_plan('D',action_id=UUID(a['action_id']),args=a['arguments'])
            self.assertEqual(self.save_state(p,mid,self.cid).action_id,UUID(a['action_id']))
            changed=self.c_plan('D',action_id=UUID(a['action_id']),args=dict(summary='Different event',category=None))
            with self.assertRaises(fixture.ActionConflictError):self.save_state(changed,mid,self.cid)
        def test_deleted_and_foreign_source_cannot_save(self):
            for change in ('deleted_conversation','foreign_author'):
                a,mid=self.candidate();self.assertEqual(self.approve(a).status_code,200)
                with self.factory() as db:
                    if change=='deleted_conversation':db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc)
                    else:db.get(Message,mid).user_id=self.oid
                    db.commit()
                r=self.execute(a);self.assertEqual(r.status_code,200);self.assertEqual(r.json()['action']['status'],'failed')
                with self.factory() as db:db.get(Conversation,self.cid).deleted_at=None;db.commit()
            self.assertEqual(self.rows(),[])
        def test_current_restriction_blocks_even_confirmed_action(self):
            a,mid=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            self.restrict(mid)
            r=self.execute(a);self.assertEqual(r.status_code,200);self.assertEqual(r.json()['action']['status'],'failed')
            self.assertEqual(self.rows(),[])
        def test_restriction_before_approval_requires_review(self):
            a,mid=self.candidate();self.restrict(mid)
            self.assertEqual(self.approve(a).status_code,409);self.assertEqual(self.rows(),[])
        def test_approval_does_not_promote_inference_plan_or_third_party(self):
            for text in ('내일 친구랑 다툼이 생길 것 같아.','AI가 내가 오늘 친구랑 싸웠다고 추론했어.','친구가 오늘 다퉜어.', '오늘 친구랑 싸웠어. password=synthetic-only'):
                a,_=self.candidate(text);self.assertEqual(self.approve(a).status_code,409)
                self.assertEqual(self.execute(a).status_code,409)
            self.assertEqual(self.rows(),[])
        def test_plain_plan_is_not_promoted_even_without_sensitive_label(self):
            a,_=self.candidate('내일 운동할 거야.','운동 계획')
            self.assertEqual(a['status'],'ready');self.assertIsNone(a['daily_confirmation'])
            self.assertEqual(self.execute(a).json()['action']['status'],'failed');self.assertEqual(self.rows(),[])
        def test_expired_review_and_confirmed_action_cannot_write(self):
            for approved in (False,True):
                a,_=self.candidate()
                if approved:self.assertEqual(self.approve(a).status_code,200)
                with self.factory() as db:self.action(db,a).created_at=datetime.now(timezone.utc)-timedelta(minutes=16);db.commit()
                if not approved:
                    a=self.call('GET',f"/agent/actions/{a['action_id']}?user_id={self.uid}").json()
                    self.assertEqual(self.approve(a).status_code,409)
                else:self.assertEqual(self.execute(a).json()['action']['status'],'failed')
            self.assertEqual(self.rows(),[])
        def test_domain_finalize_retry_is_idempotent(self):
            a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            with patch.object(fixture.common,'_finish_success',side_effect=RuntimeError('synthetic finalize failure')):
                self.assertEqual(self.execute(a).json()['action']['status'],'failed')
            self.assertEqual(len(self.rows()),1)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed');self.assertEqual(len(self.rows()),1)
        def test_precommit_failure_rolls_back_and_explicit_retry_succeeds(self):
            from agent import record_daily_trace_executor as writer
            from agent.executor_registry import get_executor,register_executor
            a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
            original=get_executor('record_daily_trace')
            def fail():raise RuntimeError('synthetic before commit')
            try:
                register_executor('record_daily_trace',lambda context:writer.record_daily_trace_executor(context,before_commit=fail))
                self.assertEqual(self.execute(a).json()['action']['status'],'failed');self.assertEqual(self.rows(),[])
            finally:register_executor('record_daily_trace',original)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed');self.assertEqual(len(self.rows()),1)
        def test_normal_and_independent_records_remain_unchanged(self):
            a,_=self.candidate('오늘 운동했어.','운동 완료')
            self.assertEqual(a['status'],'ready');self.assertIsNone(a['daily_confirmation'])
            self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            plan,_,_,_=self.c_row('D',completed=True,nullable=True)
            self.assertFalse(fixture.common.execute_action(plan.action_id,self.uid).executor_called)
            self.assertEqual(len(self.rows()),2)
        def test_sensitive_storage_does_not_update_goal_or_schedule(self):
            forbidden=[]
            def trap(conn,cursor,sql,*args):
                if sql.lstrip().split()[0].lower() in ('insert','update','delete') and any(t in sql.lower() for t in ('dream_goals','goal_daily_links','goal_progress_','schedules')):
                    forbidden.append(sql);raise AssertionError('CROSS_DOMAIN_WRITE')
            event.listen(self.engine,'before_cursor_execute',trap)
            try:
                a,_=self.candidate();self.assertEqual(self.approve(a).status_code,200)
                self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            finally:event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(forbidden,[])
        def measure_sensitive_queries(self):
            mid=self.message('오늘 친구랑 싸웠어.')
            phase=['registration'];counts={}
            def count(conn,cursor,sql,*args):
                verbs=counts.setdefault(phase[0],{});verb=sql.lstrip().split()[0].upper();verbs[verb]=verbs.get(verb,0)+1
            event.listen(self.engine,'before_cursor_execute',count)
            try:
                a,_=self.candidate(message_id=mid);phase[0]='confirmation';self.assertEqual(self.approve(a).status_code,200)
                phase[0]='first_execution';self.assertEqual(self.execute(a).json()['action']['status'],'completed')
                phase[0]='duplicate';self.assertFalse(self.execute(a).json()['executor_called'])
            finally:event.remove(self.engine,'before_cursor_execute',count)
            (root/'results/sensitive_query_counts.json').write_text(json.dumps(dict(phases=counts,source_setup_excluded=True,driver_commit_rollback_excluded=True),indent=2),'ascii')
    names=requested or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    tests={n:Cases(n) for n in names};result=unittest.TestResult();unittest.TestSuite(tests.values()).run(result)
    failed={getattr(t,'test_case',t).id() for t,_ in result.failures};errors={t.id() for t,_ in result.errors}
    rows=[dict(case_id=n,status='FAIL' if t.id() in failed else 'ERROR' if t.id() in errors else 'PASS') for n,t in tests.items()]
    data=dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')},safety=fixture.prior.SAFE,failures=[dict(case=t.id(),trace=trace) for t,trace in result.failures+result.errors],scope='RAM_ASGI_NOT_HTTP_SERVER')
    (root/'results/result.json').write_text(json.dumps(data,indent=2),'ascii');print(json.dumps(data['counts']));return 0 if result.wasSuccessful() else 1
if __name__=='__main__':raise SystemExit(run() if '--child' in sys.argv else parent())
