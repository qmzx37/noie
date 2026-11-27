"""Place suggestions and scoped read costs: real RAM/ASGI, synthetic model output."""
import json
from pathlib import Path
import sys


def run(extend_cases=None):
    out,subject,requested=Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4:]
    sys.path.insert(0,str(subject/'backend/evals'))
    from proposal_view_tests import build
    Base=build(subject)
    import hashlib
    import importlib
    import os
    import traceback
    from contextlib import ExitStack
    from unittest.mock import patch
    from uuid import UUID,uuid4
    from sqlalchemy import select,event
    import database
    import main
    import chat_agent_integration_service as integration
    import relationship_regression as safety
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from agent.schemas import OrchestratorResult
    from models import (AgentAction,Activity,Conversation,Message,PlaceEvent,ObjectIdentity,ObjectAlias,
        ObjectMentionIdentityLink,DailyLifeEvent,GoalProgressEvent,Recommendation)

    class Fixture(Base):
        def setUp(self):
            super().setUp()
            for name in ('record_place_event_executor','save_object_mention_executor','create_object_identity_executor','place_memory_executor'):
                self.stack.enter_context(patch.object(importlib.import_module('agent.'+name),'SessionLocal',self.factory))
            original=self.app
            self.app=main.app
            self.stack.enter_context(patch.dict(main.app.dependency_overrides,{**original.dependency_overrides,
                require_core_principal:lambda:self.principal,main.resolve_auth_principal:lambda:self.principal}))
            self.stack.enter_context(patch.dict(os.environ,NOIE_AUTH_ENABLED='true',NOIE_RATE_LIMIT_ENABLED='false',
                NOIE_ACTIVITY_RECORDER_ENABLED='true',NOIE_OBJECT_MENTION_ENABLED='true',NOIE_OBJECT_IDENTITY_ENABLED='true'))
            self.observations=[]
            self.targets={}

        def fingerprint(self):
            with self.factory() as db:
                rows={table.name:sorted([dict(row) for row in db.execute(table.select()).mappings()],key=str)
                    for table in database.Base.metadata.sorted_tables}
            return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest()

        def post(self,path,body,expected=200,*,readonly=False):
            before=self.fingerprint() if readonly else None
            sql=[]
            def observe(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
            event.listen(self.engine,'before_cursor_execute',observe)
            import time
            started=time.perf_counter()
            try:response=self.call('POST',path,body)
            finally:event.remove(self.engine,'before_cursor_execute',observe)
            self.observations.append(dict(path=path,http=response.status_code,request=body,response=response.json(),
                SQL=len(sql),DML=sum(op in {'INSERT','UPDATE','DELETE'} for op in sql),readonly=readonly,
                elapsed_ms=(time.perf_counter()-started)*1000))
            self.assertEqual(response.status_code,expected,response.text)
            if readonly:
                self.assertFalse(any(op in {'INSERT','UPDATE','DELETE'} for op in sql))
                self.assertEqual(self.fingerprint(),before)
            return response.json()

        def chat(self,text,place=False,kind='preference'):
            args=dict(place_name='Atlas',kind='preference',preference='like',occurred_at=None,
                report_spans=dict(statement=dict(start=0,end=len(text)),target=dict(start=text.index('Atlas'),end=text.index('Atlas')+5),
                    purpose=dict(start=text.index('독서'),end=text.index('독서')+2))) if place and kind=='preference' else None
            if place and kind!='preference':
                args=dict(place_name='Atlas',kind=kind,preference=None,occurred_at=None)
            route=OrchestratorResult(needs_action=place,actions=[dict(type='place',intent='record_place_event',mode='record',
                reason='Synthetic source-bound Place report',confidence=.95,requires_confirmation=False,execution_order=1,arguments=args)] if place else [])
            view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='합성 상태')
            analysis=dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),
                emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='false',NOIE_LV4_SHADOW_ENABLED='0'))
                stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
                stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='보고를 확인했어요.'))
                for module in (main,integration):
                    stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',return_value=[]))
                stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=route))
                stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
                stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
                stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
                stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
                return self.post('/chat',dict(text=text,conversation_id=str(self.cid),request_id=str(uuid4())))

        def recommend(self, text, args=None, *, reasoner=None, request=None, expected_http=200, operation=None, extra_actions=(), body_override=None, analysis_override=None):
            import lv4_production_service as production
            from agent.lv4.context_bridge import Lv4ContextBridge
            from agent.lv4.read_providers import make_read_providers
            actions = [] if args is None else [dict(type='place', intent='record_place_event', mode='record',
                reason='Synthetic source-bound Place candidate', confidence=.95, requires_confirmation=False,
                execution_order=1, arguments=args)]
            if operation is not None:
                actions=[dict(type='place',intent='manage_place_memory',mode='execute',reason='Explicit synthetic Place selection',
                    confidence=.95,requires_confirmation=True,execution_order=1,arguments=operation)]
            actions.extend(extra_actions)
            route = OrchestratorResult(needs_action=bool(actions), actions=actions)
            view = dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='합성 상태')
            analysis = dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),
                emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
            if analysis_override is not None:analysis=analysis_override
            def bridge(owner, memories):
                return Lv4ContextBridge(make_read_providers(session_factory=self.factory, memory_provider=lambda *a:[]))
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='true' if reasoner else 'false', NOIE_LV4_SHADOW_ENABLED='0'))
                stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
                stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='장소 보고를 확인했어요.'))
                stack.enter_context(patch.object(main,'retrieve_relevant_memories_safe',return_value=[]))
                stack.enter_context(patch.object(integration,'retrieve_relevant_memories_safe',return_value=[]))
                stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=route))
                stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
                stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
                stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
                stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
                if reasoner:
                    stack.enter_context(patch.object(production,'_make_bridge',side_effect=bridge))
                    stack.enter_context(patch.object(production,'OpenAIRecommendationAdapter',return_value=reasoner))
                response = self.call('POST','/chat',body_override or dict(text=text,conversation_id=str(self.cid),request_id=str(request or uuid4())))
            self.observations.append(dict(path='/chat',input=text,args=args,http=response.status_code,response=response.json()))
            self.assertEqual(response.status_code,expected_http,response.text)
            return response.json()

        def execute(self,intent,args,message_id,*,approved=False):
            plans=self.post('/agent/tool-plan',dict(actions=[dict(type='daily_life' if intent=='record_daily_trace' else 'object',
                intent=intent,mode='record' if intent=='record_daily_trace' else 'execute',reason='Explicit synthetic selection',
                confidence=.95,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
            action=self.post('/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),
                message_id=str(message_id),plans=plans),201)[0]
            if approved:
                self.assertEqual(action['status'],'pending_confirmation')
                self.post(f"/agent/actions/{action['action_id']}/execute",dict(user_id=str(self.uid)),409)
                action=self.post(f"/agent/actions/{action['action_id']}/confirm",dict(user_id=str(self.uid),confirmation_id=action['confirmation_id']))
            result=self.post(f"/agent/actions/{action['action_id']}/execute",dict(user_id=str(self.uid)))
            self.assertEqual(result['action']['status'],'completed',result)
            return result['action']['result']['data']

        def identity(self,label='Atlas 본점'):
            # 기존 parser가 지원하는 활동명. place 종류/이름은 사용자가 별도 선택·승인합니다.
            mid=self.chat('Atlas 독서했어.')['user_message_id']
            self.execute('record_daily_trace',dict(summary='Atlas 독서했어.',category=None),mid)
            activity=next(a for a in self.rows(Activity) if str(a.message_id)==mid)
            mention=self.execute('save_object_mention',dict(activity_id=str(activity.id),kind='place',label='Atlas',
                source_span=dict(start=0,end=5)),mid,approved=True)
            result=self.execute('create_object_identity_from_mention',dict(mention_id=mention['mention_id'],alias=label,naming_basis='user_label'),mid,approved=True)
            return result,UUID(mid)

        def source(self,kind='preference'):
            text={'preference':'나는 독서할 때 Atlas를 좋아해.','visit':'나는 Atlas에 다녀왔어.','context':'지금 Atlas에 있어.'}[kind]
            mid=self.chat(text,place=True,kind=kind)['user_message_id']
            row=next(r for r in self.rows(PlaceEvent) if str(r.message_id)==mid)
            request=self.message('이전에 보고한 장소의 연결 후보를 확인하고 싶어.')
            return row,request

        def candidates(self,row,request,expected=200):
            result=self.post(f'/place-events/{row.id}/identity-candidates',dict(request_message_id=str(request),query='Atlas'),expected,readonly=True)
            if expected==200:
                self.targets.update({item['identity_id']:item['target_digest'] for item in result['candidates']})
            return result

        def preview(self,row,request,target,source_digest,expected=200,revision=1):
            return self.post(f'/place-events/{row.id}/identity-preview',dict(request_message_id=str(request),
                identity_id=target,expected_identity_revision=revision,expected_source_digest=source_digest,
                expected_target_digest=self.targets.get(target,'0'*64)),expected,readonly=True)


    from models.place_memory import PlaceEventIdentityLink as Link,PlaceReportRevision as Revision
    from agent.place_memory_schemas import TOOL
    from sqlalchemy.exc import IntegrityError

    def args(row,op='create_identity',**extra):
        return dict(place_event_id=str(row.id),operation=op,expected_link_revision=0,expected_report_revision=0,**extra)

    def plan(c,row,request,values):
        plans=c.post('/agent/tool-plan',dict(actions=[dict(type='place',intent=TOOL,mode='execute',
            reason='Explicit user-selected Place operation',confidence=.95,requires_confirmation=True,
            execution_order=1,arguments=values)]))['plans']
        return c.post('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),
            message_id=str(request),plans=plans),201)[0]

    def confirm(c,action):
        return c.post(f"/agent/actions/{action['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=action['confirmation_id']))

    def execute(c,action,status=200):
        return c.post(f"/agent/actions/{action['action_id']}/execute",dict(user_id=str(c.uid)),status)

    def operate(c,row,request,values):
        action=plan(c,row,request,values)
        confirm(c,action)
        result=execute(c,action)
        c.assertEqual(result['action']['status'],'completed',result)
        return action,result['action']['result']['data']

    def created(c):
        row,_=c.source();request=c.message('이 장소를 Atlas 본점으로 새로 구분해서 연결해줘.')
        action,receipt=operate(c,row,request,args(row,alias='Atlas 본점'))
        return row,action,receipt,c.rows(Link)[0].identity_id


    from agent.place_suggestion import PlaceSuggestion
    from agent.lv4.recommendation_specialist import RecommendationDecision
    from models import ChatRequestRecord

    def choose(c,received):
        def reasoner(request,evidence):
            places=[e for e in evidence if e.source_type=='place']
            received.extend(json.loads(e.summary) for e in places)
            pref=next(e for e in places if json.loads(e.summary)['kind']=='preference' and json.loads(e.summary)['preference']=='like')
            visits=[e.evidence_ref for e in places if json.loads(e.summary)['kind']=='visit']
            choice=PlaceSuggestion(version='place-suggestion-v1',purpose='reading',preference_ref=pref.evidence_ref,experience_refs=tuple(visits))
            return RecommendationDecision(recommendation=None,used_evidence_refs=['current',*choice.refs()],place_suggestion=choice)
        return reasoner

    def pn(c):
        row,_,_,ident=created(c)
        request=c.message('독서 보고를 Atlas 별관이라는 새 장소에 연결해줘.')
        other,_=c.source()
        operate(c,other,request,args(other,alias='Atlas 별관'))
        target=next(l.identity_id for l in c.rows(Link) if l.place_event_id==other.id)
        request=c.message('첫 선호 보고만 선택한 별관으로 정정해줘.')
        operate(c,row,request,dict(args(row,'link',identity_id=str(target),expected_identity_revision=1),expected_link_revision=1))
        received=[];request=uuid4()
        import lv4_production_service as production
        real=production._run_pipeline;project=production.project_lv4_decision
        def pipeline(*a,**kw):
            try:
                value=real(*a,**kw)
                c.observations.append(dict(pipeline=value.model_dump(mode='json')))
                return value
            except Exception:
                c.observations.append(dict(pipeline_error=traceback.format_exc()));raise
        def projection(*a,**kw):
            try:return project(*a,**kw)
            except Exception:
                c.observations.append(dict(projection_error=traceback.format_exc()));raise
        import agent.place_suggestion as contract
        actual=contract.validate_material
        stage=integration.stage_final_chat_recommendation
        def validation(*a,**kw):
            try:return actual(*a,**kw)
            except Exception:
                c.observations.append(dict(material_error=traceback.format_exc()));raise
        def staging(*a,**kw):
            try:return stage(*a,**kw)
            except Exception:
                c.observations.append(dict(stage_error=traceback.format_exc()));raise
        with patch.object(production,'_run_pipeline',side_effect=pipeline),patch.object(production,'project_lv4_decision',side_effect=projection),patch.object(contract,'validate_material',side_effect=validation),patch.object(integration,'stage_final_chat_recommendation',side_effect=staging):
            result=c.recommend('독서할 장소를 추천해줘.',reasoner=choose(c,received),request=request)
        c.assertTrue(received)
        c.assertIn('Atlas 별관',result['reply'])
        c.assertIn('독서해 보는 것을 제안',result['reply'])
        c.assertIn('직접 보고하신 선호',result['reply'])
        c.assertIn('현재 영업',result['reply'])
        c.assertEqual(result.get('proposal_view',{}).get('execution_authority'),'none')
        c.assertEqual(len(c.rows(Recommendation)),1,c.observations)
        display=c.call('GET',f"/recommendations/display?conversation_id={c.cid}&message_id={result['user_message_id']}")
        c.assertEqual(display.status_code,200,display.text)
        c.assertEqual((display.json()['state'],display.json()['reply']),('allowed',result['reply']))
        c.assertEqual(c.rows(Recommendation)[0].primary_action,'"Atlas 별관"(사용자 지정 장소)에서 독서해 보는 것을 제안해요.')
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        before=len(c.rows(AgentAction))
        repeated=c.recommend('독서할 장소를 추천해줘.',reasoner=choose(c,[]),request=request)
        c.assertEqual(result,repeated)
        c.assertEqual(len(c.rows(AgentAction)),before);c.assertEqual(len(c.rows(Recommendation)),1)
        c.observations.append(dict(original_PN01_string='FAIL preserved in original file',new_meaning='corrected identity + purpose + attributed preference + uncertainty + no execution',reply=result['reply']))

    def cost(c):
        row,_,_,ident=created(c)
        for count in (1,3,5):
            while len(c.rows(PlaceEvent))<count:
                another,request=c.source()
                operate(c,another,request,args(another,'link',identity_id=str(ident),expected_identity_revision=1))
            sql=[]
            def observe(conn,cursor,statement,*unused):sql.append(statement)
            before=c.fingerprint()
            event.listen(c.engine,'before_cursor_execute',observe)
            try:
                response=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
                listing=c.call('GET',f'/users/{c.uid}/place-events')
            finally:event.remove(c.engine,'before_cursor_execute',observe)
            c.assertEqual(response.status_code,200,response.text);c.assertEqual(listing.status_code,200,listing.text)
            c.assertEqual(len(listing.json()),count)
            c.assertEqual(c.fingerprint(),before)
            c.assertFalse(any(s.split()[0].upper() in {'INSERT','UPDATE','DELETE'} for s in sql))
            c.observations.append(dict(scope='same-identity linked detail + list',records=count,SQL=len(sql),DML=0,
                repeated_queries={s:sql.count(s) for s in set(sql) if sql.count(s)>1}))

    def flow(c):
        pref,_=c.source()
        text='나는 독서할 때 Atlas에서 사람이 많아 불편한 경험을 겪었어.'
        record=dict(place_name='Atlas',kind='visit',preference=None,occurred_at=None,report_spans=dict(
            statement=dict(start=0,end=len(text)),target=dict(start=text.index('Atlas'),end=text.index('Atlas')+5),
            purpose=dict(start=text.index('독서'),end=text.index('독서')+2)))
        response=c.recommend(text,args=record)
        visit=next(p for p in c.rows(PlaceEvent) if str(p.message_id)==response['user_message_id'])
        request=c.message('이 방문을 Atlas 본점으로 선택해서 연결해줘.')
        operate(c,visit,request,args(visit,alias='Atlas 본점'))
        request=c.message('독서 선호 장소는 Atlas 별관으로 선택할게.')
        operate(c,pref,request,args(pref,alias='Atlas 별관'))
        target=next(l.identity_id for l in c.rows(Link) if l.place_event_id==pref.id)
        request=c.message('불편했던 방문 장소도 선택한 별관으로 정정해줘.')
        operate(c,visit,request,dict(args(visit,'link',identity_id=str(target),expected_identity_revision=1),expected_link_revision=1))
        return pref,visit,target

    def experience(c):
        pref,visit,target=flow(c);received=[]
        response=c.recommend('독서할 장소를 추천해줘.',reasoner=choose(c,received))
        c.assertIn('"Atlas 별관"(사용자 지정 장소)에서 독서해 보는 것을 제안',response['reply'])
        c.assertIn('사람이 많아 불편한 경험',response['reply'])
        c.assertIn('나는 독서할 때 Atlas를 좋아해.',response['reply'])
        c.assertIn('현재 조건을 확인한 뒤 선택',response['reply'])
        c.assertNotIn('Atlas 본점',response['reply'])
        c.assertEqual(len(c.rows(Recommendation)),1)
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        c.observations.append(dict(reply=response['reply'],preference=str(pref.id),experience=str(visit.id),correct_identity=str(target),
            meaning='concrete conditional revisit candidate, attributed preference and discomfort reason, no current venue facts'))

    def blocked(c,kind):
        pref,visit,target=flow(c)
        question='독서할 장소를 추천해줘.'
        if kind=='unrelated':question='휴식할 장소를 추천해줘.'
        if kind=='denied':question='나는 Atlas를 좋아하지 않아. 독서할 장소를 추천해줘.'
        if kind=='withdraw':
            request=c.message('이 독서 선호를 철회해줘.')
            operate(c,pref,request,dict(args(pref,'withdraw'),expected_link_revision=1))
        if kind=='same_name':
            another,_=c.source('context')
            request=c.message('다른 지점도 Atlas 별관으로 구분해서 만들게.')
            operate(c,another,request,args(another,alias='Atlas 별관'))
            other=next(l.identity_id for l in c.rows(Link) if l.place_event_id==another.id)
            request=c.message('경험은 이름이 같은 다른 지점으로 연결해줘.')
            operate(c,visit,request,dict(args(visit,'link',identity_id=str(other),expected_identity_revision=1),expected_link_revision=2))
        if kind=='conflict':
            text='나는 독서할 때 Atlas를 싫어해.'
            record=dict(place_name='Atlas',kind='preference',preference='dislike',occurred_at=None,report_spans=dict(
                statement=dict(start=0,end=len(text)),target=dict(start=text.index('Atlas'),end=text.index('Atlas')+5),
                purpose=dict(start=text.index('독서'),end=text.index('독서')+2)))
            response=c.recommend(text,args=record)
            row=next(p for p in c.rows(PlaceEvent) if str(p.message_id)==response['user_message_id'])
            request=c.message('선택한 동일 장소에 대한 반대 선호도 연결해줘.')
            operate(c,row,request,args(row,'link',identity_id=str(target),expected_identity_revision=1))
        response=c.recommend(question,reasoner=choose(c,[]))
        c.assertEqual(c.rows(Recommendation),[],c.observations)
        c.assertNotIn('사용자 지정 장소)에서 독서해 보는 것을 제안',response['reply'])
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        c.observations.append(dict(rejected=kind,response=response['reply']))

    def stale(c):
        pref,visit,target=flow(c);request=uuid4();reasoner=choose(c,[])
        first=c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request)
        rec=c.rows(Recommendation)[0]
        change=c.message('이 방문 경험을 철회해줘.')
        operate(c,visit,change,dict(args(visit,'withdraw'),expected_link_revision=2))
        c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request,expected_http=409)
        response=c.call('GET',f'/recommendations/{rec.id}?user_id={c.uid}')
        c.assertEqual(response.status_code,404,response.text)
        before=c.fingerprint()
        restored=c.call('GET',f"/recommendations/display?conversation_id={c.cid}&message_id={first['user_message_id']}")
        c.assertEqual(restored.status_code,200,restored.text)
        c.assertEqual((restored.json()['state'],restored.json()['reply']),('restricted',None))
        c.assertEqual(c.fingerprint(),before)
        fresh=c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner)
        c.assertNotIn('사람이 많아 불편한 경험',fresh['reply'])
        c.assertIn('직접 보고하신 선호',fresh['reply'])
        c.assertEqual(len(c.rows(Recommendation)),2)
        c.assertEqual(c.rows(PlaceEvent)[0].place_name,'Atlas')

    def recovery_case(c,kind):
        from agent.executor_registry import get_executor,register_executor
        from agent import suggest_recommendation_executor as executor
        import chat_persistence_service as persistence
        import chat_recovery_service as recovery
        import chat_request_lifecycle as lifecycle
        from datetime import datetime,timezone
        from sqlalchemy.exc import SQLAlchemyError
        pref,visit,target=flow(c);request=uuid4();reasoner=choose(c,[])
        if kind=='precommit':
            old=get_executor('suggest_recommendation')
            def fail():raise RuntimeError('synthetic precommit failure')
            register_executor('suggest_recommendation',lambda context:executor.suggest_recommendation_executor(context,before_commit=fail))
            try:c.recommend('독서할 장소를추천해줘.',reasoner=reasoner,request=request,expected_http=503)
            finally:register_executor('suggest_recommendation',old)
            c.assertEqual(c.rows(Recommendation),[])
            c.recommend('독서할 장소를추천해줘.',reasoner=reasoner,request=request,expected_http=409)
            return
        if kind=='loss':
            complete=main.complete_chat_request
            def lost(*a,**kw):complete(*a,**kw);raise RuntimeError('synthetic response loss after commit')
            with patch.object(main,'complete_chat_request',side_effect=lost):
                with c.assertRaisesRegex(RuntimeError,'synthetic response loss'):c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request)
            with c.factory() as db:record=db.get(ChatRequestRecord,request);expected=record.response;c.assertEqual(record.status,'completed')
            c.assertEqual(c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request),expected)
        else:
            config=dict(NOIE_CHAT_RECOVERY_ENABLED='1',NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_LEASE_ENABLED='1',NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10')
            original=persistence._insert_chat_assistant
            def fail(db,*a,**kw):original(db,*a,**kw);raise SQLAlchemyError('synthetic assistant rollback')
            with patch.dict(os.environ,config),patch.object(lifecycle,'database_now',side_effect=lambda db:datetime.now(timezone.utc)),patch.object(recovery,'database_now',side_effect=lambda db:datetime.now(timezone.utc)):
                with patch.object(persistence,'_insert_chat_assistant',side_effect=fail):
                    c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request,expected_http=403)
                c.assertEqual(len(c.rows(Recommendation)),1)
                rec=c.rows(Recommendation)[0]
                action=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                result=recovery.recover_chat_request(c.principal,request)
                c.assertIn('Atlas 별관',result['reply'])
                c.assertEqual(c.rows(Recommendation)[0].id,rec.id)
                current=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
                c.assertEqual((current.id,current.attempt_count,current.result),(action.id,action.attempt_count,action.result))
                c.assertEqual(c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request),result)
        c.assertEqual(len(c.rows(Recommendation)),1)
        with c.factory() as db:
            record=db.get(ChatRequestRecord,request)
            c.assertIsNotNone(record.assistant_message_id)
            c.assertEqual(len(list(db.scalars(select(Message).where(Message.id==record.assistant_message_id)))),1)
            c.assertEqual(len(list(db.scalars(select(Message).where(Message.role=='assistant',Message.metadata_['request_id'].as_string()==str(request))))),1)

    def schema(c):
        from pydantic import ValidationError
        for extra in (dict(opening_hours='24h'),dict(claimed_effects=['reservation_done']),dict(identity_id=str(uuid4())),dict(public_message='백업 복구가 성공했어요.')):
            with c.assertRaises(ValidationError):PlaceSuggestion.model_validate(dict(version='place-suggestion-v1',purpose='reading',preference_ref='place_0',**extra))
        c.assertEqual(c.rows(Recommendation),[])

    def adapter(c,bad=False):
        from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
        from types import SimpleNamespace
        flow(c);calls=[]
        def create(**kw):
            payload=json.loads(kw['input'][1]['content']);items=payload['recommendation_evidence']
            pref=next(e for e in items if e['source_type']=='place' and json.loads(e['summary'])['kind']=='preference')
            visits=[e['evidence_ref'] for e in items if e['source_type']=='place' and json.loads(e['summary'])['kind']=='visit']
            candidate=dict(version='place-suggestion-v1',purpose='reading',preference_ref=pref['evidence_ref'],experience_refs=visits)
            if bad:candidate['opening_hours']='24h'
            value=dict(needs_action=True,actions=[],needs_user_input=False,input_question=None,future_work=None,
                place_question=None,place_suggestion=candidate,used_evidence_refs=['current',pref['evidence_ref'],*visits])
            calls.append(dict(schema=kw['text']['format']['schema'],model_payload=payload,output=value))
            return SimpleNamespace(status='completed',output_text=json.dumps(value,ensure_ascii=False))
        fake=SimpleNamespace(responses=SimpleNamespace(create=create))
        result=c.recommend('독서할 장소를 추천해줘.',reasoner=OpenAIRecommendationAdapter(client=fake))
        c.assertEqual(len(calls),1)
        if bad:c.assertEqual(c.rows(Recommendation),[]);c.assertNotIn('24h',result['reply'])
        else:c.assertEqual(len(c.rows(Recommendation)),1);c.assertIn('불편한 경험',result['reply'])
        c.observations.append(dict(fake_SDK_calls=calls,actual_model='NOT_RUN'))

    def restricted(c):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        pref,_,_=flow(c)
        c.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
        with c.factory() as db:
            source=db.get(Message,pref.message_id)
            memory=Memory(user_id=c.uid,kind='fact',content=source.content,metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        result=c.recommend('독서할 장소를 추천해줘.',reasoner=choose(c,[]))
        c.assertEqual(c.rows(Recommendation),[])
        c.assertNotIn('직접 보고하신 선호',result['reply'])

    def fresh_scope(c):
        from agent.place_read_scope import read_scope,prime_histories
        from agent.place_memory_service import project
        row,_,_,ident=created(c)
        with c.factory() as db,read_scope(db):
            base=db.get(PlaceEvent,row.id);prime_histories(db,[base]);old=project(db,base)
            c.assertEqual(old.identity_label,'Atlas 본점')
        request=c.message('Atlas 별칭을 추가해줘.')
        _,alias=operate(c,row,request,dict(args(row,'add_alias',identity_id=str(ident),expected_identity_revision=1,alias='Atlas'),expected_link_revision=1))
        request=c.message('선택한 별칭을 대표명으로 바꿔줘.')
        operate(c,row,request,dict(args(row,'set_primary',identity_id=str(ident),expected_identity_revision=2,alias_id=alias['alias_id']),expected_link_revision=1))
        with c.factory() as db,read_scope(db):
            current=project(db,db.get(PlaceEvent,row.id))
            c.assertEqual(current.identity_label,'Atlas');c.assertNotEqual(old._place_epoch,current._place_epoch)
        with c.factory() as db:db.get(Message,row.message_id).content='원문이 변경됐어.';db.commit()
        with c.factory() as db,read_scope(db):
            with c.assertRaises(ValueError):project(db,db.get(PlaceEvent,row.id))

    def generation_race(c):
        pref,_,_=flow(c);base=choose(c,[])
        def changed(request,evidence):
            choice=base(request,evidence)
            with c.factory() as db:db.get(Message,pref.message_id).content='선호 보고를 바꿨어.';db.commit()
            return choice
        c.recommend('독서할 장소를 추천해줘.',reasoner=changed,expected_http=403)
        c.assertEqual(c.rows(Recommendation),[])

    def forged_owner(c):
        from agent.place_suggestion import PlaceSuggestionMaterial,validate_material
        flow(c);result=c.recommend('독서할 장소를 추천해줘.',reasoner=choose(c,[]))
        action=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
        data=action.metadata_['chat_delivery']['decision']['place_suggestion']
        changed=json.loads(json.dumps(data));changed['sources'][0]['owner_id']=str(c.oid)
        with c.factory() as db:
            request=db.get(Message,action.message_id)
            with c.assertRaises(ValueError):validate_material(db,c.uid,request,PlaceSuggestionMaterial.model_validate(changed))
        c.assertEqual(len(c.rows(Recommendation)),1)

    def distinct_cost(c):
        from contextlib import nullcontext
        import agent.place_event_router as router
        row,_,_,_=created(c)
        for count in (1,3,5):
            while len(c.rows(PlaceEvent))<count:
                another,_=c.source();label='Atlas 지점 '+str(len(c.rows(PlaceEvent)))
                request=c.message(label+'으로 명시적으로 구분해줘.')
                operate(c,another,request,args(another,alias=label))
            outputs=[];costs=[];before=c.fingerprint()
            for cached in (False,True):
                statements=[]
                def observe(conn,cursor,statement,*unused):statements.append(statement)
                event.listen(c.engine,'before_cursor_execute',observe)
                try:
                    with ExitStack() as stack:
                        if not cached:stack.enter_context(patch.object(router,'read_scope',side_effect=lambda db:nullcontext()))
                        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
                        listing=c.call('GET',f'/users/{c.uid}/place-events')
                    c.assertEqual(detail.status_code,200,detail.text);c.assertEqual(listing.status_code,200,listing.text)
                    outputs.append((detail.json(),listing.json()));costs.append(len(statements))
                finally:event.remove(c.engine,'before_cursor_execute',observe)
                c.assertFalse(any(s.split()[0].upper() in {'INSERT','UPDATE','DELETE'} for s in statements))
            c.assertEqual(outputs[0],outputs[1]);c.assertEqual(c.fingerprint(),before)
            c.assertLess(costs[1],costs[0])
            c.observations.append(dict(scope='distinct identities, identical data/DTO, read-scope disabled control vs enabled',
                records=count,baseline_SQL=costs[0],optimized_SQL=costs[1],DML=0))

    def question_regression(c):
        from agent.lv4.place_question import PlaceQuestion
        flow(c)
        def reasoner(request,evidence):
            pref=next(e.evidence_ref for e in evidence if e.source_type=='place' and json.loads(e.summary)['kind']=='preference')
            visit=next(e.evidence_ref for e in evidence if e.source_type=='place' and json.loads(e.summary)['kind']=='visit')
            choice=PlaceQuestion(purpose='reading',preference_ref=pref,experience_ref=visit)
            return RecommendationDecision(recommendation=None,needs_user_input=True,place_question=choice,
                used_evidence_refs=['current',*choice.refs()])
        request=uuid4();first=c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request)
        c.assertIn('지금도 이 선호를 적용',first['reply'])
        c.assertEqual(c.rows(Recommendation),[])
        c.assertEqual(c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request),first)

    def source_changed(c):
        pref,_,_=flow(c);request=uuid4();reasoner=choose(c,[])
        c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request)
        rec=c.rows(Recommendation)[0]
        with c.factory() as db:db.get(Message,pref.message_id).content='이전 선호 보고를 바꿨어.';db.commit()
        c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request,expected_http=409)
        c.assertEqual(c.call('GET',f'/recommendations/{rec.id}?user_id={c.uid}').status_code,404)
        c.assertEqual(len(c.rows(Recommendation)),1)

    def relinked(c):
        pref,visit,target=flow(c);request=uuid4();reasoner=choose(c,[])
        c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request)
        rec=c.rows(Recommendation)[0]
        another,_=c.source('context');choice=c.message('Atlas 다른 지점으로 명시해서 만들어줘.')
        operate(c,another,choice,args(another,alias='Atlas 다른 지점'))
        identity=next(l.identity_id for l in c.rows(Link) if l.place_event_id==another.id)
        choice=c.message('독서 선호를 새로 선택한 다른 지점에 연결해줘.')
        operate(c,pref,choice,dict(args(pref,'link',identity_id=str(identity),expected_identity_revision=1),expected_link_revision=1))
        c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request,expected_http=409)
        c.assertEqual(c.call('GET',f'/recommendations/{rec.id}?user_id={c.uid}').status_code,404)
        c.assertEqual(len(c.rows(Recommendation)),1)

    def storage_race(c):
        from agent.executor_registry import get_executor,register_executor
        from agent import suggest_recommendation_executor as executor
        pref,_,_=flow(c);old=get_executor('suggest_recommendation');hits=[]
        def changed():
            hits.append('before_insert')
            with c.factory() as db:db.get(Message,pref.message_id).content='선호 근거가 변경됐어.';db.commit()
        register_executor('suggest_recommendation',lambda context:executor.suggest_recommendation_executor(context,before_insert=changed))
        try:c.recommend('독서할 장소를 추천해줘.',reasoner=choose(c,[]),expected_http=503)
        finally:register_executor('suggest_recommendation',old)
        c.assertEqual(hits,['before_insert']);c.assertEqual(c.rows(Recommendation),[])

    cases=dict(NS01=pn,QC01=cost,NS02=experience,NB01=lambda c:blocked(c,'unrelated'),NB02=lambda c:blocked(c,'denied'),
        NB03=lambda c:blocked(c,'withdraw'),NB04=lambda c:blocked(c,'same_name'),NB05=lambda c:blocked(c,'conflict'),
        NC01=stale,NR01=lambda c:recovery_case(c,'precommit'),NR02=lambda c:recovery_case(c,'assistant'),NR03=lambda c:recovery_case(c,'loss'),NX01=schema,
        NS03=adapter,NX02=lambda c:adapter(c,True),NB06=restricted,QC02=fresh_scope,NC02=generation_race,NX03=forged_owner,QC03=distinct_cost,
        SQ01=question_regression,NC03=source_changed,NC04=relinked,NR04=storage_race)

    if extend_cases is not None:cases=extend_cases(locals())
    results=[]
    for key in requested or cases:
        c=Fixture('test_PV05_current_user_report_not_relabelled_as_proposal');error=None
        try:c.setUp();cases[key](c)
        except Exception:error=traceback.format_exc()
        finally:
            if hasattr(c,'stack'):c.tearDown();c.doCleanups()
        results.append(dict(id=key,status='FAIL' if error else 'PASS',error=error,observations=getattr(c,'observations',[])))
        print(key,results[-1]['status'],flush=True)
    (out/'EVIDENCE.json').write_text(json.dumps(dict(results=results,subject=str(subject),guards=safety.SAFE,actual_model='NOT_RUN'),
        ensure_ascii=False,indent=2,default=str),encoding='utf8')
    return int(any(r['status']!='PASS' for r in results))

if __name__=='__main__':
    if '--child' in sys.argv:raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
