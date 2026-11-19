"""Public Relationship Action regressions; real product functions on synthetic RAM SQL."""
import contextlib
from dataclasses import replace
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import unittest
from uuid import UUID, uuid4

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import emotion_regression as previous
state=previous.state
prior=previous.prior
from sqlalchemy import select,event
from sqlalchemy.orm.attributes import flag_modified
from fastapi import HTTPException
from agent import action_router as routes
from agent.action_schemas import PersistActionPlanRequest,ExecuteActionRequest
from agent.action_service import ActionConflictError
from agent.tool_schemas import GatewayAction,ToolPlanRequest
from agent.tool_gateway import create_tool_plan
from agent.executor_registry import ExecutorContext
from agent import executor_service as common
from models import AgentAction,RelationshipEvent,Conversation,Message


class Cases(previous.Cases):
    def rel_plan(self,*,action_id=None,records=None,order=1):
        if records is None:
            fields=dict(person_label='민수',identity_kind='named',record_kind='social_relation',
                relationship_type='friend',meaning_relation_type=None,
                relationship_statement='민수는 내 친구이자 회사 동료야.',temporal_scope='current',confidence=.95)
            records=[fields,dict(fields,relationship_type='colleague')]
        return create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=action_id,type='relationship',
            intent='record_relationship_event',mode='record',reason='synthetic public action',confidence=.95,
            requires_confirmation=False,execution_order=order,arguments={'records':records})])).plans[0]

    def rel_fixture(self,*,completed=True):
        plan=self.rel_plan();mid=self.message('민수는 내 친구이자 회사 동료야.')
        self.save_state(plan,mid,self.cid)
        if completed:
            result=common.execute_action(plan.action_id,self.uid);self.assertEqual(result.action.status,'completed')
            return plan,mid,None,[UUID(value) for value in result.action.result['data']['relationship_event_ids']]
        _,lease=common._acquire_lease(plan.action_id,self.uid)
        context=ExecutorContext(str(plan.action_id),str(self.uid),'record_relationship_event',lease.attempt_count)
        result=prior.relationship.record_relationship_event_executor(context)
        return plan,mid,(context,lease),[UUID(value) for value in result.data['relationship_event_ids']]

    def rel_mutate(self,scenario,plan,mid,ids):
        with self.factory() as db:
            row=db.get(RelationshipEvent,ids[0])
            if scenario=='owner':row.user_id=self.oid
            elif scenario=='conversation':
                other=Conversation(user_id=self.uid,title='synthetic distinct conversation',metadata_={})
                db.add(other);db.flush();row.conversation_id=other.id
            elif scenario=='message':
                msg=Message(user_id=self.uid,conversation_id=self.cid,role='user',content='다른 합성 원문',metadata_={})
                db.add(msg);db.flush();row.message_id=msg.id
            elif scenario=='payload':row.confidence=.5
            elif scenario=='partial':db.delete(db.get(RelationshipEvent,ids[-1]))
            elif scenario=='index_gap':db.get(RelationshipEvent,ids[-1]).record_index=2
            elif scenario=='source_role':db.get(Message,mid).role='assistant'
            elif scenario=='source_text':db.get(Message,mid).content='전혀 다른 합성 발화'
            elif scenario=='deleted_conversation':db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc)
            else:
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==plan.action_id))
                if scenario=='wrong_tool':action.tool_name='test_success_tool'
                elif scenario=='missing_result':action.result=None
                else:
                    result=json.loads(json.dumps(action.result));data=result['data']
                    if scenario=='result_order':data['relationship_event_ids']=list(reversed(data['relationship_event_ids']))
                    elif scenario=='result_duplicates':data['relationship_event_ids']=[str(ids[0]),str(ids[0])]
                    elif scenario=='result_foreign_id':data['relationship_event_ids']=[str(uuid4()),str(ids[-1])]
                    elif scenario=='result_flag':data['recorded']=1
                    elif scenario=='result_outcome':result['outcome']='emotion_recorded'
                    else:raise AssertionError('unknown mutation')
                    action.result=result;flag_modified(action,'result')
            db.commit()

    def public_case(self,scenario):
        if scenario.startswith('cache_'):
            plan,mid,_,ids=self.rel_fixture()
            self.rel_mutate(scenario[6:],plan,mid,ids);before=self.fingerprint()
            with self.assertRaises(common.ExecutorConflictError):common.execute_action(plan.action_id,self.uid)
            self.assertEqual(self.fingerprint(),before)
            self.observations.update(surface='completed_execution_cache',rejected=True,repair=False)
            return
        if scenario.startswith('plan_'):
            plan,mid,_,ids=self.rel_fixture()
            records=[dict(record) for record in plan.arguments.model_dump()['records']];cid=self.cid;order=1
            if scenario=='plan_payload':records[0]['confidence']=.9
            elif scenario=='plan_message':mid=self.message('民수는 내 친구이자 회사 동료야.')
            elif scenario=='plan_conversation':
                with self.factory() as db:
                    conv=Conversation(user_id=self.uid,title='synthetic',metadata_={});db.add(conv);db.flush()
                    msg=Message(user_id=self.uid,conversation_id=conv.id,role='user',content='민수는 내 친구이자 회사 동료야.',metadata_={})
                    db.add(msg);db.commit();cid,mid=conv.id,msg.id
            elif scenario=='plan_order':order=2
            elif scenario=='plan_completed_corrupt':self.rel_mutate('owner',plan,mid,ids)
            elif scenario=='plan_records_reordered':records.reverse()
            second=self.rel_plan(action_id=plan.action_id,records=records,order=order);before=self.fingerprint()
            if scenario=='plan_normal':self.assertEqual(self.save_state(second,mid,cid).action_id,plan.action_id)
            else:
                with self.assertRaises(ActionConflictError):self.save_state(second,mid,cid)
            self.assertEqual(self.fingerprint(),before)
            return
        if scenario=='normal_cache':
            plan,mid,_,ids=self.rel_fixture();before=self.fingerprint();writes=[]
            def observe(conn,cursor,statement,params,ctx,many):
                if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):writes.append(1)
            event.listen(self.engine,'before_cursor_execute',observe)
            try:result=common.execute_action(plan.action_id,self.uid)
            finally:event.remove(self.engine,'before_cursor_execute',observe)
            self.assertFalse(result.executor_called);self.assertEqual(writes,[])
            self.assertEqual(result.action.result['data']['relationship_event_ids'],[str(value) for value in ids])
            self.assertEqual(self.fingerprint(),before)
            self.observations.update(dml=0,executor_called=False,records=2)
            return
        if scenario=='foreign_execution':
            plan,_,_,_=self.rel_fixture();before=self.fingerprint()
            with self.assertRaises(common.ExecutorNotFoundError):common.execute_action(plan.action_id,self.oid)
            self.assertEqual(self.fingerprint(),before);return
        if scenario=='tool_context':
            plan,mid,(context,lease),ids=self.rel_fixture(completed=False);before=self.fingerprint()
            with self.assertRaises(prior.relationship.RecordRelationshipError):
                prior.relationship.record_relationship_event_executor(replace(context,tool_name='test_success_tool'))
            self.assertEqual(self.fingerprint(),before);return
        if scenario=='finalize_loss':
            plan,mid,(context,lease),ids=self.rel_fixture(completed=False)
            common._finish_failure(lease,RuntimeError('synthetic finalize loss'));before=self.domain_fingerprint()
            result=common.execute_action(plan.action_id,self.uid)
            self.assertEqual(result.action.status,'completed');self.assertFalse(result.action.result['data']['recorded'])
            self.assertEqual(result.action.result['data']['relationship_event_ids'],[str(value) for value in ids])
            self.assertEqual(self.domain_fingerprint(),before)
            self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)
            return
        if scenario=='new_request':
            first,_,_,first_ids=self.rel_fixture();second,_,_,second_ids=self.rel_fixture()
            self.assertNotEqual(first.action_id,second.action_id);self.assertFalse(set(first_ids)&set(second_ids));return
        raise AssertionError('unknown scenario')

    def test_Route01_changed_plan_is_409(self):
        plan,mid,_,_=self.rel_fixture();records=plan.arguments.model_dump()['records'];records[0]['confidence']=.9
        changed=self.rel_plan(action_id=plan.action_id,records=records)
        with self.factory() as db:
            with self.assertRaises(HTTPException) as error:
                routes.post_action_plan(PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,message_id=mid,plans=[changed]),
                    principal=prior.AuthPrincipal(self.uid),db=db)
        self.assertEqual(error.exception.status_code,409)

    def test_Route02_corrupt_completed_is_409(self):
        plan,mid,_,ids=self.rel_fixture();self.rel_mutate('result_foreign_id',plan,mid,ids)
        with self.assertRaises(HTTPException) as error:
            routes.post_execute_action(plan.action_id,ExecuteActionRequest(user_id=self.uid),principal=prior.AuthPrincipal(self.uid))
        self.assertEqual(error.exception.status_code,409)

    def test_Route03_mismatched_principal_is_403(self):
        plan,_,_,_=self.rel_fixture()
        with self.assertRaises(HTTPException) as error:
            routes.post_execute_action(plan.action_id,ExecuteActionRequest(user_id=self.uid),principal=prior.AuthPrincipal(self.oid))
        self.assertEqual(error.exception.status_code,403)

    def test_Route04_foreign_action_is_404(self):
        plan,_,_,_=self.rel_fixture()
        with self.assertRaises(HTTPException) as error:
            routes.post_execute_action(plan.action_id,ExecuteActionRequest(user_id=self.oid),principal=prior.AuthPrincipal(self.oid))
        self.assertEqual(error.exception.status_code,404)

    def test_Route05_normal_completed_response_schema(self):
        plan,_,_,ids=self.rel_fixture()
        result=routes.post_execute_action(plan.action_id,ExecuteActionRequest(user_id=self.uid),principal=prior.AuthPrincipal(self.uid))
        self.assertFalse(result.executor_called);self.assertEqual(result.action.status,'completed')
        self.assertEqual(result.action.result['data']['relationship_event_ids'],[str(value) for value in ids])

    def test_Route06_history_owner_filter_preserved(self):
        plan,_,_,_=self.rel_fixture()
        with self.factory() as db:
            self.assertEqual(routes.get_action_by_id(plan.action_id,user_id=self.uid,principal=prior.AuthPrincipal(self.uid),db=db).status,'completed')
            with self.assertRaises(HTTPException) as error:
                routes.get_action_by_id(plan.action_id,user_id=self.oid,principal=prior.AuthPrincipal(self.oid),db=db)
        self.assertEqual(error.exception.status_code,404)

    def test_L01_changed_tool_cannot_skip_registration_binding(self):
        plan,mid,_,_=self.rel_fixture()
        data=plan.model_dump(mode='json')
        data.update(tool_name='test_success_tool',action_type='cognitive_state',intent='test_success_tool')
        changed=type(plan).model_validate(data);before=self.fingerprint()
        with self.assertRaises(ActionConflictError):self.save_state(changed,mid,self.cid)
        self.assertEqual(self.fingerprint(),before)

    def test_L02_ready_reregistration_is_read_only(self):
        plan=self.rel_plan();mid=self.message(plan.arguments.records[0].relationship_statement)
        self.save_state(plan,mid,self.cid);before=self.fingerprint()
        self.assertEqual(self.save_state(plan,mid,self.cid).action_id,plan.action_id)
        self.assertEqual(self.fingerprint(),before)

    def test_L03_ready_changed_payload_is_rejected(self):
        plan=self.rel_plan();mid=self.message(plan.arguments.records[0].relationship_statement)
        self.save_state(plan,mid,self.cid)
        records=plan.arguments.model_dump()['records'];records[0]['confidence']=.9
        changed=self.rel_plan(action_id=plan.action_id,records=records);before=self.fingerprint()
        with self.assertRaises(ActionConflictError):self.save_state(changed,mid,self.cid)
        self.assertEqual(self.fingerprint(),before)

    def test_L04_failed_reregistration_does_not_automatically_retry(self):
        plan,mid,(context,lease),ids=self.rel_fixture(completed=False)
        common._finish_failure(lease,RuntimeError('synthetic finalize loss'));before=self.fingerprint()
        result=self.save_state(plan,mid,self.cid)
        self.assertEqual(result.status,'failed');self.assertEqual(self.fingerprint(),before)
        result=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(result.action.status,'completed');self.assertFalse(result.action.result['data']['recorded'])
        self.assertEqual(result.action.result['data']['relationship_event_ids'],[str(value) for value in ids])

    def test_L05_failed_retry_cannot_reuse_corrupt_events(self):
        plan,mid,(context,lease),ids=self.rel_fixture(completed=False)
        common._finish_failure(lease,RuntimeError('synthetic finalize loss'))
        self.rel_mutate('owner',plan,mid,ids);before=self.domain_fingerprint()
        result=common.execute_action(plan.action_id,self.uid)
        self.assertEqual(result.action.status,'failed');self.assertIsNone(result.action.result)
        self.assertEqual(self.domain_fingerprint(),before)

    def test_L06_active_processing_is_not_recovered(self):
        plan,mid,(context,lease),ids=self.rel_fixture(completed=False);before=self.fingerprint()
        with self.assertRaises(common.ExecutorBusyError):common.execute_action(plan.action_id,self.uid)
        self.assertEqual(self.fingerprint(),before)


