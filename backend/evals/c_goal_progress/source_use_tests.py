"""C Behavior/Memory purpose binding on the existing synthetic RAM fixture."""
from pathlib import Path
import argparse,json,os,subprocess,sys

def parent():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--label',required=True);parser.add_argument('cases',nargs='*');args=parser.parse_args()
    root=Path(args.output).resolve();root.mkdir(parents=True);(root/'results').mkdir()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(root))
    with (root/'stdout.txt').open('x') as out,(root/'stderr.txt').open('x') as err:
        child=subprocess.Popen([sys.executable,'-I','-u','-B',__file__,'--child',str(root),args.label,*args.cases],env=env,stdout=out,stderr=err)
        timeout=False
        try:code=child.wait(timeout=180)
        except subprocess.TimeoutExpired:timeout=True;child.kill();code=child.wait(timeout=10)
    (root/'process.json').write_text(json.dumps(dict(exit=code,timeout=timeout,automatic_retries=0,child_exited=child.poll() is not None)),'ascii')
    print(json.dumps(dict(output=str(root),exit=code,timeout=timeout,retries=0)));return code or int(timeout)

def child():
    root=Path(sys.argv[2]);label=sys.argv[3];requested=sys.argv[4:];sys.argv=[__file__,label]
    here=Path(__file__).resolve().parent;sys.path[:0]=[str(here),str(here.parent/'b_reuse'),str(here.parents[1])]
    import card_tests as fixture
    import hashlib,importlib,unittest
    from unittest.mock import patch
    from datetime import datetime,timezone
    from uuid import UUID,uuid4
    from sqlalchemy import Table,event,inspect
    from sqlalchemy.exc import OperationalError
    from fastapi import HTTPException
    from models import Memory,MemoryEvidence,Message,User
    from auth_context import AuthPrincipal
    from agent import behavior_service as behavior,goal_progress_service as progress
    from agent.lv4 import behavior_adapter as adapter
    from memory_use_policy_service import bind_provenance,update_policy,content_hash,usage_scope
    from private_model_access import require_private_model_access,PrivateModelAccessDenied
    from memory_schemas import MemoryUsePolicyRequest
    class Cases(fixture.Cases):
        def policy(self,mid,policy='PERSONALIZATION_RESTRICTED'):
            self.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                source=db.get(Message,mid);memory=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
                db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush();bind_provenance(db,memory);db.commit()
                ident=memory.id
                update_policy(db,self.principal,ident,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                    content_version=content_hash(memory.content),action='RESTRICT',policy=policy))
            return ident
        def release(self,ident):
            with self.factory() as db:
                memory=db.get(Memory,ident)
                update_policy(db,self.principal,ident,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                    content_version=content_hash(memory.content),action='RELEASE'))
        def analyze(self,mid,principal=None,**kw):
            with self.factory() as db:return behavior.analyze_owned_behavior(db,mid,principal or self.principal,**kw)
        def all_data(self):
            from database import Base
            with self.factory() as db:
                value={name:[dict(r) for r in db.execute(Base.metadata.tables[name].select()).mappings()] for name in sorted(inspect(self.engine).get_table_names())}
            return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()
        def test_source_self_analysis_denied(self):
            mid=self.message('오늘 운동했어');self.policy(mid);before=self.all_data()
            result=self.analyze(mid);self.assertEqual(result.reason,'privacy_restricted');self.assertEqual(result.behaviors,[]);self.assertEqual(before,self.all_data())
        def test_recommendation_adapter_denied(self):
            text='운동할까 개발할까?';mid=self.message(text);self.policy(mid,'RECOMMENDATION_RESTRICTED');before=self.all_data()
            with patch.object(adapter,'SessionLocal',self.factory):result=adapter.read_behavior(user_id=self.uid,message_id=mid,current_utterance=text)
            self.assertEqual(result,[]);self.assertEqual(before,self.all_data())
        def test_purposes_remain_distinct(self):
            mid=self.message('오늘 운동했어');self.policy(mid,'RECOMMENDATION_RESTRICTED')
            self.assertEqual(self.analyze(mid).reason,'recognized')
            self.assertEqual(self.analyze(mid,purpose='RECOMMENDATION').reason,'privacy_restricted')
            self.assertEqual(self.analyze(mid,purpose='UNKNOWN').reason,'privacy_restricted')
            text='운동할까 개발할까?';allowed=self.message(text)
            with patch.object(adapter,'SessionLocal',self.factory):
                self.assertEqual(len(adapter.read_behavior(user_id=self.uid,message_id=allowed,current_utterance=text)),2)
                self.assertEqual(adapter.read_behavior(user_id=self.uid,message_id=allowed,current_utterance='changed'),[])
        def test_release_and_reentry_rechecks(self):
            mid=self.message('오늘 운동했어');self.assertEqual(self.analyze(mid).reason,'recognized')
            ident=self.policy(mid);self.assertEqual(self.analyze(mid).reason,'privacy_restricted')
            self.release(ident);before=self.all_data()
            for _ in range(2):self.assertEqual(self.analyze(mid).behaviors[0].status,'performed')
            self.assertEqual(before,self.all_data())
        def test_stale_policy_anchor_rejected(self):
            mid=self.message('오늘 운동했어');self.policy(mid)
            with self.factory() as db:db.get(Message,mid).content='오늘 독서했어';db.commit()
            result=self.analyze(mid);self.assertEqual(result.reason,'privacy_restricted');self.assertEqual(result.behaviors,[])
        def test_recommendation_scope_rechecks_after_read(self):
            text='운동할까 개발할까?';mid=self.message(text)
            with usage_scope(self.uid,'RECOMMENDATION',self.factory):
                with patch.object(adapter,'SessionLocal',self.factory):
                    self.assertEqual(len(adapter.read_behavior(user_id=self.uid,message_id=mid,current_utterance=text)),2)
                require_private_model_access()
                self.policy(mid,'RECOMMENDATION_RESTRICTED')
                with self.assertRaises(PrivateModelAccessDenied):require_private_model_access()
        def test_foreign_deleted_and_anonymous_denied(self):
            mid=self.message('오늘 운동했어')
            for principal,code in [(AuthPrincipal(self.oid),404),(None,401)]:
                with self.factory() as db:
                    with self.assertRaises(HTTPException) as error:behavior.analyze_owned_behavior(db,mid,principal)
                    self.assertEqual(error.exception.status_code,code)
            with self.factory() as db:db.get(User,self.uid).deleted_at=datetime.now(timezone.utc);db.commit()
            with self.assertRaises(HTTPException) as error:self.analyze(mid)
            self.assertEqual(error.exception.status_code,404)
        def test_read_has_no_flush_or_domain_effect(self):
            mid=self.message('오늘 운동했어');before=self.all_data();writes=[]
            def trap(conn,cursor,statement,params,context,many):
                if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):writes.append(statement);raise AssertionError('READ_DML')
            event.listen(self.engine,'before_cursor_execute',trap)
            try:
                with self.factory() as db:
                    db.add(Message(user_id=self.uid,conversation_id=self.cid,role='user',content='unsaved synthetic'))
                    self.assertEqual(behavior.analyze_owned_behavior(db,mid,self.principal).behaviors[0].status,'performed');db.rollback()
            finally:event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(writes,[]);self.assertEqual(before,self.all_data());self.assertEqual(self.view()['reported_total'],'0.000')
        def test_database_error_and_explicit_read_retry(self):
            mid=self.message('오늘 운동했어');before=self.all_data()
            with patch.object(behavior,'source_view',side_effect=OperationalError('synthetic',None,RuntimeError('synthetic-private'))):
                with self.assertRaises(HTTPException) as error:self.analyze(mid)
            self.assertEqual(error.exception.status_code,503);self.assertNotIn('synthetic-private',str(error.exception.detail))
            self.assertEqual(self.analyze(mid).reason,'recognized');self.assertEqual(before,self.all_data())
        def test_behavior_never_approves_or_restores_progress(self):
            with self.factory() as db:mid=db.get(fixture.DailyLifeEvent,self.did).message_id
            preview,done=self.confirmed();result=self.run_card(preview);self.assertEqual(result['current']['reported_total'],'20.000')
            self.lid=UUID(result['link_id'])
            ident=self.policy(mid);before=self.all_data()
            for _ in range(2):self.assertEqual(self.analyze(mid).reason,'privacy_restricted')
            self.assertEqual(before,self.all_data());self.assertEqual(self.view()['status'],'evaluation_blocked')
            self.release(ident);self.assertEqual(self.view()['reported_total'],'20.000')
            self.commit_preview(self.preview([self.effect(kind='retract',value='0',root=self.root())]))
            before=self.all_data();self.assertEqual(self.analyze(mid).reason,'recognized');self.assertEqual(self.view()['reported_total'],'0.000');self.assertEqual(before,self.all_data())
    names=requested or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    def case_for(name):
        if '.' not in name:return Cases(name)
        module,cls,method=name.rsplit('.',2)
        return getattr(importlib.import_module(module),cls)(method)
    selected={n:case_for(n) for n in names}
    original_copy=Table.to_metadata
    def copy_with_dialect_guards(table,*args,**kwargs):
        copied=original_copy(table,*args,**kwargs)
        # Legacy SQLite fixtures copy metadata; SQLAlchemy does not copy ddl_if.
        for constraint in table.constraints:
            if constraint._ddl_if is None:continue
            matches=[c for c in copied.constraints if type(c) is type(constraint) and c.name==constraint.name
                     and str(getattr(c,'sqltext',''))==str(getattr(constraint,'sqltext',''))]
            if len(matches)!=1:raise AssertionError('AMBIGUOUS_DIALECT_GUARD_COPY')
            matches[0]._ddl_if=constraint._ddl_if
        return copied
    suite=unittest.TestSuite(selected.values());result=unittest.TestResult()
    with patch.object(Table,'to_metadata',copy_with_dialect_guards):suite.run(result)
    failed={t.id() for t,_ in result.failures};errors={t.id() for t,_ in result.errors};skipped={t.id() for t,_ in result.skipped}
    rows=[dict(case_id=n,status='FAIL' if t.id() in failed else 'ERROR' if t.id() in errors else 'NOT_RUN' if t.id() in skipped else 'PASS') for n,t in selected.items()]
    safe=__import__('relationship_regression').SAFE
    data=dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')},safety=safe,
        failures=[dict(case=t._testMethodName,trace=trace) for t,trace in result.failures+result.errors],actual_HTTP_servers=0,actual_browsers=0,PostgreSQL='NOT_RUN')
    (root/'results/result.json').write_text(json.dumps(data,indent=2),'ascii');print(json.dumps(data['counts']))
    return 0 if result.wasSuccessful() else 1
if __name__=='__main__':raise SystemExit(child() if '--child' in sys.argv else parent())
