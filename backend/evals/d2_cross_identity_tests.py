"""Current D-2 correction contracts, actual RAM/ASGI with synthetic routing only."""
import sys
from pathlib import Path


def extend(cases, env):
    from uuid import UUID,uuid4
    from unittest.mock import patch
    from sqlalchemy import select
    from auth_context import AuthPrincipal
    from models import AgentAction,ObjectIdentity,ObjectAlias,ObjectMentionIdentityLink as Link,Message,Activity,DailyLifeEvent
    from models.thing_identity_transition import ThingIdentityTransition as Plan
    from models.thing_transition_application import ThingTransitionApplication as Application
    from agent.thing_transition_schemas import PREPARE_TOOL,digest
    from agent.thing_apply_schemas import APPLY_TOOL
    def review_digest(action):
        return digest(dict(action=str(action.action_id),confirmation=str(action.confirmation_id),tool=action.tool_name,
            arguments=action.arguments,material={k:action.metadata_.get(k) for k in
                ('transition_plan_binding','thing_apply_binding','thing_apply_source_binding')}))

    def seed(c):
        _,left,_=c.identity('노트북');_,right,_=c.identity('노트북')
        mid=c.chat('잘못 연결한 사물 한 건을 다른 대상으로 정정할게.')
        with c.factory() as db:
            old=db.get(Link,UUID(left['link_id']))
            args=dict(transition_type='correct_link',source_identity_id=left['identity_id'],source_revision=1,
                target_identity_id=right['identity_id'],target_revision=1,items=[dict(record_type='link',record_id=str(old.id),
                before_identity_id=left['identity_id'],proposed_identity_id=right['identity_id'],
                evidence_action_id=str(old.agent_action_id),reason_code='user_correction')])
        return left,right,mid,args

    def confirm(c,row):
        with c.factory() as db:stamp=review_digest(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(row['action_id']))))
        return c.request(f"/agent/actions/{row['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=row['confirmation_id'],preview_digest=stamp))

    def prepared(c):
        left,right,mid,args=seed(c)
        pending=c.plan(PREPARE_TOOL,args,mid)
        c.assertEqual(pending['status'],'pending_confirmation')
        before=c.fingerprint();c.request(f"/agent/actions/{pending['action_id']}/execute",dict(user_id=str(c.uid)),409)
        c.assertEqual(c.fingerprint(),before);c.assertEqual(c.rows(Plan),[])
        saved=c.execute(confirm(c,pending))['action']
        c.assertEqual(len(c.rows(Plan)),1);c.assertEqual(c.rows(Application),[])
        c.assertEqual(len(c.rows(Link)),2)
        with c.factory() as db:
            header=db.get(Plan,UUID(saved['result']['data']['transition_id']));author=db.get(AgentAction,header.agent_action_id)
            apply_args=dict(transition_id=str(header.id),plan_digest=digest(dict(transition_id=str(header.id),approval_digest=header.approval_digest,
                source_digest=header.source_digest,arguments=author.arguments)),source_revision=1,target_revision=1)
        return left,right,mid,apply_args,saved

    def applied(c):
        left,right,mid,args,prep=prepared(c)
        row=c.plan(APPLY_TOOL,args,mid)
        before=c.fingerprint();c.request(f"/agent/actions/{row['action_id']}/execute",dict(user_id=str(c.uid)),409)
        c.assertEqual(before,c.fingerprint())
        result=c.execute(confirm(c,row))['action']
        c.assertEqual(len(c.rows(Application)),1);c.assertEqual(len(c.rows(Link)),3)
        a=c.read(left['identity_id']);b=c.read(right['identity_id'])
        c.assertEqual(a['links'],[]);c.assertEqual(len(b['links']),2)
        c.assertEqual((a['revision'],b['revision']),(2,2))
        c.assertEqual(len(c.rows(ObjectAlias)),2)
        with c.factory() as db:c.assertEqual(db.get(Link,UUID(left['link_id'])).status,'superseded')
        before=c.fingerprint();c.execute(result);c.execute(prep);c.assertEqual(before,c.fingerprint())
        return left,right,row,result

    def contract(c):applied(c)

    def stale(c):
        left,right,mid,args,_=prepared(c);row=c.plan(APPLY_TOOL,args,mid)
        c.approved('add_thing_identity_alias',dict(identity_id=right['identity_id'],expected_revision=1,alias='다른 별칭',naming_basis='user_label'),mid)
        before=c.fingerprint()
        with c.factory() as db:stamp=review_digest(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(row['action_id']))))
        c.request(f"/agent/actions/{row['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=row['confirmation_id'],preview_digest=stamp),409)
        c.assertEqual(before,c.fingerprint());c.assertEqual(c.rows(Application),[])

    def changed(c):
        left,right,mid,args,_=prepared(c);row=c.plan(APPLY_TOOL,args,mid)
        with c.factory() as db:db.get(Message,UUID(mid)).content='정정을 취소할게.';db.commit()
        before=c.fingerprint()
        c.request(f"/agent/actions/{row['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=row['confirmation_id'],preview_digest='0'*64),409)
        c.assertEqual(before,c.fingerprint());c.assertEqual(c.rows(Application),[])

    def foreign(c):
        _,_,mid,args=seed(c)
        with c.factory() as db:db.get(ObjectIdentity,UUID(args['target_identity_id'])).user_id=c.oid;db.commit()
        before=c.fingerprint();c.plan(PREPARE_TOOL,args,mid,expected=400);c.assertEqual(before,c.fingerprint())
        c.assertEqual(c.rows(Plan),[])

    def source_after(c):
        left,right,row,result=applied(c)
        with c.factory() as db:
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(row['action_id'])))
            db.get(Message,action.message_id).content='記録の原文を変更';db.commit()
        before=c.fingerprint();c.request('/objects/things/read',dict(identity_id=right['identity_id']),404)
        c.request(f"/agent/actions/{row['action_id']}/execute",dict(user_id=str(c.uid)),409)
        c.assertEqual(before,c.fingerprint());c.assertEqual(len(c.rows(Application)),1)

    def rollback(c):
        _,_,mid,args,_=prepared(c);row=confirm(c,c.plan(APPLY_TOOL,args,mid))
        from agent import executor_registry,thing_transition_executor as module
        def fail():raise RuntimeError('injected_before_commit')
        # Registry replacement matches the existing Executor failure-injection pattern.
        registry=executor_registry._EXECUTORS if hasattr(executor_registry,'_EXECUTORS') else executor_registry.EXECUTORS
        with patch.dict(registry,{APPLY_TOOL:lambda ctx:module.thing_transition_executor(ctx,before_commit=fail)}):
            c.execute(row,expected='failed')
        c.assertEqual(c.rows(Application),[]);c.assertEqual(len(c.rows(Link)),2)
        c.execute(row);c.assertEqual(len(c.rows(Application)),1)

    def dialogue(c):
        left,right,_,_=seed(c)
        previous=None
        def say(text,expected=200):
            nonlocal previous
            body=dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()))
            if previous:body['object_dialogue_ref']=previous['request_id']
            value=c.request('/chat',body,expected)
            if expected==200:previous=value
            return value,body
        listing,_=say('사물 목록을 보여줘')
        c.assertTrue(listing['object_dialogue']);c.assertEqual(listing['reply'].count('노트북'),2)
        with c.factory() as db:state=db.get(Message,UUID(listing['user_message_id'])).metadata_['object_dialogue_v1']['state']
        n=next(i for i,v in enumerate(state['things'],1) if v['id']==left['identity_id'])
        say(f'{n}번 사물을 선택할게');say('이 사물의 연결을 정정할게');say('1번 연결을 정정할게')
        question,_=say('1번 대상으로 옮겨줘')
        c.assertIn('계획 저장만',question['reply']);c.assertEqual(c.rows(Plan),[])
        paused,_=say('응');c.assertEqual(c.rows(Plan),[])
        previous=question
        prepared_reply,_=say('이 사물 변경을 승인할게')
        c.assertIn('아직 바뀌지',prepared_reply['reply']);c.assertEqual(len(c.rows(Plan)),1);c.assertEqual(c.rows(Application),[])
        done,body=say('이 사물 변경을 승인할게')
        c.assertIn('적용했어요',done['reply']);c.assertEqual(len(c.rows(Application)),1)
        before=c.fingerprint();again=c.request('/chat',body);c.assertEqual(done,again);c.assertEqual(before,c.fingerprint())
        allowed=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={done["user_message_id"]}')
        c.assertEqual(allowed.status_code,200,allowed.text);c.assertEqual(allowed.json()['reply'],done['reply'])
        old=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={question["user_message_id"]}')
        c.assertEqual(old.status_code,200,old.text)
        c.assertEqual((old.json()['state'],old.json()['reply']),('restricted',None))
        c.assertEqual(before,c.fingerprint(),'Restoration reads must not change storage')
        c.observations.append(dict(current_restoration=allowed.json(),old_preview_restoration=old.json(),read_net_storage_delta=0))
        c.read(right['identity_id']);c.assertEqual(len(c.rows(Link)),3)
        # Old preview has the old revisions; it cannot be restored as current approval.
        c.request('/chat',dict(text='이 사물 변경을 승인할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=question['request_id']))
        c.assertEqual(len(c.rows(Application)),1)
        c.observations.append(dict(final_reply=done['reply'],synthetic_model='NOT_USED: deterministic server dialogue'))

    def finalize_loss(c):
        _,_,mid,args,_=prepared(c);row=confirm(c,c.plan(APPLY_TOOL,args,mid))
        from agent import executor_service as common
        with patch.object(common,'_finish_success',side_effect=RuntimeError('injected_finalize_loss')):
            c.execute(row,expected='failed')
        c.assertEqual(len(c.rows(Application)),1);c.assertEqual(len(c.rows(Link)),3)
        done=c.execute(row)['action'];c.assertTrue(done['result']['data']['reused'])
        before=c.fingerprint();c.execute(row);c.assertEqual(before,c.fingerprint())

    def selected_usage(c):
        mid,left,_=c.identity('기타');_,right,_=c.identity('다른 기타')
        activity=next(r for r in c.rows(Activity) if str(r.message_id)==mid)
        c.approved('link_thing_usage_experience',dict(identity_id=left['identity_id'],expected_revision=1,label='기타',
            source_span=dict(start=0,end=2),behavior_span=dict(start=3,end=7),activity_id=str(activity.id)),mid)
        c.assertEqual(c.read(left['identity_id'])['information']['experiences'],[dict(action='연습',basis='user_reported')])
        request=c.chat('이 경험의 사물 연결이 잘못됐어. 다른 기타로 정정할게.')
        with c.factory() as db:link=db.get(Link,UUID(left['link_id']))
        args=dict(transition_type='correct_link',source_identity_id=left['identity_id'],source_revision=2,target_identity_id=right['identity_id'],target_revision=1,
            items=[dict(record_type='link',record_id=left['link_id'],before_identity_id=left['identity_id'],proposed_identity_id=right['identity_id'],
                evidence_action_id=str(link.agent_action_id),reason_code='user_correction')])
        prep=c.execute(confirm(c,c.plan(PREPARE_TOOL,args,request)))['action']
        with c.factory() as db:
            header=db.get(Plan,UUID(prep['result']['data']['transition_id']));author=db.get(AgentAction,header.agent_action_id)
            args=dict(transition_id=str(header.id),source_revision=2,target_revision=1,
                plan_digest=digest(dict(transition_id=str(header.id),approval_digest=header.approval_digest,source_digest=header.source_digest,arguments=author.arguments)))
        c.execute(confirm(c,c.plan(APPLY_TOOL,args,request)))
        c.assertEqual(c.read(left['identity_id'])['information']['experiences'],[])
        c.assertEqual(c.read(right['identity_id'])['information']['experiences'],[],'No automatic experience transfer')
        c.assertEqual(len([r for r in c.rows(AgentAction) if r.tool_name=='link_thing_usage_experience']),1,'Audit receipt preserved')

    def restricted(c):
        _,_,mid,args,_=prepared(c);row=c.plan(APPLY_TOOL,args,mid)
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        with c.factory() as db:
            memory=Memory(user_id=c.uid,content=db.get(Message,UUID(mid)).content,kind='fact',metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=UUID(mid)));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                content_version=content_hash(memory.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        before=c.fingerprint()
        c.request(f"/agent/actions/{row['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=row['confirmation_id'],preview_digest='0'*64),409)
        c.assertEqual(before,c.fingerprint());c.assertEqual(c.rows(Application),[])

    def invalid(c):
        _,_,mid,args=seed(c)
        for change in (dict(type='place'),dict(mode='query'),dict(intent='merge_things')):
            body=dict(type='object',intent=PREPARE_TOOL,mode='execute',reason='invalid shape',confidence=1,requires_confirmation=True,execution_order=1,arguments=args)
            body.update(change);before=c.fingerprint();c.request('/agent/tool-plan',dict(actions=[body]),422);c.assertEqual(before,c.fingerprint())
        changed={**args,'transition_type':'merge','items':[{**args['items'][0],'reason_code':'user_grouping'}]}
        c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent=PREPARE_TOOL,mode='execute',reason='not a link correction',confidence=1,
            requires_confirmation=True,execution_order=1,arguments=changed)]),422)
        c.assertEqual(c.rows(Plan),[])

    def approval_source(c):
        left,right,_,_=seed(c)
        question=c.request('/chat',dict(text='사물 목록을 보여줘',conversation_id=str(c.cid),request_id=str(uuid4())))
        body=dict(text='이 사물 변경을 승인할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=question['request_id'])
        denied=c.request('/chat',body);c.assertIn('실행하지',denied['reply']);c.assertEqual(c.rows(Plan),[])
        # A question belonging to another conversation may never grant authority.
        from models import Conversation
        with c.factory() as db:other=Conversation(user_id=c.uid);db.add(other);db.commit();cid=other.id
        c.request('/chat',dict(text='1번 사물을 선택할게',conversation_id=str(cid),request_id=str(uuid4()),object_dialogue_ref=question['request_id']))
        c.assertEqual(c.rows(Plan),[]);c.assertEqual(c.rows(Application),[])

    def chat_alias(c):
        _,ids,_=c.identity('개인 기기')
        previous=None
        def say(text):
            nonlocal previous
            value=c.request('/chat',dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()),
                **(dict(object_dialogue_ref=previous['request_id']) if previous else {})))
            previous=value;return value
        say('사물 목록을 보여줘');say('1번 사물을 선택할게');preview=say('사물 별칭을 "작업 도구"로 추가해줘')
        c.assertEqual(len(c.rows(ObjectAlias)),1)
        question=previous
        say('이 사물 변경은 안 할게');c.assertEqual(len(c.rows(ObjectAlias)),1)
        say('사물 목록을 보여줘');say('1번 사물을 선택할게');say('사물 별칭을 "작업 도구"로 추가해줘')
        approved=say('이 사물 변경을 승인할게');c.assertIn('적용했어요',approved['reply'])
        c.assertEqual(len(c.rows(ObjectAlias)),2)
        # Changing the actual approval Message invalidates later memory, not its audit rows.
        with c.factory() as db:db.get(Message,UUID(approved['user_message_id'])).content='승인하지 않았어';db.commit()
        c.request('/objects/things/read',dict(identity_id=ids['identity_id']),404)
        c.assertEqual(len(c.rows(ObjectAlias)),2)

    def multiple(c):
        _,_,mid,args=seed(c)
        c.plan(PREPARE_TOOL,args,mid);c.plan(PREPARE_TOOL,args,mid)
        listing=c.request('/chat',dict(text='사물 변경 요청을 보여줘',conversation_id=str(c.cid),request_id=str(uuid4())))
        denied=c.request('/chat',dict(text='이 사물 변경을 승인할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=listing['request_id']))
        c.assertIn('실행하지',denied['reply']);c.assertEqual(c.rows(Plan),[])
        chosen=c.request('/chat',dict(text='1번 사물 변경을 확인할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=listing['request_id']))
        applied=c.request('/chat',dict(text='이 사물 변경을 승인할게',conversation_id=str(c.cid),request_id=str(uuid4()),object_dialogue_ref=chosen['request_id']))
        c.assertEqual(len(c.rows(Plan)),1);c.assertEqual(c.rows(Application),[])
        c.assertIn('아직 바뀌지',applied['reply'])

    def approval_snapshot(c):
        _,_,mid,args,_=prepared(c);row=c.plan(APPLY_TOOL,args,mid)
        before=c.fingerprint()
        c.request(f"/agent/actions/{row['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=row['confirmation_id'],preview_digest='0'*64),409)
        c.assertEqual(before,c.fingerprint())
        from datetime import datetime,timedelta,timezone
        with c.factory() as db:
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(row['action_id'])))
            action.created_at=datetime.now(timezone.utc)-timedelta(minutes=16);stamp=review_digest(action);db.commit()
        before=c.fingerprint()
        c.request(f"/agent/actions/{row['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=row['confirmation_id'],preview_digest=stamp),409)
        c.assertEqual(before,c.fingerprint());c.assertEqual(c.rows(Application),[])

    def prepare_recovery(c):
        _,_,mid,args=seed(c);row=confirm(c,c.plan(PREPARE_TOOL,args,mid))
        from agent import executor_service as common,thing_transition_executor as module
        def fail():raise RuntimeError('injected_prepare_before_commit')
        with patch.object(common,'get_executor',return_value=lambda ctx:module.thing_transition_executor(ctx,before_commit=fail)):
            c.execute(row,expected='failed')
        c.assertEqual(c.rows(Plan),[]);c.assertEqual(len(c.rows(Link)),2)
        with patch.object(common,'_finish_success',side_effect=RuntimeError('injected_prepare_finalize_loss')):
            c.execute(row,expected='failed')
        c.assertEqual(len(c.rows(Plan)),1);c.assertEqual(c.rows(Application),[])
        c.execute(row);before=c.fingerprint();c.execute(row);c.assertEqual(before,c.fingerprint())
        c.assertEqual(len(c.rows(Plan)),1)

    def restricted_usage(c):
        mid,ids,_=c.identity('기타')
        text='기타로 연습했어';source=c.chat(text)
        c.approved('link_thing_usage_experience',dict(identity_id=ids['identity_id'],expected_revision=1,label='기타',
            source_span=dict(start=0,end=2),behavior_span=dict(start=4,end=len(text)),activity_id=None),source)
        c.assertEqual(len(c.read(ids['identity_id'])['information']['experiences']),1)
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        with c.factory() as db:
            memory=Memory(user_id=c.uid,content=text,kind='fact',metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=UUID(source)));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                content_version=content_hash(memory.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        before=c.fingerprint();c.request('/objects/things/read',dict(identity_id=ids['identity_id']),404)
        c.assertEqual(before,c.fingerprint());c.assertEqual(len([a for a in c.rows(AgentAction) if a.tool_name=='link_thing_usage_experience']),1)

    def current_detail_chat(c):
        _,ids,_=c.identity('기기')
        previous=None
        for revision,value in ((1,'G1'),(2,'G2')):
            text=f'정정할게. 모델은 {value}야.';mid=c.chat(text);start=text.index(value)
            saved=c.approved('record_thing_detail',dict(identity_id=ids['identity_id'],expected_revision=revision,field='model',value=value,
                evidence_span=dict(start=0,end=len(text)),value_span=dict(start=start,end=start+len(value)),supersedes_record_id=previous),mid)
            previous=saved['action']['result']['data']['record_id']
        prior=None
        for text in ('사물 목록을 보여줘','1번 사물을 선택할게','이 사물에 대해 알려줘'):
            value=c.request('/chat',dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()),
                **(dict(object_dialogue_ref=prior['request_id']) if prior else {})));prior=value
        c.assertIn('모델: G2 (사용자 보고)',value['reply']);c.assertNotIn('G1',value['reply'])
        c.assertIn('실제 소유',value['reply'])
        c.assertEqual([(x['value'],x['is_current']) for x in c.read(ids['identity_id'])['information']['details']],[('G1',False),('G2',True)])
        c.observations.append(dict(current_detail_reply=value['reply'],automatic_domain_writes=0))

    cases.update(X01=contract,X02=stale,X03=changed,X04=foreign,X05=source_after,X06=rollback,X07=dialogue,
        X08=finalize_loss,X09=selected_usage,X10=restricted,X11=invalid,X12=approval_source,X13=chat_alias,X14=multiple,
        X15=approval_snapshot,X16=prepare_recovery,X17=restricted_usage,X18=current_detail_chat)
    for key in [f'X{i:02}' for i in range(1,19)]:
        original=cases[key]
        def checked(c,original=original,key=key):
            original(c)
            expected=1 if key in {'X13','X17','X18'} else 2
            c.assertEqual(len(c.rows(DailyLifeEvent)),expected,'Only the explicit fixture Daily approvals may persist')
            c.assertEqual(len(c.rows(Activity)),expected,'Correction/chat must not perform or create Activity')
            c.observations.append(dict(domain_counts=dict(Daily=len(c.rows(DailyLifeEvent)),Activity=len(c.rows(Activity)),
                Recommendation=0,GoalProgress=0),explicit_fixture_daily=expected,automatic_daily=0,automatic_activity=0))
        cases[key]=checked
    return cases


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        import importlib.util
        spec=importlib.util.spec_from_file_location('current_d2_fixture',Path(__file__).with_name('d2_object_acceptance_tests.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        raise SystemExit(module.run(extend))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
