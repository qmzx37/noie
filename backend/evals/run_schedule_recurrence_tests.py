"""Focused real recurrence/service/API/SQLite checks, without model or network calls."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_crud_tests as legacy
from datetime import datetime,timedelta,timezone,date
import contextlib,importlib.util,json,tempfile,threading,unittest
from types import SimpleNamespace
from uuid import UUID,uuid4
from zoneinfo import ZoneInfo
from unittest.mock import patch
from sqlalchemy import select,func,event,create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import database,models
from models import ScheduleSeries,ScheduleSegment,ScheduleException,ScheduleSeriesMutation,Schedule,User,AgentAction
from agent.schedule_schemas import CreateScheduleArguments
from agent.schedule_recurrence_schemas import RecurrenceRule,SeriesSpec,CreateSeriesArguments,UpdateSeriesArguments,CancelSeriesArguments
from agent.schedule_recurrence import list_occurrences,occurrence_id,generated,Budget,RecurrenceLimitError
from agent.schedule_series_executor import execute_series
from agent.schedule_executor import ScheduleExecutionError,ScheduleRevisionConflict,ScheduleOverlapConflict
from agent.executor_registry import ExecutorContext
import agent.executor_service as common
from pydantic import ValidationError


class Cases(legacy.Cases):
    def setUp(self):
        super().setUp()
        self.start=datetime(2030,1,1,9,tzinfo=timezone.utc)

    def spec(self,**changes):
        args=dict(title='Synthetic recurrence',start_at=self.start,end_at=self.start+timedelta(hours=1),
            location=None,timezone_name='UTC',recurrence=RecurrenceRule(frequency='daily',count=5))
        args.update(changes)
        return SeriesSpec(**args)

    def series(self,spec=None,until=None):
        spec=spec or self.spec()
        args=CreateSeriesArguments(**spec.model_dump(),conflict_check_until=until or spec.start_at+timedelta(days=10))
        plan=self.plan('create_schedule_series',args)
        self.approve(self.persist(plan))
        result=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(result.action.status,'completed',result.action.error_message)
        return UUID(result.action.result['data']['series_id'])

    def target(self,sid,scope='THIS_OCCURRENCE',index=2,**changes):
        with self.factory() as db:
            root=db.get(ScheduleSeries,sid)
            ex=db.scalar(select(ScheduleException).where(ScheduleException.series_id==sid,ScheduleException.occurrence_index==index))
            args=dict(series_id=sid,expected_revision=root.revision,scope=scope,
                occurrence_index=index if scope!='ENTIRE_SERIES' else None,
                occurrence_id=occurrence_id(sid,index) if scope!='ENTIRE_SERIES' else None,
                expected_exception_revision=(ex.revision if ex else 0) if scope=='THIS_OCCURRENCE' else None)
        return args|changes

    def change(self,sid,replacement,scope='THIS_OCCURRENCE',index=2,**changes):
        return UpdateSeriesArguments(**self.target(sid,scope,index,**changes),replacement=replacement,
            conflict_check_until=replacement.start_at+timedelta(days=12))

    def apply(self,args,cancel=False,**hooks):
        context=self.context(self.plan('cancel_schedule_series' if cancel else 'update_schedule_series',args))
        return execute_series(context,self.factory,**hooks)

    def rows(self,sid,from_at=None,to_at=None,include_cancelled=False):
        with self.factory() as db:
            return list_occurrences(db,self.uid,from_at or self.start-timedelta(days=1),to_at or self.start+timedelta(days=20),
                                    series_id=sid,include_cancelled=include_cancelled)

    def counts_series(self):
        with self.factory() as db:
            return tuple(db.scalar(select(func.count()).select_from(model)) for model in
                         (ScheduleSeries,ScheduleSegment,ScheduleException,ScheduleSeriesMutation))

    def test_r01_daily_weekly_monthly(self):
        for frequency in ('daily','weekly','monthly'):
            seed=self.start+timedelta(hours={'daily':0,'weekly':2,'monthly':4}[frequency])
            sid=self.series(self.spec(start_at=seed,end_at=seed+timedelta(hours=1),recurrence=RecurrenceRule(frequency=frequency,count=3)),seed+timedelta(days=100))
            rows=self.rows(sid,to_at=self.start+timedelta(days=100))
            self.assertEqual(len(rows),3)
            self.assertEqual(len({r['occurrence_id'] for r in rows}),3)
        self.assertEqual(self.counts_series(),(3,3,0,3))

    def test_r02_until_count_weekdays_and_interval(self):
        seed=datetime(2030,1,7,9,tzinfo=timezone.utc)
        sid=self.series(self.spec(start_at=seed,end_at=None,recurrence=RecurrenceRule(frequency='weekly',interval=2,
            weekdays=[0,2],until=date(2030,1,21))),seed+timedelta(days=25))
        self.assertEqual([r['start_at'].day for r in self.rows(sid,to_at=seed+timedelta(days=30))],[7,9,21])
        with self.assertRaises(ValidationError):RecurrenceRule(frequency='daily',count=2,until=date(2030,2,1))
        with self.assertRaises(ValidationError):RecurrenceRule(frequency='weekly',weekdays=[0,0])

    def test_r03_infinite_bounded_no_materialized_rows(self):
        sid=self.series(self.spec(recurrence=RecurrenceRule(frequency='daily',count=None)))
        self.assertEqual(len(self.rows(sid,from_at=self.start,to_at=self.start+timedelta(days=366))),366)
        self.assertEqual(self.counts_series(),(1,1,0,1))
        with self.assertRaises(ValueError):self.rows(sid,to_at=self.start+timedelta(days=367))
        with self.assertRaises(RecurrenceLimitError):self.rows(sid,from_at=datetime(2100,1,1,tzinfo=timezone.utc),to_at=datetime(2100,1,2,tzinfo=timezone.utc))

    def test_r04_this_move_stable_id_and_next_untouched(self):
        sid=self.series();original=self.rows(sid)
        replacement=CreateScheduleArguments(title='Moved only',start_at=self.start+timedelta(days=1,hours=3),end_at=None,location='Synthetic room')
        self.apply(self.change(sid,replacement))
        rows=self.rows(sid)
        self.assertEqual(rows[1]['occurrence_id'],original[1]['occurrence_id'])
        self.assertEqual(rows[1]['start_at'],replacement.start_at)
        self.assertEqual(rows[2]['start_at'],original[2]['start_at'])
        self.assertEqual(len(rows),5)
        # Lookup must find a moved exception even outside its original grid window.
        exact=self.rows(sid,from_at=replacement.start_at,to_at=replacement.start_at+timedelta(minutes=1))
        self.assertEqual([r['occurrence_index'] for r in exact],[2])
        moved_earlier=CreateScheduleArguments(title='Earlier than original window',start_at=self.start+timedelta(days=1,hours=5),end_at=None)
        self.apply(self.change(sid,moved_earlier,index=4))
        exact=self.rows(sid,from_at=moved_earlier.start_at,to_at=moved_earlier.start_at+timedelta(minutes=1))
        self.assertEqual([r['occurrence_index'] for r in exact],[4])
        self.assertEqual(exact[0]['occurrence_id'],original[3]['occurrence_id'])

    def test_r05_cancel_this_and_no_resurrection(self):
        sid=self.series()
        self.apply(CancelSeriesArguments(**self.target(sid)),cancel=True)
        self.assertEqual([r['occurrence_index'] for r in self.rows(sid)],[1,3,4,5])
        self.assertTrue(self.rows(sid,include_cancelled=True)[1]['cancelled'])
        with self.assertRaises(ScheduleRevisionConflict):
            self.apply(self.change(sid,CreateScheduleArguments(**self.args(start_at=self.start+timedelta(days=1),end_at=None))))

    def test_r06_following_rule_change_preserves_exceptions_and_history(self):
        sid=self.series()
        moved=CreateScheduleArguments(title='Preserve explicit exception',start_at=self.start+timedelta(days=3,hours=5),end_at=None)
        self.apply(self.change(sid,moved,index=4))
        self.apply(CancelSeriesArguments(**self.target(sid,index=5)),cancel=True)
        before=self.rows(sid)
        spec=self.spec(start_at=self.start+timedelta(days=2,hours=2),end_at=None,
                       recurrence=RecurrenceRule(frequency='daily',interval=2,count=3))
        self.apply(self.change(sid,spec,'THIS_AND_FOLLOWING',3))
        rows=self.rows(sid)
        self.assertEqual(rows[0]['start_at'],before[0]['start_at'])
        self.assertEqual(rows[1]['start_at'],before[1]['start_at'])
        self.assertEqual(next(r for r in rows if r['occurrence_index']==4)['start_at'],moved.start_at)
        self.assertNotIn(5,[r['occurrence_index'] for r in rows])
        self.assertEqual(self.counts_series(),(1,2,2,4))

    def test_r07_following_cancel_and_entire_update_keep_tombstone(self):
        sid=self.series()
        self.apply(CancelSeriesArguments(**self.target(sid,'THIS_AND_FOLLOWING',3)),cancel=True)
        self.assertEqual([r['occurrence_index'] for r in self.rows(sid)],[1,2])
        self.apply(self.change(sid,self.spec(title='Changed remaining fields'),'ENTIRE_SERIES'))
        self.assertEqual([r['occurrence_index'] for r in self.rows(sid)],[1,2])
        self.assertEqual(self.counts_series()[1],3)

    def test_r08_entire_update_cancel_and_shrink_protection(self):
        sid=self.series()
        moved=CreateScheduleArguments(title='Pinned',start_at=self.start+timedelta(days=3,hours=5),end_at=None)
        self.apply(self.change(sid,moved,index=4))
        with self.assertRaises(ValueError):
            self.apply(self.change(sid,self.spec(recurrence=RecurrenceRule(frequency='daily',count=2)),'ENTIRE_SERIES'))
        self.assertEqual(len(self.rows(sid)),5)
        self.apply(self.change(sid,self.spec(title='Entire changed'),'ENTIRE_SERIES'))
        self.assertEqual(self.rows(sid)[0]['title'],'Entire changed')
        self.apply(CancelSeriesArguments(**self.target(sid,'ENTIRE_SERIES')),cancel=True)
        self.assertEqual(self.rows(sid),[])
        self.assertEqual(len(self.rows(sid,include_cancelled=True)),5)

    def test_r09_month_end_timezone_and_dst_policies(self):
        def expand_spec(spec):
            segment=SimpleNamespace(first_index=1,spec=spec.model_dump(mode='json'))
            return list(generated(segment,Budget()))
        seoul=ZoneInfo('Asia/Seoul');seed=datetime(2030,1,31,9,tzinfo=seoul)
        result=expand_spec(self.spec(start_at=seed,end_at=None,timezone_name='Asia/Seoul',recurrence=RecurrenceRule(frequency='monthly',count=3)))
        self.assertEqual([row['start_at'].astimezone(seoul).month for _,row in result],[1,3,5])
        ny=ZoneInfo('America/New_York');seed=datetime(2030,3,9,2,30,tzinfo=ny)
        result=expand_spec(self.spec(start_at=seed,end_at=None,timezone_name='America/New_York',recurrence=RecurrenceRule(frequency='daily',count=3)))
        self.assertEqual([row['start_at'].astimezone(ny).day for _,row in result],[9,11,12])
        seed=datetime(2030,11,2,1,30,tzinfo=ny)
        result=expand_spec(self.spec(start_at=seed,end_at=None,timezone_name='America/New_York',recurrence=RecurrenceRule(frequency='daily',count=3)))
        self.assertEqual(result[1][1]['start_at'].astimezone(ny).fold,0)
        self.assertEqual(result[2][1]['start_at'].astimezone(ny).utcoffset(),timedelta(hours=-5))
        with self.assertRaises(ValidationError):self.spec(start_at=datetime(2030,3,10,2,30,tzinfo=ny),end_at=None,timezone_name='America/New_York')

    def test_r10_single_series_and_series_series_conflicts_rollback(self):
        self.create(start_at=self.start+timedelta(days=1),end_at=self.start+timedelta(days=1,hours=1))
        args=CreateSeriesArguments(**self.spec().model_dump(),conflict_check_until=self.start+timedelta(days=10))
        with self.assertRaises(ScheduleOverlapConflict):execute_series(self.context(self.plan('create_schedule_series',args)),self.factory)
        self.assertEqual(self.counts_series(),(0,0,0,0))
        sid=self.series(self.spec(start_at=self.start+timedelta(hours=3),end_at=self.start+timedelta(hours=4)))
        with self.assertRaises(ScheduleOverlapConflict):execute_series(self.context(self.plan('create_schedule_series',CreateSeriesArguments(
            **self.spec(start_at=self.start+timedelta(hours=3),end_at=self.start+timedelta(hours=4)).model_dump(),conflict_check_until=self.start+timedelta(days=10)))),self.factory)
        context=self.context(self.plan(args=CreateScheduleArguments(**self.args(start_at=self.start+timedelta(hours=3),end_at=None))))
        from agent.schedule_executor import execute_schedule
        with self.assertRaises(ScheduleOverlapConflict):execute_schedule(context,self.factory)
        with self.assertRaises(ScheduleOverlapConflict):self.apply(self.change(sid,CreateScheduleArguments(**self.args(
            start_at=self.start+timedelta(days=1),end_at=None))))
        self.assertEqual(self.counts_series(),(1,1,0,1))

    def test_r11_ownership_approval_scope_and_revisions(self):
        sid=self.series()
        self.assertEqual(self.client.get(f'/schedule-series/{sid}',params={'user_id':str(self.oid)}).status_code,403)
        with self.factory() as db:self.assertEqual(list_occurrences(db,self.oid,self.start,self.start+timedelta(days=2),series_id=sid),[])
        args=self.change(sid,CreateScheduleArguments(**self.args(start_at=self.start+timedelta(days=1,hours=2),end_at=None)))
        plan=self.plan('update_schedule_series',args)
        self.persist(plan)
        with self.assertRaises(Exception):common.execute_action(plan.action_id,self.uid)
        with self.assertRaises(ValidationError):CancelSeriesArguments(series_id=sid,expected_revision=1,scope='THIS_AND_FOLLOWING')
        with self.assertRaises(ValidationError):CancelSeriesArguments(**(self.target(sid)|{'occurrence_id':uuid4()}))
        self.apply(args)
        with self.assertRaises(ScheduleRevisionConflict):self.apply(args)
        with self.assertRaises(ScheduleRevisionConflict):self.apply(self.change(sid,args.replacement,expected_exception_revision=0))
        with self.assertRaises(ScheduleRevisionConflict):
            self.apply(UpdateSeriesArguments(**(self.target(sid,'ENTIRE_SERIES')|{'series_id':uuid4()}),
                replacement=self.spec(),conflict_check_until=self.start+timedelta(days=10)))
        saved=self.uid,self.cid,self.mid
        with self.factory() as db:
            conversation=models.Conversation(user_id=self.oid,title='Synthetic other account',metadata_={})
            db.add(conversation);db.flush()
            message=models.Message(user_id=self.oid,conversation_id=conversation.id,role='user',content='Synthetic recurring request',metadata_={})
            db.add(message);db.commit()
            self.uid,self.cid,self.mid=self.oid,conversation.id,message.id
        try:foreign=self.series()
        finally:self.uid,self.cid,self.mid=saved
        foreign_args=CancelSeriesArguments(**self.target(foreign,'ENTIRE_SERIES'))
        with self.assertRaises(ScheduleRevisionConflict):self.apply(foreign_args,cancel=True)
        self.assertEqual(self.client.get(f'/schedule-series/{foreign}',params={'user_id':str(self.uid)}).status_code,404)
        context=self.context(self.plan('cancel_schedule_series',CancelSeriesArguments(**self.target(sid,'ENTIRE_SERIES'))))
        with self.factory() as db:
            db.get(models.Message,self.mid).user_id=self.oid;db.commit()
        with self.assertRaises(ScheduleExecutionError):execute_series(context,self.factory)

    def test_r12_rollback_lost_finalize_retry_duplicate_and_stale(self):
        sid=self.series();before=self.counts_series()
        args=self.change(sid,CreateScheduleArguments(**self.args(start_at=self.start+timedelta(days=1,hours=2),end_at=None)))
        context=self.context(self.plan('update_schedule_series',args))
        def fail():raise RuntimeError('Synthetic commit boundary failure')
        with self.assertRaises(RuntimeError):execute_series(context,self.factory,before_commit=fail)
        self.assertEqual(self.counts_series(),before)
        result=execute_series(context,self.factory)
        lease=common.Lease(UUID(context.action_id),self.uid,context.tool_name,context.attempt_count)
        common._finish_failure(lease,RuntimeError('Synthetic finalize loss'))
        retried=common.execute_action(UUID(context.action_id),self.uid)
        self.assertEqual(retried.action.status,'completed')
        self.assertFalse(retried.action.result['data']['applied'])
        self.assertEqual(retried.action.result['data']['revision'],result.data['revision'])
        with self.assertRaises(ScheduleExecutionError):execute_series(context,self.factory)
        common.execute_action(UUID(context.action_id),self.uid)
        self.assertEqual(self.counts_series(),(1,1,1,2))

    def test_r13_bounded_api_and_no_ai_evidence_misattribution(self):
        sid=self.series()
        query={'from_at':self.start.isoformat(),'to_at':(self.start+timedelta(days=8)).isoformat(),'series_id':str(sid)}
        response=self.client.get(f'/users/{self.uid}/schedule-occurrences',params=query)
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json()),5)
        query['to_at']=(self.start+timedelta(days=400)).isoformat()
        self.assertEqual(self.client.get(f'/users/{self.uid}/schedule-occurrences',params=query).status_code,422)
        query['series_id']=str(uuid4())
        self.assertEqual(self.client.get(f'/users/{self.uid}/schedule-occurrences',params=query).status_code,404)
        self.apply(CancelSeriesArguments(**self.target(sid)),cancel=True)
        self.assertEqual(self.client.get(f'/users/{self.uid}/schedules').json(),[])
        with self.factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(Schedule)),0)
            self.assertEqual(db.get(models.Message,self.mid).content,'일정 생성 요청')
        self.assertEqual(self.client.get(f'/schedule-series/{sid}',params={'user_id':str(self.uid)}).status_code,200)

    def test_r14_schema_gateway_and_closed_background_schedule_path(self):
        from agent.schedule_contract import SCHEDULE_ARGUMENTS
        from agent.orchestrator import ORCHESTRATOR_OUTPUT_SCHEMA
        from agent.schemas import OrchestratorAction,OrchestratorResult
        import chat_agent_integration_service as integration
        choices=ORCHESTRATOR_OUTPUT_SCHEMA['properties']['actions']['items']['properties']['arguments']['anyOf']
        for name,model in SCHEDULE_ARGUMENTS.items():
            branch=next(b for b in choices if set(b.get('properties',{}))==set(model.model_fields))
            self.assertEqual(set(branch['required']),set(model.model_fields))
            self.assertNotIn('$ref',json.dumps(branch))
        args=CreateSeriesArguments(**self.spec().model_dump(),conflict_check_until=self.start+timedelta(days=10))
        routing=OrchestratorResult(needs_action=True,actions=[OrchestratorAction(type='schedule',intent='create_schedule_series',
            mode='execute',reason='Synthetic explicit plan',confidence=.95,requires_confirmation=True,execution_order=1,arguments=args)])
        with patch.object(integration,'retrieve_relevant_memories_safe',return_value=[]),patch.object(integration,'orchestrate_with_openai',return_value=routing):
            integration.run_chat_agent_integration(self.mid,uuid4())
        self.assertEqual(self.counts_series(),(0,0,0,0))
        with self.factory() as db:
            # Bound /chat Preview/Approval is tested in run_schedule_chat_tests.
            self.assertIsNone(db.scalar(select(AgentAction)))

    def test_r15_actual_alembic_0030_roundtrip_and_no_second_application(self):
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from alembic.runtime.environment import EnvironmentContext
        from alembic.migration import MigrationContext
        from sqlalchemy import inspect
        single=self.create()
        engine=create_engine('sqlite://',poolclass=StaticPool)
        @event.listens_for(engine,'connect')
        def setup(conn,rec):
            conn.execute('PRAGMA foreign_keys=ON')
            conn.create_function('gen_random_uuid',0,lambda:uuid4().hex)
            conn.create_function('now',0,lambda:datetime.now(timezone.utc).replace(tzinfo=None).isoformat(' '))
        config=Config();config.set_main_option('script_location',str(legacy.ROOT/'migrations'))
        script=ScriptDirectory.from_config(config)
        with engine.begin() as conn:
            old=(models.User,models.Conversation,models.Message,models.AgentAction,models.Schedule,models.ScheduleMutation,
                 models.ChatRequestRecord,models.Recommendation,models.Memory,models.MemoryEvidence,
                 models.MemoryUsePolicyEvent,models.MemoryUseDependency)
            database.Base.metadata.create_all(conn,tables=[m.__table__ for m in old])
            with self.factory() as source:
                for model in old:
                    for item in source.scalars(select(model)):
                        conn.execute(model.__table__.insert().values(**{c.name:getattr(item,model.__mapper__.get_property_by_column(c).key) for c in model.__table__.columns}))
            before=conn.execute(select(Schedule)).all()
            MigrationContext.configure(conn).stamp(script,'20261102_0029')
            def upgrade():
                with EnvironmentContext(config,script,fn=lambda rev,ctx:script._upgrade_revs('head',rev)) as env:
                    env.configure(connection=conn);env.run_migrations()
            upgrade()
            self.assertEqual(conn.execute(select(Schedule)).all(),before)
            tables=inspect(conn).get_table_names()
            self.assertIn('schedule_exceptions',tables)
            for model in (ScheduleSeries,ScheduleSegment,ScheduleException,ScheduleSeriesMutation):
                actual={fk['name'] for fk in inspect(conn).get_foreign_keys(model.__tablename__)}
                self.assertEqual(actual,{fk.name for fk in model.__table__.foreign_key_constraints})
                self.assertEqual(inspect(conn).get_pk_constraint(model.__tablename__)['name'],model.__table__.primary_key.name)
            upgrade()
            self.assertEqual(MigrationContext.configure(conn).get_current_heads(),('20261102_0030',))
        factory=sessionmaker(engine,expire_on_commit=False,autoflush=False)
        with patch.object(common,'SessionLocal',factory),patch.object(database,'SessionLocal',factory),patch.object(importlib.import_module('agent.create_schedule_executor'),'SessionLocal',factory):
            oldfactory=self.factory;self.factory=factory
            try:
                sid=self.series(self.spec(start_at=self.start+timedelta(hours=3),end_at=None))
                self.apply(CancelSeriesArguments(**self.target(sid)),cancel=True)
                self.assertEqual(len(self.rows(sid)),4)
            finally:self.factory=oldfactory
        engine.dispose()

    def test_r16_sqlite_independent_revision_race(self):
        with tempfile.TemporaryDirectory(prefix='noie-series-synthetic-') as folder:
            engine=legacy.engine_at('sqlite:///'+str(Path(folder)/'synthetic.db'),connect_args={'timeout':2,'check_same_thread':False})
            factory=sessionmaker(engine,expire_on_commit=False,autoflush=False)
            old=(models.User,models.Conversation,models.Message)
            with self.factory() as source,factory() as dest:
                for model in old:
                    for item in source.scalars(select(model)):
                        dest.execute(model.__table__.insert().values(**{c.name:getattr(item,model.__mapper__.get_property_by_column(c).key) for c in model.__table__.columns}))
                dest.commit()
            original=self.factory;self.factory=factory
            with patch.object(common,'SessionLocal',factory),patch.object(database,'SessionLocal',factory):
                try:
                    sid=self.series();target=self.target(sid)
                    update_args=self.change(sid,CreateScheduleArguments(**self.args(start_at=self.start+timedelta(days=1,hours=2),end_at=None)))
                    contexts=[self.context(self.plan('update_schedule_series',update_args)),self.context(self.plan('cancel_schedule_series',CancelSeriesArguments(**target)))]
                    barrier=threading.Barrier(2);results=[]
                    def worker(context):
                        try:results.append(execute_series(context,factory,before_apply=lambda:barrier.wait(timeout=5)))
                        except (ScheduleExecutionError,ScheduleRevisionConflict) as error:results.append(type(error).__name__)
                    threads=[threading.Thread(target=worker,args=(c,)) for c in contexts]
                    for t in threads:t.start()
                    for t in threads:t.join(timeout=10)
                    self.assertFalse(any(t.is_alive() for t in threads));self.assertEqual(len(results),2)
                    self.assertEqual(sum(not isinstance(x,str) for x in results),1)
                    with factory() as db:
                        self.assertEqual(db.get(ScheduleSeries,sid).revision,2)
                        self.assertEqual(db.scalar(select(func.count()).select_from(ScheduleSeriesMutation)),2)
                finally:self.factory=original
            engine.dispose()

    def test_r17_account_purge_owned_children_only(self):
        from account_lifecycle_service import purge_deleted_account,validate_inventory
        sid=self.series()
        self.apply(CancelSeriesArguments(**self.target(sid)),cancel=True)
        database.Base.metadata.create_all(self.engine)
        validate_inventory()
        with self.factory() as db:
            db.get(User,self.uid).deleted_at=self.now;db.commit()
            self.assertEqual(purge_deleted_account(db,self.uid),'purged')
            self.assertIsNotNone(db.get(User,self.oid))
            self.assertEqual(db.scalar(select(func.count()).select_from(ScheduleSeries)),0)
            self.assertEqual(db.scalar(select(func.count()).select_from(ScheduleException)),0)
            self.assertEqual(db.scalar(select(func.count()).select_from(ScheduleSeriesMutation)),0)
            self.assertEqual(purge_deleted_account(db,self.uid),'already_absent')


if __name__=='__main__':
    suite=unittest.TestSuite(Cases(name) for name in sorted(Cases.__dict__) if name.startswith('test_r'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps({'kind':'SYNTHETIC_SQLITE_REAL_RECURRENCE_AND_API','PASS':result.testsRun-len(result.failures)-len(result.errors),
                      'FAIL':len(result.failures),'ERROR':len(result.errors),'native_postgresql':'NOT_RUN','LLM':'NOT_RUN'}))
    raise SystemExit(not result.wasSuccessful())
