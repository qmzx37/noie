"""Natural chat Place selection/approval, actual RAM/ASGI with synthetic routing."""
import sys


def cases(env):
    from uuid import UUID,uuid4
    from datetime import datetime,timedelta,timezone
    from models import AgentAction,Message,Recommendation,DailyLifeEvent,GoalProgressEvent,ObjectAlias
    from models.place_memory import PlaceEventIdentityLink as Link,PlaceReportRevision as Revision
    from agent.place_review import report_view

    def send(c,text,prior=None,request=None,body_extra=None):
        body=dict(text=text,request_id=str(request or uuid4()),conversation_id=str(c.cid),**(body_extra or {}))
        if prior:body['place_dialogue_ref']=prior['request_id']
        import main,traceback
        from unittest.mock import patch
        original=main.mark_chat_request_failed
        def observed(ctx):
            c.observations.append(dict(failed_trace=traceback.format_exc()))
            return original(ctx)
        with patch.object(main,'mark_chat_request_failed',side_effect=observed):
            value=c.recommend(text,body_override=body)
        return value,body

    def select(c,row):
        result,_=send(c,'장소 기록을 보여줘.')
        with c.factory() as db:
            from agent.place_dialogue import KEY
            state=db.get(Message,UUID(result['user_message_id'])).metadata_[KEY]['state']
        number=next(i for i,x in enumerate(state['reports'],1) if x['id']==str(row.id))
        return send(c,f'{number}번 장소 기록을 선택할게.',result)[0]

    def prepare(c,row,prior=None):
        prior=prior or select(c,row)
        return send(c,'장소 이름을 "Atlas 본점"으로 새로 연결해줘.',prior)[0]

    def check_no_side_effect(c):
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        c.assertEqual(c.rows(Recommendation),[])

    def link(c):
        row,_=c.source();old=c.fingerprint();prior=select(c,row)
        c.assertEqual(c.rows(Link),[])
        review=prepare(c,row,prior);c.assertIn('아직 적용하지',review['reply']);c.assertEqual(c.rows(Link),[])
        with c.factory() as db:
            action=db.query(AgentAction).filter_by(tool_name='manage_place_memory').one()
            aid=str(action.action_id);confirmation=str(action.confirmation_id)
            from agent.place_review import action_review
            stamp=action_review(db,action)['preview_digest']
        c.post(f'/agent/actions/{aid}/confirm',dict(user_id=str(c.uid),confirmation_id=confirmation,preview_digest=stamp),409)
        applied,body=send(c,'이 장소 변경을 승인할게.',review)
        c.assertIn('변경을 적용했어요',applied['reply']);c.assertEqual(len(c.rows(Link)),1)
        duplicate=c.post('/chat',body);c.assertEqual(duplicate,applied);c.assertEqual(len(c.rows(Link)),1)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={applied["user_message_id"]}')
        c.assertEqual(display.status_code,200,display.text)
        check_no_side_effect(c)

    def candidates(c):
        row,_,_,first=env['created'](c)
        other,_=c.source('context');req=c.message('Atlas 본점이라는 새 장소로 연결해줘.')
        env['operate'](c,other,req,env['args'](other,alias='Atlas 본점'))
        prior=select(c,row);found,_=send(c,'장소 후보를 "Atlas"로 찾아줘.',prior)
        c.assertEqual(found['reply'].count('번: Atlas 본점'),2)
        before=len(c.rows(Link));review,_=send(c,'2번 장소로 연결해줘.',found)
        c.assertEqual(len(c.rows(Link)),before)
        with c.factory() as db:
            from agent.place_dialogue import KEY
            action_id=db.get(Message,UUID(review['user_message_id'])).metadata_[KEY]['state']['action']
            action=db.query(AgentAction).filter_by(action_id=UUID(action_id)).one();target=action.arguments['identity_id']
        send(c,'이 장소 변경을 승인할게.',review)
        with c.factory() as db:c.assertEqual(report_view(db,c.uid,c.cid,row.id)['identity']['id'],target)

    def alias(c):
        row,_,_,_=env['created'](c);prior=select(c,row)
        review,_=send(c,'장소 별칭을 "Atlas 조용한방"으로 추가해줘.',prior)
        c.assertIn('대표명과 경험 원문은 바꾸지',review['reply']);c.assertEqual(len(c.rows(ObjectAlias)),1)
        send(c,'이 장소 변경을 승인할게.',review);c.assertEqual(len(c.rows(ObjectAlias)),2)
        prior=select(c,row);review,_=send(c,'장소 대표명을 "Atlas 조용한방"으로 바꿔줘.',prior)
        c.assertIn('연결된 기록의 표시명',review['reply']);send(c,'이 장소 변경을 승인할게.',review)
        with c.factory() as db:c.assertEqual(report_view(db,c.uid,c.cid,row.id)['identity']['label'],'Atlas 조용한방')

    def correction(c):
        row,_,_,_=env['created'](c);prior=select(c,row)
        question,_=send(c,'이 장소 기록을 정정할게.',prior)
        review,_=send(c,'나는 독서할 때 Atlas를 싫어해.',question)
        c.assertIn('정정 보고',review['reply']);c.assertEqual(c.rows(Revision),[])
        send(c,'이 장소 변경을 승인할게.',review)
        with c.factory() as db:
            current=report_view(db,c.uid,c.cid,row.id);c.assertEqual(current['preference'],'dislike');c.assertIsNone(current['identity'])
        prior=select(c,row);review,_=send(c,'이 장소 기억을 철회해줘.',prior)
        send(c,'이 장소 변경을 승인할게.',review);c.assertEqual(len(c.rows(Revision)),2)
        c.assertEqual(c.rows(PlaceEvent)[0].preference,'like')
        check_no_side_effect(c)

    def ambiguous(c,multiple=False):
        row,_=c.source();review=prepare(c,row)
        if multiple:
            other,_=c.source();second=prepare(c,other)
            denied,_=send(c,'이 장소 변경을 승인할게.',second)
            c.assertIn('실행하지',denied['reply'])
            c.assertEqual(c.rows(Link),[])
            options,_=send(c,'장소 변경 요청을 보여줘.',denied)
            chosen,_=send(c,'1번 장소 변경을 확인할게.',options)
            send(c,'이 장소 변경을 거절할게.',chosen);c.assertEqual(c.rows(Link),[])
        else:
            denied,_=send(c,'응',review);c.assertIn('확정할 수 없어',denied['reply']);c.assertEqual(c.rows(Link),[])
            denied,_=send(c,'이 장소 변경을 승인할게.');c.assertEqual(c.rows(Link),[])

    def stale(c,expiry=False):
        row,_=c.source();review=prepare(c,row)
        with c.factory() as db:
            if expiry:
                action=db.query(AgentAction).filter_by(tool_name='manage_place_memory').one()
                action.created_at=datetime.now(timezone.utc)-timedelta(minutes=16)
            else:db.get(Message,row.message_id).content='원문이 변경됐어.'
            db.commit()
        denied,_=send(c,'이 장소 변경을 승인할게.',review)
        c.assertIn('실행하지',denied['reply']);c.assertEqual(c.rows(Link),[])

    def isolation(c):
        from auth_context import AuthPrincipal
        row,_=c.source();review=prepare(c,row);principal=c.principal;c.principal=AuthPrincipal(c.oid)
        try:
            response=c.call('POST','/chat',dict(text='이 장소 변경을 승인할게.',request_id=str(uuid4()),
                conversation_id=str(c.cid),place_dialogue_ref=review['request_id']))
            c.assertIn(response.status_code,(200,403,503));c.assertNotIn('Atlas',response.text)
        finally:c.principal=principal
        c.assertEqual(c.rows(Link),[])

    def retry(c):
        from agent.executor_registry import get_executor,register_executor
        from agent.place_memory_executor import execute_place_memory
        row,_=c.source();review=prepare(c,row);old=get_executor('manage_place_memory')
        def fail(*_):raise RuntimeError('injected_place_chat_commit_failure')
        register_executor('manage_place_memory',lambda ctx:execute_place_memory(ctx,before_commit=fail))
        try:failed,_=send(c,'이 장소 변경을 승인할게.',review)
        finally:register_executor('manage_place_memory',old)
        c.assertIn('완료를 확인하지',failed['reply']);c.assertEqual(c.rows(Link),[])
        applied,_=send(c,'이 장소 변경을 다시 실행해줘.',failed)
        c.assertEqual(len(c.rows(Link)),1);c.assertIn('변경을 적용했어요',applied['reply'])
        check_no_side_effect(c)

    def changed_ref(c):
        row,_=c.source();review=prepare(c,row)
        denied,body=send(c,'응',review)
        c.post('/chat',{**body,'place_dialogue_ref':str(uuid4())},409)
        c.post('/chat',{**body,'conversation_id':str(uuid4())},409)
        c.assertEqual(c.rows(Link),[])

    def old_ui_absent(c):
        root=env['subject']
        chat=(root/'mobile/src/features/chat/ChatFeature.tsx').read_text('utf8')
        app=(root/'mobile/App.tsx').read_text('utf8')
        c.assertNotIn('PlaceMemoryCard',chat);c.assertNotIn('onPlacePrepare',app)
        c.assertIn('ScheduleDetails',chat);c.assertIn('DailyTraceCandidateCard',chat)

    def ordinary(c):
        response=c.chat('지금 Atlas에 있어.',place=True,kind='context')
        c.assertNotIn('place_dialogue',response);c.assertEqual(len(c.rows(PlaceEvent)),1)
        c.assertEqual(c.rows(Link),[]);c.assertEqual(c.rows(Revision),[])
        result,_=send(c,'2개 했어.')
        c.assertNotIn('place_dialogue',result)
        c.assertFalse(any(x.tool_name=='manage_place_memory' for x in c.rows(AgentAction)))

    def stale_ref_ordinary(c):
        row,_=c.source();review=prepare(c,row)
        with c.factory() as db:
            from agent.place_dialogue import KEY
            m=db.get(Message,UUID(review['user_message_id']));value=m.metadata_[KEY]
            value={**value,'state':{**value['state'],'at':(datetime.now(timezone.utc)-timedelta(minutes=20)).isoformat()}}
            m.metadata_={**m.metadata_,KEY:value};db.commit()
        response=c.recommend('지금 Atlas에 있어.',args=dict(place_name='Atlas',kind='context',preference=None,occurred_at=None),
            body_override=dict(text='지금 Atlas에 있어.',request_id=str(uuid4()),conversation_id=str(c.cid),place_dialogue_ref=review['request_id']))
        c.assertNotIn('place_dialogue',response);c.assertEqual(len(c.rows(PlaceEvent)),2);c.assertEqual(c.rows(Link),[])

    def wrong_selection(c):
        row,_=c.source();prior=select(c,row)
        denied,_=send(c,'9번 장소로 연결해줘.',prior);c.assertIn('실행하지',denied['reply'])
        c.assertEqual(c.rows(Link),[])
        review=prepare(c,row)
        denied,_=send(c,'"이 장소 변경을 승인할게"라고 친구가 말했어.',review)
        c.assertEqual(c.rows(Link),[])

    def approval_source(c):
        row,_=c.source();review=prepare(c,row)
        applied,_=send(c,'이 장소 변경을 승인할게.',review)
        with c.factory() as db:db.get(Message,UUID(applied['user_message_id'])).content='이 장소 변경은 승인하지 않았어.';db.commit()
        response=c.call('GET',f'/place-events/chat-review?conversation_id={c.cid}&message_id={row.message_id}')
        c.assertEqual(response.status_code,200);c.assertEqual(response.json()['reports'],[])
        c.assertEqual(len(c.rows(Link)),1)

    def legacy_pending(c):
        row,_=c.source()
        with c.factory() as db:view=report_view(db,c.uid,c.cid,row.id)
        value=dict(version='place-review-v1',origin_message_id=str(row.message_id),place_event_id=str(row.id),
            expected_event_digest=view['record_digest'],operation='create_identity',alias='Atlas 본점')
        c.post('/chat',dict(text='Atlas 본점이라는 새 장소로 연결해줘.',request_id=str(uuid4()),place_review=value))
        options,_=send(c,'장소 변경 요청을 보여줘.')
        chosen,_=send(c,'1번 장소 변경을 확인할게.',options)
        send(c,'이 장소 변경을 승인할게.',chosen);c.assertEqual(len(c.rows(Link)),1)

    def state_tamper(c):
        row,_=c.source();review=prepare(c,row)
        with c.factory() as db:
            from agent.place_dialogue import KEY
            m=db.get(Message,UUID(review['user_message_id']));material=m.metadata_[KEY]
            m.metadata_={**m.metadata_,KEY:{**material,'state':{**material['state'],'explicit':True}}};db.commit()
        denied,_=send(c,'이 장소 변경을 승인할게.',review)
        c.assertIn('실행하지',denied['reply']);c.assertEqual(c.rows(Link),[])

    from models import PlaceEvent
    return dict(PC01=link,PC02=candidates,PC03=alias,PC04=correction,PC05=ambiguous,
        PC06=lambda c:ambiguous(c,True),PC07=stale,PC08=lambda c:stale(c,True),PC09=isolation,
        PC10=retry,PC11=changed_ref,PC12=old_ui_absent,PC13=ordinary,PC14=wrong_selection,
        PC15=approval_source,PC16=stale_ref_ordinary,PC17=legacy_pending,PC18=state_tamper,
        PG01=env['pn'],PG02=env['question_regression'])


if __name__=='__main__':
    if '--child' in sys.argv:
        from pathlib import Path
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from place_suggestion_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
