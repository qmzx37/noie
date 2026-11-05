"""Phase 15.1: actual services/API on synthetic SQLite; no network or live DB."""
import contextlib
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DATABASE_URL'] = ''
os.environ['NOIE_AUTH_ENABLED'] = 'false'
for key in ('OPENAI_API_KEY', 'SUPABASE_URL', 'SUPABASE_KEY', 'SUPABASE_SERVICE_ROLE_KEY'):
    os.environ.pop(key, None)
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
socket.create_connection = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('network forbidden'))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, event, select, func, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator
from sqlalchemy.schema import CreateColumn
import database
import models
from models import AgentAction, Conversation, Message, Schedule, ScheduleMutation, User
from agent.schedule_schemas import CreateScheduleArguments, UpdateScheduleArguments, CancelScheduleArguments
from agent.schedule_service import get_schedule, list_schedules, find_schedule_conflicts, ScheduleNotFoundError
from agent.schedule_executor import execute_schedule, ScheduleExecutionError, ScheduleRevisionConflict
from agent.executor_registry import ExecutorContext
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest, ToolExecutionPlan
from agent.action_schemas import PersistActionPlanRequest, ConfirmationRequest
from agent.action_service import persist_action_plan, confirm_action, ActionConflictError
import agent.executor_service as common
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal


@compiles(JSONB, 'sqlite')
def jsonb_sqlite(type_, compiler, **kwargs):
    return 'JSON'


@compiles(CreateColumn, 'sqlite')
def sqlite_defaults(element, compiler, **kwargs):
    return compiler.visit_create_column(element, **kwargs).replace("::jsonb", "")


class SQLiteUTC(TypeDecorator):
    """Fixture adapter only; PostgreSQL timestamp behavior is NOT being proved."""
    impl = DateTime
    cache_ok = True
    def process_bind_param(self, value, dialect):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value and value.tzinfo else value
    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


for table in database.Base.metadata.tables.values():
    for column in table.columns:
        if isinstance(column.type, DateTime):
            column.type = SQLiteUTC()


def engine_at(url, **kwargs):
    engine = create_engine(url, **kwargs)
    @event.listens_for(engine, 'connect')
    def setup(connection, record):
        connection.execute('PRAGMA foreign_keys=ON')
        connection.create_function('gen_random_uuid', 0, lambda: uuid4().hex)
        connection.create_function('now', 0, lambda: datetime.now(timezone.utc).replace(tzinfo=None).isoformat(' '))
    selected = (User, Conversation, Message, AgentAction, Schedule, ScheduleMutation,
                models.ScheduleSeries,models.ScheduleSegment,models.ScheduleException,models.ScheduleSeriesMutation,
                models.ChatRequestRecord, models.Recommendation, models.Memory, models.MemoryEvidence,
                models.MemoryUsePolicyEvent, models.MemoryUseDependency)
    database.Base.metadata.create_all(engine, tables=[model.__table__ for model in selected])
    return engine


