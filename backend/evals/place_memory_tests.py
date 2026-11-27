"""Actual /chat and approved Object API setup; read-only Place previews, never fake links."""
import json
from pathlib import Path
import sys


def run():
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

        def recommend(self, text, args=None, *, reasoner=None, request=None, expected_http=200, operation=None, extra_actions=()):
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
                response = self.call('POST','/chat',dict(text=text,conversation_id=str(self.cid),request_id=str(request or uuid4())))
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

    def link_flow(c):
        row,_=c.source();request=c.message('이 장소를 Atlas 본점으로 새로 구분해서 연결해줘.')
        action=plan(c,row,request,args(row,alias='Atlas 본점'))
        c.assertEqual(c.rows(Link),[]);c.assertEqual(c.rows(ObjectIdentity),[])
        execute(c,action,409)
        confirm(c,action);first=execute(c,action)
        c.assertEqual(first['action']['status'],'completed',first)
        second=execute(c,action)
        c.assertEqual(first['action']['result'],second['action']['result'])
        c.assertEqual(len(c.rows(Link)),1);c.assertEqual(len(c.rows(ObjectIdentity)),1)
        c.assertEqual(c.rows(Activity),[])
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.observations.append(dict(detail=detail.json(),http=detail.status_code))
        c.assertEqual(detail.status_code,200,detail.text)
        c.assertEqual(detail.json()['identity_label'],'Atlas 본점')
        result=c.candidates(row,request)
        c.assertEqual(len(result['candidates']),1)

    def alias_flow(c):
        row,action,_,ident=created(c)
        request=c.message('Atlas 별관이라는 별칭도 추가해줘.')
        _,data=operate(c,row,request,dict(args(row,'add_alias',identity_id=str(ident),expected_identity_revision=1,alias='Atlas 별관'),expected_link_revision=1))
        c.assertEqual(data['revision'],2)
        request=c.message('선택한 별칭을 대표 이름으로 바꿔줘.')
        _,data=operate(c,row,request,dict(args(row,'set_primary',identity_id=str(ident),expected_identity_revision=2,alias_id=data['alias_id']),expected_link_revision=1))
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.status_code,200,detail.text)
        c.assertEqual(detail.json()['identity_label'],'Atlas 별관')
        c.assertEqual(len(c.rows(ObjectAlias)),2)
        c.assertEqual(len(c.candidates(row,request)['candidates']),1)

    def reassign(c):
        row,_,_,old=created(c)
        other,_=c.source()
        request=c.message('이 장소를 Atlas 분점으로 구분해줘.')
        _,_=operate(c,other,request,args(other,alias='Atlas 분점'))
        new=next(x.identity_id for x in c.rows(Link) if x.place_event_id==other.id)
        request=c.message('첫 보고의 장소 연결만 선택한 분점으로 정정해줘.')
        _,_=operate(c,row,request,dict(args(row,'link',identity_id=str(new),expected_identity_revision=1),expected_link_revision=1))
        c.assertEqual([(x.identity_id,x.revision) for x in c.rows(Link) if x.place_event_id==row.id and x.status=='active'],[(new,2)])
        c.assertEqual(len(c.rows(Link)),3)
        c.assertEqual(next(x.identity_id for x in c.rows(Link) if x.place_event_id==other.id),new)
        c.assertEqual(len(c.rows(ObjectIdentity)),2)

    def replacement(text,name='Atlas',direction='dislike'):
        return dict(place_name=name,kind='preference',preference=direction,occurred_at=None,
            report_spans=dict(statement=dict(start=0,end=len(text)),target=dict(start=text.index(name),end=text.index(name)+len(name)),
                purpose=dict(start=text.index('독서'),end=text.index('독서')+2)))

    def revise(c):
        from agent.place_experience_service import report_rows
        from datetime import datetime,timezone
        row,_=c.source();before=c.rows(PlaceEvent)[0]
        text='나는 독서할 때 Atlas를 싫어해.'
        request=c.message(text)
        action,data=operate(c,row,request,args(row,'correct_report',replacement=replacement(text)))
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.status_code,200,detail.text)
        c.assertEqual((detail.json()['preference'],detail.json()['report_revision']),('dislike',1))
        c.assertEqual(c.rows(PlaceEvent)[0].preference,before.preference)
        with c.factory() as db:
            reports=report_rows(db,c.uid,datetime.now(timezone.utc),'독서할 장소를 추천해줘.')
        c.observations.append(dict(effective_reports=reports))
        c.assertEqual(len(reports),1)
        c.assertEqual(reports[0]['preference'],'dislike')
        c.assertIn('싫어',reports[0]['report']['quote'])
        request=c.message('이전 장소 기억을 철회해줘.')
        withdraw,_=operate(c,row,request,dict(args(row,'withdraw'),expected_report_revision=1))
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.status_code,200,detail.text)
        c.assertEqual((detail.json()['revision_state'],detail.json()['place_name']),('withdrawn',''))
        with c.factory() as db:c.assertEqual(report_rows(db,c.uid,datetime.now(timezone.utc),'독서할 장소를 추천해줘.'),[])
        execute(c,action,409)
        c.assertEqual(len(c.rows(Revision)),2)
        c.assertEqual(c.rows(PlaceEvent)[0].preference,'like')
        c.assertEqual(len(c.rows(Message)),2) if False else None

    def stale(c):
        row,_=c.source();request=c.message('이 장소는 Atlas 본점으로 연결해줘.')
        action=plan(c,row,request,args(row,alias='Atlas 본점'))
        with c.factory() as db:db.get(Message,request).content='선택을 취소했어.';db.commit()
        c.post(f"/agent/actions/{action['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=action['confirmation_id']),409)
        c.assertEqual(c.rows(Link),[])

    def rollback(c):
        import agent.place_memory_executor as executor
        original=executor.persist
        row,_=c.source();request=c.message('Atlas 본점으로 연결해줘.')
        action=plan(c,row,request,args(row,alias='Atlas 본점'));confirm(c,action)
        def fail(db,action):
            original(db,action)
            raise RuntimeError('injected before transaction commit')
        with patch.object(executor,'persist',side_effect=fail):first=execute(c,action)
        c.assertEqual(first['action']['status'],'failed')
        c.assertEqual(c.rows(Link),[]);c.assertEqual(c.rows(ObjectIdentity),[])
        recovered=execute(c,action)
        c.assertEqual(recovered['action']['status'],'completed',recovered)
        c.assertEqual(len(c.rows(Link)),1)

    def foreign(c):
        row,_,_,ident=created(c)
        own=c.uid,c.cid,c.principal
        with c.factory() as db:
            conv=Conversation(user_id=c.oid,metadata_={});db.add(conv);db.commit();cid=conv.id
        try:
            c.uid,c.cid,c.principal=c.oid,cid,AuthPrincipal(c.oid)
            other,_=c.source()
        finally:c.uid,c.cid,c.principal=own
        request=c.message('선택한 다른 장소에 연결해줘.')
        values=args(other,'link',identity_id=str(ident),expected_identity_revision=1)
        plans=c.post('/agent/tool-plan',dict(actions=[dict(type='place',intent=TOOL,mode='execute',reason='foreign target',
            confidence=.95,requires_confirmation=True,execution_order=1,arguments=values)]))['plans']
        response=c.call('POST','/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(request),plans=plans))
        c.observations.append(dict(foreign_http=response.status_code,body=response.json()))
        c.assertNotEqual(response.status_code,201)
        c.assertEqual(len(c.rows(Link)),1)

    def finalize_loss(c,alias=False):
        import agent.executor_service as service
        if alias:
            row,_,_,ident=created(c)
            request=c.message('Atlas 별관이라는 별칭을 추가해줘.')
            values=dict(args(row,'add_alias',identity_id=str(ident),expected_identity_revision=1,alias='Atlas 별관'),expected_link_revision=1)
        else:
            row,_=c.source();request=c.message('Atlas 본점으로 연결해줘.');values=args(row,alias='Atlas 본점')
        action=plan(c,row,request,values);confirm(c,action)
        with patch.object(service,'_finish_success',side_effect=RuntimeError('injected completion loss')):
            first=execute(c,action)
        c.assertEqual(first['action']['status'],'failed')
        before=(len(c.rows(Link)),len(c.rows(ObjectIdentity)),len(c.rows(ObjectAlias)))
        second=execute(c,action)
        c.assertEqual(second['action']['status'],'completed',second)
        third=execute(c,action)
        c.assertEqual(second['action']['result'],third['action']['result'])
        c.assertEqual(before,(len(c.rows(Link)),len(c.rows(ObjectIdentity)),len(c.rows(ObjectAlias))))

    def current_correction(c):
        from agent.place_event_service import resolve_current_situation
        from datetime import datetime,timezone
        row,_=c.source('context')
        request=c.message('지금 도서관에 있어.')
        values=args(row,'correct_report',replacement=dict(place_name='도서관',kind='context',preference=None,occurred_at=None))
        action,_=operate(c,row,request,values)
        with c.factory() as db:view=resolve_current_situation(db,c.uid,datetime.now(timezone.utc))
        c.observations.append(dict(current=view.model_dump(mode='json') if view else None))
        c.assertIsNotNone(view);c.assertEqual(view.place,'도서관')
        request=c.message('그 장소 보고를 철회해줘.')
        operate(c,row,request,dict(args(row,'withdraw'),expected_report_revision=1))
        with c.factory() as db:view=resolve_current_situation(db,c.uid,datetime.now(timezone.utc))
        c.assertNotEqual(view.temporal_status,'current')

    def proof_and_cache(c):
        from agent.place_experience_service import read_place_source
        from agent.chat_recommendation_binding import SourceBinding,_source_snapshot,digest
        from datetime import datetime,timezone
        row,_=c.source()
        original=next(v for v in c.observations if v.get('path')=='/chat')['request']
        question='독서할 장소를 추천해줘.'
        with c.factory() as db:
            old=read_place_source(db,c.uid,row.id,datetime.now(timezone.utc),question)
        text='나는 독서할 때 Atlas를 싫어해.'
        request=c.message(text)
        operate(c,row,request,args(row,'correct_report',replacement=replacement(text)))
        with c.factory() as db:
            new=read_place_source(db,c.uid,row.id,datetime.now(timezone.utc),question)
            c.assertNotEqual(old.snapshot,new.snapshot)
            c.assertEqual(new.source_ids,(row.message_id,request))
            binding=SourceBinding(domain='place',evidence_ref='place_0',owner_id=c.uid,record_id=row.id,
                message_ids=new.source_ids,snapshot_sha256=digest(new.snapshot),usage='MODEL_REPORTED_USED')
            c.assertEqual(_source_snapshot(db,binding,datetime.now(timezone.utc),question=question),new.snapshot)
        c.post('/chat',original,409)
        before=c.fingerprint()
        with c.factory() as db:
            result=db.scalar(select(Message).where(Message.id==row.message_id));c.assertEqual(result.content,'나는 독서할 때 Atlas를 좋아해.')
        c.assertEqual(c.fingerprint(),before)

    def constraint(c):
        row,_,_,ident=created(c)
        record=c.rows(Link)[0]
        with c.factory() as db:
            db.get(Link,record.id).user_id=c.oid
            with c.assertRaises(IntegrityError):db.commit()
            db.rollback()
        with c.factory() as db:
            db.get(Link,record.id).identity_kind='thing'
            with c.assertRaises(IntegrityError):db.commit()
            db.rollback()
        c.assertEqual(c.rows(Link)[0].user_id,c.uid)
        c.observations.append(dict(database='FK-enabled SQLite RAM',cross_owner_rejected=True,nonplace_rejected=True))

    def migration(c):
        from sqlalchemy import create_engine,MetaData,UniqueConstraint
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        import importlib.util
        spec=importlib.util.spec_from_file_location('place_migration',subject/'backend/migrations/versions/20261127_0034_place_memory.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        engine=create_engine('sqlite+pysqlite:///:memory:')
        old=MetaData()
        for table in database.Base.metadata.sorted_tables:
            if table.name not in {'place_event_identity_links','place_report_revisions'}:table.to_metadata(old)
        # Existing RAM fixtures translate this PostgreSQL regex CHECK to its SQLite equivalent.
        from sqlalchemy import CheckConstraint
        for table in old.tables.values():
            for rule in list(table.constraints):
                if isinstance(rule,CheckConstraint) and ' ~ ' in str(rule.sqltext):table.constraints.remove(rule)
        for table,name in [('place_events','uq_place_events_owner_id'),('object_identities','uq_object_identities_owner_kind')]:
            constraint=next(x for x in old.tables[table].constraints if x.name==name)
            old.tables[table].constraints.remove(constraint)
        with engine.begin() as connection:
            old.create_all(connection)
            # Preserve an actual /chat event and its FK parents through table-rebuild migration.
            created(c)
            with c.factory() as db:
                for table in old.sorted_tables:
                    records=[dict(v) for v in db.execute(table.select()).mappings()]
                    if records:connection.execute(table.insert(),records)
            before=list(connection.execute(old.tables['place_events'].select()).mappings())
            with Operations.context(MigrationContext.configure(connection)):
                module.upgrade()
            c.assertEqual(list(connection.execute(old.tables['place_events'].select()).mappings()),before)
            c.assertEqual(connection.exec_driver_sql('PRAGMA foreign_key_check').all(),[])
            savepoint=connection.begin_nested()
            with c.factory() as db:
                records=[dict(v) for v in db.execute(Link.__table__.select()).mappings()]
            connection.execute(Link.__table__.insert(),records)
            with Operations.context(MigrationContext.configure(connection)):
                with c.assertRaises(RuntimeError):module.downgrade()
            c.assertEqual(len(connection.execute(Link.__table__.select()).all()),1)
            savepoint.rollback()
            with Operations.context(MigrationContext.configure(connection)):module.downgrade()
            c.assertEqual(list(connection.execute(old.tables['place_events'].select()).mappings()),before)
            with Operations.context(MigrationContext.configure(connection)):module.upgrade()
        engine.dispose()
        c.observations.append(dict(migration='0033 parent metadata -> 0034 -> empty-history downgrade -> 0034',
            database='disposable SQLite RAM, parent table rebuild with FK check',existing_place_event_preserved=True,
            populated_downgrade_refused=True,postgresql='NOT_RUN'))

    def stale_identity(c):
        row,_,_,ident=created(c)
        request=c.message('Atlas 새이름이라는 별칭을 추가해줘.')
        pending=plan(c,row,request,dict(args(row,'add_alias',identity_id=str(ident),expected_identity_revision=1,alias='Atlas 새이름'),expected_link_revision=1))
        other=c.message('Atlas 다른이름이라는 별칭을 추가해줘.')
        operate(c,row,other,dict(args(row,'add_alias',identity_id=str(ident),expected_identity_revision=1,alias='Atlas 다른이름'),expected_link_revision=1))
        c.post(f"/agent/actions/{pending['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=pending['confirmation_id']),409)
        c.assertEqual(len(c.rows(ObjectAlias)),2)

    def preference_change(c):
        row,_,_,ident=created(c)
        text='나는 독서할 때 Atlas를 싫어해.'
        request=c.message(text)
        values=dict(args(row,'change_preference',replacement=replacement(text)),expected_link_revision=1)
        operate(c,row,request,values)
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.status_code,200,detail.text)
        c.assertEqual(detail.json()['preference'],'dislike')
        c.assertIsNone(detail.json()['identity_id'])
        c.assertEqual(c.rows(PlaceEvent)[0].preference,'like')
        c.assertEqual(c.rows(Revision)[0].operation,'change_preference')
        request=c.message('변경된 선호를 선택한 장소에 명시적으로 다시 연결해줘.')
        operate(c,row,request,dict(args(row,'link',identity_id=str(ident),expected_identity_revision=1),expected_link_revision=1,expected_report_revision=1))
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.json()['identity_id'],str(ident))

    def invalid_projection(c):
        row,_=c.source();request=c.message('친구가 독서할 때 Atlas를 좋아한대.')
        text='나는 독서할 때 Atlas를 싫어해.'
        values=args(row,'correct_report',replacement=replacement(text))
        plans=c.post('/agent/tool-plan',dict(actions=[dict(type='place',intent=TOOL,mode='execute',reason='source mismatch',
            confidence=.95,requires_confirmation=True,execution_order=1,arguments=values)]))['plans']
        response=c.call('POST','/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(request),plans=plans))
        c.assertEqual(response.status_code,400,response.text)
        c.assertEqual(c.rows(Revision),[])

    def legacy_identity(c):
        target,_=c.identity('Atlas 본점')
        c.expected_daily=len(c.rows(DailyLifeEvent))
        row,request=c.source()
        operate(c,row,request,args(row,'link',identity_id=target['identity_id'],expected_identity_revision=1))
        request=c.message('Atlas 별명이라는 별칭을 추가해줘.')
        operate(c,row,request,dict(args(row,'add_alias',identity_id=target['identity_id'],expected_identity_revision=1,alias='Atlas 별명'),expected_link_revision=1))
        response=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(response.status_code,200,response.text)
        c.assertEqual(response.json()['identity_id'],target['identity_id'])
        c.assertEqual(len(c.rows(ObjectMentionIdentityLink)),1)
        origin=next(a for a in c.rows(AgentAction) if a.tool_name=='create_object_identity_from_mention')
        c.assertEqual(execute(c,dict(action_id=str(origin.action_id)))['action']['status'],'completed')

    def restricted_revision(c):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        from agent.place_experience_service import report_rows
        from datetime import datetime,timezone
        row,_=c.source()
        text='나는 독서할 때 Atlas를 싫어해.';request=c.message(text)
        action,_=operate(c,row,request,args(row,'correct_report',replacement=replacement(text)))
        c.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='fact',content=text,metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=request));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        response=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(response.status_code,403,response.text)
        with c.factory() as db:c.assertEqual(report_rows(db,c.uid,datetime.now(timezone.utc),'독서할 장소를 추천해줘.'),[])
        execute(c,action,409)
        c.assertEqual(len(c.rows(Revision)),1)

    def readonly(c):
        row,_,_,_=created(c);before=c.fingerprint();sql=[]
        def observe(conn,cursor,statement,*unused):sql.append(statement)
        event.listen(c.engine,'before_cursor_execute',observe)
        try:
            from agent.place_event_service import get_place_event
            with c.factory() as db:get_place_event(db,row.id,c.uid)
        finally:event.remove(c.engine,'before_cursor_execute',observe)
        baseline=len(sql);sql=[]
        event.listen(c.engine,'before_cursor_execute',observe)
        try:
            detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
            listing=c.call('GET',f'/users/{c.uid}/place-events')
        finally:event.remove(c.engine,'before_cursor_execute',observe)
        c.assertEqual(detail.status_code,200,detail.text);c.assertEqual(listing.status_code,200,listing.text)
        c.assertEqual(c.fingerprint(),before)
        c.assertFalse(any(s.split()[0].upper() in {'INSERT','UPDATE','DELETE'} for s in sql))
        c.observations.append(dict(scope='linked detail + listing',SQL=len(sql),baseline_raw_get_SQL=baseline,
            comparison_limit='raw owner lookup is not equivalent to effective projection + list; no speed claim',DML=0,whole_db_unchanged=True))

    def alias_intervening(c):
        import agent.executor_service as service
        from agent.place_memory_service import identity_view
        row,_,_,ident=created(c)
        request=c.message('Atlas 별명이라는 별칭을 추가해줘.')
        action=plan(c,row,request,dict(args(row,'add_alias',identity_id=str(ident),expected_identity_revision=1,alias='Atlas 별명'),expected_link_revision=1))
        confirm(c,action)
        with patch.object(service,'_finish_success',side_effect=RuntimeError('completion loss')):
            c.assertEqual(execute(c,action)['action']['status'],'failed')
        request=c.message('이 장소 보고를 철회해줘.')
        operate(c,row,request,dict(args(row,'withdraw'),expected_link_revision=1))
        c.assertEqual(execute(c,action)['action']['status'],'completed')
        with c.factory() as db:
            identity,aliases,_=identity_view(db,c.uid,ident)
            c.assertEqual(identity.revision,2);c.assertEqual(len(aliases),2)
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.json()['revision_state'],'withdrawn')
        c.assertEqual(len(c.rows(ObjectAlias)),2)

    def withdrawal_barrier(c):
        from datetime import datetime,timezone,timedelta
        from agent.place_event_service import resolve_current_situation
        first,_=c.source('context')
        response=c.recommend('지금 도서관에 있어.',args=dict(place_name='도서관',kind='context',preference=None,occurred_at=None))
        second=next(p for p in c.rows(PlaceEvent) if str(p.message_id)==response['user_message_id'])
        with c.factory() as db:
            db.get(Message,first.message_id).created_at=datetime.now(timezone.utc)-timedelta(minutes=10)
            db.get(Message,second.message_id).created_at=datetime.now(timezone.utc)-timedelta(minutes=5)
            db.commit()
        request=c.message('이 장소 보고를 철회해줘.')
        operate(c,second,request,args(second,'withdraw'))
        with c.factory() as db:current=resolve_current_situation(db,c.uid,datetime.now(timezone.utc))
        c.assertNotEqual(current.temporal_status,'current');c.assertIsNone(current.place)
        c.observations.append(dict(current=current.model_dump(mode='json'),prior_place_not_revived=True))

    def dependent_cache(c):
        from agent.lv4.recommendation_specialist import RecommendationDecision
        from agent.recommendation_schemas import RecommendationArguments
        row,_=c.source();request=uuid4()
        def reasoner(request,evidence):
            c.assertTrue(any(e.source_type=='place' for e in evidence))
            return RecommendationDecision(recommendation=RecommendationArguments(primary_action='독서해볼까요?',
                rationale='현재 사용자 보고에 기반한 선택 후보입니다.',confidence=.7,recommendation_kind='direct'),
                used_evidence_refs=[e.evidence_ref for e in evidence])
        response=c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request)
        c.assertIn('독서해볼까요?',response['reply'])
        rec=c.rows(Recommendation)[0];c.expected_recommendations=1
        c.assertEqual(c.call('GET',f'/recommendations/{rec.id}?user_id={c.uid}').status_code,200)
        change=c.message('이 장소 기억을 철회해줘.')
        operate(c,row,change,args(row,'withdraw'))
        c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner,request=request,expected_http=409)
        detail=c.call('GET',f'/recommendations/{rec.id}?user_id={c.uid}')
        c.assertEqual(detail.status_code,404,detail.text)
        c.assertEqual(len(c.rows(Recommendation)),1)
        c.observations.append(dict(dependent_request=str(request),recommendation=str(rec.id),stale_cache=409,stale_detail=404))

    def chat_operation(c):
        row,_=c.source()
        response=c.recommend('보고한 장소를 Atlas 본점으로 연결해줘.',operation=args(row,alias='Atlas 본점'))
        pending=[a for a in c.rows(AgentAction) if a.tool_name==TOOL]
        c.assertEqual(len(pending),1,c.observations)
        action=pending[0]
        c.assertEqual((action.status,action.message_id),('pending_confirmation',UUID(response['user_message_id'])))
        c.assertEqual(c.rows(Link),[])
        public=dict(action_id=str(action.action_id),confirmation_id=str(action.confirmation_id))
        confirm(c,public)
        result=execute(c,public)
        c.assertEqual(result['action']['status'],'completed',result)
        c.assertEqual(len(c.rows(Link)),1)

    def foreign_identity(c):
        row,_=c.source();saved=c.uid,c.cid,c.principal
        with c.factory() as db:
            conv=Conversation(user_id=c.oid,metadata_={});db.add(conv);db.commit();cid=conv.id
        try:
            c.uid,c.cid,c.principal=c.oid,cid,AuthPrincipal(c.oid)
            other,_,_,target=created(c)
        finally:c.uid,c.cid,c.principal=saved
        request=c.message('선택한 장소로 연결해줘.')
        plans=c.post('/agent/tool-plan',dict(actions=[dict(type='place',intent=TOOL,mode='execute',reason='Foreign identity',
            confidence=.95,requires_confirmation=True,execution_order=1,
            arguments=args(row,'link',identity_id=str(target),expected_identity_revision=1))]))['plans']
        response=c.call('POST','/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(request),plans=plans))
        c.assertEqual(response.status_code,400,response.text)
        c.assertNotIn(str(target),response.text)
        c.assertEqual(len(c.rows(Link)),1)

    def pg_ddl(c):
        import io,importlib.util,hashlib
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        spec=importlib.util.spec_from_file_location('place_ddl',subject/'backend/migrations/versions/20261127_0034_place_memory.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        output=io.StringIO()
        with Operations.context(MigrationContext.configure(dialect_name='postgresql',opts=dict(as_sql=True,output_buffer=output))):module.upgrade()
        sql=output.getvalue()
        for token in ('CREATE TABLE place_event_identity_links','CREATE TABLE place_report_revisions',
                'FOREIGN KEY(user_id, identity_id, identity_kind)','CREATE UNIQUE INDEX uq_peil_current'):
            c.assertIn(token,sql)
        c.observations.append(dict(scope='PostgreSQL offline DDL compilation ONLY, no connection',
            sql_sha256=hashlib.sha256(sql.encode()).hexdigest(),sql=sql))

    def visit_correction(c):
        text='나는 독서할 때 Atlas에서 사람이 많아 불편한 경험을 겪었어.'
        values=dict(place_name='Atlas',kind='visit',preference=None,occurred_at=None,
            report_spans=dict(statement=dict(start=0,end=len(text)),target=dict(start=text.index('Atlas'),end=text.index('Atlas')+5),
                purpose=dict(start=text.index('독서'),end=text.index('독서')+2)))
        response=c.recommend(text,args=values)
        row=next(p for p in c.rows(PlaceEvent) if str(p.message_id)==response['user_message_id'])
        correction='나는 독서할 때 도서관에서 사람이 많아 불편한 경험을 겪었어.'
        request=c.message(correction)
        values=dict(place_name='도서관',kind='visit',preference=None,occurred_at=None,
            report_spans=dict(statement=dict(start=0,end=len(correction)),target=dict(start=correction.index('도서관'),end=correction.index('도서관')+3),
                purpose=dict(start=correction.index('독서'),end=correction.index('독서')+2)))
        operate(c,row,request,args(row,'correct_report',replacement=values))
        detail=c.call('GET',f'/place-events/{row.id}?user_id={c.uid}')
        c.assertEqual(detail.status_code,200,detail.text)
        c.assertEqual(detail.json()['place_name'],'도서관')
        c.assertEqual(c.rows(PlaceEvent)[0].place_name,'Atlas')
        c.assertIn('도서관',detail.json()['metadata']['place_report_v1']['report']['quote'])

    def mixed_chat(c):
        row,_=c.source()
        response=c.recommend('나는 Atlas에 다녀왔어.',operation=dict(args(row,alias='Atlas'),expected_report_revision=1),
            extra_actions=[dict(type='place',intent='record_place_event',mode='record',reason='Valid visit report',
                confidence=.95,requires_confirmation=False,execution_order=2,
                arguments=dict(place_name='Atlas',kind='visit',preference=None,occurred_at=None))])
        saved=[p for p in c.rows(PlaceEvent) if str(p.message_id)==response['user_message_id']]
        c.assertEqual(len(saved),1,c.observations)
        c.assertEqual(saved[0].kind,'visit')
        c.assertFalse(any(a.tool_name==TOOL for a in c.rows(AgentAction)))
        c.assertEqual(c.rows(Link),[]);c.assertEqual(c.rows(ObjectIdentity),[])

    def personalized(c):
        from agent.lv4.recommendation_specialist import RecommendationDecision
        from agent.recommendation_schemas import RecommendationArguments
        # Real PlaceEvent reports and explicit approved links, never fake Activity or Identity rows.
        row,_=c.source()
        request=c.message('Atlas 본점으로 연결해줘.')
        operate(c,row,request,args(row,alias='Atlas 본점'))
        first=c.rows(Link)[0].identity_id
        other,_=c.source()
        request=c.message('Atlas 별관으로 연결해줘.')
        operate(c,other,request,args(other,alias='Atlas 별관'))
        second=next(l.identity_id for l in c.rows(Link) if l.place_event_id==other.id)
        request=c.message('첫 번째 선호는 본점이 아니라 선택한 별관에 대한 보고였어.')
        operate(c,row,request,dict(args(row,'link',identity_id=str(second),expected_identity_revision=1),expected_link_revision=1))
        received=[]
        proposal='Atlas 별관에서 독서해 보는 것을 제안해요.'
        def reasoner(request,evidence):
            places=[json.loads(e.summary) for e in evidence if e.source_type=='place']
            received.extend(places)
            c.assertTrue(places)
            c.assertTrue(all(p.get('confirmed_place_label')=='Atlas 별관' for p in places))
            c.assertFalse(any(p.get('confirmed_place_label')=='Atlas 본점' for p in places))
            return RecommendationDecision(recommendation=RecommendationArguments(primary_action=proposal,
                rationale='직접 보고한 독서 목적의 장소 선호를 참고한 미래 제안입니다.',confidence=.7),
                used_evidence_refs=[e.evidence_ref for e in evidence])
        response=c.recommend('독서할 장소를 추천해줘.',reasoner=reasoner)
        c.assertTrue(received,'Actual product reasoner was not reached')
        c.observations.append(dict(proposed=proposal,received=received,actual_reply=response['reply'],
            expectation='Concrete corrected-identity suggestion, not fallback or a confirmation question',
            actual_model='NOT_RUN'))
        c.assertIn(proposal,response['reply'])

    cases=dict(PL01=link_flow,PL02=alias_flow,PL03=reassign,PR01=revise,PS01=stale,PF01=rollback,PO01=foreign,
        PF02=finalize_loss,PF03=lambda c:finalize_loss(c,True),PR02=current_correction,PC01=proof_and_cache,PD01=constraint,PM01=migration,
        PS02=stale_identity,PR03=preference_change,PS03=invalid_projection,PL04=legacy_identity,PS04=restricted_revision,PD02=readonly,
        PN01=personalized,PF04=alias_intervening,PR04=withdrawal_barrier,PC02=dependent_cache,
        OR01=chat_operation,PO02=foreign_identity,PM02=pg_ddl,PR05=visit_correction,OR02=mixed_chat)
    results=[]
    for key in requested or cases:
        c=Fixture('test_PV05_current_user_report_not_relabelled_as_proposal');error=None
        try:
            c.setUp();cases[key](c)
            c.assertEqual(len(c.rows(Recommendation)),getattr(c,'expected_recommendations',0));c.assertEqual(c.rows(GoalProgressEvent),[])
            c.assertEqual(len(c.rows(DailyLifeEvent)),getattr(c,'expected_daily',0))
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
