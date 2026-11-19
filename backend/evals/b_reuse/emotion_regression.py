"""Emotion and cumulative backend regressions on existing RAM fixtures only."""
import contextlib
import importlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
from uuid import UUID
import unittest

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import state_regression as state
prior=state.prior
from sqlalchemy import select
from models import EmotionEvent,BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Schedule,Message
from agent.tool_schemas import GatewayAction,ToolPlanRequest
from agent.tool_gateway import create_tool_plan
from agent.action_service import ActionConflictError
from agent.executor_registry import get_executor,register_executor
from agent import executor_service as common
emotion=importlib.import_module('agent.record_emotion_executor')

AXES={key:0. for key in 'FADJCGTR'}
AXES.update(J=.7,confidence=.95)
state.SPECS['E']=dict(kind='emotion',tool='record_emotion',model=EmotionEvent,module=emotion,
                      error=emotion.RecordEmotionValidationError,axis='f',empty_axis=None,key='emotion_event_id')


class Cases(state.Cases):
    def fingerprint(self):
        with self.factory() as db:
            return prior.digest({m.__tablename__:[dict(row) for row in db.execute(m.__table__.select()).mappings()]
                for m in (EmotionEvent,BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Schedule,
                          state.AgentAction,Message,state.Conversation)})

    def domain_rows(self):
        with self.factory() as db:
            return {m.__tablename__:{str(row['id']):dict(row) for row in db.execute(m.__table__.select()).mappings()}
                    for m in (EmotionEvent,BodyStateEvent,CognitiveStateEvent,RelationshipEvent,Schedule)}

    def domain_fingerprint(self): return prior.digest(self.domain_rows())

    def plan_state(self,spec,*,action_id=None,args=None,order=1):
        if spec['kind']!='emotion':return super().plan_state(spec,action_id=action_id,args=args,order=order)
        return create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=action_id,type='emotion',
            intent='record_emotion',mode='record',reason='synthetic emotion regression',confidence=.95,
            requires_confirmation=False,execution_order=order,arguments=dict(AXES) if args is None else args)])).plans[0]

    def state_scenario(self,code,scenario):
        if code!='E':return super().state_scenario(code,scenario)
        spec=state.SPECS['E']
        if scenario.startswith('persist_'):
            plan,mid=self.prepared_state(spec);args=dict(AXES);cid=self.cid;order=1
            if scenario=='persist_payload':args['F']=.6
            elif scenario=='persist_message':mid=self.message('다른 합성 감정 원문')
            elif scenario=='persist_conversation':
                with self.factory() as db:
                    conv=state.Conversation(user_id=self.uid,title='synthetic',metadata_={});db.add(conv);db.flush()
                    msg=Message(user_id=self.uid,conversation_id=conv.id,role='user',content='다른 대화 원문',metadata_={})
                    db.add(msg);db.commit();cid,mid=conv.id,msg.id
            elif scenario=='persist_order':order=2
            second=self.plan_state(spec,action_id=plan.action_id,args=args,order=order);before=self.fingerprint()
            if scenario=='persist_normal':self.assertEqual(self.save_state(second,mid,cid).action_id,plan.action_id)
            else:
                with self.assertRaises(ActionConflictError):self.save_state(second,mid,cid)
            self.assertEqual(self.fingerprint(),before)
            return
        if scenario in ('reuse_dominant','complete_dominant'):
            completed=scenario.startswith('complete_')
            plan,mid,pair,rid=self.state_row(spec,completed=completed)
            with self.factory() as db:db.get(EmotionEvent,rid).dominant_emotion='F';db.commit()
            before=self.fingerprint()
            if completed:
                with self.assertRaises(common.ExecutorConflictError):common.execute_action(plan.action_id,self.uid)
            else:
                with self.assertRaises(emotion.RecordEmotionValidationError):self.executor(spec)(pair[0])
            self.assertEqual(self.fingerprint(),before)
            return
        if scenario=='source_ticket_changed':
            plan,mid,_,rid=self.state_row(spec,completed=True)
            self.create(title='합성 감정 원문 검증 일정')
            from agent.lv4.read_providers import read_emotion_source
            with self.factory() as db:origin=read_emotion_source(db,self.uid,rid,datetime.now(timezone.utc))
            binding=prior.SourceBinding(domain='emotion',evidence_ref='emotion_source',owner_id=self.uid,
                record_id=rid,message_ids=(mid,),snapshot_sha256=prior.digest(origin.snapshot),usage='NOT_SUPPLIED')
            request=prior.InspectionRequest(profile='STATE',conversation_id=self.cid,
                question_message_id=self.message('내일 일정에 관해 생각해 볼까?'),window=self.window,
                schedule=self.capture(),sources=(binding,))
            self.assertEqual(self.inspect(request).status,'VERIFIED_READ_ONLY')
            with self.factory() as db:db.get(Message,mid).content='변경된 합성 감정 원문';db.commit()
            before=self.fingerprint();self.assertEqual(self.inspect(request).status,'REJECTED')
            self.assertEqual(self.fingerprint(),before)
            return
        return super().state_scenario(code,scenario)

    def five_domain_request(self):
        emotion_mid,emotion_aid=self.record('emotion','record_emotion',dict(AXES),'합성 감정 상태')
        cognitive_mid,cognitive_aid=self.record('cognitive_state','record_cognitive_state',
                                              {'focus':.2,'confidence':.95},'합성 인지 상태')
        from agent.lv4.read_providers import read_cognitive_source,read_emotion_source
        with self.factory() as db:
            erid=db.scalar(select(EmotionEvent.id).where(EmotionEvent.agent_action_id==emotion_aid))
            crid=db.scalar(select(CognitiveStateEvent.id).where(CognitiveStateEvent.agent_action_id==cognitive_aid))
            eorigin=read_emotion_source(db,self.uid,erid,datetime.now(timezone.utc))
            corigin=read_cognitive_source(db,self.uid,crid,datetime.now(timezone.utc))
        request=self.three_domain_request()
        bindings=tuple(prior.SourceBinding(domain=domain,evidence_ref=domain+'_source',owner_id=self.uid,
            record_id=rid,message_ids=(mid,),snapshot_sha256=prior.digest(origin.snapshot),usage='NOT_SUPPLIED')
            for domain,rid,mid,origin in [('emotion',erid,emotion_mid,eorigin),('cognitive',crid,cognitive_mid,corigin)])
        return request.model_copy(update={'sources':(*request.sources,*bindings)})

    def test_M01_five_domains_cumulative_read_only(self):
        request=self.five_domain_request();before=self.fingerprint();result=self.inspect(request)
        self.assertEqual(result.status,'VERIFIED_READ_ONLY')
        self.assertEqual(set(result.checked_domains),{'body','cognitive','emotion','relationship','schedule'})
        self.assertFalse(result.model_allowed);self.assertFalse(result.execution_allowed)
        self.assertEqual(self.fingerprint(),before)
        self.observations.update(cumulative=True,domains=sorted(result.checked_domains),model_allowed=False,execution_allowed=False)

    def integration_failure_recovery(self,tool):
        self.five_domain_request();before=self.domain_rows();injected=[]
        if tool=='record_relationship_event':aid=self.prepared();function=prior.relationship.record_relationship_event_executor
        else:
            code=next(code for code,spec in state.SPECS.items() if spec['tool']==tool)
            plan,_=self.prepared_state(state.SPECS[code]);aid=plan.action_id;function=self.executor(state.SPECS[code])
        old=get_executor(tool)
        def fail():injected.append(1);raise RuntimeError('synthetic isolated commit fault')
        try:
            register_executor(tool,lambda context:function(context,before_commit=fail))
            first=common.execute_action(aid,self.uid);self.assertEqual(first.action.status,'failed')
            self.assertEqual(self.domain_rows(),before)
            register_executor(tool,old)
            second=common.execute_action(aid,self.uid);self.assertEqual(second.action.status,'completed')
            self.assertEqual(second.action.attempt_count,2);self.assertEqual(injected,[1])
            after=self.domain_rows()
            for table,rows in before.items():
                for rid,row in rows.items():self.assertEqual(after[table][rid],row)
            before_duplicate=self.fingerprint();self.assertFalse(common.execute_action(aid,self.uid).executor_called)
            self.assertEqual(self.fingerprint(),before_duplicate)
            self.observations.update(precommit_faults=1,explicit_action_retry=1,existing_rows_unchanged=True)
        finally:register_executor(tool,old)

    def test_M02_relationship_failure_retry_preserves_five_domains(self):self.integration_failure_recovery('record_relationship_event')
    def test_M03_body_failure_retry_preserves_five_domains(self):self.integration_failure_recovery('record_body_state')
    def test_M04_cognitive_failure_retry_preserves_five_domains(self):self.integration_failure_recovery('record_cognitive_state')
    def test_M05_emotion_failure_retry_preserves_five_domains(self):self.integration_failure_recovery('record_emotion')

    def test_M06_foreign_principal_five_domains_rejected(self):
        request=self.five_domain_request();before=self.fingerprint()
        result=prior.inspect_personalization(self.factory,prior.AuthPrincipal(self.oid),request)
        self.assertEqual(result.status,'FORBIDDEN');self.assertEqual(self.fingerprint(),before)

    def test_M07_changed_emotion_invalidates_five_domain_read(self):
        request=self.five_domain_request();previous=self.inspect(request)
        self.assertEqual(previous.status,'VERIFIED_READ_ONLY')
        ref=next(source for source in request.sources if source.domain=='emotion')
        with self.factory() as db:db.get(EmotionEvent,ref.record_id).f=.6;db.commit()
        before=self.fingerprint();self.assertEqual(self.inspect(request,previous=previous).status,'REJECTED')
        self.assertEqual(self.fingerprint(),before)

    def test_N01_all_zero_and_low_interpretation_confidence_preserved(self):
        args={key:0. for key in 'FADJCGTR'};args['confidence']=0.
        plan=self.plan_state(state.SPECS['E'],args=args)
        mid=self.message('합성 중립 상태');self.save_state(plan,mid,self.cid)
        outcome=common.execute_action(plan.action_id,self.uid);self.assertEqual(outcome.action.status,'completed')
        with self.factory() as db:
            row=db.get(EmotionEvent,UUID(outcome.action.result['data']['emotion_event_id']))
            self.assertIsNone(row.dominant_emotion);self.assertEqual(row.confidence,0.)
        self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)

    def test_N02_tie_uses_original_dominant_order(self):
        args={key:0. for key in 'FADJCGTR'};args.update(F=.6,J=.6,confidence=.95)
        plan=self.plan_state(state.SPECS['E'],args=args);self.save_state(plan,self.message('합성 동률 감정'),self.cid)
        outcome=common.execute_action(plan.action_id,self.uid);self.assertEqual(outcome.action.status,'completed')
        with self.factory() as db:self.assertEqual(db.get(EmotionEvent,UUID(outcome.action.result['data']['emotion_event_id'])).dominant_emotion,'F')
        self.assertFalse(common.execute_action(plan.action_id,self.uid).executor_called)

    def test_N03_original_emotion_plan_contract(self):
        import run_record_emotion_tests as existing
        plan=existing.emotion_plan()
        self.assertEqual(plan.status,'ready');self.assertEqual(plan.tool_name,'record_emotion')
        self.assertEqual(plan.arguments.model_dump(),existing.AXIS)
        self.assertFalse(plan.requires_confirmation)


