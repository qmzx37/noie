"""D2 typed report contracts on isolated product RAM/ASGI. Not real-model evidence."""
import sys
from pathlib import Path


def cases(previous,env):
    from uuid import UUID,uuid4
    from sqlalchemy import select
    from unittest.mock import patch
    from models import AgentAction,Message,Recommendation,DailyLifeEvent,Activity
    from models.thing_report import ThingReport as Report,ThingReportRevision as Revision
    from agent.thing_report_schemas import RECORD,REVISE
    from agent.thing_report_parser import parse
    from agent.thing_report_service import current,reports
    from agent.thing_transition_schemas import digest
    def seed(c):return c.identity('노트북')[1]
    def record(c,ids,text):
        mid=str(c.message(text));start=text.index('노트북')
        payload=parse(text);c.assertIsNotNone(payload,text)
        args=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=start,end=start+3),payload=payload.model_dump(mode='json'))
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent=RECORD,mode='record',reason='Synthetic typed report',confidence=1,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
        row=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=mid,plans=plans),201)[0]
        c.assertEqual(row['status'],'ready');done=c.execute(row)['action'];return mid,done
    def view(c,rid):
        with c.factory() as db:return current(db,c.uid,UUID(rid))
    def revised(c,ids,rid,operation,*,text='이 사물 기억을 철회할게.',target=None,replacement=None):
        mid=c.chat(text);before=view(c,rid)
        args=dict(identity_id=before['identity_id'],report_id=rid,expected_revision=before['revision'],expected_digest=before['digest'],operation=operation)
        if target:args.update(target_identity_id=target['identity_id'],target_identity_revision=1)
        if replacement:args['replacement']=replacement
        pending=c.plan(REVISE,args,mid);finger=c.fingerprint()
        c.request(f"/agent/actions/{pending['action_id']}/execute",dict(user_id=str(c.uid)),409);c.assertEqual(c.fingerprint(),finger)
        with c.factory() as db:
            from agent.object_dialogue import stamp
            snap=stamp(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(pending['action_id']))))
        approved=c.request(f"/agent/actions/{pending['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=pending['confirmation_id'],preview_digest=snap))
        from agent import executor_service,thing_report_executor
        def observed(ctx):
            try:return thing_report_executor.execute(ctx)
            except Exception:
                import traceback
                c.observations.append(dict(executor_trace=traceback.format_exc()));raise
        with patch.object(executor_service,'get_executor',return_value=observed):return c.execute(approved)['action']
    def basic(c):
        ids=seed(c);_,a=record(c,ids,'노트북을 사고 싶어. 지금 노트북은 내 것이 아니야.')
        rid=a['result']['data']['report_id'];v=view(c,rid)
        c.assertEqual([(f['facet'],f['value']) for f in v['facts']],[('purchase_intent','wish'),('ownership','not_owns')])
        before=c.fingerprint();c.execute(a);c.assertEqual(c.fingerprint(),before);c.assertEqual(len(c.rows(Report)),1)
        c.observations.append(dict(report=v))
    def chronology(c):
        ids=seed(c)
        for text in ('어제 노트북을 샀어.','어제 노트북이 고장 났어.','노트북을 수리했어. 지금 노트북은 정상 작동해.','노트북을 처분했어.'):
            record(c,ids,text)
        with c.factory() as db:values=reports(db,c.uid,identity_id=UUID(ids['identity_id']))
        c.assertEqual(len(values),4);c.assertCountEqual([f['value'] for v in values for f in v['facts']],['bought','broken','working','repaired','disposed'])
    def revision(c):
        ids=seed(c);_,a=record(c,ids,'노트북은 발열 때문에 불편했어.');rid=a['result']['data']['report_id']
        original=c.rows(Report)[0].payload
        revised(c,ids,rid,'withdraw');v=view(c,rid);c.assertTrue(v['withdrawn']);c.assertEqual(v['revision'],2)
        c.assertEqual(c.rows(Report)[0].payload,original)
    def boundaries(c):
        for text in ('노트북이 고장 나면 어떻게 해?','노트북을 구매했으면 좋겠어.','"노트북을 샀어"','노트북을 샀다는 말은 아니야.'):
            c.assertIsNone(parse(text),text)
        values=parse('친구가 노트북을 샀어. 친구가 노트북은 발열 때문에 불편했다고 말했어.')
        c.assertTrue(all(f.subject=='other' for f in values.facts));c.assertEqual(values.facts[-1].basis,'hearsay')
        c.assertEqual(parse('어제 노트북은 내 것이야.').facts[0].temporal,'past')
    def correction(c):
        ids=seed(c);_,a=record(c,ids,'노트북은 발열 때문에 불편했어.');rid=a['result']['data']['report_id']
        text='기억을 정정할게. 노트북은 소음 때문에 불편했어.';start=text.index('노트북')
        replacement=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=start,end=start+3),payload=parse(text).model_dump(mode='json'))
        revised(c,ids,rid,'correct',text=text,replacement=replacement)
        v=view(c,rid);c.assertIn('소음',v['facts'][0]['reason_text']);c.assertNotIn('발열',str(v['facts']));c.assertEqual(len(c.rows(Revision)),1)
        _,other,_=c.identity('다른 기기')
        revised(c,ids,rid,'rebind',text='다른 기기로 잘못된 경험 연결을 정정할게.',target=other)
        c.assertEqual(view(c,rid)['identity_id'],other['identity_id']);c.assertEqual(len(c.rows(Revision)),2)
        c.assertEqual(len(c.rows(Report)),1)
    def nl(c):
        ids=seed(c);prior=None
        import main,traceback
        original_failure=main.mark_chat_request_failed
        def failed(ctx):c.observations.append(dict(chat_trace=traceback.format_exc()));return original_failure(ctx)
        c.stack.enter_context(patch.object(main,'mark_chat_request_failed',side_effect=failed))
        import agent.thing_report_service as rsvc
        original_bind=rsvc.bind
        def bind(*args,**kwargs):
            try:return original_bind(*args,**kwargs)
            except Exception:c.observations.append(dict(bind_trace=traceback.format_exc()));raise
        c.stack.enter_context(patch.object(rsvc,'bind',side_effect=bind))
        def say(text):
            nonlocal prior
            body=dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()))
            if prior:body['object_dialogue_ref']=prior['request_id']
            value=c.request('/chat',body);prior=value;return value,body
        say('사물 목록을 보여줘');say('1번 사물을 선택할게')
        msg,_=say('노트북을 샀어. 노트북은 발열 때문에 불편했어.')
        c.assertIn('기억했어요',msg['reply']);c.assertEqual(len(c.rows(Report)),1)
        say('사물 기억을 보여줘');say('1번 사물 기억을 선택할게')
        question,_=say('기억을 정정할게. 노트북은 소음 때문에 불편했어.')
        c.assertEqual(c.rows(Revision),[]);c.assertIn('소음',question['reply'])
        saved,_=say('이 사물 변경을 승인할게');c.assertIn('적용했어요',saved['reply']);c.assertEqual(len(c.rows(Revision)),1)
        suggestion,body=say('이 사물을 교체할지 추천해줘')
        c.assertIn('소음',suggestion['reply']);c.assertNotIn('발열',suggestion['reply']);c.assertIn('비교',suggestion['reply'])
        c.assertEqual(suggestion['proposal_view']['execution_authority'],'none')
        c.expected_recommendations=1;c.assertEqual(len(c.rows(Recommendation)),1)
        old=c.fingerprint();c.assertEqual(c.request('/chat',body),suggestion);c.assertEqual(old,c.fingerprint())
        say('사물 기억을 보여줘');say('1번 사물 기억을 선택할게');say('이 기억을 철회할게')
        c.assertEqual(len(c.rows(Revision)),1)
        say('이 사물 변경을 승인할게');c.assertEqual(len(c.rows(Revision)),2)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={suggestion["user_message_id"]}')
        c.assertEqual(display.status_code,200,display.text);c.assertEqual(display.json()['state'],'restricted')
        c.observations.append(dict(personalized=suggestion['reply'],after_withdrawal=display.json()))
    def stale(c):
        ids=seed(c);_,a=record(c,ids,'노트북은 발열 때문에 불편했어.');rid=a['result']['data']['report_id'];old=view(c,rid)
        mid=c.chat('이 기억을 철회할게.')
        args=dict(identity_id=ids['identity_id'],report_id=rid,expected_revision=1,expected_digest=old['digest'],operation='withdraw')
        pending=c.plan(REVISE,args,mid);revised(c,ids,rid,'withdraw')
        before=c.fingerprint();c.request(f"/agent/actions/{pending['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=pending['confirmation_id'],preview_digest='0'*64),409)
        c.assertEqual(before,c.fingerprint());c.assertEqual(len(c.rows(Revision)),1)
    def contradiction(c):
        ids=seed(c);text='노트북을 사고 싶어.';mid=str(c.message(text));payload=parse(text).model_dump(mode='json')
        payload['facts'][0].update(facet='purchase',value='bought',temporal='past')
        args=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=0,end=3),payload=payload)
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent=RECORD,mode='record',reason='contradicted synthetic model',confidence=1,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
        before=c.fingerprint();c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=mid,plans=plans),400)
        c.assertEqual(before,c.fingerprint());c.assertEqual(c.rows(Report),[])
        args['payload']=parse(text).model_dump(mode='json')
        valid=c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent=RECORD,mode='record',reason='domain mismatch',confidence=1,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
        valid[0]['action_type']='place'
        c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=mid,plans=valid),400)
        c.assertEqual(c.rows(Report),[])
        other_text='회사가 노트북을 샀어.';other_mid=str(c.message(other_text));at=other_text.index('노트북')
        args=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=at,end=at+3),payload=parse(other_text).model_dump(mode='json'))
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent=RECORD,mode='record',reason='unconfirmed actor',confidence=1,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
        c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=other_mid,plans=plans),400)
        c.assertEqual(c.rows(Report),[])
    def recovery(c):
        ids=seed(c);_,first=record(c,ids,'노트북은 발열 때문에 불편했어.');rid=first['result']['data']['report_id']
        from agent import executor_service as common,thing_report_executor as module
        mid=c.chat('정확히 이 기억을 철회할게.');v=view(c,rid)
        pending=c.plan(REVISE,dict(identity_id=ids['identity_id'],report_id=rid,expected_revision=1,expected_digest=v['digest'],operation='withdraw'),mid)
        with c.factory() as db:
            from agent.object_dialogue import stamp
            snapshot=stamp(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(pending['action_id']))))
        row=c.request(f"/agent/actions/{pending['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=pending['confirmation_id'],preview_digest=snapshot))
        def fail():raise RuntimeError('before_commit')
        with patch.object(common,'get_executor',return_value=lambda ctx:module.execute(ctx,before_commit=fail)):c.execute(row,'failed')
        c.assertEqual(c.rows(Revision),[])
        with patch.object(common,'_finish_success',side_effect=RuntimeError('finalize_lost')):c.execute(row,'failed')
        c.assertEqual(len(c.rows(Revision)),1)
        c.execute(row);before=c.fingerprint();c.execute(row);c.assertEqual(before,c.fingerprint());c.assertEqual(len(c.rows(Revision)),1)
    def migration(c):
        import importlib.util
        from sqlalchemy import inspect
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        spec=importlib.util.spec_from_file_location('migration35',Path(env['subject'])/'backend/migrations/versions/20261127_0035_thing_reports.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        old_mid=c.message('마이그레이션 전부터 보존할 사용자 원문')
        before=len(c.rows(Message));Revision.__table__.drop(c.engine);Report.__table__.drop(c.engine)
        def execute(fn):
            with c.engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):fn()
        execute(module.upgrade);c.assertIn('thing_reports',inspect(c.engine).get_table_names());execute(module.downgrade)
        c.assertNotIn('thing_reports',inspect(c.engine).get_table_names());c.assertEqual(len(c.rows(Message)),before)
        with c.factory() as db:c.assertEqual(db.get(Message,UUID(str(old_mid))).content,'마이그레이션 전부터 보존할 사용자 원문')
        execute(module.upgrade);ids=seed(c);record(c,ids,'노트북을 샀어.')
        with c.assertRaises(RuntimeError):execute(module.downgrade)
        c.assertEqual(len(c.rows(Report)),1)
        from sqlalchemy.exc import IntegrityError
        root=c.rows(Report)[0]
        author=next(a for a in c.rows(AgentAction) if a.tool_name=='create_object_identity_from_mention')
        with c.factory() as db:
            db.add(Report(user_id=c.oid,identity_id=root.identity_id,agent_action_id=author.id,message_id=root.message_id,payload=root.payload,source_digest=root.source_digest))
            with c.assertRaises(IntegrityError):db.commit()
            db.rollback()
        c.assertEqual(len(c.rows(Report)),1)
    def cost(c):
        from sqlalchemy import event
        import agent.thing_report_service as module
        ids=seed(c);results=[]
        for n in range(1,11):
            record(c,ids,f'노트북은 발열 때문에 불편했어. 보고 번호 {n}.')
            if n not in (1,5,10):continue
            def measured(reference):
                statements=[]
                def obs(conn,cursor,sql,*_):statements.append(sql.split()[0].upper())
                original=module.record_material
                def repeat(*args,**kwargs):kwargs.pop('messages',None);kwargs.pop('aliases',None);return original(*args,**kwargs)
                event.listen(c.engine,'before_cursor_execute',obs)
                try:
                    with patch.object(module,'record_material',side_effect=repeat) if reference else patch.object(module,'record_material',wraps=original):
                        with c.factory() as db:value=reports(db,c.uid,identity_id=UUID(ids['identity_id']))
                finally:event.remove(c.engine,'before_cursor_execute',obs)
                c.assertTrue(all(op=='SELECT' for op in statements),statements)
                return value,len(statements)
            old,before=measured(True);new,after=measured(False);c.assertEqual(old,new);c.assertLess(after,before)
            results.append(dict(records=n,reference_repeated_SQL=before,batched_SQL=after))
        c.observations.append(dict(cost=results,reference='Same read with redundant per-source material lookups; not historic Place SQL4571 fixture'))
    def temporal(c):
        from agent.thing_report_service import temporal_state
        ids=seed(c)
        record(c,ids,'지금 노트북은 내 것이야. 지금 노트북이 고장 나 있어.')
        record(c,ids,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
        values=c.read(ids['identity_id']);c.assertEqual(values['report_state']['condition'],'working')
        record(c,ids,'노트북을 처분했어.')
        values=c.read(ids['identity_id']);c.assertIsNone(values['report_state']['ownership'])
        c.assertEqual(len(values['reports']),3);c.assertTrue(any(f['value']=='broken' for r in values['reports'] for f in r['facts']))
    def owner_and_restriction(c):
        ids=seed(c);mid,a=record(c,ids,'노트북은 발열 때문에 불편했어.')
        from auth_context import AuthPrincipal
        owner=c.principal;c.principal=AuthPrincipal(c.oid)
        before=c.fingerprint();c.request('/objects/things/read',dict(identity_id=ids['identity_id']),404);c.assertEqual(before,c.fingerprint());c.principal=owner
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,UUID(mid)).content,metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=UUID(mid)));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                content_version=content_hash(memory.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        c.request('/objects/things/read',dict(identity_id=ids['identity_id']),409)
        c.assertEqual(len(c.rows(Report)),1)
    def lost_response(c):
        ids=seed(c);record(c,ids,'노트북은 발열 때문에 불편했어.')
        prior=c.request('/chat',dict(text='사물 목록을 보여줘',conversation_id=str(c.cid),request_id=str(uuid4())))
        chosen=c.request('/chat',dict(text='1번 사물을 선택할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=prior['request_id']))
        body=dict(text='이 사물을 교체할지 추천해줘',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=chosen['request_id'])
        import main
        complete=main.complete_chat_request
        def drop(*a,**k):complete(*a,**k);raise RuntimeError('injected_response_lost_after_commit')
        with patch.object(main,'complete_chat_request',side_effect=drop):c.request('/chat',body,503)
        c.expected_recommendations=1;c.assertEqual(len(c.rows(Recommendation)),1)
        reply=c.request('/chat',body);c.assertIn('발열',reply['reply']);before=c.fingerprint();c.request('/chat',body);c.assertEqual(before,c.fingerprint())
    def duplicated_source(c):
        ids=seed(c);text='노트북을 샀어.'
        result=c.request('/chat',dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4())))
        c.assertEqual(len(c.rows(Report)),1)
        args=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=0,end=3),payload=parse(text).model_dump(mode='json'))
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent=RECORD,mode='record',reason='duplicate producer',confidence=1,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
        before=c.fingerprint();c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=result['user_message_id'],plans=plans),400)
        c.assertEqual(before,c.fingerprint());c.assertEqual(len(c.rows(Report)),1)
    def first_conversation(c):
        seed(c);body=dict(text='사물 목록을 보여줘',request_id=str(uuid4()))
        value=c.request('/chat',body);c.assertTrue(value['conversation_id']);c.assertTrue(value['object_dialogue'])
        old=c.fingerprint();c.assertEqual(c.request('/chat',body),value);c.assertEqual(old,c.fingerprint())
    def corrected_lifecycle(c):
        ids=seed(c);_,target,_=c.identity('작업기기')
        _,a=record(c,ids,'노트북을 샀어. 노트북은 발열 때문에 불편했어.');rid=a['result']['data']['report_id']
        revised(c,ids,rid,'rebind',text='그 경험은 작업기기에 대한 보고로 정정할게.',target=target)
        listing=c.request('/chat',dict(text='사물 목록을 보여줘',conversation_id=str(c.cid),request_id=str(uuid4())))
        with c.factory() as db:state=db.get(Message,UUID(listing['user_message_id'])).metadata_['object_dialogue_v1']['state']
        n=next(i for i,r in enumerate(state['things'],1) if r['id']==target['identity_id'])
        selected=c.request('/chat',dict(text=f'{n}번 사물을 선택할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=listing['request_id']))
        status=c.request('/chat',dict(text='작업기기를 수리했어. 지금 작업기기는 정상 작동해.',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=selected['request_id']))
        c.assertEqual(len(c.rows(Report)),2)
        result=c.request('/chat',dict(text='이 사물을 교체할지 추천해줘',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=status['request_id']))
        c.expected_recommendations=1
        for word in ('작업기기','발열','정상 작동','기억 정정','비교'):c.assertIn(word,result['reply'])
        c.assertEqual(c.read(ids['identity_id'])['reports'],[])
        c.observations.append(dict(lifecycle_reply=result['reply'],report_id=rid,target=target['identity_id'],automatic_daily=0,automatic_progress=0))
    def homonyms(c):
        ids=seed(c);_,a=record(c,ids,'노트북은 발열 때문에 불편했어.');rid=a['result']['data']['report_id']
        _,other,_=c.identity('노트북')
        c.assertEqual(view(c,rid)['identity_id'],ids['identity_id'])
        c.assertEqual(c.read(other['identity_id'])['reports'],[])
        request=dict(text='노트북을 샀어.',conversation_id=str(c.cid),request_id=str(uuid4()))
        response=c.request('/chat',request);c.assertIn('어느 사물',response['reply']);c.assertEqual(len(c.rows(Report)),1)
    def nl_record_recovery(c):
        ids=seed(c)
        listing=c.request('/chat',dict(text='사물 목록을 보여줘',conversation_id=str(c.cid),request_id=str(uuid4())))
        selected=c.request('/chat',dict(text='1번 사물을 선택할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=listing['request_id']))
        from agent import executor_service as common
        original=common._finish_success
        def lose(lease,result):
            if result.outcome=='thing_report_recorded':raise RuntimeError('injected_report_finalization_loss')
            return original(lease,result)
        with patch.object(common,'_finish_success',side_effect=lose):
            failed=c.request('/chat',dict(text='노트북은 발열 때문에 불편했어.',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=selected['request_id']))
        c.assertIn('수동 복구',failed['reply']);c.assertEqual(len(c.rows(Report)),1)
        body=dict(text='이 사물 변경을 다시 실행해줘',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=failed['request_id'])
        done=c.request('/chat',body);c.assertIn('저장을 복구했어요',done['reply']);c.assertEqual(len(c.rows(Report)),1)
        before=c.fingerprint();c.assertEqual(c.request('/chat',body),done);c.assertEqual(before,c.fingerprint())
        c.assertEqual(len(c.read(ids['identity_id'])['reports']),1)
    previous.update(T01=basic,T02=chronology,T03=revision,T04=boundaries,T05=correction,T06=nl,
        T07=stale,T08=contradiction,T09=recovery,T10=migration,T11=cost,T12=temporal,T13=owner_and_restriction,T14=lost_response,T15=duplicated_source,T16=first_conversation,T17=corrected_lifecycle,T18=homonyms,T19=nl_record_recovery)
    for key in [f'T{i:02}' for i in range(1,20)]:
        original=previous[key]
        def checked(c,key=key,original=original):
            original(c)
            expected=0 if key=='T04' else 2 if key in {'T05','T17','T18'} else 1
            c.assertEqual(len(c.rows(DailyLifeEvent)),expected,'No Daily beyond explicitly approved Identity Fixture seed')
            c.assertEqual(len(c.rows(Activity)),expected,'Object reports do not fabricate Activity')
            c.observations.append(dict(explicit_fixture_daily=expected,automatic_daily=0,automatic_activity=0,automatic_goal_progress=0))
        previous[key]=checked
    return previous


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
