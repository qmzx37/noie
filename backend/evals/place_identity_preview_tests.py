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
            for name in ('record_place_event_executor','save_object_mention_executor','create_object_identity_executor'):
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
            try:response=self.call('POST',path,body)
            finally:event.remove(self.engine,'before_cursor_execute',observe)
            self.observations.append(dict(path=path,http=response.status_code,request=body,response=response.json(),
                SQL=len(sql),DML=sum(op in {'INSERT','UPDATE','DELETE'} for op in sql),readonly=readonly))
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

    def valid(c):
        target,_=c.identity()
        row,request=c.source()
        result=c.candidates(row,request)
        c.assertEqual([x['identity_id'] for x in result['candidates']],[target['identity_id']])
        c.assertEqual(result['state'],'selection_required')
        c.assertFalse(result['persisted_link'])
        before=len(c.rows(ObjectMentionIdentityLink))
        preview=c.preview(row,request,target['identity_id'],result['source_digest'])
        c.assertEqual(preview['candidate']['identity_id'],target['identity_id'])
        c.assertEqual(preview['state'],'preview_only')
        c.assertTrue(preview['approval_required'])
        c.assertFalse(preview['can_execute'])
        c.assertFalse(preview['persisted_link'])
        c.assertEqual(c.preview(row,request,target['identity_id'],result['source_digest']),preview)
        c.assertEqual(len(c.rows(ObjectMentionIdentityLink)),before)

    def ambiguity(c):
        first,_=c.identity('Atlas')
        second,_=c.identity('Atlas')
        row,request=c.source()
        result=c.candidates(row,request)
        c.assertEqual({v['identity_id'] for v in result['candidates']},{first['identity_id'],second['identity_id']})
        c.assertEqual(result['state'],'selection_required')
        c.assertNotIn('selected_identity_id',result)
        selected=c.preview(row,request,second['identity_id'],result['source_digest'])
        c.assertEqual(selected['candidate']['identity_id'],second['identity_id'])

    def ownership(c):
        c.identity()
        row,request=c.source()
        result=c.candidates(row,request)
        uid,cid,principal=c.uid,c.cid,c.principal
        with c.factory() as db:
            other=Conversation(user_id=c.oid,metadata_={});db.add(other);db.commit();other_cid=other.id
        try:
            c.uid,c.cid,c.principal=c.oid,other_cid,AuthPrincipal(c.oid)
            foreign,foreign_message=c.identity('Atlas 비공개')
            c.candidates(row,request,404)
        finally:c.uid,c.cid,c.principal=uid,cid,principal
        denied=c.preview(row,request,foreign['identity_id'],result['source_digest'],404)
        c.assertNotIn('Atlas 비공개',json.dumps(denied,ensure_ascii=False))
        c.preview(row,request,str(uuid4()),result['source_digest'],404)
        c.candidates(row,foreign_message,404)

    def changed_request(c):
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        with c.factory() as db:db.get(Message,request).content='다른 장소를 선택할게.';db.commit()
        c.preview(row,request,target['identity_id'],result['source_digest'],409)

    def changed_original(c):
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        with c.factory() as db:db.get(Message,row.message_id).content='원래 보고를 변경했어.';db.commit()
        c.preview(row,request,target['identity_id'],result['source_digest'],409)

    def revision(c):
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        c.preview(row,request,target['identity_id'],result['source_digest'],409,revision=2)
        with c.factory() as db:db.get(ObjectAlias,UUID(target['alias_id'])).label='Atlas 무승인 변경';db.commit()
        c.preview(row,request,target['identity_id'],result['source_digest'],409)

    def restrict(c,mid):
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        c.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,mid).content,metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))

    def restricted_place(c):
        c.identity();row,request=c.source();restrict(c,row.message_id)
        c.candidates(row,request,403)

    def restricted_identity(c):
        target,mid=c.identity();row,request=c.source();result=c.candidates(row,request);restrict(c,mid)
        c.assertEqual(c.candidates(row,request)['candidates'],[])
        c.preview(row,request,target['identity_id'],result['source_digest'],403)

    def input_and_role(c):
        c.identity();row,request=c.source()
        assistant=next(m for m in c.rows(Message) if m.role=='assistant')
        c.candidates(row,assistant.id,404)
        c.candidates(row,uuid4(),404)
        c.post(f'/place-events/{row.id}/identity-candidates',dict(request_message_id=str(request),query='Atlas',verified=True),422,readonly=True)

    def stale_target(c):
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        c.targets[target['identity_id']]='0'*64
        c.preview(row,request,target['identity_id'],result['source_digest'],409)

    def alias_lookup(c):
        target,_=c.identity('별빛 카페');row,request=c.source()
        source=c.candidates(row,request)
        by_alias=c.post(f'/place-events/{row.id}/identity-candidates',dict(request_message_id=str(request),query='별빛'),readonly=True)
        c.assertEqual([r['identity_id'] for r in source['candidates']],[target['identity_id']])
        c.assertEqual(by_alias['candidates'],source['candidates'])
        c.assertEqual(source['candidates'][0]['source_label'],'Atlas')
        c.assertEqual(source['candidates'][0]['label'],'별빛 카페')
        c.preview(row,request,target['identity_id'],source['source_digest'])

    def source_receipt(c):
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        with c.factory() as db:
            action=db.get(AgentAction,row.agent_action_id)
            action.result={**action.result,'data':{**action.result['data'],'place_event_id':str(uuid4())}}
            db.commit()
        c.preview(row,request,target['identity_id'],result['source_digest'],409)

    def missing_source_binding(c):
        from agent.place_experience_service import KEY
        c.identity();row,request=c.source()
        with c.factory() as db:
            place=db.get(PlaceEvent,row.id);place.metadata_={k:v for k,v in place.metadata_.items() if k!=KEY};db.commit()
        c.candidates(row,request,409)

    def disabled(c):
        c.identity();row,request=c.source()
        with patch.dict(os.environ,NOIE_OBJECT_IDENTITY_ENABLED='false'):
            c.candidates(row,request,503)

    def no_auth(c):
        c.identity();row,request=c.source()
        c.principal=None
        c.candidates(row,request,401)

    def identity_source(c):
        target,mid=c.identity();row,request=c.source();result=c.candidates(row,request)
        with c.factory() as db:db.get(Message,mid).content='Atlas 운동했어.';db.commit()
        c.preview(row,request,target['identity_id'],result['source_digest'],409)

    def read_failure(c):
        from sqlalchemy.exc import SQLAlchemyError
        import agent.place_identity_read as reader
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        first=c.preview(row,request,target['identity_id'],result['source_digest'])
        with patch.object(reader,'_identity',side_effect=SQLAlchemyError('synthetic_read_failure')):
            c.preview(row,request,target['identity_id'],result['source_digest'],500)
        c.assertEqual(c.preview(row,request,target['identity_id'],result['source_digest']),first)
        c.observations.append(dict(scope='Read failure/retry only, not persistent link Recovery'))

    def visit_source(c):
        target,_=c.identity();row,request=c.source('visit');result=c.candidates(row,request)
        c.assertEqual((row.kind,row.preference,row.occurred_at),('visit',None,None))
        c.preview(row,request,target['identity_id'],result['source_digest'])

    def current_source(c):
        from agent.place_event_service import resolve_current_situation
        from datetime import datetime,timezone
        target,_=c.identity('Atlas 별칭');row,request=c.source('context')
        with c.factory() as db:before=resolve_current_situation(db,c.uid,datetime.now(timezone.utc))
        result=c.candidates(row,request)
        c.preview(row,request,target['identity_id'],result['source_digest'])
        with c.factory() as db:after=resolve_current_situation(db,c.uid,datetime.now(timezone.utc))
        c.assertEqual(before.model_dump(),after.model_dump())
        c.assertEqual((after.place,after.place_event_id),('Atlas',row.id))
        c.observations.append(dict(current_place=after.model_dump(mode='json'),alias_not_substituted=True))

    def stale_session(c):
        from agent.place_identity_read import PreviewRequest,identity_preview
        target,_=c.identity();row,request=c.source();result=c.candidates(row,request)
        with c.factory() as held:
            cached=held.get(PlaceEvent,row.id)
            with c.factory() as changed:
                current=changed.get(PlaceEvent,row.id)
                current.metadata_={**current.metadata_,'unexpected_change':'source snapshot changed'}
                changed.commit()
            expected=PreviewRequest(request_message_id=request,identity_id=target['identity_id'],expected_identity_revision=1,
                expected_source_digest=result['source_digest'],expected_target_digest=c.targets[target['identity_id']])
            with c.assertRaises(ValueError):
                identity_preview(held,c.principal,row.id,expected)
            c.observations.append(dict(scope='Held ORM session freshness only, not PostgreSQL concurrency',cached_row=str(cached.id)))

    def previous_conversation(c):
        target,_=c.identity();row,request=c.source();original=c.candidates(row,request)
        cid=c.cid
        with c.factory() as db:
            other=Conversation(user_id=c.uid,metadata_={});db.add(other);db.commit();new_cid=other.id
        try:
            c.cid=new_cid
            fresh=c.message('이전 대화에서 보고한 장소의 후보를 확인할게.')
        finally:c.cid=cid
        changed=c.candidates(row,fresh)
        c.assertNotEqual(changed['source_digest'],original['source_digest'])
        c.preview(row,fresh,target['identity_id'],original['source_digest'],409)
        c.preview(row,fresh,target['identity_id'],changed['source_digest'])
        c.observations.append(dict(scope='Exact IDs across owned conversations only, not pronoun resolution or durable link'))

    cases=dict(PV01=valid,PV02=ambiguity,PV03=ownership,PV04=changed_request,PV05=changed_original,
        PV06=revision,PV07=restricted_place,PV08=restricted_identity,PV09=input_and_role,
        PV10=stale_target,PV11=alias_lookup,PV12=source_receipt,PV13=missing_source_binding,
        PV14=disabled,PV15=no_auth,PV16=identity_source,PV17=read_failure,PV18=visit_source,PV19=current_source,
        PV20=stale_session,PV21=previous_conversation)
    results=[]
    for key in requested or cases:
        c=Fixture('test_PV05_current_user_report_not_relabelled_as_proposal');error=None
        try:
            c.setUp();cases[key](c)
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        except Exception:error=traceback.format_exc()
        finally:
            if hasattr(c,'stack'):c.tearDown();c.doCleanups()
        results.append(dict(id=key,status='FAIL' if error else 'PASS',error=error,observations=getattr(c,'observations',[])))
        print(key,results[-1]['status'],flush=True)
    (out/'EVIDENCE.json').write_text(json.dumps(dict(results=results,subject=str(subject),guards=safety.SAFE,
        actual_model='NOT_RUN',scope='Read-only preview; no persistent PlaceEvent-Identity links'),ensure_ascii=False,indent=2),encoding='utf8')
    return int(any(r['status']!='PASS' for r in results))


if __name__=='__main__':
    if '--child' in sys.argv:raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
