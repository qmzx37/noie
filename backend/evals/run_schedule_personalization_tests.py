"""Isolated source inspection, not a mixed-H1 recommendation or real model evaluation."""
from pathlib import Path
import json,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_h1_tests as prior
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from uuid import uuid4
from sqlalchemy import select,text
from sqlalchemy.exc import OperationalError
from models import AgentAction,BodyStateEvent,EmotionEvent,CognitiveStateEvent,RelationshipEvent,Message,Conversation
import database
from agent.tool_schemas import GatewayAction,ToolPlanRequest
from agent.tool_gateway import create_tool_plan
from agent.action_service import persist_action_plan
from agent.action_schemas import PersistActionPlanRequest
from agent.chat_recommendation_binding import SourceBinding,_source_snapshot,digest
from agent.lv4.read_providers import read_body_source
from agent.lv4.relationship_source import read_relationship_source
from agent.schedule_personalization import InspectionRequest,inspect_personalization,require_personalization_model_context,MixedScheduleH1Unsupported
from auth_context import AuthPrincipal
import agent.executor_service as executor

class Cases(prior.Cases):
    def setUp(self):
        super().setUp()
        database.Base.metadata.create_all(self.engine,tables=[m.__table__ for m in (BodyStateEvent,EmotionEvent,CognitiveStateEvent,RelationshipEvent)])
        for name in ('agent.record_body_state_executor','agent.record_relationship_event_executor',
                     'agent.record_emotion_executor','agent.record_cognitive_state_executor'):
            import importlib
            self.stack.enter_context(patch.object(importlib.import_module(name),'SessionLocal',self.factory))

    def message(self,content):
        with self.factory() as db:
            row=Message(user_id=self.uid,conversation_id=self.cid,role='user',content=content,metadata_={})
            db.add(row);db.commit();return row.id

    def record(self,kind,intent,arguments,content):
        mid=self.message(content)
        candidate=GatewayAction(type=kind,intent=intent,mode='record',reason='synthetic explicit statement',
            confidence=.95,requires_confirmation=False,execution_order=1,arguments=arguments)
        plan=create_tool_plan(ToolPlanRequest(actions=[candidate])).plans[0]
        with self.factory() as db:
            saved=persist_action_plan(db,PersistActionPlanRequest(user_id=self.uid,conversation_id=self.cid,message_id=mid,plans=[plan]))[0]
        result=executor.execute_action(saved.action_id,self.uid)
        self.assertEqual(result.action.status,'completed',result.action.error_message)
        return mid,result.action.id

    def inputs(self,profile='STATE',*,relation_label='민수'):
        self.create(title='합성 수업')
        sources=[]
        if profile!='RELATIONSHIP':
            mid,aid=self.record('body_state','record_body_state',{'energy':.2,'confidence':.95},'지금 기운이 없어.')
            with self.factory() as db:rid=db.scalar(select(BodyStateEvent.id).where(BodyStateEvent.agent_action_id==aid))
            with self.factory() as db:
                origin=read_body_source(db,self.uid,rid,datetime.now(timezone.utc))
                sources.append(SourceBinding(domain='body',evidence_ref='body_source',owner_id=self.uid,record_id=rid,
                    message_ids=(mid,),snapshot_sha256=digest(origin.snapshot),usage='NOT_SUPPLIED'))
        if profile!='STATE':
            statement=f'{relation_label}는 내 친구야.'
            fields=dict(person_label=relation_label,identity_kind='named',record_kind='social_relation',
                relationship_type='friend',meaning_relation_type=None,relationship_statement=statement,temporal_scope='current',confidence=.95)
            mid,aid=self.record('relationship','record_relationship_event',{'records':[fields]},statement)
            with self.factory() as db:rid=db.scalar(select(RelationshipEvent.id).where(RelationshipEvent.agent_action_id==aid))
            sources.append((rid,mid))
        question=self.message(f'{relation_label}와 내일 일정에 관해 생각해 볼까?')
        if profile!='STATE':
            rid,mid=sources.pop()
            with self.factory() as db:
                origin=read_relationship_source(db,self.uid,rid,datetime.now(timezone.utc),f'{relation_label}와 내일 일정에 관해 생각해 볼까?')
                sources.append(SourceBinding(domain='relationship',evidence_ref=origin.evidence_ref,owner_id=self.uid,record_id=rid,
                    message_ids=origin.message_ids,snapshot_sha256=digest(origin.snapshot),usage='NOT_SUPPLIED'))
        return InspectionRequest(profile=profile,conversation_id=self.cid,question_message_id=question,
            window=self.window,schedule=self.capture(),sources=tuple(sources))

    def inspect(self,request,**kwargs):return inspect_personalization(self.factory,AuthPrincipal(self.uid),request,**kwargs)

    def test_P01_State_canonical_read_and_DB_unchanged(self):
        request=self.inputs();before=self.domain();result=self.inspect(request)
        self.assertEqual(result.status,'VERIFIED_READ_ONLY');self.assertFalse(result.model_allowed)
        self.assertEqual(result.checked_domains,('schedule','body'));self.assertEqual(self.domain(),before)
        with self.assertRaises(MixedScheduleH1Unsupported):require_personalization_model_context(result)

    def test_P02_Relationship_history_not_current_fact_or_schedule_link(self):
        request=self.inputs('RELATIONSHIP');result=self.inspect(request)
        self.assertEqual(result.status,'VERIFIED_READ_ONLY');self.assertFalse(result.current_relationship_fact_allowed)
        self.assertNotIn('민수',result.model_dump_json());self.assertNotIn('친구',result.model_dump_json())
        self.assertFalse(result.model_allowed)

    def test_P03_three_domains_inspected_but_not_supplied(self):
        request=self.inputs('STATE_RELATIONSHIP');result=self.inspect(request)
        self.assertEqual(result.status,'VERIFIED_READ_ONLY')
        self.assertEqual(set(result.checked_domains),{'schedule','body','relationship'})
        with self.assertRaises(MixedScheduleH1Unsupported):require_personalization_model_context(result,enabled=True)

    def test_P04_wrong_Owner_before_query(self):
        request=self.inputs().model_dump(mode='json');request['sources'][0]['owner_id']=str(self.oid)
        with patch('agent.schedule_personalization.readonly_session',side_effect=AssertionError('must not query')):
            self.assertEqual(self.inspect(request).status,'FORBIDDEN')

    def test_P05_forged_hash_and_Revision(self):
        request=self.inputs().model_dump(mode='json');request['sources'][0]['snapshot_sha256']='0'*64
        self.assertEqual(self.inspect(request).status,'REJECTED')
        request['sources'][0]['revision']=999
        self.assertEqual(self.inspect(request).status,'INVALID')

    def test_P06_old_State_ref_rejected(self):
        request=self.inputs()
        with self.factory() as db:
            row=db.get(BodyStateEvent,request.sources[0].record_id)
            row.created_at=datetime.now(timezone.utc)-timedelta(hours=3);row.updated_at=row.created_at;db.commit()
        self.assertEqual(self.inspect(request).status,'REJECTED')

    def test_P07_changed_Relationship_rejected_on_recheck(self):
        request=self.inputs('RELATIONSHIP');previous=self.inspect(request)
        with self.factory() as db:
            row=db.get(RelationshipEvent,request.sources[0].record_id);row.metadata_={**row.metadata_,'synthetic_revision':2};db.commit()
        self.assertEqual(self.inspect(request,previous=previous).status,'REJECTED')

    def test_P08_cancelled_Schedule_invalidates_old_request(self):
        from models import Schedule
        from agent.schedule_schemas import CancelScheduleArguments
        request=self.inputs()
        with self.factory() as db:row=db.scalar(select(Schedule).where(Schedule.user_id==self.uid))
        self.apply_plan('delete_schedule',CancelScheduleArguments(schedule_id=row.id,expected_revision=row.revision))
        self.assertEqual(self.inspect(request).status,'REJECTED')

    def test_P09_read_failure_is_not_empty(self):
        request=self.inputs()
        with patch('agent.schedule_personalization.collect_schedule_evidence',side_effect=OperationalError('synthetic',{},RuntimeError())):
            self.assertEqual(self.inspect(request).status,'UNAVAILABLE')

    def test_P10_Result_is_not_Model_capability(self):
        from pydantic import ValidationError
        request=self.inputs();result=self.inspect(request)
        with self.assertRaises(ValidationError):type(result).model_validate({**result.model_dump(),'model_allowed':True})
        self.assertFalse(result.execution_allowed)

    def test_P11_query_only_enforced(self):
        request=self.inputs();seen=[]
        original=_source_snapshot
        def no_write(db,*args,**kwargs):
            seen.append(db.connection().exec_driver_sql('PRAGMA query_only').scalar())
            return original(db,*args,**kwargs)
        with patch('agent.schedule_personalization._source_snapshot',side_effect=no_write):
            self.assertEqual(self.inspect(request).status,'VERIFIED_READ_ONLY')
        self.assertEqual(seen,[1])
        self.message('읽기 검사 후 연결이 원래대로 복원됨')

    def test_P12_ASGI_unsupported_profile_has_no_provider_reads(self):
        with patch('agent.schedule_personalization.inspect_personalization',side_effect=AssertionError('not a mixed Reader')),\
             patch('agent.schedule_personalization._source_snapshot',side_effect=AssertionError('must not query')):
            response,data=self.send('내일 일정 알려줘',schedule={'context_profile':'STATE_RELATIONSHIP'})
        self.assertEqual(response.status_code,200,response.text)
        actual=response.json()
        self.assertEqual(actual['schedule']['status'],'NOT_SUPPORTED')
        self.assertEqual(actual['schedule']['capabilities']['personalization_mixed_h1'],'NOT_SUPPORTED')

    def test_P13_expired_inspection_ticket(self):
        request=self.inputs();result=self.inspect(request).model_dump(mode='json')
        old=datetime.now(timezone.utc)-timedelta(minutes=6)
        result.update(captured_at=old.isoformat(),expires_at=(old+timedelta(minutes=5)).isoformat())
        self.assertEqual(self.inspect(request,previous=result).status,'EXPIRED')

    def test_P14_forged_Schedule_revision(self):
        from agent.schedule_evidence_schemas import ScheduleSnapshot
        from agent.schedule_evidence_snapshot import _payload
        request=self.inputs().model_dump(mode='json');snapshot=request['schedule']
        snapshot['items'][0]['source']['revision']=999
        snapshot['sha256']=digest(_payload(ScheduleSnapshot.model_validate(snapshot)))
        self.assertEqual(self.inspect(request).status,'REJECTED')

    def test_P15_other_person_cannot_replace_question_target(self):
        request=self.inputs('RELATIONSHIP')
        question=self.message('준호와 내일 일정을 살펴볼까?')
        request=request.model_copy(update={'question_message_id':question})
        self.assertEqual(self.inspect(request).status,'REJECTED')

    def test_P16_model_used_claim_is_not_accepted(self):
        request=self.inputs().model_dump(mode='json');request['sources'][0]['usage']='MODEL_REPORTED_USED'
        self.assertEqual(self.inspect(request).status,'INVALID')

    def test_P17_occurrence_cancellation_invalidates_inspection(self):
        from agent.schedule_recurrence_schemas import RecurrenceRule,CancelSeriesArguments
        request=self.inputs()
        sid=self.series(self.spec(title='합성 반복',start_at=self.start+timedelta(hours=2),end_at=None,
            recurrence=RecurrenceRule(frequency='weekly',weekdays=[0],count=3)),until=self.start+timedelta(days=30))
        request=request.model_copy(update={'schedule':self.capture()})
        self.assertEqual(self.inspect(request).status,'VERIFIED_READ_ONLY')
        self.apply_plan('cancel_schedule_series',CancelSeriesArguments(**self.target(sid,index=1)))
        self.assertEqual(self.inspect(request).status,'REJECTED')

    def test_P18_State_permission_revocation(self):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        request=self.inputs();self.assertEqual(self.inspect(request).status,'VERIFIED_READ_ONLY')
        with self.factory() as db:
            source=db.get(Message,request.sources[0].message_ids[0]);memory=Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        self.assertEqual(self.inspect(request).status,'REJECTED')

    def test_P19_missing_source_not_a_personalization_guess(self):
        request=self.inputs().model_dump(mode='json');request['sources']=[]
        self.assertEqual(self.inspect(request).status,'INVALID')

    def test_P20_forged_model_capability_still_rejected(self):
        with self.assertRaises(MixedScheduleH1Unsupported):
            require_personalization_model_context({'model_allowed':True,'h1_profile':'caller_invented_profile'})

    def test_P21_inspection_cannot_pollute_model_usage_scope(self):
        from memory_use_policy_service import usage_scope
        request=self.inputs()
        with usage_scope(self.uid,'RECOMMENDATION',self.factory) as usage:
            before=(dict(usage.grants),dict(usage.sources))
            with patch('agent.schedule_personalization.readonly_session',side_effect=AssertionError('must not query')):
                result=self.inspect(request)
            self.assertEqual(result.reason,'active_usage_context_unsupported')
            self.assertEqual((usage.grants,usage.sources),before)

    def test_P22_changed_question_invalidates_previous_inspection(self):
        request=self.inputs();previous=self.inspect(request)
        with self.factory() as db:
            question=db.get(Message,request.question_message_id);question.content='변경된 합성 질문';db.commit()
        self.assertEqual(self.inspect(request,previous=previous).status,'INVALID')

    def test_P23_all_three_State_readers_remain_independent(self):
        request=self.inputs();sources=list(request.sources)
        for domain,kind,intent,model,args,statement in (
            ('cognitive','cognitive_state','record_cognitive_state',CognitiveStateEvent,{'focus':.3,'confidence':.95},'지금 집중이 잘 안 돼.'),
            ('emotion','emotion','record_emotion',EmotionEvent,{**dict.fromkeys('FADJCGTR',.1),'confidence':.95},'지금 약간 불안해.')):
            mid,aid=self.record(kind,intent,args,statement)
            with self.factory() as db:
                rid=db.scalar(select(model.id).where(model.agent_action_id==aid))
                source=SourceBinding(domain=domain,evidence_ref=domain+'_source',owner_id=self.uid,record_id=rid,
                    message_ids=(mid,),snapshot_sha256='0'*64,usage='NOT_SUPPLIED')
                source=source.model_copy(update={'snapshot_sha256':digest(_source_snapshot(db,source,datetime.now(timezone.utc)))})
            sources.append(source)
        result=self.inspect(request.model_copy(update={'sources':tuple(sources)}))
        self.assertEqual(result.status,'VERIFIED_READ_ONLY');self.assertFalse(result.model_allowed)
        self.assertEqual(set(result.checked_domains),{'schedule','body','emotion','cognitive'})

    def test_P24_other_Conversation_relationship_not_combined(self):
        request=self.inputs('RELATIONSHIP')
        with self.factory() as db:
            other=Conversation(user_id=self.uid,title='separate synthetic context',metadata_={});db.add(other);db.flush()
            question=Message(user_id=self.uid,conversation_id=other.id,role='user',content='민수와 내일 일정에 관해 생각해 볼까?',metadata_={})
            db.add(question);db.commit();cid,mid=other.id,question.id
        self.assertEqual(self.inspect(request.model_copy(update={'conversation_id':cid,'question_message_id':mid})).status,'REJECTED')

    def test_P25_duplicate_schedule_refs_not_counted_twice(self):
        request=self.inputs().model_dump(mode='json')
        request['schedule']['items'].append(request['schedule']['items'][0])
        self.assertEqual(self.inspect(request).status,'INVALID')

    def test_P26_inspection_size_budget_before_read(self):
        request=self.inputs()
        with patch('agent.schedule_personalization.MAX_MODEL_INPUT_BYTES',128),\
             patch('agent.schedule_personalization.readonly_session',side_effect=AssertionError('must not query')):
            self.assertEqual(self.inspect(request).status,'INVALID')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--result',required=True);args=parser.parse_args()
    suite=unittest.TestSuite(Cases(name) for name in sorted(vars(Cases)) if name.startswith('test_P'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    summary={'tests':result.testsRun,'PASS':result.testsRun-len(result.failures)-len(result.errors),
        'FAIL':len(result.failures),'ERROR':len(result.errors),'Native_PostgreSQL':'NOT_RUN','actual_API_calls':0,
        'mixed_H1_model_supply':'BLOCKED','scope':'READ_ONLY_INPUT_INSPECTION_NOT_PERSONALIZED_RECOMMENDATION'}
    Path(args.result).write_text(json.dumps(summary,indent=2)+'\n',encoding='ascii')
    print(json.dumps(summary));raise SystemExit(0 if result.wasSuccessful() else 1)