class Cases(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.engine = engine_at('sqlite://', connect_args={'check_same_thread':False}, poolclass=StaticPool)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=False)
        for name in ('database','agent.create_schedule_executor','agent.executor_service','chat_agent_integration_service'):
            self.stack.enter_context(patch.object(importlib.import_module(name),'SessionLocal',self.factory))
        with self.factory() as db:
            user, other = User(name='__schedule_owner__',metadata_={}), User(name='__schedule_other__',metadata_={})
            db.add_all([user,other]); db.flush()
            conversation=Conversation(user_id=user.id,title='synthetic',metadata_={})
            db.add(conversation); db.flush()
            message=Message(user_id=user.id,conversation_id=conversation.id,role='user',
                            content='일정 생성 요청',metadata_={})
            db.add(message); db.commit()
            self.uid,self.oid,self.cid,self.mid=user.id,other.id,conversation.id,message.id
        self.now=datetime.now(timezone.utc)
        self.start=self.now+timedelta(days=4)
        app=FastAPI()
        from agent.schedule_router import router as schedule_router
        from agent.action_router import router as action_router
        app.include_router(schedule_router); app.include_router(action_router)
        def session():
            with self.factory() as db:
                yield db
        app.dependency_overrides[database.get_db]=session
        app.dependency_overrides[require_core_principal]=lambda:AuthPrincipal(self.uid)
        self.app,self.client=app,TestClient(app)

    def tearDown(self):
        self.client.close(); self.stack.close(); self.engine.dispose()

    def args(self, **changes):
        return dict(title='운동',start_at=self.start,end_at=self.start+timedelta(hours=1),location='체육관') | changes

    def plan(self, intent='create_schedule', args=None, *, action_id=None):
        value=CreateScheduleArguments(**self.args()) if args is None else args
        action=GatewayAction(action_id=action_id,type='schedule',intent=intent,mode='execute',reason='사용자 요청',
                             confidence=.95,requires_confirmation=False,execution_order=1,arguments=value)
        return create_tool_plan(ToolPlanRequest(actions=[action])).plans[0]

    def persist(self, plan):
        with self.factory() as db:
            return persist_action_plan(db,PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,
                message_id=self.mid,plans=[plan]))[0]

    def approve(self, action):
        with self.factory() as db:
            return confirm_action(db,action.action_id,ConfirmationRequest(user_id=self.uid,confirmation_id=action.confirmation_id))

    def context(self, plan):
        action=self.approve(self.persist(plan))
        _,lease=common._acquire_lease(action.action_id,self.uid)
        return ExecutorContext(str(lease.action_id),str(self.uid),lease.tool_name,lease.attempt_count)

    def create(self, **changes):
        plan=self.plan(args=CreateScheduleArguments(**self.args(**changes)))
        self.approve(self.persist(plan))
        result=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(result.action.status,'completed')
        with self.factory() as db:
            return db.scalar(select(Schedule).where(Schedule.agent_action_id==result.action.id))

    def change_args(self, row, **changes):
        return UpdateScheduleArguments(**self.args(),schedule_id=row.id,expected_revision=row.revision).model_copy(update=changes)

    def counts(self):
        with self.factory() as db:
            return tuple(db.scalar(select(func.count()).select_from(model)) for model in (Schedule,ScheduleMutation))

    def test_01_create_pending_approval_and_replay(self):
        plan=self.plan(); saved=self.persist(plan)
        self.assertEqual(saved.status,'pending_confirmation'); self.assertEqual(self.counts(),(0,0))
        with self.assertRaises(common.ExecutorConflictError): common.execute_action(plan.action_id,self.uid)
        self.approve(saved)
        first=common.execute_action(plan.action_id,self.uid)
        repeat=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(first.action.status,'completed'); self.assertFalse(repeat.executor_called)
        self.assertEqual(self.counts(),(1,0))

    def test_02_api_detail_list_update_cancel(self):
        row=self.create()
        response=self.client.get(f'/schedules/{row.id}',params={'user_id':str(self.uid)})
        self.assertEqual(response.status_code,200); self.assertEqual(response.json()['revision'],1)
        plan=self.plan('update_schedule',self.change_args(row,title='변경',location=None))
        body=PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,message_id=self.mid,plans=[plan])
        response=self.client.post('/agent/actions/plan',json=body.model_dump(mode='json'))
        self.assertEqual(response.status_code,201,response.text)
        action=response.json()[0]
        self.assertEqual(action['arguments']['title'],'변경')  # 승인 전 전체 목표 값
        self.assertEqual(self.client.post(f"/agent/actions/{plan.action_id}/confirm",json={'user_id':str(self.uid),'confirmation_id':action['confirmation_id']}).status_code,200)
        changed=self.client.post(f'/agent/actions/{plan.action_id}/execute',json={'user_id':str(self.uid)})
        self.assertEqual(changed.json()['action']['status'],'completed',changed.text)
        current=self.client.get(f'/schedules/{row.id}',params={'user_id':str(self.uid)}).json()
        self.assertEqual((current['title'],current['location'],current['revision']),('변경',None,2))
        cancel=self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=2))
        self.approve(self.persist(cancel)); outcome=common.execute_action(cancel.action_id,self.uid)
        self.assertEqual(outcome.action.status,'completed')
        self.assertEqual(self.client.get(f'/schedules/{row.id}',params={'user_id':str(self.uid)}).status_code,404)
        self.assertEqual(self.client.get(f'/users/{self.uid}/schedules').json(),[])
        included=self.client.get(f'/schedules/{row.id}',params={'user_id':str(self.uid),'include_cancelled':True})
        self.assertEqual(included.json()['status'],'cancelled'); self.assertEqual(included.json()['revision'],3)

    def test_03_range_timezone_and_invalid_period(self):
        row=self.create(start_at=datetime(2030,1,2,0,15,tzinfo=timezone(timedelta(hours=9))),end_at=None)
        query={'date_from':'2030-01-02'}
        self.assertEqual(len(self.client.get(f'/users/{self.uid}/schedules',params=query).json()),1)
        self.assertEqual(self.client.get(f'/users/{self.uid}/schedules',params={'date_from':'2030-01-03'}).json(),[])
        for bad in ({'from_at':'2030-01-01T00:00:00'}, {'date_from':'bad'},
                    {'date_from':'2030-01-02','date_to':'2030-01-01'},
                    {'date_from':'2030-01-02','timezone_name':'Unknown/Zone'}):
            self.assertEqual(self.client.get(f'/users/{self.uid}/schedules',params=bad).status_code,422)

    def test_04_missing_foreign_owner_and_deleted_conversation(self):
        row=self.create()
        self.assertEqual(self.client.get(f'/schedules/{uuid4()}',params={'user_id':str(self.uid)}).status_code,404)
        self.assertEqual(self.client.get(f'/schedules/{row.id}',params={'user_id':str(self.oid)}).status_code,403)
        with self.factory() as db:
            with self.assertRaises(ScheduleNotFoundError): get_schedule(db,row.id,self.oid)
            db.get(Conversation,self.cid).deleted_at=self.now; db.commit()
        self.assertEqual(self.client.get(f'/schedules/{row.id}',params={'user_id':str(self.uid)}).status_code,404)

    def test_05_foreign_target_and_source_message_blocked(self):
        row=self.create()
        with self.factory() as db:
            db.get(Schedule,row.id).user_id=self.oid; db.commit()
        context=self.context(self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1)))
        with self.assertRaises(ScheduleExecutionError): execute_schedule(context,self.factory)
        with self.factory() as db:
            db.get(Message,self.mid).user_id=self.oid; db.commit()
        context=self.context(self.plan(args=CreateScheduleArguments(**self.args(start_at=self.start+timedelta(days=1),end_at=None))))
        with self.assertRaises(ScheduleExecutionError): execute_schedule(context,self.factory)

    def test_06_schema_time_target_and_unknown_fields(self):
        for fields in ({'title':' '},{'start_at':'2030-01-01T12:00:00'},
                       {'end_at':self.start},{'recurrence':'daily'}):
            with self.assertRaises(ValidationError): CreateScheduleArguments(**(self.args()|fields))
        with self.assertRaises(ValidationError): CancelScheduleArguments(schedule_id=uuid4(),expected_revision=0)
        with self.assertRaises(ValidationError): self.plan('update_schedule',CreateScheduleArguments(**self.args()))
        with self.assertRaises(ValidationError): ToolExecutionPlan.model_validate(self.plan().model_dump()|{'requires_confirmation':False})

    def test_07_payload_idempotency_and_legacy_optional_location(self):
        plan=self.plan(); first=self.persist(plan); repeat=self.persist(plan)
        self.assertEqual(first.id,repeat.id)
        altered=plan.model_copy(update={'arguments':CreateScheduleArguments(**self.args(title='다른 요청'))})
        with self.assertRaises(ActionConflictError): self.persist(altered)
        with self.factory() as db:
            action=db.get(AgentAction,first.id); args=dict(action.arguments); args.pop('location')
            action.arguments=args; db.commit()
        equivalent=plan.model_copy(update={'arguments':CreateScheduleArguments(**self.args(location=None))})
        self.assertEqual(self.persist(equivalent).id,first.id)

    def test_08_conflicts_boundaries_unknown_end_and_cancelled(self):
        row=self.create()
        with self.factory() as db:
            self.assertEqual(len(find_schedule_conflicts(db,self.uid,self.start+timedelta(minutes=15),None)),1)
            self.assertEqual(find_schedule_conflicts(db,self.uid,self.start+timedelta(hours=1),None),[])
            self.assertEqual(find_schedule_conflicts(db,self.oid,self.start,None),[])
        context=self.context(self.plan())
        with self.assertRaises(ScheduleExecutionError): execute_schedule(context,self.factory)
        cancel=self.context(self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1)))
        execute_schedule(cancel,self.factory)
        self.assertEqual(self.create().status,'active')

    def test_09_repeated_cancel_and_creation_replay_do_not_restore(self):
        row=self.create()
        cancel=self.context(self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1)))
        first=execute_schedule(cancel,self.factory); replay=execute_schedule(cancel,self.factory)
        self.assertEqual(first.data['revision'],2); self.assertFalse(replay.data['applied'])
        another=self.context(self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=2)))
        with self.assertRaises(ScheduleRevisionConflict): execute_schedule(another,self.factory)
        self.assertEqual(self.counts(),(1,1))

    def test_10_failed_commit_rolls_back_schedule_and_history(self):
        row=self.create()
        context=self.context(self.plan('update_schedule',self.change_args(row,title='미저장')))
        def fail(): raise RuntimeError('synthetic controlled save fault')
        with self.assertRaises(RuntimeError): execute_schedule(context,self.factory,before_commit=fail)
        with self.factory() as db:
            current=db.get(Schedule,row.id)
            self.assertEqual((current.title,current.revision),('운동',1))
        self.assertEqual(self.counts(),(1,0))

    def test_11_lost_finalize_reuses_mutation_then_fences_old_attempt(self):
        row=self.create()
        plan=self.plan('update_schedule',self.change_args(row,title='완료된 변경'))
        context=self.context(plan)
        saved=execute_schedule(context,self.factory)
        with self.factory() as db:
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id))
            action.lease_expires_at=self.now-timedelta(seconds=1); db.commit()
        recovered=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(recovered.action.status,'completed')
        self.assertFalse(recovered.action.result['data']['applied'])
        self.assertEqual(saved.data['revision'],2); self.assertEqual(self.counts(),(1,1))
        with self.assertRaises(ScheduleExecutionError): execute_schedule(context,self.factory)

    def test_12_stale_revision_and_expired_attempt(self):
        row=self.create()
        first=self.context(self.plan('update_schedule',self.change_args(row,title='하나')))
        second=self.context(self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1)))
        execute_schedule(first,self.factory)
        with self.assertRaises(ScheduleRevisionConflict): execute_schedule(second,self.factory)
        with self.factory() as db:
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(second.action_id)))
            action.lease_expires_at=self.now-timedelta(seconds=1); db.commit()
        with self.assertRaises(ScheduleExecutionError): execute_schedule(second,self.factory)

    def test_13_unapproved_and_low_confidence(self):
        plan=self.plan(); action=self.persist(plan)
        forged=ExecutorContext(str(plan.action_id),str(self.uid),'create_schedule',0)
        with self.assertRaises(ScheduleExecutionError): execute_schedule(forged,self.factory)
        data=plan.model_dump(); data['status']='needs_review'; data['confidence']=.2
        low=ToolExecutionPlan.model_validate(data)
        self.assertTrue(low.requires_confirmation); self.assertEqual(self.counts(),(0,0))

    def test_14_current_timezone_and_adjacent_schema_contracts(self):
        from agent.orchestrator import schedule_time_context
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(schedule_time_context(self.now)['timezone'],'Asia/Seoul')
        with patch.dict(os.environ,{'NOIE_SCHEDULE_TIMEZONE':''}):
            self.assertIsNone(schedule_time_context(self.now)['timezone'])
        from account_lifecycle_service import validate_inventory
        validate_inventory()
        from agent.cognitive_state_schemas import RecordCognitiveStateArguments
        cognitive=RecordCognitiveStateArguments(focus=.2,confidence=.8)
        action=GatewayAction(type='cognitive_state',intent='record_cognitive_state',mode='record',
            confidence=.8,reason='합성 근거',requires_confirmation=False,execution_order=1,arguments=cognitive)
        self.assertEqual(create_tool_plan(ToolPlanRequest(actions=[action])).plans[0].tool_name,'record_cognitive_state')
        with self.assertRaises(ValidationError): GatewayAction.model_validate(action.model_dump()|{'arguments':self.args()})

    def test_15_mutation_source_not_misattributed_to_creation(self):
        row=self.create()
        from memory_use_policy_service import schedule_source_predicate
        with self.factory() as db:
            self.assertIsNotNone(db.scalar(select(Schedule).where(Schedule.id==row.id,
                schedule_source_predicate(self.uid,self.now+timedelta(days=1)))))
        context=self.context(self.plan('update_schedule',self.change_args(row,title='새 근거')))
        execute_schedule(context,self.factory)
        with self.factory() as db:
            self.assertIsNone(db.scalar(select(Schedule).where(Schedule.id==row.id,
                schedule_source_predicate(self.uid,self.now+timedelta(days=1)))))
            self.assertEqual(get_schedule(db,row.id,self.uid).title,'새 근거')

    def test_16_sqlite_independent_connections_update_cancel_race(self):
        with tempfile.TemporaryDirectory(prefix='noie-schedule-synthetic-') as directory:
            engine=engine_at('sqlite:///'+str(Path(directory)/'synthetic.db'),connect_args={'check_same_thread':False,'timeout':2})
            factory=sessionmaker(bind=engine,expire_on_commit=False)
            with self.factory() as src,factory() as dst:
                # Fixture rows, not mocked executors or changed model outputs.
                for model in (User,Conversation,Message):
                    for item in src.scalars(select(model)).all():
                        dst.add(model(**{c.key:getattr(item,c.key) for c in model.__mapper__.column_attrs}))
                dst.commit()
            with patch.object(importlib.import_module('agent.create_schedule_executor'),'SessionLocal',factory),patch.object(common,'SessionLocal',factory):
                plan=self.plan()
                with factory() as db:
                    action=persist_action_plan(db,PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,message_id=self.mid,plans=[plan]))[0]
                    confirm_action(db,plan.action_id,ConfirmationRequest(user_id=self.uid,confirmation_id=action.confirmation_id))
                created=common.execute_action(plan.action_id,self.uid)
                with factory() as db:
                    row=db.scalar(select(Schedule))
                contexts=[]
                for intent,args in [('update_schedule',self.change_args(row,title='경쟁 변경')),
                                    ('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1))]:
                    plan=self.plan(intent,args)
                    with factory() as db:
                        action=persist_action_plan(db,PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,message_id=self.mid,plans=[plan]))[0]
                        confirm_action(db,plan.action_id,ConfirmationRequest(user_id=self.uid,confirmation_id=action.confirmation_id))
                    _,lease=common._acquire_lease(plan.action_id,self.uid)
                    contexts.append(ExecutorContext(str(plan.action_id),str(self.uid),intent,lease.attempt_count))
                barrier=threading.Barrier(2); outcomes=[]
                def worker(context):
                    try: outcomes.append(execute_schedule(context,factory,before_apply=lambda:barrier.wait(timeout=5)))
                    except Exception as error: outcomes.append(type(error).__name__)
                threads=[threading.Thread(target=worker,args=(c,)) for c in contexts]
                for t in threads:t.start()
                for t in threads:t.join(timeout=10)
                self.assertFalse(any(t.is_alive() for t in threads)); self.assertEqual(len(outcomes),2)
                self.assertEqual(sum(not isinstance(v,str) for v in outcomes),1)
                with factory() as db:
                    self.assertEqual(db.scalar(select(Schedule)).revision,2)
                    self.assertEqual(db.scalar(select(func.count()).select_from(ScheduleMutation)),1)
            engine.dispose()

    def test_17_background_schedule_plans_closed_and_fabricated_target_rejected(self):
        import chat_agent_integration_service as integration
        from agent.schemas import OrchestratorAction, OrchestratorResult
        def routing(intent,args):
            return OrchestratorResult(needs_action=True,actions=[OrchestratorAction(type='schedule',
                intent=intent,mode='execute',reason='synthetic explicit request',confidence=.95,
                requires_confirmation=True,execution_order=1,arguments=args)])
        with patch.object(integration,'retrieve_relevant_memories_safe',return_value=[]), \
             patch.object(integration,'orchestrate_with_openai',return_value=routing('create_schedule',CreateScheduleArguments(**self.args()))):
            integration.run_chat_agent_integration(self.mid,uuid4())
        with self.factory() as db:
            # The old unbound background path is retired; /chat uses bound previews.
            self.assertEqual(db.scalar(select(func.count()).select_from(AgentAction)),0)
        self.assertEqual(self.counts(),(0,0))
        fake=CancelScheduleArguments(schedule_id=uuid4(),expected_revision=1)
        with patch.object(integration,'retrieve_relevant_memories_safe',return_value=[]), \
             patch.object(integration,'orchestrate_with_openai',return_value=routing('delete_schedule',fake)):
            integration.run_chat_agent_integration(self.mid,uuid4())
        with self.factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(AgentAction)),0)

    def test_18_migration_from_legacy_rows_and_single_head(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from sqlalchemy import text, inspect
        legacy=self.create()
        engine=create_engine('sqlite://',poolclass=StaticPool)
        @event.listens_for(engine,'connect')
        def functions(conn,record):
            conn.execute('PRAGMA foreign_keys=ON')
            conn.create_function('gen_random_uuid',0,lambda:uuid4().hex)
            conn.create_function('now',0,lambda:datetime.now(timezone.utc).replace(tzinfo=None).isoformat(' '))
        def migration(filename):
            spec=importlib.util.spec_from_file_location('migration_'+filename,ROOT/'migrations/versions'/filename)
            module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            return module
        with engine.begin() as conn:
            database.Base.metadata.create_all(conn,tables=[m.__table__ for m in (User,Conversation,Message,AgentAction)])
            with self.factory() as source:
                for model in (User,Conversation,Message,AgentAction):
                    for item in source.scalars(select(model)).all():
                        values={column.name:getattr(item,model.__mapper__.get_property_by_column(column).key)
                                for column in model.__table__.columns}
                        conn.execute(model.__table__.insert().values(**values))
            context=MigrationContext.configure(conn)
            with Operations.context(context):
                migration('20261003_0012_add_schedules.py').upgrade()
                conn.execute(text("INSERT INTO schedules(id,user_id,agent_action_id,title,start_at,source,metadata) VALUES(:id,:u,:a,'legacy','2030-01-01 10:00:00','orchestrator','{}')"),
                             {'id':uuid4().hex,'u':self.uid.hex,'a':legacy.agent_action_id.hex})
                migration('20261102_0029_schedule_crud.py').upgrade()
            row=conn.execute(text('SELECT title,status,revision,location,cancelled_at FROM schedules')).one()
            self.assertEqual(tuple(row),('legacy','active',1,None,None))
            self.assertIn('schedule_mutations',inspect(conn).get_table_names())
        engine.dispose()
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        config=Config(); config.set_main_option('script_location',str(ROOT/'migrations'))
        self.assertEqual(ScriptDirectory.from_config(config).get_heads(),['20261102_0030'])

    def test_19_neighbour_schemas_and_recorded_history_not_rewritten(self):
        from agent.relationship_schemas import RecordRelationshipArguments, RelationshipRecord
        from agent.schemas import OrchestratorAction
        args=RecordRelationshipArguments(records=[RelationshipRecord(person_label='헬스장 형',identity_kind='temporary',
            record_kind='observation',relationship_statement='헬스장 형이 운동을 도와줬어.',temporal_scope='current',confidence=.8)])
        action=OrchestratorAction(type='relationship',intent='record_relationship_event',mode='record',
            reason='합성 경험',confidence=.8,requires_confirmation=False,execution_order=1,arguments=args)
        self.assertEqual(GatewayAction.model_validate(action.model_dump()).arguments,args)
        row=self.create()
        with self.factory() as db:
            origin=db.get(AgentAction,row.agent_action_id).arguments.copy()
            source=db.get(Message,self.mid).content
        context=self.context(self.plan('update_schedule',self.change_args(row,title='변경 후')))
        execute_schedule(context,self.factory)
        with self.factory() as db:
            self.assertEqual(db.get(AgentAction,row.agent_action_id).arguments,origin)
            self.assertEqual(db.get(Message,self.mid).content,source)

    def test_20_creation_rollback_and_legacy_validation(self):
        context=self.context(self.plan())
        def fail(): raise RuntimeError('synthetic controlled insertion failure')
        with self.assertRaises(RuntimeError): execute_schedule(context,self.factory,before_commit=fail)
        self.assertEqual(self.counts(),(0,0))
        spec=importlib.util.spec_from_file_location('legacy_schedule_checks',ROOT/'evals/run_schedule_tests.py')
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        module.run_validation()

    def test_21_failed_action_retry_preserves_cancelled_result(self):
        row=self.create()
        plan=self.plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=1))
        context=self.context(plan)
        original=execute_schedule(context,self.factory)
        lease=common.Lease(UUID(context.action_id),self.uid,context.tool_name,context.attempt_count)
        failed,fenced=common._finish_failure(lease,RuntimeError('synthetic finalize failure'))
        self.assertFalse(fenced); self.assertEqual(failed.status,'failed')
        recovered=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(recovered.action.status,'completed')
        self.assertEqual(recovered.action.result['data']['schedule_id'],original.data['schedule_id'])
        self.assertEqual(recovered.action.result['data']['revision'],2)
        self.assertFalse(recovered.action.result['data']['applied'])
        self.assertEqual(self.counts(),(1,1))

    def test_22_time_location_change_and_inactive_owner(self):
        from sqlalchemy.dialects import postgresql
        from agent.schedule_service import _visible_schedules
        locking = _visible_schedules(self.uid, include_cancelled=True).with_for_update(of=Schedule)
        self.assertTrue(str(locking.compile(dialect=postgresql.dialect())).endswith('FOR UPDATE OF schedules'))
        row=self.create()
        changed=self.change_args(row,start_at=self.start+timedelta(days=1),end_at=None,location='새 장소')
        execute_schedule(self.context(self.plan('update_schedule',changed)),self.factory)
        with self.factory() as db:
            current=get_schedule(db,row.id,self.uid)
            self.assertEqual((current.start_at,current.end_at,current.location),(changed.start_at,None,'새 장소'))
            db.get(User,self.uid).deleted_at=self.now; db.commit()
            with self.assertRaises(ScheduleNotFoundError): list_schedules(db,self.uid,50)
        with self.assertRaises(Exception):
            common.execute_action(self.plan().action_id,self.uid)

    def test_23_orchestrator_schedule_output_matches_server_fields(self):
        from agent.orchestrator import ORCHESTRATOR_OUTPUT_SCHEMA
        from agent.schedule_schemas import SCHEDULE_ARGUMENTS
        choices=ORCHESTRATOR_OUTPUT_SCHEMA['properties']['actions']['items']['properties']['arguments']['anyOf']
        for model in SCHEDULE_ARGUMENTS.values():
            fields=set(model.model_fields)
            branch=next(item for item in choices if set(item.get('properties',{}))==fields)
            self.assertEqual(set(branch['required']),fields)
            self.assertFalse(branch['additionalProperties'])
            if 'schedule_id' in fields:
                self.assertIn('pattern',branch['properties']['schedule_id'])
            if 'location' in fields:
                self.assertEqual(branch['properties']['location']['anyOf'][1],{'type':'null'})


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Cases))
    summary={'kind':'SYNTHETIC_SQLITE_AND_INPROCESS_API','PASS':result.testsRun-len(result.failures)-len(result.errors),
             'FAIL':len(result.failures),'ERROR':len(result.errors),'native_postgresql':'NOT_RUN','LLM':'NOT_RUN'}
    print(json.dumps(summary))
    raise SystemExit(not result.wasSuccessful())
