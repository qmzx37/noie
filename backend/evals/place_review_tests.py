"""Place chat approval contracts; actual RAM/ASGI, synthetic model only."""
import sys


def cases(env):
    from datetime import datetime,timedelta,timezone
    from uuid import UUID,uuid4
    from models import AgentAction,ObjectIdentity,ObjectAlias,PlaceEvent,Recommendation,DailyLifeEvent,GoalProgressEvent
    from models.place_memory import PlaceEventIdentityLink as Link,PlaceReportRevision as Revision
    from auth_context import AuthPrincipal
    created,operate,args=env['created'],env['operate'],env['args']

    def context(c,message):
        response=c.call('GET',f'/place-events/chat-review?conversation_id={c.cid}&message_id={message}')
        c.assertEqual(response.status_code,200,response.text)
        return response.json()

    def view(c,row):return next(r for r in context(c,row.message_id)['reports'] if r['id']==str(row.id))

    def prepare(c,row,operation='create_identity',text='Atlas 본점이라는 새 장소로 연결해줘.',extra=None,request=None,expected=200):
        data=view(c,row)
        value=dict(version='place-review-v1',origin_message_id=str(row.message_id),place_event_id=str(row.id),
            expected_event_digest=data['record_digest'],operation=operation,**(extra or {}))
        if operation=='create_identity':value['alias']='Atlas 본점'
        body=dict(text=text,request_id=str(request or uuid4()),place_review=value)
        response=c.post('/chat',body,expected)
        if expected!=200:return response,body
        c.assertIsNone(response['analysis']);c.assertEqual(response['analysis_status'],'NOT_RUN')
        action_id=response['place_review']['action_id']
        action=c.call('GET',f'/agent/actions/{action_id}?user_id={c.uid}')
        c.assertEqual(action.status_code,200,action.text)
        review=action.json()['place_review']
        c.assertEqual(review['state'],'pending_confirmation',review)
        c.assertIsNone(action.json()['arguments'])
        return review,body

    def approve(c,review):
        c.post(f"/agent/actions/{review['action_id']}/confirm",dict(user_id=str(c.uid),
            confirmation_id=review['confirmation_id'],preview_digest=review['preview_digest']))
        result=c.post(f"/agent/actions/{review['action_id']}/execute",dict(user_id=str(c.uid)))
        c.assertEqual(result['action']['status'],'completed')
        return result

    def link(c):
        row,request=c.source()
        before=c.fingerprint();data=context(c,row.message_id);c.assertEqual(c.fingerprint(),before)
        c.assertEqual(len(data['reports']),1);c.assertEqual(data['actions'],[])
        review,_=prepare(c,row)
        c.assertEqual(c.rows(Link),[]);c.assertEqual(c.rows(ObjectIdentity),[])
        c.assertEqual(review['before']['id'],str(row.id));c.assertEqual(review['after']['label'],'Atlas 본점')
        c.post(f"/agent/actions/{review['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=review['confirmation_id']),409)
        approve(c,review)
        c.assertEqual(len(c.rows(Link)),1)
        second=c.post(f"/agent/actions/{review['action_id']}/execute",dict(user_id=str(c.uid)))
        c.assertFalse(second['executor_called']);c.assertEqual(len(c.rows(Link)),1)
        c.assertEqual(view(c,row)['identity']['label'],'Atlas 본점')

    def relink(c,same_name=False):
        row,_,_,first=created(c)
        label='Atlas 본점' if same_name else 'Atlas 별관'
        other,_=c.source();req=c.message(label+'이라는 새 장소로 연결해줘.')
        operate(c,other,req,args(other,alias=label))
        candidate_response=c.post(f'/place-events/{row.id}/identity-candidates',dict(request_message_id=str(row.message_id),query='Atlas'),readonly=True)
        c.assertEqual(len(candidate_response['candidates']),2)
        if same_name:c.assertEqual(len({x['label'] for x in candidate_response['candidates']}),1)
        chosen=next(x for x in candidate_response['candidates'] if x['identity_id']!=str(first))
        review,_=prepare(c,row,'link','선택한 별관으로 이 기록만 정정해줘.',
            dict(identity_id=chosen['identity_id'],expected_target_digest=chosen['target_digest']))
        c.assertEqual(review['before']['identity']['id'],str(first));c.assertEqual(review['after']['identity_id'],chosen['identity_id'])
        c.assertEqual(len(c.rows(Link)),2)
        approve(c,review)
        c.assertEqual(view(c,row)['identity']['id'],chosen['identity_id'])
        c.assertEqual(len(c.rows(Link)),3)
        c.assertEqual(sum(x.status=='active' and x.place_event_id==row.id for x in c.rows(Link)),1)

    def alias(c):
        row,_,_,ident=created(c)
        data=view(c,row)['identity']
        review,_=prepare(c,row,'add_alias','Atlas 조용한방이라는 별칭을 추가해줘.',
            dict(identity_id=str(ident),expected_target_digest=data['target_digest'],alias='Atlas 조용한방'))
        c.assertEqual(len(c.rows(ObjectAlias)),1)
        c.assertIn('대표명과 경험 원문은 바꾸지 않아요',review['scope'])
        approve(c,review)
        data=view(c,row)['identity'];chosen=next(a for a in data['aliases'] if not a['primary'])
        review,_=prepare(c,row,'set_primary',chosen['label']+'을 대표명으로 변경해줘.',
            dict(identity_id=str(ident),expected_target_digest=data['target_digest'],alias_id=chosen['id']))
        c.assertEqual(view(c,row)['identity']['label'],'Atlas 본점')
        c.assertIn('연결된 기록의 표시명',review['scope'])
        approve(c,review)
        c.assertEqual(view(c,row)['identity']['label'],chosen['label'])
        c.assertEqual(len(c.rows(ObjectAlias)),2)

    def correction(c):
        row,_,_,_=created(c)
        statement='나는 독서할 때 Atlas를 싫어해.'
        replace=dict(place_name='Atlas',kind='preference',preference='dislike',occurred_at=None,
            report_spans=dict(statement=dict(start=0,end=len(statement)),target=dict(start=statement.index('Atlas'),end=statement.index('Atlas')+5),
                purpose=dict(start=statement.index('독서'),end=statement.index('독서')+2)))
        review,_=prepare(c,row,'correct_report',statement,dict(replacement=replace))
        c.assertIn('다시 선택',review['scope'])
        c.assertEqual(c.rows(Revision),[]);approve(c,review)
        current=view(c,row);c.assertEqual(current['preference'],'dislike');c.assertIsNone(current['identity'])
        c.assertEqual(c.rows(PlaceEvent)[0].preference,'like')
        review,_=prepare(c,row,'withdraw','이 장소 기억을 철회해줘.')
        approve(c,review);c.assertEqual(view(c,row)['state'],'withdrawn')
        c.assertEqual(len(c.rows(Revision)),2)

    def rejection(c):
        row,_=c.source();review,_=prepare(c,row)
        c.post(f"/agent/actions/{review['action_id']}/reject",dict(user_id=str(c.uid),confirmation_id=review['confirmation_id']))
        c.assertEqual(c.rows(Link),[])
        rejected=context(c,review['message_id']);c.assertEqual(rejected['reports'][0]['id'],str(row.id))
        c.assertNotIn('after',rejected['actions'][0]);c.assertNotIn('before',rejected['actions'][0])
        review,_=prepare(c,row)
        with c.factory() as db:
            action=db.query(AgentAction).filter_by(action_id=UUID(review['action_id'])).one()
            action.created_at=datetime.now(timezone.utc)-timedelta(minutes=16);db.commit()
        response=c.call('GET',f"/agent/actions/{review['action_id']}?user_id={c.uid}")
        c.assertEqual(response.json()['place_review']['state'],'expired');c.assertNotIn('before',response.json()['place_review'])
        c.assertEqual(context(c,review['message_id'])['reports'][0]['id'],str(row.id))
        c.post(f"/agent/actions/{review['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=review['confirmation_id'],preview_digest=review['preview_digest']),409)
        c.assertEqual(c.rows(Link),[])

    def restore(c):
        row,_=c.source();review,body=prepare(c,row)
        before=c.fingerprint();again=context(c,review['message_id'])
        c.assertEqual(c.fingerprint(),before);c.assertEqual(again['actions'][0]['preview_digest'],review['preview_digest'])
        c.assertEqual(c.rows(Link),[])
        duplicate=c.post('/chat',body);c.assertEqual(duplicate['place_review']['action_id'],review['action_id'])
        display=c.call('GET',f"/recommendations/display?conversation_id={c.cid}&message_id={review['message_id']}")
        c.assertEqual(display.status_code,200,display.text)
        c.assertEqual((display.json()['state'],display.json()['content_role']),('allowed','response'))
        changed={**body,'place_review':{**body['place_review'],'operation':'withdraw'}}
        c.post('/chat',changed,409)
        c.assertEqual(sum(a.tool_name=='manage_place_memory' for a in c.rows(AgentAction)),1)

    def ownership(c):
        row,_=c.source();review,_=prepare(c,row)
        c.assertEqual(c.call('GET',f"/agent/actions/{review['action_id']}?user_id={c.oid}").status_code,403)
        saved=c.principal;c.principal=AuthPrincipal(c.oid)
        try:
            # The override in Fixture captures principal lazily.
            response=c.call('GET',f'/place-events/chat-review?conversation_id={c.cid}&message_id={row.message_id}')
            c.assertIn(response.status_code,(403,404,409))
        finally:c.principal=saved
        c.assertEqual(c.rows(Link),[])

    def forged_origin(c):
        row,_=c.source();message=c.message('일반 대화예요.')
        value=dict(version='place-review-v1',origin_message_id=str(message),place_event_id=str(row.id),
            expected_event_digest=view(c,row)['record_digest'],operation='withdraw')
        c.post('/chat',dict(text='이 장소 기억을 철회해줘.',request_id=str(uuid4()),place_review=value),409)
        c.assertEqual(c.rows(Revision),[])

    def failure(c):
        from agent.executor_registry import get_executor,register_executor
        from agent.place_memory_executor import execute_place_memory
        row,_=c.source();review,_=prepare(c,row)
        c.post(f"/agent/actions/{review['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=review['confirmation_id'],preview_digest=review['preview_digest']))
        original=get_executor('manage_place_memory')
        def fail(*_):raise RuntimeError('injected_place_commit_failure')
        register_executor('manage_place_memory',lambda ctx:execute_place_memory(ctx,before_commit=fail))
        try:
            result=c.post(f"/agent/actions/{review['action_id']}/execute",dict(user_id=str(c.uid)))
            c.assertEqual(result['action']['status'],'failed')
        finally:register_executor('manage_place_memory',original)
        c.assertEqual(c.rows(Link),[])
        read=context(c,review['message_id']);c.assertEqual(read['actions'][0]['state'],'failed')
        c.post(f"/agent/actions/{review['action_id']}/execute",dict(user_id=str(c.uid)))
        c.assertEqual(len(c.rows(Link)),1)
        read=context(c,review['message_id']);c.assertEqual(read['actions'][0]['state'],'completed')
        c.assertEqual(read['reports'][0]['identity']['label'],'Atlas 본점')

    def anonymous(c):
        from auth_ownership import require_core_principal
        row,_=c.source();review,_=prepare(c,row)
        c.app.dependency_overrides[require_core_principal]=lambda:None
        response=c.call('GET',f"/agent/actions/{review['action_id']}?user_id={c.uid}")
        c.assertEqual(response.status_code,404,response.text)
        c.assertNotIn('Atlas',response.text)

    def context_correction(c):
        row,_=c.source('context')
        review,_=prepare(c,row,'correct_report','지금 도서관에 있어.',dict(replacement=dict(
            place_name='도서관',kind='context',preference=None,occurred_at=None,report_spans=None)))
        approve(c,review)
        c.assertEqual(view(c,row)['place_name'],'도서관')
        c.assertEqual(c.rows(PlaceEvent)[0].place_name,'Atlas')

    def invalidated(c,restricted=False):
        from models import Message,Memory,MemoryEvidence
        row,_=c.source();review,_=prepare(c,row)
        if restricted:
            import os
            from unittest.mock import patch
            from memory_use_policy_service import update_policy,bind_provenance,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            c.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with c.factory() as db:
                source=db.get(Message,row.message_id)
                memory=Memory(user_id=c.uid,kind='fact',content=source.content,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush();bind_provenance(db,memory);db.commit()
                update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                    action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        else:
            with c.factory() as db:db.get(Message,row.message_id).content='원문이 바뀌었어.';db.commit()
        response=c.call('GET',f"/agent/actions/{review['action_id']}?user_id={c.uid}")
        c.assertEqual(response.status_code,200,response.text)
        c.assertEqual(response.json()['place_review']['state'],'unavailable')
        c.assertNotIn('Atlas',response.text)
        c.post(f"/agent/actions/{review['action_id']}/confirm",dict(user_id=str(c.uid),confirmation_id=review['confirmation_id'],preview_digest=review['preview_digest']),409)
        c.assertEqual(c.rows(Link),[])

    return dict(RV01=link,RV02=relink,RV03=alias,RV04=correction,RV05=rejection,
        RV06=restore,RV07=ownership,RV08=forged_origin,RV09=failure,RV10=anonymous,RV11=context_correction,
        RV12=invalidated,RV13=lambda c:invalidated(c,True),RV14=lambda c:relink(c,True),
        RG01=env['pn'],RG02=env['question_regression'])


if __name__=='__main__':
    if '--child' in sys.argv:
        from pathlib import Path
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from place_suggestion_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
