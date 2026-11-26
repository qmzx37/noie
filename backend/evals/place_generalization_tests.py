"""D-1 clause meaning and source-binding checks on the existing guarded RAM fixture."""
import json
from pathlib import Path
import sys


def run():
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    sys.path.insert(0, str(subject/'backend/evals'))
    from proposal_view_tests import build
    Base = build(subject)
    import importlib, os, traceback
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    from uuid import UUID
    from sqlalchemy import select
    from auth_ownership import require_core_principal
    from models import Message, PlaceEvent, Recommendation, DailyLifeEvent, GoalProgressEvent
    from agent.place_event_service import resolve_current_situation
    from agent.place_schemas import explicit_context_statement
    from agent.lv4.read_providers import make_read_providers, read_evidence_links
    from agent.lv4.context_bridge import Lv4ContextBridge
    from agent.lv4.recommendation_context import RecommendationContext
    from agent.lv4.recommendation_specialist import prepare_evidence
    import main
    import relationship_regression as safety

    class Fixture(Base):
        def setUp(self):
            super().setUp()
            self.stack.enter_context(patch.object(importlib.import_module('agent.record_place_event_executor'),'SessionLocal',self.factory))
            original = self.app
            self.app = main.app
            self.stack.enter_context(patch.dict(main.app.dependency_overrides,{**original.dependency_overrides,
                require_core_principal:lambda:self.principal,main.resolve_auth_principal:lambda:self.principal}))
            self.stack.enter_context(patch.dict(os.environ,NOIE_AUTH_ENABLED='true',NOIE_RATE_LIMIT_ENABLED='false'))
            self.observations = {}
            self.clock = datetime.now(timezone.utc)-timedelta(minutes=2)

        def source(self,text):
            r=self.call('POST',f'/conversations/{self.cid}/messages',dict(role='user',content=text))
            self.assertEqual(r.status_code,201,r.text)
            mid=UUID(r.json()['id']);self.clock+=timedelta(seconds=1)
            with self.factory() as db:
                db.get(Message,mid).created_at=self.clock;db.commit()
            return mid

        def record(self,text,name,expected='completed'):
            mid=self.source(text)
            p=self.call('POST','/agent/tool-plan',dict(actions=[dict(type='place',intent='record_place_event',
                mode='record',reason='Synthetic typed candidate',confidence=.95,requires_confirmation=False,
                execution_order=1,arguments=dict(place_name=name,kind='context',preference=None,occurred_at=None))]))
            self.assertEqual(p.status_code,200,p.text)
            saved=self.call('POST','/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),
                message_id=str(mid),plans=p.json()['plans']))
            self.assertEqual(saved.status_code,201,saved.text)
            response=self.call('POST',f"/agent/actions/{saved.json()[0]['action_id']}/execute",dict(user_id=str(self.uid)))
            self.assertEqual(response.status_code,200,response.text)
            self.observations.setdefault('writes',[]).append(dict(input=text,source=str(mid),candidate=name,response=response.json()))
            self.assertEqual(response.json()['action']['status'],expected,response.text)
            if expected=='completed':
                rid=UUID(response.json()['action']['result']['data']['place_event_id'])
                with self.factory() as db:
                    row=db.get(PlaceEvent,rid)
                    self.assertEqual((row.message_id,row.user_id,row.place_name),(mid,self.uid,name))
            return mid

        def state(self):
            with self.factory() as db:
                value=resolve_current_situation(db,self.uid,datetime.now(timezone.utc))
            self.observations['state']=value.model_dump(mode='json') if value else None
            return value

        def positive(self,text,name,change='present',seed=False):
            if seed:self.record('지금 카페에 있어.','카페')
            if change=='left':self.record(f'지금 {name}에서 독서 중이야.',name)
            mid=self.record(text,name)
            state=self.state()
            self.assertIsNotNone(state)
            self.assertEqual(state.reason,'departed' if change=='left' else 'reported')
            self.assertEqual(state.place,None if change=='left' else name)
            parsed=explicit_context_statement(text)
            self.assertEqual((parsed['place'],parsed['change']),(name,change))
            self.assertIn(name,text)
            if change=='present':
                context=Lv4ContextBridge(make_read_providers(session_factory=self.factory)).build(user_id=self.uid,
                    current_utterance=f'{name}에 있을까 카페 갈까?',reference_time=datetime.now(timezone.utc)).context
                self.assertTrue(any(p.place_name==name for p in context.places))
                evidence=prepare_evidence(RecommendationContext(current_utterance=f'{name}에 있을까 카페 갈까?',
                    reference_time=datetime.now(timezone.utc),places=context.places))
                links=read_evidence_links(session_factory=self.factory,user_id=self.uid,memories=[],evidence=evidence,
                    reference_time=datetime.now(timezone.utc),question=f'{name}에 있을까 카페 갈까?')
                self.assertTrue(any(link.message_ids==(mid,) and link.validity=='VERIFIED_SOURCE' for link in links))
                self.observations['evidence']=[dict(domain=l.domain,validity=l.validity,record=str(l.record_id),
                    sources=[str(i) for i in l.message_ids]) for l in links]
            for model in (Recommendation,DailyLifeEvent,GoalProgressEvent):self.assertEqual(self.rows(model),[])

    positive=[('G01','현재 도서관에 있어.','도서관','present',False),
        ('G02','지금 도서관에 있습니다.','도서관','present',False),
        ('G03','도서관에 도착했어.','도서관','present',False),
        ('G04','이제 도서관에서 나왔습니다.','도서관','left',False),
        ('G05','지금은 카페가 아니라 도서관에 있어요.','도서관','present',True),
        ('G06','아까는 카페에 있었는데 지금은 도서관이야.','도서관','present',True),
        ('G08','현재 작업실에 있다.','작업실','present',False),
        ('G09','저는 연구실에 도착했습니다.','연구실','present',False)]
    def pending(case):
        case.record('지금 카페에 있어.','카페');case.source('연구실에 도착했어.')
        state=case.state();case.assertEqual((state.reason,state.place),('pending',None))
    def wrong_target(case):
        case.record('지금은 카페가 아니라 도서관에 있어요.','카페','failed')
        case.assertEqual(case.rows(PlaceEvent),[])
    def negative(case):
        case.record('지금 카페에 있어.','카페');case.source('지금은 카페에 없어.')
        state=case.state();case.assertEqual((state.reason,state.place),('pending',None))
    def omitted(case):
        case.record('지금 도서관에 있어.','도서관')
        before=case.state().model_dump()
        case.record('도착했어.','도서관','failed');case.assertEqual(len(case.rows(PlaceEvent)),1)
        case.assertIsNone(explicit_context_statement('도착했어.'))
        case.assertEqual(case.state().model_dump(),before)
    def wrong_time(case):
        case.record('내일 연구실에 있어.','연구실','failed')
        case.assertEqual(case.rows(PlaceEvent),[])
    def unrelated_negative(case):
        case.record('지금 도서관에 있어.','도서관');case.source('지금은 카페에 없어.')
        state=case.state();case.assertEqual((state.reason,state.place),('reported','도서관'))
    def pending_transition(case):
        case.record('지금 카페에 있어.','카페')
        case.source('아까는 카페에 있었는데 지금은 도서관이야.')
        state=case.state();case.assertEqual((state.reason,state.place),('pending',None))
    def chat_compound(case):
        from contextlib import ExitStack
        from uuid import uuid4
        import chat_agent_integration_service as integration
        from agent.schemas import OrchestratorResult
        text='아까는 카페에 있었는데 지금은 도서관이야.'
        route=OrchestratorResult(needs_action=True,actions=[dict(type='place',intent='record_place_event',mode='record',
            reason='Synthetic routing for source-contract test',confidence=.95,requires_confirmation=False,execution_order=1,
            arguments=dict(place_name='도서관',kind='context',preference=None,occurred_at=None))])
        view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='합성 상태')
        analysis=dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),
            emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='false',NOIE_LV4_SHADOW_ENABLED='0'))
            stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
            stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='장소 보고를 확인했어요.'))
            stack.enter_context(patch.object(main,'retrieve_relevant_memories_safe',return_value=[]))
            stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
            stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=route))
            stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
            stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
            stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
            response=case.call('POST','/chat',dict(text=text,request_id=str(uuid4())))
        case.assertEqual(response.status_code,200,response.text)
        rows=case.rows(PlaceEvent);case.assertEqual(len(rows),1)
        case.assertEqual((rows[0].place_name,str(rows[0].message_id)),('도서관',response.json()['user_message_id']))
        case.assertEqual(case.state().place,'도서관')
        case.observations['chat']=response.json()
        for model in (Recommendation,DailyLifeEvent,GoalProgressEvent):case.assertEqual(case.rows(model),[])
    def safety_cases(case):
        rejected=['어제 도서관에 있었어.','내일 도서관에 있을 거야.','친구가 현재 연구실에 있어.',
            '"도서관에 도착했어."','지금 도서관에 있어?','현재 도서관에 있다면 좋겠어.',
            '아까는 카페에 있었는데 친구는 지금 도서관에 있어.','지금 카페에 있고 지금 도서관에 있어.',
            '내일은 카페가 아니라 도서관에 있을 거야.','지금 도서관에 있다고 말했어.']
        for text in rejected:case.assertIsNone(explicit_context_statement(text),text)
        case.observations['rejected_inputs']=rejected
    cases={key:(lambda c,t=text,n=name,ch=change,s=seed:c.positive(t,n,ch,s)) for key,text,name,change,seed in positive}
    cases.update(P01=pending,P02=wrong_target,P03=negative,P04=omitted,P05=safety_cases,P06=wrong_time,
        P07=unrelated_negative,P08=pending_transition,Q01=chat_compound)
    if any(key not in cases for key in requested):raise ValueError('Unknown generalization contract')
    results=[]
    for key in requested or cases:
        case,error=Fixture('test_PV05_current_user_report_not_relabelled_as_proposal'),None
        try:
            case.setUp();cases[key](case)
        except Exception:error=traceback.format_exc()
        finally:
            if hasattr(case,'stack'):case.tearDown();case.doCleanups()
        results.append(dict(id=key,status='FAIL' if error else 'PASS',error=error,observations=case.observations))
        print(key,results[-1]['status'],flush=True)
    (out/'EVIDENCE.json').write_text(json.dumps(dict(results=results,guards=safety.SAFE,actual_model='NOT_RUN',
        mode='Real product RAM/Gateway/Action/Executor; typed model candidates replayed'),ensure_ascii=False,indent=2),encoding='utf8')
    return int(any(r['status']!='PASS' for r in results))


if __name__=='__main__':
    if '--child' in sys.argv:raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
