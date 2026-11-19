"""Body/Cognitive actual RAM SQL regressions. No Native or paid transport."""
import contextlib
from dataclasses import replace
from datetime import datetime, timezone
import io
import importlib
import json
from pathlib import Path
import sys
import unittest
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import relationship_regression as prior
from sqlalchemy import select, event
from sqlalchemy.orm.attributes import flag_modified
from models import BodyStateEvent, CognitiveStateEvent, RelationshipEvent, Schedule, AgentAction, Message, Conversation
body=importlib.import_module('agent.record_body_state_executor')
cognitive=importlib.import_module('agent.record_cognitive_state_executor')
from agent.action_service import ActionConflictError, persist_action_plan
from agent.action_schemas import PersistActionPlanRequest
from agent.tool_schemas import GatewayAction, ToolPlanRequest
from agent.tool_gateway import create_tool_plan
from agent.executor_registry import ExecutorContext, register_executor, get_executor
from agent import executor_service as common

SPECS = {
    'B': dict(kind='body_state',tool='record_body_state',model=BodyStateEvent,module=body,
              error=body.RecordBodyStateError,axis='energy',empty_axis='fatigue',key='body_state_event_id'),
    'C': dict(kind='cognitive_state',tool='record_cognitive_state',model=CognitiveStateEvent,module=cognitive,
              error=cognitive.RecordCognitiveStateError,axis='focus',empty_axis='motivation',key='cognitive_state_event_id')}


