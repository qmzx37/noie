"""Daily revision contracts on existing guarded RAM/ASGI infrastructure."""
from pathlib import Path
import argparse,json,os,subprocess,sys

def parent():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--performance-root');p.add_argument('--existing',choices=('card-api','c-records'));p.add_argument('cases',nargs='*');args=p.parse_args()
    root=Path(args.output).resolve();root.mkdir(parents=True);(root/'results').mkdir()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(root))
    with (root/'stdout.txt').open('x') as out,(root/'stderr.txt').open('x') as err:
        mode=['--performance-root',args.performance_root] if args.performance_root else args.cases
        entries={'card-api':'c_goal_progress/card_api_tests.py','c-records':'c_goal_daily/c_regression.py'}
        command=([str(Path(__file__).resolve().parent.parent/entries[args.existing]),'daily-revision-regression',*args.cases]
                 if args.existing else [__file__,'--child',str(root),*mode])
        c=subprocess.Popen([sys.executable,'-I','-B',*command],env=env,stdout=out,stderr=err)
        timeout=False
        try:code=c.wait(timeout=180)
        except subprocess.TimeoutExpired:timeout=True;c.kill();code=c.wait(timeout=10)
    (root/'process.json').write_text(json.dumps(dict(exit=code,timeout=timeout,child_exited=c.poll() is not None,retries=0)),'ascii')
    print(json.dumps(dict(output=str(root),exit=code,timeout=timeout)));return code or int(timeout)

