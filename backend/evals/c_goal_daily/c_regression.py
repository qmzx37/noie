"""Focused C Record/inspection tests on preserved synthetic RAM fixtures."""
import contextlib
from dataclasses import replace
from datetime import datetime,timezone
import importlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from uuid import UUID,uuid4
from unittest.mock import patch

TEST_ROOT=Path(__file__).resolve().parent
ROOT=Path(os.environ['NOIE_C_TEST_OUTPUT']).resolve(strict=True)
if not ROOT.is_dir() or not (ROOT/'results').is_dir():
    raise RuntimeError('ISOLATED_TEST_OUTPUT_REQUIRED')
sys.path[:0]=[str(TEST_ROOT),str(TEST_ROOT.parent/'b_reuse')]
import public_action_regression as previous
prior=previous.prior
from sqlalchemy import select,event
from sqlalchemy.orm.attributes import flag_modified
from fastapi import HTTPException
from models import DreamGoal,DailyLifeEvent,AgentAction,Message,Conversation,User
from agent.tool_schemas import GatewayAction,ToolPlanRequest
from agent.tool_gateway import create_tool_plan
from agent.action_service import ActionConflictError
from agent.executor_registry import ExecutorContext,get_executor,register_executor
from agent import executor_service as common
goal=importlib.import_module('agent.record_dream_goal_executor')
daily=importlib.import_module('agent.record_daily_trace_executor')
SPECS={
 'G':dict(kind='dream_goal',tool='record_dream_goal',model=DreamGoal,module=goal,error=goal.RecordDreamGoalError,key='dream_goal_id',
          args={'statement':'Keep learning','kind':'goal'},field='statement'),
 'D':dict(kind='daily_life',tool='record_daily_trace',model=DailyLifeEvent,module=daily,error=daily.RecordDailyTraceError,key='daily_event_id',
          args={'summary':'Reported exercise','category':None},field='summary')}