class Cases(prior.NewCases):
    def fingerprint(self):
        with self.factory() as db:
            values = {m.__tablename__: [dict(r) for r in db.execute(m.__table__.select()).mappings()]
                      for m in (BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Schedule,AgentAction,Message,Conversation)}
        return prior.digest(values)

    def domain_fingerprint(self):
        with self.factory() as db:
            return prior.digest({m.__tablename__: [dict(r) for r in db.execute(m.__table__.select()).mappings()]
                for m in (BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Schedule)})

    def executor(self, spec): return getattr(spec['module'], spec['tool']+'_executor')

    def plan_state(self, spec, *, action_id=None, args=None, order=1):
        args = args if args is not None else {spec['axis']:0., 'confidence':.95}
        return create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=action_id,
            type=spec['kind'],intent=spec['tool'],mode='record',reason='synthetic state regression',
            confidence=.95,requires_confirmation=False,execution_order=order,arguments=args)])).plans[0]

    def save_state(self, plan, mid, cid):
        with self.factory() as db:
            return persist_action_plan(db, PersistActionPlanRequest(user_id=self.uid,conversation_id=cid,
                                                                  message_id=mid,plans=[plan]))[0]

    def prepared_state(self, spec):
        mid = self.message('합성 상태 원문')
        plan = self.plan_state(spec)
        self.save_state(plan, mid, self.cid)
        return plan, mid

    def state_row(self, spec, *, completed=False):
        plan, mid = self.prepared_state(spec)
        if completed:
            outcome = common.execute_action(plan.action_id,self.uid)
            self.assertEqual(outcome.action.status,'completed')
            rid = UUID(outcome.action.result['data'][spec['key']])
            return plan, mid, None, rid
        _, lease = common._acquire_lease(plan.action_id,self.uid)
        context = ExecutorContext(str(plan.action_id),str(self.uid),spec['tool'],lease.attempt_count)
        result = self.executor(spec)(context)
        self.assertTrue(result.data['recorded'])
        return plan, mid, (context,lease), UUID(result.data[spec['key']])

    def mutate(self, spec, rid, mid, scenario, plan):
        with self.factory() as db:
            row = db.get(spec['model'],rid)
            if scenario.endswith('owner'): row.user_id = self.oid
            elif scenario.endswith('conversation'):
                other = Conversation(user_id=self.uid,title='synthetic distinct conversation',metadata_={})
                db.add(other);db.flush();row.conversation_id=other.id
            elif scenario.endswith('message'):
                other = Message(user_id=self.uid,conversation_id=self.cid,role='user',content='다른 합성 원문',metadata_={})
                db.add(other);db.flush();row.message_id=other.id
            elif scenario.endswith('payload'): setattr(row,spec['axis'],.7)
            elif scenario.endswith('null_zero'): setattr(row,spec['empty_axis'],0.)
            elif scenario.endswith('confidence'): row.confidence=.6
            elif scenario.endswith('result_id') or scenario.endswith('result_flag'):
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id))
                data=dict(action.result['data']);data[spec['key'] if scenario.endswith('result_id') else 'recorded']=str(uuid4()) if scenario.endswith('result_id') else 1
                action.result={**action.result,'data':data}
                flag_modified(action,'result')
            elif scenario.endswith('source_role'): db.get(Message,mid).role='assistant'
            elif scenario.endswith('deleted_conv'): db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc)
            elif scenario.endswith('missing_row'): db.delete(row)
            elif scenario.endswith('wrong_tool'):
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id));action.tool_name='test_success_tool'
            else: raise AssertionError('unknown mutation')
            db.commit()

    def state_scenario(self, code, scenario):
        spec=SPECS[code]
        if scenario.startswith('reuse_'):
            plan,mid,(context,lease),rid=self.state_row(spec)
            if scenario=='reuse_normal':
                before=self.fingerprint();result=self.executor(spec)(context)
                self.assertFalse(result.data['recorded']);self.assertEqual(result.data[spec['key']],str(rid))
                self.assertEqual(self.fingerprint(),before)
                self.observations.update(normal_reuse=True,same_record=True,effect_count=1)
                return
            if scenario=='reuse_tool_context': context=replace(context,tool_name='test_success_tool')
            elif scenario=='reuse_stale': context=replace(context,attempt_count=context.attempt_count+1)
            elif scenario=='reuse_foreign_context': context=replace(context,user_id=str(self.oid))
            else: self.mutate(spec,rid,mid,scenario,plan)
            before=self.fingerprint()
            with self.assertRaises(spec['error']):self.executor(spec)(context)
            self.assertEqual(self.fingerprint(),before)
            self.observations.update(reuse='REJECTED',repair=False,state_unchanged=True)
            return
        if scenario.startswith('complete_'):
            plan,mid,_,rid=self.state_row(spec,completed=True)
            if scenario=='complete_foreign':
                with self.assertRaises(common.ExecutorNotFoundError):common.execute_action(plan.action_id,self.oid)
                return
            if scenario=='complete_normal':
                before=self.fingerprint();writes=[]
                def observe(conn,cursor,statement,params,ctx,many):
                    if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):writes.append(1)
                event.listen(self.engine,'before_cursor_execute',observe)
                try:result=common.execute_action(plan.action_id,self.uid)
                finally:event.remove(self.engine,'before_cursor_execute',observe)
                self.assertFalse(result.executor_called);self.assertEqual(result.action.result['data'][spec['key']],str(rid))
                self.assertEqual(writes,[]);self.assertEqual(self.fingerprint(),before)
                self.observations.update(completed_cache='VALID',executor_called=False,dml=0)
                return
            self.mutate(spec,rid,mid,scenario,plan);before=self.fingerprint()
            with self.assertRaises(common.ExecutorConflictError):common.execute_action(plan.action_id,self.uid)
            self.assertEqual(self.fingerprint(),before)
            self.observations.update(completed_cache='REJECTED',repair=False,state_unchanged=True)
            return
        if scenario.startswith('persist_'):
            plan,mid=self.prepared_state(spec);args={spec['axis']:0.,'confidence':.95};order=1;cid=self.cid
            if scenario=='persist_payload':args[spec['axis']]=.7
            elif scenario=='persist_message':mid=self.message('새 요청의 변경된 합성 원문')
            elif scenario=='persist_conversation':
                with self.factory() as db:
                    conv=Conversation(user_id=self.uid,title='synthetic',metadata_={});db.add(conv);db.flush()
                    msg=Message(user_id=self.uid,conversation_id=conv.id,role='user',content='새 대화 원문',metadata_={})
                    db.add(msg);db.commit();cid,mid=conv.id,msg.id
            elif scenario=='persist_order':order=2
            second=self.plan_state(spec,action_id=plan.action_id,args=args,order=order);before=self.fingerprint()
            if scenario=='persist_normal':
                saved=self.save_state(second,mid,cid);self.assertEqual(saved.action_id,plan.action_id)
            else:
                with self.assertRaises(ActionConflictError):self.save_state(second,mid,cid)
            self.assertEqual(self.fingerprint(),before)
            return
        if scenario=='nullable_source':
            plan=self.plan_state(spec);self.save_state(plan,None,None)
            first=common.execute_action(plan.action_id,self.uid);self.assertEqual(first.action.status,'completed')
            self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
            with self.factory() as db:
                row=db.get(spec['model'],UUID(first.action.result['data'][spec['key']]))
                self.assertIsNone(row.message_id);self.assertIsNone(row.conversation_id)
            return
        if scenario=='new_request_same_payload':
            first,_,_,rid=self.state_row(spec,completed=True)
            other,_,_,rid2=self.state_row(spec,completed=True)
            self.assertNotEqual(first.action_id,other.action_id);self.assertNotEqual(rid,rid2)
            return
        if scenario=='source_ticket_changed':
            plan,mid,_,rid=self.state_row(spec,completed=True)
            self.create(title='합성 원문 변경 검사 일정')
            from agent.lv4.read_providers import read_body_source,read_cognitive_source
            with self.factory() as db:
                origin=(read_body_source if code=='B' else read_cognitive_source)(db,self.uid,rid,datetime.now(timezone.utc))
            domain='body' if code=='B' else 'cognitive'
            binding=prior.SourceBinding(domain=domain,evidence_ref=domain+'_source',owner_id=self.uid,
                record_id=rid,message_ids=(mid,),snapshot_sha256=prior.digest(origin.snapshot),usage='NOT_SUPPLIED')
            request=prior.InspectionRequest(profile='STATE',conversation_id=self.cid,
                question_message_id=self.message('내일 일정에 관해 생각해 볼까?'),window=self.window,
                schedule=self.capture(),sources=(binding,))
            self.assertEqual(self.inspect(request).status,'VERIFIED_READ_ONLY')
            with self.factory() as db:db.get(Message,mid).content='변경된 합성 원문';db.commit()
            before=self.fingerprint();self.assertEqual(self.inspect(request).status,'REJECTED')
            self.assertEqual(self.fingerprint(),before)
            self.observations.update(source_text_ticket='REJECTED_AFTER_CHANGE',writes_on_rejection=0)
            return
        if scenario=='rollback_retry':
            plan,_=self.prepared_state(spec);old=get_executor(spec['tool']);hits=[]
            def fail():hits.append(1);raise RuntimeError('synthetic precommit')
            before=self.domain_fingerprint()
            try:
                register_executor(spec['tool'],lambda c:self.executor(spec)(c,before_commit=fail))
                first=common.execute_action(plan.action_id,self.uid);self.assertEqual(first.action.status,'failed')
                self.assertEqual(self.domain_fingerprint(),before)
                register_executor(spec['tool'],old)
                second=common.execute_action(plan.action_id,self.uid);self.assertEqual(second.action.status,'completed')
                self.assertEqual(second.action.attempt_count,2);self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
                self.assertEqual(hits,[1]);self.observations.update(injections=1,explicit_action_retry=1,automatic_retry=0)
            finally:register_executor(spec['tool'],old)
            return
        if scenario in ('finalize_loss_recovery','forged_failed_retry'):
            plan,mid,(context,lease),rid=self.state_row(spec)
            failed,_=common._finish_failure(lease,RuntimeError('synthetic finalize loss'));self.assertEqual(failed.status,'failed')
            if scenario=='forged_failed_retry':self.mutate(spec,rid,mid,'reuse_payload',plan)
            before=self.domain_fingerprint();result=common.execute_action(plan.action_id,self.uid)
            self.assertEqual(self.domain_fingerprint(),before)
            if scenario=='forged_failed_retry':self.assertEqual(result.action.status,'failed');self.assertIsNone(result.action.result)
            else:
                self.assertEqual(result.action.status,'completed');self.assertFalse(result.action.result['data']['recorded'])
                self.assertEqual(result.action.result['data'][spec['key']],str(rid))
                self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
            return
        raise AssertionError('unknown scenario')

    def test_I05_cognitive_body_relationship_schedule_read_only(self):
        _,aid=self.record('cognitive_state','record_cognitive_state',{'focus':.2,'confidence':.95},'합성 인지 상태')
        with self.factory() as db:
            rid=db.scalar(select(CognitiveStateEvent.id).where(CognitiveStateEvent.agent_action_id==aid))
            from agent.lv4.read_providers import read_cognitive_source
            source=read_cognitive_source(db,self.uid,rid,datetime.now(timezone.utc))
        binding=prior.SourceBinding(domain='cognitive',evidence_ref='cognitive_source',owner_id=self.uid,
            record_id=rid,message_ids=(source.message_id,),snapshot_sha256=prior.digest(source.snapshot),usage='NOT_SUPPLIED')
        request=self.three_domain_request();request=request.model_copy(update={'sources':(*request.sources,binding)})
        before=self.fingerprint();result=self.inspect(request)
        self.assertEqual(result.status,'VERIFIED_READ_ONLY')
        self.assertEqual(set(result.checked_domains),{'schedule','body','cognitive','relationship'})
        self.assertFalse(result.model_allowed);self.assertFalse(result.execution_allowed);self.assertEqual(self.fingerprint(),before)

    def test_V02_original_body_validation(self):
        import run_body_state_tests as existing
        existing.PASSED=0;existing.run_validation();self.observations['original_assertions']=existing.PASSED

    def test_V03_original_cognitive_validation(self):
        import run_cognitive_state_tests as existing
        existing.PASSED=0;existing.run_validation();self.observations['original_assertions']=existing.PASSED