SCENARIOS=['cache_owner','cache_conversation','cache_message','cache_payload','cache_partial','cache_index_gap',
 'cache_result_order','cache_result_duplicates','cache_result_foreign_id','cache_result_flag','cache_result_outcome',
 'cache_source_role','cache_source_text','cache_deleted_conversation','cache_wrong_tool','cache_missing_result',
 'plan_payload','plan_message','plan_conversation','plan_order','plan_completed_corrupt','plan_records_reordered',
 'plan_normal','normal_cache','foreign_execution','tool_context','finalize_loss','new_request']
for index,scenario in enumerate(SCENARIOS,1):
    def method(self,scenario=scenario):self.public_case(scenario)
    setattr(Cases,f'test_P{index:02d}_{scenario}',method)

if __name__=='__main__':
    label=sys.argv[1];names=sys.argv[2:] or sorted(k for k in Cases.__dict__ if k.startswith('test_'))
    result=prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Cases(name) for name in names).run(result)
    done={row['case'] for row in result.rows};result.rows.extend(dict(case=name,status='NOT_RUN') for name in names if name not in done)
    counts={s:sum(row['status']==s for row in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    report=dict(label=label,cases=result.rows,counts=counts,safety=prior.SAFE,
        transport='RAM_SQLITE_AND_DIRECT_ROUTE_FUNCTIONS_NOT_HTTP_OR_NATIVE',cumulative_candidate='YES',
        original_assertions_changed=False,Frozen7='NOT_RUN')
    with (ROOT/'results'/f'{label}.json').open('x',encoding='utf8') as f:json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps(dict(label=label,counts=counts,safety=prior.SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
