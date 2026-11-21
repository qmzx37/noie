"""Daily writer contracts using existing guarded synthetic RAM fixtures."""
from pathlib import Path
import argparse,json,os,subprocess,sys

def parent():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('cases',nargs='*');args=parser.parse_args()
    root=Path(args.output).resolve();root.mkdir(parents=True);(root/'results').mkdir()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(root))
    with (root/'stdout.txt').open('x') as out,(root/'stderr.txt').open('x') as err:
        p=subprocess.Popen([sys.executable,'-I','-u','-B',__file__,'--child',str(root),*args.cases],env=env,stdout=out,stderr=err)
        timeout=False
        try:code=p.wait(timeout=180)
        except subprocess.TimeoutExpired:timeout=True;p.kill();code=p.wait(timeout=10)
    state=dict(exit=code,timeout=timeout,child_exited=p.poll() is not None,retries=0)
    (root/'process.json').write_text(json.dumps(state),'ascii');print(json.dumps(dict(output=str(root),**state)))
    return code or int(timeout)

def child():
    root=Path(sys.argv[2]);requested=sys.argv[3:];sys.argv=[__file__,'daily-write']
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'c_goal_daily'))
    import c_regression as fixture
    import contextlib,unittest
    from unittest.mock import patch
    from uuid import uuid4
    from datetime import datetime,timezone
    from sqlalchemy import select,update,event
    from models import AgentAction,DailyLifeEvent,Message,Conversation,Memory,MemoryEvidence
    from agent import record_daily_trace_executor as writer
    from agent import daily_life_event_service as reader
    from agent.executor_registry import get_executor,register_executor
    from memory_use_policy_service import bind_provenance,update_policy,content_hash
    from memory_schemas import MemoryUsePolicyRequest
    class Cases(fixture.Cases):
        def prepared(self,text='오늘 운동 30분 했어.',summary='운동 30분',nullable=False):
            plan=self.c_plan('D',args=dict(summary=summary,category='activity'))
            mid=None if nullable else self.message(text)
            self.save_state(plan,mid,None if nullable else self.cid)
            return plan,mid
        def rows(self):
            with self.factory() as db:return list(db.scalars(select(DailyLifeEvent)).all())
        def execute(self,plan):return fixture.common.execute_action(plan.action_id,self.uid)
        def denied(self,text,summary='완료한 생활 사건'):
            plan,mid=self.prepared(text,summary);out=self.execute(plan)
            self.assertEqual(out.action.status,'failed');self.assertEqual(self.rows(),[])
            return plan,mid
        def restrict(self,mid,policy='PERSONALIZATION_RESTRICTED'):
            self.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with self.factory() as db:
                source=db.get(Message,mid);m=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
                db.add(m);db.flush();db.add(MemoryEvidence(memory_id=m.id,message_id=mid));db.flush();bind_provenance(db,m);db.commit()
                ident=m.id
                update_policy(db,self.principal_for_daily(),ident,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=m.use_policy_revision,content_version=content_hash(m.content),action='RESTRICT',policy=policy))
            return ident
        def principal_for_daily(self):return fixture.prior.AuthPrincipal(self.uid)
        def test_explicit_performed_reports_need_no_extra_confirmation(self):
            for text in ('오늘 운동 30분 했어.','오늘 친구 민수랑 저녁 먹었어.'):
                plan,_=self.prepared(text);out=self.execute(plan)
                self.assertEqual(out.action.status,'completed');self.assertFalse(out.action.requires_confirmation)
                with self.factory() as db:self.assertEqual(reader.get_daily_life_event(db,self.rows()[-1].id,self.uid).user_id,self.uid)
            self.assertEqual(len(self.rows()),2)
        def test_plan_is_not_performed(self):self.denied('내일 운동할 거야.')
        def test_inference_is_not_fact(self):self.denied('오늘 많이 피곤해 보이니 운동을 못 했을 가능성이 있다.')
        def test_third_person_is_not_self(self):self.denied('친구가 오늘 병원에 갔어.')
        def test_named_third_person_is_not_self(self):self.denied('민수가 오늘 운동했어.')
        def test_ai_attribution_is_not_self_report(self):self.denied('AI가 오늘 운동했다고 추론했어.')
        def test_sensitive_event_cannot_bypass_confirmation(self):self.denied('오늘 친구랑 싸웠어.')
        def test_medical_and_secret_auto_save_denied(self):
            for text in ('나는 당뇨 진단을 받았어.','오늘 운동했어. password=synthetic-example-only'):
                self.denied(text)
        def test_untrusted_consent_metadata_is_not_approval(self):
            plan,_=self.prepared('오늘 친구랑 싸웠어.')
            with self.factory() as db:
                a=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id))
                a.metadata_={**a.metadata_,'saveDecision':{'savePolicy':'auto','approved':True},'sensitive_save_accepted':True};db.commit()
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_policy_changed_after_registration_rejects_write(self):
            plan,mid=self.prepared();self.restrict(mid)
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_recommendation_only_restriction_is_not_storage_ban(self):
            plan,mid=self.prepared();self.restrict(mid,'RECOMMENDATION_RESTRICTED')
            self.assertEqual(self.execute(plan).action.status,'completed')
        def test_explicit_release_then_retry_and_duplicate(self):
            plan,mid=self.prepared();ident=self.restrict(mid)
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
            with self.factory() as db:
                m=db.get(Memory,ident)
                update_policy(db,self.principal_for_daily(),ident,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=m.use_policy_revision,content_version=content_hash(m.content),action='RELEASE'))
            self.assertEqual(self.execute(plan).action.status,'completed')
            self.assertFalse(self.execute(plan).executor_called);self.assertEqual(len(self.rows()),1)
        def with_hook(self,plan,**hooks):
            original=get_executor('record_daily_trace')
            try:
                register_executor('record_daily_trace',lambda context:writer.record_daily_trace_executor(context,**hooks))
                return self.execute(plan)
            finally:register_executor('record_daily_trace',original)
        def test_source_changes_between_check_and_insert(self):
            plan,mid=self.prepared()
            def change():
                with self.factory() as db:db.get(Message,mid).content='내일 운동할 거야.';db.commit()
            self.assertEqual(self.with_hook(plan,before_insert=change).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_action_changes_between_check_and_insert(self):
            plan,_=self.prepared()
            def change():
                with self.factory() as db:
                    a=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id));a.arguments={'summary':'Changed after check','category':'activity'};db.commit()
            self.assertEqual(self.with_hook(plan,before_insert=change).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_precommit_change_rolls_back_partial_daily(self):
            plan,mid=self.prepared();active={}
            @contextlib.contextmanager
            def factory():
                with self.factory() as db:active['db']=db;yield db
            def change():active['db'].execute(update(Message).where(Message.id==mid).values(content='내일 운동할 거야.'))
            with patch.object(writer,'SessionLocal',factory):
                self.assertEqual(self.with_hook(plan,before_commit=change).action.status,'failed')
            self.assertEqual(self.rows(),[])
            with self.factory() as db:self.assertEqual(db.get(Message,mid).content,'오늘 운동 30분 했어.')
        def test_deleted_conversation_denied(self):
            plan,_=self.prepared()
            with self.factory() as db:db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc);db.commit()
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_foreign_author_denied(self):
            plan,mid=self.prepared()
            with self.factory() as db:db.get(Message,mid).user_id=self.oid;db.commit()
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_policy_changes_between_check_and_insert(self):
            plan,mid=self.prepared()
            self.assertEqual(self.with_hook(plan,before_insert=lambda:self.restrict(mid)).action.status,'failed')
            self.assertEqual(self.rows(),[])
        def test_stale_source_object_cannot_authorize_write(self):
            plan,mid=self.prepared()
            @contextlib.contextmanager
            def factory():
                with self.factory() as db:
                    old=db.get(Message,mid)
                    with self.factory() as other:other.get(Message,mid).content='내일 운동할 거야.';other.commit()
                    self.assertEqual(old.content,'오늘 운동 30분 했어.')
                    yield db
            with patch.object(writer,'SessionLocal',factory):
                self.assertEqual(self.execute(plan).action.status,'failed')
            self.assertEqual(self.rows(),[])
        def test_sensitive_classifier_keeps_existing_ui_policy(self):
            import main
            from agent.daily_write_admission import is_sensitive_event_text
            for text,expected in [('오늘 친구랑 싸웠어.',True),('오늘 운동했어.',False),('면접 떨어졌어',True)]:
                self.assertEqual(main.is_sensitive_memory_text(text),expected)
                self.assertEqual(is_sensitive_event_text(text),expected)
        def test_rejected_confirmation_state_cannot_write(self):
            plan,_=self.prepared()
            with self.factory() as db:
                a=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id));a.confirmation_status='rejected';db.commit()
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_sensitive_generated_summary_cannot_write(self):
            plan,_=self.prepared(summary='나는 당뇨 진단을 받았어.')
            self.assertEqual(self.execute(plan).action.status,'failed');self.assertEqual(self.rows(),[])
        def test_admission_query_error_is_not_success(self):
            from agent import daily_write_admission as admission
            from sqlalchemy.exc import OperationalError
            plan,_=self.prepared()
            with patch.object(admission,'source_view',side_effect=OperationalError('synthetic',None,RuntimeError('synthetic-private'))):
                out=self.execute(plan)
            self.assertEqual(out.action.status,'failed');self.assertNotIn('synthetic-private',out.action.error_message);self.assertEqual(self.rows(),[])
        def test_quoted_report_is_not_self_confirmation(self):self.denied("'오늘 운동했어.'")
        def test_sensitive_decline_cannot_be_laundered_by_new_action(self):
            plan,mid=self.prepared('오늘 친구랑 싸웠어.')
            with self.factory() as db:
                a=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id));a.confirmation_status='rejected';db.commit()
            self.assertEqual(self.execute(plan).action.status,'failed')
            second=self.c_plan('D',args={'summary':'평범한 대화','category':None})
            self.save_state(second,mid,self.cid)
            self.assertEqual(self.execute(second).action.status,'failed');self.assertEqual(self.rows(),[])
        def probe_registration_history_gap(self):
            # Opt-in unresolved contract: requires a separately approved persistent source seal.
            plan,mid=self.prepared('오늘 운동했어.','운동 완료')
            with self.factory() as db:db.get(Message,mid).content='오늘 독서했어.';db.commit()
            self.assertEqual(self.execute(plan).action.status,'failed')
            self.assertEqual(self.rows(),[])
        def measure_registration_evidence_and_queries(self):
            # Observation only: hashes below are not new product bindings or approval evidence.
            import hashlib
            from sqlalchemy import inspect
            from models import ChatRequestRecord
            plan=self.c_plan('D',args={'summary':'운동 완료','category':'activity'})
            mid=self.message('오늘 운동했어.')
            phase=['registration'];counts={}
            def observe(conn,cursor,statement,params,context,many):
                verb=statement.lstrip().split()[0].upper()
                bucket=counts.setdefault(phase[0],{})
                bucket[verb]=bucket.get(verb,0)+1
            event.listen(self.engine,'before_cursor_execute',observe)
            try:
                self.save_state(plan,mid,self.cid)
            finally:event.remove(self.engine,'before_cursor_execute',observe)
            with self.factory() as db:
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id))
                action_before=fixture.prior.digest({f.key:getattr(action,f.key) for f in inspect(AgentAction).column_attrs})
                source_before=hashlib.sha256(db.get(Message,mid).content.encode()).hexdigest()
                table_present=inspect(self.engine).has_table(ChatRequestRecord.__tablename__)
                requests=list(db.scalars(select(ChatRequestRecord).where(ChatRequestRecord.user_message_id==mid))) if table_present else None
                self.assertTrue(table_present)
                self.assertEqual(requests,[])
                self.assertEqual(set(action.metadata_),{'gateway_implemented','policy_messages'})
                self.assertEqual(db.get(Message,mid).metadata_,{})
                evidence=dict(chat_request_table_present=table_present,chat_requests_for_source=None if requests is None else len(requests),
                    action_metadata_keys=sorted(action.metadata_),message_metadata_keys=sorted(db.get(Message,mid).metadata_),
                    historical_source_digest_present=bool(requests or db.get(Message,mid).metadata_ or
                        (set(action.metadata_)-{'gateway_implemented','policy_messages'})),
                    message_columns=[f.key for f in inspect(Message).column_attrs],
                    action_columns=[f.key for f in inspect(AgentAction).column_attrs],observed_current_source_sha256=source_before,
                    observation_is_not_persisted_authority=True)
                db.get(Message,mid).content='오늘 독서했어.';db.commit()
                persisted=db.execute(select(*(getattr(AgentAction,f.key).label(f.key) for f in inspect(AgentAction).column_attrs))
                    .where(AgentAction.action_id==plan.action_id)).mappings().one()
                self.assertEqual(action_before,fixture.prior.digest(dict(persisted)))
                current_text=db.scalar(select(Message.content).where(Message.id==mid))
                self.assertNotEqual(source_before,hashlib.sha256(current_text.encode()).hexdigest())
                evidence['action_state_unchanged_after_source_edit']=True
                db.get(Message,mid).content='오늘 운동했어.';db.commit()
            original=get_executor('record_daily_trace')
            def measured(context):
                phase[0]='domain_writer'
                try:return original(context)
                finally:phase[0]='lease_finalize'
            register_executor('record_daily_trace',measured)
            event.listen(self.engine,'before_cursor_execute',observe)
            try:
                phase[0]='lease_finalize';self.assertEqual(self.execute(plan).action.status,'completed')
                phase[0]='duplicate';self.assertFalse(self.execute(plan).executor_called)
            finally:
                event.remove(self.engine,'before_cursor_execute',observe)
                register_executor('record_daily_trace',original)
            self.assertEqual(len(self.rows()),1)
            evidence['measurement_scope']='synthetic direct Daily registration, no authenticated chat hash was created'
            (root/'results/registration_observation.json').write_text(json.dumps(evidence,indent=2),'ascii')
            (root/'results/query_counts.json').write_text(json.dumps(dict(phases=counts,
                statement_events_only=True,transaction_driver_commit_calls_excluded=True,
                source_creation_and_diagnostic_reads_excluded=True,product_modified=False),indent=2),'ascii')
        def test_rejection_does_not_touch_other_pending_edits(self):
            plan,_=self.prepared('내일 운동할 거야.')
            with self.factory() as caller:
                pending=Message(user_id=self.uid,conversation_id=self.cid,role='user',content='Uncommitted caller edit');caller.add(pending)
                with patch.object(caller,'flush',side_effect=AssertionError('CALLER_FLUSH')),patch.object(caller,'rollback',side_effect=AssertionError('CALLER_ROLLBACK')):
                    self.assertEqual(self.execute(plan).action.status,'failed')
                self.assertIn(pending,caller.new);self.assertIsNone(pending.id);caller.rollback()
            self.assertEqual(self.rows(),[])
        def test_daily_save_has_no_goal_or_schedule_effect(self):
            forbidden=[]
            def trap(conn,cursor,sql,params,context,many):
                lowered=sql.lower()
                if lowered.lstrip().split()[0] in {'insert','update','delete'} and any(t in lowered for t in ('dream_goals','goal_daily_links','goal_progress_','schedules')):
                    forbidden.append(sql);raise AssertionError('CROSS_DOMAIN_WRITE')
            event.listen(self.engine,'before_cursor_execute',trap)
            try:
                plan,_=self.prepared();self.assertEqual(self.execute(plan).action.status,'completed')
            finally:event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(forbidden,[])
    names=requested or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    tests={n:Cases(n) for n in names};result=unittest.TestResult();unittest.TestSuite(tests.values()).run(result)
    failed={getattr(t,'test_case',t).id() for t,_ in result.failures};errors={t.id() for t,_ in result.errors};skipped={t.id() for t,_ in result.skipped}
    rows=[dict(case_id=n,status='FAIL' if t.id() in failed else 'ERROR' if t.id() in errors else 'NOT_RUN' if t.id() in skipped else 'PASS') for n,t in tests.items()]
    data=dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')},safety=fixture.prior.SAFE,failures=[dict(case=t.id(),trace=trace) for t,trace in result.failures+result.errors],scope='DAILY_WRITE_RAM_NOT_NATIVE')
    (root/'results/result.json').write_text(json.dumps(data,indent=2),'ascii');print(json.dumps(data['counts']))
    return 0 if result.wasSuccessful() else 1
if __name__=='__main__':raise SystemExit(child() if '--child' in sys.argv else parent())