def run():
    root=Path(sys.argv[2]);requested=sys.argv[3:];sys.argv=[__file__,'daily-revisions']
    performance_root=Path(requested[1]).resolve() if requested and requested[0]=='--performance-root' else None
    repository=performance_root or Path(__file__).resolve().parents[3]
    sys.path.insert(0,str(repository/'backend/evals/c_goal_daily'))
    import c_regression as fixture
    if performance_root:return performance(fixture,root)
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from sensitive_consent_tests import MemoryLoop
    import asyncio,httpx,unittest
    from fastapi import FastAPI
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from database import get_db
    from agent.action_router import router
    from agent.daily_life_event_router import router as reads
    from models import DailyLifeEvent,DailyLifeEventRevision as Revision,AgentAction,Message,Conversation,User,Memory,MemoryEvidence
    from sqlalchemy import select,event
    from uuid import UUID,uuid4
    from unittest.mock import patch
    from agent import daily_revision_executor as writer
    from agent import daily_revision_service as service
    from agent.tool_schemas import GatewayAction,ToolPlanRequest
    from agent.tool_gateway import create_tool_plan
    from datetime import datetime,timezone,timedelta
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy import insert,inspect,text
    import time
    class Cases(fixture.Cases):
        def setUp(self):
            super().setUp();self.app=FastAPI();self.app.include_router(router);self.app.include_router(reads)
            self.principal=AuthPrincipal(self.uid)
            self.app.dependency_overrides[require_core_principal]=lambda:self.principal
            def db():
                with self.factory() as session:yield session
            self.app.dependency_overrides[get_db]=db
            self.stack.enter_context(patch.object(writer,'SessionLocal',self.factory))
            def fk(connection,record,proxy):self.assertEqual(connection.execute('PRAGMA foreign_keys').fetchone()[0],1)
            event.listen(self.engine,'checkout',fk)
            self.addCleanup(lambda:event.remove(self.engine,'checkout',fk))
        def call(self,method,path,body=None):
            async def invoke():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as c:
                    return await c.request(method,path,json=body) if body is not None else await c.request(method,path)
            return asyncio.run(invoke(),loop_factory=MemoryLoop)
        def base(self):
            p,mid,_,ident=self.c_row('D',completed=True,content='오늘 운동했어.')
            return p,mid,ident
        def get(self,ident):return self.call('GET',f'/daily-life-events/{ident}?user_id={self.uid}')
        def prepare(self,ident,operation='correct',summary='Corrected reported exercise',*,view=None,request=None,mid=None):
            view=view or self.get(ident).json()
            args=dict(daily_life_event_id=str(ident),operation=operation,expected_revision_id=view['revision_id'],
                expected_digest=view['revision_digest'],summary=summary if operation=='correct' else None,category=None)
            p=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=request,type='daily_life',intent=service.TOOL,mode='execute',
                reason='synthetic explicit Daily edit',confidence=.95,requires_confirmation=True,execution_order=1,arguments=args)])).plans[0]
            body=dict(user_id=str(self.uid),conversation_id=str(self.cid),message_id=str(mid) if mid else None,plans=[p.model_dump(mode='json')])
            response=self.call('POST','/agent/actions/plan',body)
            self.assertEqual(response.status_code,201,response.text)
            return response.json()[0],body
        def approve(self,a):
            return self.call('POST',f"/agent/actions/{a['action_id']}/confirm",dict(user_id=str(self.uid),
                confirmation_id=a['confirmation_id'],preview_digest=a['daily_revision_review']['preview_digest']))
        def execute(self,a):return self.call('POST',f"/agent/actions/{a['action_id']}/execute",dict(user_id=str(self.uid)))
        def apply(self,ident,operation='correct',summary='Corrected reported exercise',**kwargs):
            a,body=self.prepare(ident,operation,summary,**kwargs);r=self.approve(a);self.assertEqual(r.status_code,200,r.text)
            r=self.execute(a);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['action']['status'],'completed',r.text)
            return a,body,r.json()
        def count(self):
            with self.factory() as db:return len(list(db.scalars(select(Revision))))
        def restrict(self,mid):
            from memory_use_policy_service import bind_provenance,update_policy,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            self.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                m=Memory(user_id=self.uid,content=db.get(Message,mid).content,kind='fact',metadata_={});db.add(m);db.flush()
                db.add(MemoryEvidence(memory_id=m.id,message_id=mid));db.flush();bind_provenance(db,m);db.commit()
                update_policy(db,AuthPrincipal(self.uid),m.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=m.use_policy_revision,content_version=content_hash(m.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        def action(self,db,a):return db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(a['action_id'])))
        def measure(self,name,fn):
            statements=[]
            def count(conn,cursor,sql,*args):statements.append(sql.lstrip().split()[0].upper())
            event.listen(self.engine,'before_cursor_execute',count);start=time.perf_counter()
            try:return fn()
            finally:
                self.observations[name]=dict(SQL=len(statements),DML=sum(s in ('INSERT','UPDATE','DELETE') for s in statements),
                    milliseconds=round((time.perf_counter()-start)*1000,3))
                event.remove(self.engine,'before_cursor_execute',count)
        def test_explicit_correction_and_withdrawal(self):
            p,mid,ident=self.base()
            from agent.daily_life_event_service import get_daily_life_event
            with self.factory() as db:get_daily_life_event(db,ident,self.uid)
            r=self.get(ident);self.assertEqual(r.status_code,200)
            self.assertIn('revision_digest',r.json())
            a,_=self.measure('correction_registration',lambda:self.prepare(ident,view=r.json()))
            self.assertEqual(self.measure('correction_confirmation',lambda:self.approve(a)).status_code,200)
            self.assertEqual(self.measure('correction_execution',lambda:self.execute(a)).json()['action']['status'],'completed')
            self.assertFalse(self.measure('correction_duplicate',lambda:self.execute(a)).json()['executor_called'])
            self.assertEqual(self.measure('corrected_detail',lambda:self.get(ident)).json()['summary'],'Corrected reported exercise')
            self.assertEqual(self.get(ident).json()['revision_sequence'],1)
            self.apply(ident,'withdraw');self.assertEqual(self.get(ident).status_code,404)
            self.assertEqual(self.call('GET',f'/users/{self.uid}/daily-life-events').json(),[])
            self.assertEqual(self.count(),2)
            with self.factory() as db:self.assertEqual(db.get(DailyLifeEvent,ident).summary,'Reported exercise')
        def test_no_approval_reject_and_untrusted_flag(self):
            _,_,ident=self.base();a,_=self.prepare(ident)
            self.assertEqual(self.execute(a).status_code,409)
            body=dict(user_id=str(self.uid),confirmation_id=a['confirmation_id'],preview_digest=a['daily_revision_review']['preview_digest'],approved=True)
            self.assertEqual(self.call('POST',f"/agent/actions/{a['action_id']}/confirm",body).status_code,422)
            body.pop('approved');body['preview_digest']='0'*64
            self.assertEqual(self.call('POST',f"/agent/actions/{a['action_id']}/confirm",body).status_code,409)
            body.pop('preview_digest')
            self.assertEqual(self.call('POST',f"/agent/actions/{a['action_id']}/reject",body).status_code,200)
            self.assertEqual(self.execute(a).status_code,409);self.assertEqual(self.count(),0)
        def test_owner_and_principal_boundaries(self):
            _,_,ident=self.base();a,body=self.prepare(ident)
            self.principal=AuthPrincipal(self.oid)
            self.assertEqual(self.approve(a).status_code,403);self.assertEqual(self.execute(a).status_code,403)
            self.assertEqual(self.get(ident).status_code,403)
            foreign={**body,'user_id':str(self.oid),'conversation_id':None}
            self.assertEqual(self.call('POST','/agent/actions/plan',foreign).status_code,409)
            self.principal=None
            self.assertEqual(self.call('POST','/agent/actions/plan',body).status_code,401)
            self.assertEqual(self.execute(a).status_code,409);self.assertEqual(self.count(),0)
        def test_duplicate_registration_and_receipt_are_idempotent(self):
            _,_,ident=self.base();a,body=self.prepare(ident)
            replay=self.call('POST','/agent/actions/plan',body);self.assertEqual(replay.status_code,201,replay.text)
            self.assertEqual(replay.json()[0]['confirmation_id'],a['confirmation_id'])
            self.assertEqual(self.approve(a).status_code,200)
            done=self.execute(a);self.assertEqual(done.json()['action']['status'],'completed',done.text)
            self.assertFalse(self.execute(a).json()['executor_called']);self.assertEqual(self.count(),1)
            self.assertEqual(self.call('POST','/agent/actions/plan',body).status_code,201)
            changed=json.loads(json.dumps(body));changed['plans'][0]['arguments']['summary']='Altered same request'
            self.assertEqual(self.call('POST','/agent/actions/plan',changed).status_code,409)
            self.assertEqual(self.count(),1)
        def test_ordered_competition_rejects_stale_revision(self):
            _,_,ident=self.base();view=self.get(ident).json()
            first,_=self.prepare(ident,summary='First correction',view=view)
            second,body=self.prepare(ident,summary='Second correction',view=view)
            self.assertEqual(self.approve(first).status_code,200);self.assertEqual(self.approve(second).status_code,200)
            self.assertEqual(self.execute(first).json()['action']['status'],'completed')
            failed=self.execute(second);self.assertEqual(failed.json()['action']['status'],'failed',failed.text)
            self.assertEqual(self.call('POST','/agent/actions/plan',body).status_code,201)
            self.assertEqual(self.count(),1);self.assertEqual(self.get(ident).json()['summary'],'First correction')
            self.observations['competition']='RAM ordered CAS, not PostgreSQL simultaneous locking'
        def test_source_change_after_confirmation_is_rejected(self):
            _,mid,ident=self.base();a,_=self.prepare(ident);self.assertEqual(self.approve(a).status_code,200)
            with self.factory() as db:db.get(Message,mid).content='오늘 다른 정상 활동을 했어.';db.commit()
            result=self.execute(a);self.assertEqual(result.json()['action']['status'],'failed',result.text)
            self.assertEqual(self.count(),0)
        def test_restricted_original_or_correction_source_hides_current_view(self):
            for which in ('original','correction'):
                _,mid,ident=self.base();new=self.message('오늘 수행량을 정정했어.')
                self.apply(ident,mid=new);self.assertEqual(self.get(ident).status_code,200)
                self.restrict(mid if which=='original' else new)
                self.assertEqual(self.get(ident).status_code,404)
        def test_deleted_source_or_changed_owner_blocks_mutation(self):
            for mode in ('deleted','owner'):
                _,mid,ident=self.base();a,_=self.prepare(ident);self.assertEqual(self.approve(a).status_code,200)
                with self.factory() as db:
                    if mode=='deleted':db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc)
                    else:db.get(Message,mid).user_id=self.oid
                    db.commit()
                result=self.execute(a);self.assertEqual(result.json()['action']['status'],'failed')
                with self.factory() as db:
                    db.get(Conversation,self.cid).deleted_at=None;db.get(Message,mid).user_id=self.uid;db.commit()
            self.assertEqual(self.count(),0)
        def test_binding_and_stored_revision_tampering_fail_closed(self):
            _,_,ident=self.base();a,_=self.prepare(ident)
            with self.factory() as db:
                row=self.action(db,a);meta=dict(row.metadata_);binding=dict(meta[service.KEY]);binding['schema']='unknown';meta[service.KEY]=binding;row.metadata_=meta;db.commit()
            self.assertEqual(self.approve(a).status_code,409);self.assertEqual(self.count(),0)
            b,_,_=self.apply(ident)
            with self.factory() as db:
                row=db.scalar(select(Revision));row.summary_after='Tampered history';db.commit()
            self.assertEqual(self.get(ident).status_code,404)
            self.assertEqual(self.execute(b).status_code,409)
        def test_sensitive_correction_requires_exact_current_confirmation(self):
            _,_,ident=self.base();new=self.message('오늘 친구와 싸웠어.')
            a,_=self.prepare(ident,summary='친구와 다툰 최근 사건',mid=new)
            self.assertEqual(self.execute(a).status_code,409);self.assertEqual(self.count(),0)
            self.assertEqual(self.approve(a).status_code,200)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            self.assertEqual(self.get(ident).json()['summary'],'친구와 다툰 최근 사건')
        def test_read_only_projection_preserves_pending_orm_edits(self):
            from agent.daily_life_event_service import get_daily_life_event,list_daily_life_events
            _,_,ident=self.base();self.apply(ident);dml=[]
            def trap(conn,cursor,sql,*args):
                if sql.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):dml.append(sql);raise AssertionError('READ_DML')
            with self.factory() as db:
                original=db.get(DailyLifeEvent,ident);original.summary='UNSAVED caller edit'
                event.listen(self.engine,'before_cursor_execute',trap)
                try:
                    self.assertEqual(get_daily_life_event(db,ident,self.uid).summary,'Corrected reported exercise')
                    self.assertEqual(list_daily_life_events(db,self.uid,10)[0].summary,'Corrected reported exercise')
                    self.assertEqual(original.summary,'UNSAVED caller edit');self.assertIn(original,db.dirty)
                finally:event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(dml,[]);self.observations['reader_DML']=0
        def test_mutation_rejects_dirty_session_without_rollback(self):
            from agent.action_service import persist_action_plan,confirm_action,ActionConflictError
            from agent.action_schemas import PersistActionPlanRequest,ConfirmationRequest
            _,_,ident=self.base();a,body=self.prepare(ident)
            with self.factory() as db:
                original=db.get(DailyLifeEvent,ident);original.summary='UNSAVED caller edit';writes=[]
                def trap(conn,cursor,sql,*args):
                    if sql.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):writes.append(sql);raise AssertionError('UNEXPECTED_FLUSH')
                event.listen(self.engine,'before_cursor_execute',trap)
                try:
                    with self.assertRaises(ActionConflictError):persist_action_plan(db,PersistActionPlanRequest.model_validate(body),_daily_principal=self.principal)
                    with self.assertRaises(ActionConflictError):confirm_action(db,UUID(a['action_id']),ConfirmationRequest(user_id=self.uid,
                        confirmation_id=UUID(a['confirmation_id']),preview_digest=a['daily_revision_review']['preview_digest']),principal=self.principal)
                    self.assertEqual(original.summary,'UNSAVED caller edit');self.assertIn(original,db.dirty);self.assertEqual(writes,[])
                finally:event.remove(self.engine,'before_cursor_execute',trap)
        def test_precommit_failure_rolls_back_then_explicit_retry(self):
            from agent.executor_registry import get_executor,register_executor
            _,_,ident=self.base();a,_=self.prepare(ident);self.assertEqual(self.approve(a).status_code,200)
            old=get_executor(service.TOOL)
            def fail():raise RuntimeError('synthetic precommit failure')
            try:
                register_executor(service.TOOL,lambda c:writer.execute_daily_revision(c,before_commit=fail))
                self.assertEqual(self.execute(a).json()['action']['status'],'failed');self.assertEqual(self.count(),0)
                self.assertEqual(self.get(ident).json()['summary'],'Reported exercise')
            finally:register_executor(service.TOOL,old)
            self.assertEqual(self.execute(a).json()['action']['status'],'completed');self.assertEqual(self.count(),1)
        def test_finalize_failure_retry_after_new_revision_and_withdrawal_does_not_restore(self):
            _,_,ident=self.base();a,_=self.prepare(ident);self.assertEqual(self.approve(a).status_code,200)
            with patch.object(fixture.common,'_finish_success',side_effect=RuntimeError('synthetic finalize failure')):
                result=self.execute(a);self.assertEqual(result.json()['action']['status'],'failed')
            self.assertEqual(self.count(),1);self.assertEqual(self.get(ident).json()['summary'],'Corrected reported exercise')
            self.apply(ident,summary='New correction');self.apply(ident,'withdraw')
            with self.factory() as db:self.action(db,a).created_at=datetime.now(timezone.utc)-timedelta(minutes=16);db.commit()
            retry=self.execute(a);self.assertEqual(retry.json()['action']['status'],'completed',retry.text)
            self.assertIsNone(retry.json()['action']['arguments']);self.assertEqual(self.count(),3)
            self.assertEqual(self.get(ident).status_code,404)
            self.assertFalse(self.execute(a).json()['executor_called']);self.assertEqual(self.count(),3)
        def test_old_creator_receipt_and_action_history_cannot_restore_fact(self):
            p,_,ident=self.base();self.apply(ident,'withdraw')
            from admin_access_service import read_owner_records
            with self.factory() as db:self.assertEqual(read_owner_records(db,self.uid,'daily'),[])
            with self.assertRaises(fixture.common.ExecutorConflictError):fixture.common.execute_action(p.action_id,self.uid)
            self.assertEqual(self.call('GET',f'/agent/actions/{p.action_id}?user_id={self.uid}').status_code,404)
            history=self.call('GET',f'/users/{self.uid}/agent-actions')
            self.assertEqual(history.status_code,200);self.assertNotIn('Reported exercise',history.text)
            self.assertEqual(self.count(),1)
        def test_revision_read_uses_fresh_sources_not_identity_map(self):
            from agent.daily_life_event_service import get_daily_life_event,DailyLifeEventNotFoundError
            _,mid,ident=self.base();self.apply(ident)
            with self.factory() as db:
                old=db.get(Message,mid)
                with self.factory() as other:other.get(Message,mid).content='Different persisted source';other.commit()
                self.assertNotEqual(old.content,'Different persisted source')
                with self.assertRaises(DailyLifeEventNotFoundError):get_daily_life_event(db,ident,self.uid)
        def test_canonical_analysis_and_unbound_derived_cache_are_blocked(self):
            from memory_use_policy_service import canonical_source_predicate
            from agent.recommendation_service import get_recommendation,RecommendationNotFoundError
            from models import Recommendation
            import database,chat_persistence_service as chat
            from models.chat_request import ChatRequestRecord
            database.Base.metadata.create_all(self.engine,tables=[Recommendation.__table__,ChatRequestRecord.__table__])
            p,mid,ident=self.base();rid=uuid4();request=uuid4()
            with self.factory() as db:
                db.add(Recommendation(id=rid,user_id=self.uid,agent_action_id=db.scalar(select(AgentAction.id).where(AgentAction.action_id==p.action_id)),
                    recommendation_kind='direct',primary_action='Legacy derived statement',rationale='synthetic',confidence=.95,metadata_={}))
                db.add(ChatRequestRecord(request_id=request,conversation_id=self.cid,request_hash='a'*64,user_message_id=mid,status='completed',response={'reply':'Legacy fact'}));db.commit()
                self.assertIsNotNone(get_recommendation(db,rid,self.uid))
            self.stack.enter_context(patch.object(chat,'SessionLocal',self.factory))
            self.assertIsNotNone(chat._wait_for_existing_request(request,'a'*64,authenticated_user_id=self.uid).cached_response)
            self.apply(ident,'withdraw')
            with self.factory() as db:
                self.assertTrue(db.scalar(select(service.unbound_derived_allowed(self.oid))))
                self.assertIsNone(db.scalar(select(DailyLifeEvent.id).where(canonical_source_predicate(DailyLifeEvent,self.uid,datetime.now(timezone.utc),'SELF_ANALYSIS'))))
                with self.assertRaises(RecommendationNotFoundError):get_recommendation(db,rid,self.uid)
            with self.assertRaises(chat.RequestIdConflictError):chat._wait_for_existing_request(request,'a'*64,authenticated_user_id=self.uid)
        def test_database_owner_foreign_keys_and_sequence_constraints(self):
            _,_,ident=self.base();a,_=self.prepare(ident)
            with self.factory() as db:
                actor=self.action(db,a).id
            values=dict(id=uuid4(),user_id=self.uid,daily_life_event_id=ident,agent_action_id=actor,sequence=1,
                previous_revision_id=None,operation='correct',expected_projection_sha256='a'*64,summary_after='Synthetic correction',category_after=None)
            for change in (dict(user_id=self.oid),dict(daily_life_event_id=uuid4()),dict(agent_action_id=uuid4()),
                    dict(user_id=None),dict(daily_life_event_id=None),dict(agent_action_id=None),dict(sequence=0),
                    dict(sequence=2),dict(operation='cancel'),dict(operation='withdraw'),dict(expected_projection_sha256='short')):
                with self.factory() as db:
                    self.assertEqual(db.connection().exec_driver_sql('PRAGMA foreign_keys').scalar(),1)
                    with self.assertRaises(IntegrityError):db.execute(insert(Revision).values(**{**values,**change}));db.commit()
            self.assertEqual(self.count(),0)
            self.assertEqual(self.approve(a).status_code,200);self.assertEqual(self.execute(a).json()['action']['status'],'completed')
            with self.factory() as db:
                with self.assertRaises(IntegrityError):db.execute(insert(Revision).values(**values));db.commit()
            self.assertEqual(self.count(),1)
        def test_migration_ram_data_preservation_and_postgres_ddl(self):
            import database,importlib.util
            from sqlalchemy.schema import CreateTable,CreateIndex
            from sqlalchemy.dialects import postgresql
            from alembic.migration import MigrationContext
            from alembic.operations import Operations
            path=Path(__file__).resolve().parents[2]/'migrations/versions/20261121_0033_daily_life_revisions.py'
            spec=importlib.util.spec_from_file_location('daily_revision_migration',path);migration=importlib.util.module_from_spec(spec);spec.loader.exec_module(migration)
            self.assertEqual((migration.down_revision,migration.revision),('20261119_0032','20261121_0033'))
            _,_,ident=self.base()
            with self.factory() as db:before=[dict(r) for r in db.execute(DailyLifeEvent.__table__.select()).mappings()]
            Revision.__table__.drop(self.engine)
            with self.engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):migration.upgrade()
            inspector=inspect(self.engine);columns=inspector.get_columns('daily_life_event_revisions')
            self.assertEqual({r['name']:r['nullable'] for r in columns},{c.name:c.nullable for c in Revision.__table__.columns})
            self.assertEqual({r['name'] for r in inspector.get_foreign_keys('daily_life_event_revisions')},{c.name for c in Revision.__table__.foreign_key_constraints})
            self.assertEqual({r['name'] for r in inspector.get_unique_constraints('daily_life_event_revisions')},{c.name for c in Revision.__table__.constraints if c.__class__.__name__=='UniqueConstraint'})
            with self.factory() as db:
                self.assertEqual([dict(r) for r in db.execute(DailyLifeEvent.__table__.select()).mappings()],before)
                self.assertEqual(db.connection().exec_driver_sql('PRAGMA foreign_keys').scalar(),1)
            captured=[]
            def receive(sql,*args,**kwargs):captured.append(str(sql.compile(dialect=postgresql.dialect())))
            from sqlalchemy import create_mock_engine
            mock=create_mock_engine('postgresql://',receive)
            with Operations.context(MigrationContext.configure(mock.connect())):migration.upgrade()
            # The inherited RAM fixture replaces every TZ type with SQLiteUTC at import.
            # Restore only the declared revision timestamp type during offline PG compilation.
            from sqlalchemy import DateTime
            with patch.object(Revision.__table__.c.created_at,'type',DateTime(timezone=True)):
                expected=[str(CreateTable(Revision.__table__).compile(dialect=postgresql.dialect())),
                    *[str(CreateIndex(i).compile(dialect=postgresql.dialect())) for i in Revision.__table__.indexes]]
            normalize=lambda sql:' '.join(sql.split()).replace('CONSTRAINT pk_daily_life_event_revisions PRIMARY KEY','PRIMARY KEY')
            self.assertEqual(sorted(map(normalize,captured)),sorted(map(normalize,expected)))
            self.apply(ident)
            with self.engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):
                    with self.assertRaisesRegex(RuntimeError,'Populated Daily revision'):migration.downgrade()
            self.observations.update(migration='0033 upgrade RAM only, PG DDL compile only',backfill=0,existing_data_preserved=True)
        def test_account_purge_preserves_other_owner_and_removes_revision_chain(self):
            import database
            from account_lifecycle_service import purge_deleted_account,validate_inventory
            database.Base.metadata.create_all(self.engine)
            _,_,ident=self.base();self.apply(ident);self.apply(ident,'withdraw')
            validate_inventory()
            with self.factory() as db:
                foreign=dict(db.execute(User.__table__.select().where(User.id==self.oid)).mappings().one())
                db.get(User,self.uid).deleted_at=datetime.now(timezone.utc);db.commit()
                self.assertEqual(purge_deleted_account(db,self.uid),'purged')
            with self.factory() as db:
                self.assertEqual(list(db.scalars(select(Revision))),[]);self.assertIsNone(db.get(DailyLifeEvent,ident))
                self.assertEqual(dict(db.execute(User.__table__.select().where(User.id==self.oid)).mappings().one()),foreign)
        def test_expired_and_changed_review_does_not_mutate(self):
            _,_,ident=self.base();a,_=self.prepare(ident)
            with self.factory() as db:self.action(db,a).created_at=datetime.now(timezone.utc)-timedelta(minutes=16);db.commit()
            self.assertEqual(self.approve(a).status_code,409);self.assertEqual(self.execute(a).status_code,409)
            self.assertEqual(self.count(),0)
        def test_withdrawn_original_is_not_reinterpreted_from_message_or_memory(self):
            from agent.behavior_service import analyze_owned_behavior
            from memory_use_policy_service import use_predicate,source_view,source_views,MemoryUseDenied,register,validate_grants,_policy_fingerprint
            _,mid,ident=self.base()
            with self.factory() as db:
                memory=Memory(user_id=self.uid,content='오늘 운동했어.',kind='fact',metadata_={});db.add(memory);db.flush()
                memory_id=memory.id;db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.commit()
                grant=register(memory,memory.content,'SELF_ANALYSIS')
                prior_policy=_policy_fingerprint(db,self.uid)
                self.assertEqual(analyze_owned_behavior(db,mid,self.principal).behaviors[0].status,'performed')
            correction_source=self.message('오늘 운동25분 했어.')
            self.apply(ident,mid=correction_source);self.apply(ident,'withdraw')
            with self.factory() as db:
                self.assertEqual(analyze_owned_behavior(db,mid,self.principal).behaviors,[])
                with self.assertRaises(MemoryUseDenied):source_view(db,self.uid,db.get(Message,mid),'RECOMMENDATION')
                with self.assertRaises(MemoryUseDenied):source_view(db,self.uid,db.get(Message,correction_source),'SELF_ANALYSIS')
                with self.assertRaises(MemoryUseDenied):source_views(db,self.uid,[db.get(Message,mid)],'SELF_ANALYSIS')
                self.assertNotEqual(_policy_fingerprint(db,self.uid),prior_policy)
                unrelated=self.message('오늘 다른 독립 기록이야.')
                self.assertEqual(source_views(db,self.uid,[db.get(Message,unrelated)],'SELF_ANALYSIS')[unrelated][0],'오늘 다른 독립 기록이야.')
                self.assertIsNone(db.scalar(select(Memory.id).where(Memory.id==memory_id,use_predicate('SELF_ANALYSIS'))))
                with self.assertRaises(MemoryUseDenied):validate_grants(db,self.uid,[grant])
        def test_nullable_original_remains_explicitly_revisable(self):
            _,_,_,ident=self.c_row('D',completed=True,nullable=True)
            self.apply(ident);self.assertEqual(self.get(ident).json()['summary'],'Corrected reported exercise')
            self.apply(ident,'withdraw');self.assertEqual(self.get(ident).status_code,404)
        def test_goal_link_and_quantity_remain_stored_but_require_review(self):
            sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'c_goal_progress'))
            import progress_tests as goal_fixture
            from models import GoalDailyLink,DreamGoal,Schedule
            from models.goal_progress_spec import GoalProgressSpec
            from models.goal_progress_event import GoalProgressEvent
            f=goal_fixture.Cases('runTest');f.setUp()
            try:
                f.configure();f.apply()
                self.assertEqual(f.view()['reported_total'],'20.000')
                models=(GoalDailyLink,DreamGoal,Schedule,GoalProgressSpec,GoalProgressEvent)
                def snapshot():
                    with f.factory() as db:return {m.__tablename__:[dict(r) for r in db.execute(m.__table__.select()).mappings()] for m in models}
                before=snapshot()
                adapter=Cases('runTest');adapter.__dict__.update(f.__dict__);adapter.app=FastAPI();adapter.app.include_router(router);adapter.app.include_router(reads)
                adapter.app.dependency_overrides[require_core_principal]=lambda:f.principal
                def db():
                    with f.factory() as s:yield s
                adapter.app.dependency_overrides[get_db]=db
                with patch.object(writer,'SessionLocal',f.factory):
                    adapter.apply(f.did);self.assertEqual(snapshot(),before)
                    state=f.view();self.assertEqual(state['status'],'evaluation_blocked');self.assertTrue(state['needs_review'])
                    adapter.apply(f.did,'withdraw');self.assertEqual(snapshot(),before)
                    self.assertEqual(f.view()['status'],'evaluation_blocked')
                self.observations.update(goal_ledger_unchanged=True,schedule_unchanged=True,automatic_progress_changes=0)
            finally:f.tearDown();f.doCleanups()
        def test_failed_creator_retry_cannot_return_withdrawn_fact(self):
            p,_,(_,lease),ident=self.c_row('D',content='오늘 운동했어.')
            fixture.common._finish_failure(lease,RuntimeError('synthetic old creator finalize loss'))
            self.apply(ident,'withdraw')
            retry=fixture.common.execute_action(p.action_id,self.uid)
            self.assertEqual(retry.action.status,'failed');self.assertIsNone(retry.action.result)
            self.assertEqual(self.count(),1);self.assertEqual(self.get(ident).status_code,404)
        def test_confirmation_does_not_promote_plan_inference_or_third_party(self):
            _,_,ident=self.base();_,body=self.prepare(ident)
            for content in ('내일 운동할 거야.','AI가 내가 운동했다고 추론했어.','친구가 오늘 운동했어.'):
                changed=json.loads(json.dumps(body));p=changed['plans'][0];p['action_id']=str(uuid4());p['idempotency_key']=str(uuid4())
                changed['message_id']=str(self.message(content))
                self.assertEqual(self.call('POST','/agent/actions/plan',changed).status_code,409)
            self.assertEqual(self.count(),0)
    names=requested or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    tests={n:Cases(n) for n in names};result=unittest.TestResult();unittest.TestSuite(tests.values()).run(result)
    failed={getattr(t,'test_case',t).id() for t,_ in result.failures};errors={t.id() for t,_ in result.errors}
    rows=[dict(case_id=n,status='FAIL' if t.id() in failed else 'ERROR' if t.id() in errors else 'PASS',observations=getattr(t,'observations',{})) for n,t in tests.items()]
    data=dict(cases=rows,counts={s:sum(x['status']==s for x in rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')},failures=[dict(case=t.id(),trace=trace) for t,trace in result.failures+result.errors],safety=fixture.prior.SAFE,scope='DAILY_REVISION_RAM_ASGI_NOT_NATIVE')
    (root/'results/result.json').write_text(json.dumps(data,indent=2),'ascii');print(json.dumps(data['counts']));return 0 if result.wasSuccessful() else 1

def performance(fixture,root):
    import time
    from sqlalchemy import event
    from agent.daily_life_event_service import get_daily_life_event,list_daily_life_events
    case=fixture.Cases('runTest');case.setUp();metrics={}
    def sample(name,fn):
        queries=[]
        def observe(conn,cursor,sql,*args):queries.append(sql.lstrip().split()[0].upper())
        event.listen(case.engine,'before_cursor_execute',observe);start=time.perf_counter()
        try:return fn()
        finally:
            metrics[name]=dict(statements=len(queries),DML=sum(q in ('INSERT','UPDATE','DELETE') for q in queries),milliseconds=round((time.perf_counter()-start)*1000,3))
            event.remove(case.engine,'before_cursor_execute',observe)
    try:
        p=case.c_plan('D');mid=case.message('오늘 운동했어.')
        sample('registration',lambda:case.save_state(p,mid,case.cid))
        first=sample('first_execution',lambda:fixture.common.execute_action(p.action_id,case.uid))
        case.assertEqual(first.action.status,'completed')
        replay=sample('duplicate',lambda:fixture.common.execute_action(p.action_id,case.uid));case.assertFalse(replay.executor_called)
        from uuid import UUID
        ident=UUID(first.action.result['data']['daily_event_id'])
        with case.factory() as db:
            sample('detail',lambda:get_daily_life_event(db,ident,case.uid))
        with case.factory() as db:
            sample('list',lambda:list_daily_life_events(db,case.uid,10))
        result=dict(scope='SAME_FIXTURE_RAM_SQL_COST_NOT_A_LOAD_TEST',metrics=metrics,safety=fixture.prior.SAFE)
        (root/'results/performance.json').write_text(json.dumps(result,indent=2),'ascii');print(json.dumps(metrics));return 0
    finally:case.tearDown();case.doCleanups()
if __name__=='__main__':raise SystemExit(run() if '--child' in sys.argv else parent())