SCENARIOS=['reuse_owner','reuse_conversation','reuse_message','reuse_payload','reuse_null_zero','reuse_confidence',
 'reuse_tool_context','reuse_normal','reuse_stale','reuse_foreign_context','complete_owner','complete_payload',
 'complete_message','complete_result_id','complete_result_flag','complete_source_role','complete_deleted_conv',
 'complete_missing_row','complete_normal','complete_foreign','complete_wrong_tool','persist_payload',
 'persist_message','persist_conversation','persist_order','persist_normal','nullable_source','new_request_same_payload',
 'rollback_retry','finalize_loss_recovery','forged_failed_retry','source_ticket_changed']
for code in SPECS:
    for index,scenario in enumerate(SCENARIOS,1):
        def method(self,code=code,scenario=scenario):self.state_scenario(code,scenario)
        setattr(Cases,f'test_{code}{index:02d}_{scenario}',method)

if __name__=='__main__':
    label=sys.argv[1]
    names=sys.argv[2:] or sorted(k for k in Cases.__dict__ if k.startswith('test_'))
    result=prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Cases(name) for name in names).run(result)
    done={row['case'] for row in result.rows};result.rows.extend(dict(case=name,status='NOT_RUN') for name in names if name not in done)
    counts={s:sum(row['status']==s for row in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    report=dict(label=label,cases=result.rows,counts=counts,safety=prior.SAFE,transport='RAM_SQLITE_NOT_NATIVE',
        original_frozen7='NOT_RUN',fixture_or_acceptance_assertions_changed=False,
        source_text_snapshot='NOT_PRESENT_IN_ORIGINAL_STATE_CONTRACT_NO_NEW_REQUIREMENT',
        session_and_sequence='No record-level session/sequence column; conversation/message/action execution_order checked')
    with (ROOT/'results'/f'{label}.json').open('x',encoding='utf8') as f:json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps(dict(label=label,counts=counts,safety=prior.SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