class Cases(previous.Cases):
    def setUp(self):
        super().setUp()
        import database
        from models import DailyLifeEventRevision
        database.Base.metadata.create_all(self.engine,tables=[DreamGoal.__table__,DailyLifeEvent.__table__,DailyLifeEventRevision.__table__])
        for module in (goal,daily):self.stack.enter_context(patch.object(module,'SessionLocal',self.factory))

    def fingerprint(self):
        base=super().fingerprint()
        with self.factory() as db:
            rows={m.__tablename__:{str(r['id']):dict(r) for r in db.execute(m.__table__.select()).mappings()} for m in (DreamGoal,DailyLifeEvent,User)}
        return prior.digest({'base':base,'extra':rows})

    def domain_rows(self):
        rows=super().domain_rows()
        with self.factory() as db:
            rows.update({m.__tablename__:{str(r['id']):dict(r) for r in db.execute(m.__table__.select()).mappings()}
                         for m in (DreamGoal,DailyLifeEvent)})
        return rows

    def c_plan(self,code,*,action_id=None,args=None):
        spec=SPECS[code]
        return create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type=spec['kind'],intent=spec['tool'],mode='record',
            reason='synthetic C test',confidence=.95,requires_confirmation=False,execution_order=1,action_id=action_id,
            arguments=spec['args'] if args is None else args)])).plans[0]

    def c_row(self,code,*,completed=False,nullable=False,content='오늘 운동했어'):
        spec=SPECS[code];plan=self.c_plan(code);mid=None if nullable else self.message(content)
        self.save_state(plan,mid,None if nullable else self.cid)
        if completed:
            result=common.execute_action(plan.action_id,self.uid);self.assertEqual(result.action.status,'completed')
            return plan,mid,None,UUID(result.action.result['data'][spec['key']])
        _,lease=common._acquire_lease(plan.action_id,self.uid)
        context=ExecutorContext(str(plan.action_id),str(self.uid),spec['tool'],lease.attempt_count)
        result=getattr(spec['module'],spec['tool']+'_executor')(context)
        return plan,mid,(context,lease),UUID(result.data[spec['key']])

    def mutate_c(self,code,scenario,plan,mid,rid):
        spec=SPECS[code]
        with self.factory() as db:
            row=db.get(spec['model'],rid)
            if scenario=='owner':row.user_id=self.oid
            elif scenario=='conversation':
                conv=Conversation(user_id=self.uid,title='other synthetic',metadata_={});db.add(conv);db.flush();row.conversation_id=conv.id
            elif scenario=='message':row.message_id=self.mid
            elif scenario=='payload':setattr(row,spec['field'],'Changed synthetic payload')
            else:
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id));value=json.loads(json.dumps(action.result))
                value['data'][spec['key'] if scenario=='result_id' else 'recorded']=str(uuid4()) if scenario=='result_id' else 1
                action.result=value;flag_modified(action,'result')
            db.commit()

    def c_case(self,code,scenario):
        spec=SPECS[code];function=getattr(spec['module'],spec['tool']+'_executor')
        if scenario.startswith('reuse_'):
            plan,mid,(context,lease),rid=self.c_row(code)
            if scenario=='reuse_context':context=replace(context,tool_name='test_success_tool')
            elif scenario!='reuse_normal':self.mutate_c(code,scenario[6:],plan,mid,rid)
            before=self.fingerprint()
            if scenario=='reuse_normal':self.assertFalse(function(context).data['recorded'])
            else:
                with self.assertRaises(spec['error']):function(context)
            self.assertEqual(self.fingerprint(),before);return
        if scenario.startswith('cache_'):
            plan,mid,_,rid=self.c_row(code,completed=True)
            if scenario!='cache_normal':self.mutate_c(code,scenario[6:],plan,mid,rid)
            before=self.fingerprint()
            if scenario=='cache_normal':self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
            else:
                with self.assertRaises(common.ExecutorConflictError):common.execute_action(plan.action_id,self.uid)
            self.assertEqual(self.fingerprint(),before);return
        if scenario.startswith('plan_'):
            plan,mid,_,rid=self.c_row(code,completed=True);args=dict(spec['args'])
            if scenario=='plan_payload':args[spec['field']]='Changed synthetic request'
            elif scenario=='plan_message':mid=self.message('Another synthetic source')
            changed=self.c_plan(code,action_id=plan.action_id,args=args);before=self.fingerprint()
            if scenario=='plan_normal':self.assertEqual(self.save_state(changed,mid,self.cid).action_id,plan.action_id)
            else:
                with self.assertRaises(ActionConflictError):self.save_state(changed,mid,self.cid)
            self.assertEqual(self.fingerprint(),before);return
        if scenario=='nullable':
            plan,_,_,rid=self.c_row(code,completed=True,nullable=True)
            self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
            with self.factory() as db:self.assertIsNone(db.get(spec['model'],rid).message_id)
            return
        if scenario in ('finalize_loss','failed_corrupt'):
            plan,mid,(context,lease),rid=self.c_row(code)
            common._finish_failure(lease,RuntimeError('synthetic finalize loss'))
            if scenario=='failed_corrupt':self.mutate_c(code,'payload',plan,mid,rid)
            before=self.domain_rows();result=common.execute_action(plan.action_id,self.uid)
            self.assertEqual(result.action.status,'failed' if scenario=='failed_corrupt' else 'completed')
            if scenario=='finalize_loss':self.assertFalse(result.action.result['data']['recorded'])
            else:self.assertIsNone(result.action.result)
            self.assertEqual(self.domain_rows(),before);return
        if scenario=='rollback_retry':
            plan=self.c_plan(code);self.save_state(plan,self.message('Synthetic source'),self.cid)
            original=get_executor(spec['tool']);hits=[]
            def fail():hits.append(1);raise RuntimeError('synthetic C precommit')
            before=self.domain_rows()
            try:
                register_executor(spec['tool'],lambda c:function(c,before_commit=fail))
                result=common.execute_action(plan.action_id,self.uid);self.assertEqual(result.action.status,'failed')
                with self.factory() as db:self.assertIsNone(db.scalar(select(spec['model']).where(spec['model'].agent_action_id==result.action.id)))
                self.assertEqual(self.domain_rows(),before)
                register_executor(spec['tool'],original);self.assertEqual(common.execute_action(plan.action_id,self.uid).action.status,'completed')
                self.assertEqual(hits,[1]);self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
            finally:register_executor(spec['tool'],original)
            return
        raise AssertionError('unknown C scenario')

    def c_pair(self,*,content='오늘 운동했어',nullable=None):
        gp,gm,_,gid=self.c_row('G',completed=True,nullable=nullable=='G',content='A declared long term goal')
        dp,dm,_,did=self.c_row('D',completed=True,nullable=nullable=='D',content=content)
        return gid,did,gm,dm

    def read_c(self,gid,did,principal=None,*,anonymous=False):
        from agent.goal_daily_evidence import inspect_goal_daily_evidence
        before=self.fingerprint();dml=[]
        def trap(conn,cursor,statement,parameters,context,many):
            if statement.lstrip().split()[0].upper() in {'INSERT','UPDATE','DELETE'}:
                dml.append(1);raise AssertionError('READER_DML_FORBIDDEN')
        event.listen(self.engine,'before_cursor_execute',trap)
        try:return inspect_goal_daily_evidence(self.factory,None if anonymous else (principal or prior.AuthPrincipal(self.uid)),gid,did)
        finally:
            event.remove(self.engine,'before_cursor_execute',trap)
            self.assertEqual(dml,[]);self.assertEqual(self.fingerprint(),before)
            with self.factory() as db:self.assertEqual(db.connection().exec_driver_sql('PRAGMA query_only').scalar(),0)
            self.observations.update(reader_DML=0,data_unchanged=True,query_only_restored=True)

    def test_I01_owned_read_only_example(self):
        gid,did,gm,dm=self.c_pair();result=self.read_c(gid,did)
        self.assertEqual(result.status,'verified_read_only');self.assertEqual(result.behaviors.behaviors[0].status,'performed')
        self.assertEqual(result.goal.id,gid);self.assertEqual(result.daily.id,did)
        self.assertIsNone(result.progress_value);self.assertIsNone(result.completion_claim)
        self.assertFalse(result.writes or result.model_allowed or result.execution_allowed)
        with self.factory() as db:self.assertEqual(result.daily.source.observed_at,db.get(Message,dm).created_at)
        with (ROOT/'results'/f'{sys.argv[1]}-example.json').open('x',encoding='utf8') as file:json.dump(result.model_dump(mode='json'),file,indent=2)

    def test_I02_six_statuses_not_promoted(self):
        cases=[('오늘 운동했어','performed'),('지금 운동하고 있어','ongoing'),('내일 운동할 거야','intended'),
               ('운동하고 싶어','desired'),('오늘 운동 안 했어','not_performed'),('운동할까?','candidate')]
        for content,status in cases:
            with self.subTest(status=status):
                gid,did,_,_=self.c_pair(content=content);result=self.read_c(gid,did)
                self.assertEqual([v.status for v in result.behaviors.behaviors],[status]);self.assertIsNone(result.progress_value)
                self.assertIsNone(result.behaviors.behaviors[0].confidence)

    def test_I03_anonymous_before_queries(self):
        from agent.goal_daily_evidence import inspect_goal_daily_evidence
        queries=[]
        def factory():queries.append(1);raise AssertionError('MUST_NOT_QUERY')
        for principal in [None,self.uid,object()]:
            with self.assertRaises(HTTPException) as error:inspect_goal_daily_evidence(factory,principal,uuid4(),uuid4())
            self.assertEqual(error.exception.status_code,401)
        self.assertEqual(queries,[])

    def test_I04_foreign_missing_and_invalid(self):
        gid,did,_,_=self.c_pair()
        for g,d,p,code in [(gid,did,prior.AuthPrincipal(self.oid),404),(uuid4(),did,None,404),(gid,uuid4(),None,404),(str(gid),did,None,422)]:
            with self.assertRaises(HTTPException) as error:self.read_c(g,d,p)
            self.assertEqual(error.exception.status_code,code)

    def test_I05_inactive_user_and_conversation(self):
        gid,did,_,_=self.c_pair()
        with self.factory() as db:db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc);db.commit()
        with self.assertRaises(HTTPException) as error:self.read_c(gid,did)
        self.assertEqual(error.exception.status_code,404)
        with self.factory() as db:
            db.get(Conversation,self.cid).deleted_at=None;db.get(User,self.uid).deleted_at=datetime.now(timezone.utc);db.commit()
        with self.assertRaises(HTTPException) as error:self.read_c(gid,did)
        self.assertEqual(error.exception.status_code,404)

    def test_I06_corrupt_source_and_payload(self):
        for code,scenario in [('G','owner'),('D','conversation'),('G','payload'),('D','result_id')]:
            with self.subTest(code=code,scenario=scenario):
                gid,did,gm,dm=self.c_pair();rid=gid if code=='G' else did
                with self.factory() as db:action=db.get(AgentAction,db.get(SPECS[code]['model'],rid).agent_action_id)
                self.mutate_c(code,scenario,action,gm if code=='G' else dm,rid)
                with self.assertRaises(HTTPException) as error:self.read_c(gid,did)
                self.assertEqual(error.exception.status_code,404)
        gid,did,gm,dm=self.c_pair()
        with self.factory() as db:db.get(Message,dm).role='assistant';db.commit()
        with self.assertRaises(HTTPException) as error:self.read_c(gid,did)
        self.assertEqual(error.exception.status_code,404)

    def test_I07_nullable_or_unfinished_unverifiable(self):
        for code in ('G','D'):
            gid,did,_,_=self.c_pair(nullable=code);result=self.read_c(gid,did)
            self.assertEqual(result.status,'unverifiable');self.assertIsNone(result.behaviors)
        gid,did,_,_=self.c_pair()
        with self.factory() as db:
            action=db.get(AgentAction,db.get(DreamGoal,gid).agent_action_id);action.status='failed';db.commit()
        result=self.read_c(gid,did);self.assertEqual(result.status,'unverifiable');self.assertIsNone(result.progress_value)

    def test_I08_same_owner_cross_conversation(self):
        _,_,_,gid=self.c_row('G',completed=True)
        old=self.cid
        with self.factory() as db:
            other=Conversation(user_id=self.uid,title='second owned conversation',metadata_={});db.add(other);db.commit();self.cid=other.id
        try:_,_,_,did=self.c_row('D',completed=True)
        finally:self.cid=old
        result=self.read_c(gid,did);self.assertEqual(result.status,'verified_read_only')
        self.assertNotEqual(result.goal.source.conversation_id,result.daily.source.conversation_id)

    def test_I09_unsupported_is_not_empty_progress(self):
        gid,did,_,_=self.c_pair(content='A synthetic unrecognized narrative')
        result=self.read_c(gid,did);self.assertEqual(result.status,'no_explicit_behavior')
        self.assertEqual(result.behaviors.behaviors,[]);self.assertIsNone(result.progress_value)

    def test_I10_privacy_abstains(self):
        from memory_privacy import automatic_memory_allowed
        content='내 비밀번호는 synthetic-test-password야'
        self.assertFalse(automatic_memory_allowed(content))
        gid,did,_,_=self.c_pair(content=content);result=self.read_c(gid,did)
        self.assertEqual(result.status,'privacy_restricted');self.assertIsNone(result.daily);self.assertIsNone(result.behaviors)

    def test_I11_existing_policy_revocation(self):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        gid,did,_,dm=self.c_pair();self.assertEqual(self.read_c(gid,did).status,'verified_read_only')
        with self.factory() as db:
            source=db.get(Message,dm);memory=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=dm));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,prior.AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        with self.assertRaises(HTTPException) as error:self.read_c(gid,did)
        self.assertEqual(error.exception.status_code,403)

    def test_I12_database_error_is_safe_503(self):
        from sqlalchemy.exc import OperationalError
        gid,did,_,_=self.c_pair()
        with patch('agent.goal_daily_evidence.readonly_session',side_effect=OperationalError('synthetic',None,RuntimeError('not logged'))):
            with self.assertRaises(HTTPException) as error:self.read_c(gid,did)
        self.assertEqual(error.exception.status_code,503);self.assertEqual(error.exception.detail,'Evidence is unavailable')

    def test_I13_capability_and_registry_guards(self):
        from agent.tool_registry import find_tool
        from pydantic import ValidationError
        gid,did,_,_=self.c_pair();result=self.read_c(gid,did)
        for values in ({'progress_value':10},{'completion_claim':True},{'writes':True},{'model_allowed':True},{'execution_allowed':True}):
            with self.assertRaises(ValidationError):type(result).model_validate({**result.model_dump(),**values})
        self.assertFalse(find_tool('dream_goal','update_dream_progress').implemented)
        self.assertFalse(find_tool('dream_goal','confirm_action_dream_link').implemented)

    def test_I14_original_get_owner_contracts(self):
        from agent.dream_goal_event_router import get_dream_goal_by_id
        from agent.daily_life_event_router import get_daily_life_event_by_id
        gid,did,_,_=self.c_pair()
        for function,ident in [(get_dream_goal_by_id,gid),(get_daily_life_event_by_id,did)]:
            with self.factory() as db:
                self.assertEqual(function(ident,user_id=self.uid,principal=prior.AuthPrincipal(self.uid),db=db).id,ident)
                with self.assertRaises(HTTPException) as error:function(ident,user_id=self.oid,principal=prior.AuthPrincipal(self.oid),db=db)
                self.assertEqual(error.exception.status_code,404)

    def test_I15_cumulative_seven_domains_read_only(self):
        self.five_domain_request();before=self.domain_rows()
        gid,did,_,_=self.c_pair();controls=self.domain_rows()
        self.assertEqual(self.read_c(gid,did).status,'verified_read_only')
        self.assertEqual(self.domain_rows(),controls)
        for table,rows in before.items():
            for ident,row in rows.items():self.assertEqual(controls[table][ident],row)
        self.observations.update(domains=7,original_B_rows_preserved=True)

    def test_I16_c_failures_preserve_seven_domain_controls(self):
        self.five_domain_request();self.c_pair();controls=self.domain_rows();observed=[]
        for code,spec in SPECS.items():
            plan=self.c_plan(code);self.save_state(plan,self.message('Synthetic new record attempt'),self.cid)
            function=getattr(spec['module'],spec['tool']+'_executor');original=get_executor(spec['tool']);hits=[]
            def fail():hits.append(1);raise RuntimeError('synthetic C integration fault')
            try:
                register_executor(spec['tool'],lambda c:function(c,before_commit=fail))
                self.assertEqual(common.execute_action(plan.action_id,self.uid).action.status,'failed')
                self.assertEqual(hits,[1]);self.assertEqual(self.domain_rows(),controls)
                register_executor(spec['tool'],original)
                self.assertEqual(common.execute_action(plan.action_id,self.uid).action.status,'completed')
                after=self.domain_rows()
                for table,rows in controls.items():
                    for ident,row in rows.items():self.assertEqual(after[table][ident],row)
                controls=after;self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
                observed.append(code)
            finally:register_executor(spec['tool'],original)
        self.observations.update(domains=7,precommit_fault_each=1,explicit_retry_each=1,old_rows_preserved=True,record_domains=observed)

    def test_P01_goal_classification_binding(self):self.c_classification('G')
    def test_P02_daily_classification_binding(self):self.c_classification('D')

    def c_classification(self,code):
        plan,mid,_,_=self.c_row(code,completed=True)
        values=plan.model_dump(mode='json');values.update(tool_name='test_success_tool',intent='test_success_tool',action_type='cognitive_state')
        changed=type(plan).model_validate(values);before=self.fingerprint()
        with self.assertRaises(ActionConflictError):self.save_state(changed,mid,self.cid)
        self.assertEqual(self.fingerprint(),before)

    def test_P03_goal_completed_corrupt_reregister(self):self.c_corrupt_reregister('G')
    def test_P04_daily_completed_corrupt_reregister(self):self.c_corrupt_reregister('D')

    def c_corrupt_reregister(self,code):
        plan,mid,_,rid=self.c_row(code,completed=True);self.mutate_c(code,'owner',plan,mid,rid);before=self.fingerprint()
        with self.assertRaises(ActionConflictError):self.save_state(plan,mid,self.cid)
        self.assertEqual(self.fingerprint(),before)

    def test_P05_existing_public_error_responses(self):
        from agent.action_router import post_action_plan,post_execute_action
        from agent.action_schemas import PersistActionPlanRequest,ExecuteActionRequest
        for code in SPECS:
            plan,mid,_,rid=self.c_row(code,completed=True);args=dict(SPECS[code]['args']);args[SPECS[code]['field']]='Changed request'
            changed=self.c_plan(code,action_id=plan.action_id,args=args)
            with self.factory() as db:
                with self.assertRaises(HTTPException) as error:post_action_plan(PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,message_id=mid,plans=[changed]),principal=prior.AuthPrincipal(self.uid),db=db)
                self.assertEqual(error.exception.status_code,409)
            self.mutate_c(code,'result_id',plan,mid,rid)
            for claimed,principal,status in [(self.uid,self.uid,409),(self.uid,self.oid,403),(self.oid,self.oid,404)]:
                with self.assertRaises(HTTPException) as error:post_execute_action(plan.action_id,ExecuteActionRequest(user_id=claimed),principal=prior.AuthPrincipal(principal))
                self.assertEqual(error.exception.status_code,status)