EMOTION_SCENARIOS=[s for s in state.SCENARIOS if s!='reuse_null_zero']+['reuse_dominant','complete_dominant']
for index,scenario in enumerate(EMOTION_SCENARIOS,1):
    def method(self,scenario=scenario):self.state_scenario('E',scenario)
    setattr(Cases,f'test_E{index:02d}_{scenario}',method)

if __name__=='__main__':
    label=sys.argv[1]
    names=sys.argv[2:] or sorted(k for k in Cases.__dict__ if k.startswith('test_'))
    result=prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Cases(name) for name in names).run(result)
    done={row['case'] for row in result.rows};result.rows.extend(dict(case=name,status='NOT_RUN') for name in names if name not in done)
    counts={s:sum(row['status']==s for row in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    report=dict(label=label,cases=result.rows,counts=counts,safety=prior.SAFE,cumulative_source='YES_ONE_CANDIDATE',
        transport='SYNTHETIC_RAM_SQLITE_NOT_POSTGRESQL',frozen7='NOT_RUN',original_assertions_changed=False)
    with (ROOT/'results'/f'{label}.json').open('x',encoding='utf8') as f:json.dump(report,f,indent=2);f.write('\n')
    print(json.dumps(dict(label=label,counts=counts,safety=prior.SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