SCENARIOS=['reuse_owner','reuse_conversation','reuse_message','reuse_payload','reuse_context','reuse_normal',
 'cache_owner','cache_result_id','cache_result_flag','cache_normal','plan_payload','plan_message','plan_normal','nullable',
 'rollback_retry','finalize_loss','failed_corrupt']
for code in SPECS:
    for index,scenario in enumerate(SCENARIOS,1):
        def method(self,code=code,scenario=scenario):self.c_case(code,scenario)
        setattr(Cases,f'test_{code}{index:02d}_{scenario}',method)

if __name__=='__main__':
    label=sys.argv[1];names=sys.argv[2:] or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    result=prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):unittest.TestSuite(Cases(n) for n in names).run(result)
    done={r['case'] for r in result.rows};result.rows.extend(dict(case=n,status='NOT_RUN') for n in names if n not in done)
    counts={s:sum(r['status']==s for r in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    answer=dict(label=label,counts=counts,cases=result.rows,safety=prior.SAFE,transport='SYNTHETIC_RAM_SQLITE_NOT_NATIVE',Frozen7='NOT_RUN')
    with (ROOT/'results'/f'{label}.json').open('x',encoding='utf8') as f:json.dump(answer,f,indent=2)
    print(json.dumps(dict(label=label,counts=counts,safety=prior.SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
