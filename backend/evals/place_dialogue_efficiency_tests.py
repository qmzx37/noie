"""Same bounded fixture growth, correction purpose and read-scope safety."""
import sys


def cases(env):
    from uuid import UUID,uuid4
    from sqlalchemy import event
    from models import Message,AgentAction,PlaceEvent,Recommendation,DailyLifeEvent,GoalProgressEvent
    from models.place_memory import PlaceEventIdentityLink as Link,PlaceReportRevision as Revision

    def send(c,text,prior=None,expected=200):
        body=dict(text=text,request_id=str(uuid4()),conversation_id=str(c.cid))
        if prior:body['place_dialogue_ref']=prior['request_id']
        return c.recommend(text,body_override=body,expected_http=expected)

    def select(c,row):
        response=send(c,'장소 기록을 보여줘.')
        with c.factory() as db:
            from agent.place_dialogue import KEY
            state=db.get(Message,UUID(response['user_message_id'])).metadata_[KEY]['state']
        number=next(i for i,r in enumerate(state['reports'],1) if r['id']==str(row.id))
        return send(c,f'{number}번 장소 기록을 선택할게.',response)

    def measure(c,text,count):
        statements=[]
        def observe(conn,cursor,statement,*_):statements.append(statement.split()[0].upper())
        before=(len(c.rows(Link)),len(c.rows(Revision)),len(c.rows(Recommendation)))
        event.listen(c.engine,'before_cursor_execute',observe)
        try:response=send(c,text)
        finally:event.remove(c.engine,'before_cursor_execute',observe)
        c.assertTrue(response['place_dialogue'])
        c.assertEqual(before,(len(c.rows(Link)),len(c.rows(Revision)),len(c.rows(Recommendation))))
        c.observations.append(dict(measurement=True,text=text,records=count,SQL=len(statements),
            SELECT=statements.count('SELECT'),DML=sum(s in {'INSERT','UPDATE','DELETE'} for s in statements),reply=response['reply']))

    def records(c):
        row,_,_,identity=env['created'](c)
        for count in (1,4,12):
            while len(c.rows(PlaceEvent))<count:
                other,request=c.source('context')
                env['operate'](c,other,request,env['args'](other,'link',identity_id=str(identity),expected_identity_revision=1))
            measure(c,'장소 기록을 보여줘.',count)

    def actions(c):
        row,_,_,identity=env['created'](c)
        for count in (1,4,8):
            while sum(a.tool_name=='manage_place_memory' for a in c.rows(AgentAction))<count:
                revision=max(x.revision for x in c.rows(Link))
                request=c.message('이 장소를 Atlas 본점으로 다시 연결해줘.')
                values=env['args'](row,'link',identity_id=str(identity),expected_identity_revision=1)
                values['expected_link_revision']=revision
                env['operate'](c,row,request,values)
            measure(c,'장소 변경 요청을 보여줘.',count)

    def corrected_purpose(c):
        from agent.place_memory_service import project
        pref,visit,target=env['flow'](c)
        prior=select(c,visit);prior=send(c,'이 장소 기록을 정정할게.',prior)
        statement='나는 독서할 때 Atlas에서 사람이 적어 편안한 경험을 겪었어.'
        review=send(c,statement,prior)
        c.assertEqual(c.rows(Revision),[])
        send(c,'이 장소 변경을 승인할게.',review)
        c.assertEqual(len(c.rows(Revision)),1)
        with c.factory() as db:
            view=project(db,db.get(PlaceEvent,visit.id))
            c.assertEqual(view._effective_metadata['report']['purpose'],'독서')
        selected=select(c,visit);candidates=send(c,'장소 후보를 "Atlas"로 찾아줘.',selected)
        line=next(x for x in candidates['reply'].splitlines() if '번: Atlas 별관 /' in x)
        prepared=send(c,line.split('번:')[0]+'번 장소로 연결해줘.',candidates)
        send(c,'이 장소 변경을 승인할게.',prepared)
        response=c.recommend('독서할 장소를 추천해줘.',reasoner=env['choose'](c,[]))
        c.assertIn('Atlas 별관',response['reply']);c.assertIn(statement,response['reply'])
        c.assertNotIn('사람이 많아 불편',response['reply'])
        c.assertEqual(len(c.rows(Recommendation)),1);c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])

    def commit_boundary(c):
        from unittest.mock import patch
        import agent.executor_service as executor
        row,_=c.source();prior=select(c,row)
        review=send(c,'장소 이름을 "Atlas 본점"으로 새로 연결해줘.',prior)
        original=executor.execute_action
        def changed(*a,**kw):
            with c.factory() as db:db.get(Message,row.message_id).content='원문이 승인 뒤 바뀌었어.';db.commit()
            return original(*a,**kw)
        with patch.object(executor,'execute_action',side_effect=changed):send(c,'이 장소 변경을 승인할게.',review,expected=503)
        c.assertEqual(c.rows(Link),[]);c.assertEqual(c.rows(Revision),[])

    def purpose_bound(c):
        from agent.place_dialogue import _replacement
        view=dict(kind='preference')
        for purpose in ('독서','공부','휴식'):
            text=f'나는 {purpose}할 때 Atlas를 좋아해.'
            result=_replacement(view,'Atlas',text)
            span=result.report_spans.purpose
            c.assertEqual(text[span.start:span.end],purpose)
        result=_replacement(view,'Atlas','나는 Atlas를 좋아해.')
        c.assertIsNone(result.report_spans.purpose)
        with c.assertRaises(ValueError):_replacement(view,'Atlas','친구는 독서할 때 Atlas를 좋아해.')

    def guided_choice(c):
        row,_,_,_=env['created'](c);other,_=c.source('context')
        prior=select(c,other);question=send(c,'연결할 장소를 찾을게.',prior)
        c.assertIn('이름만',question['reply'])
        candidates=send(c,'Atlas',question)
        prepared=send(c,'1번 장소로 연결해줘.',candidates)
        count=len(c.rows(Link));send(c,'이 내용으로 변경해줘.',prepared)
        c.assertEqual(len(c.rows(Link)),count+1)
        selected=select(c,other);prepared=send(c,'이 기록은 잊어줘.',selected)
        c.assertIn('원문과 이력은 보존',prepared['reply'])
        send(c,'이 변경은 안 할게.',prepared);c.assertEqual(c.rows(Revision),[])

    return dict(G01=records,G02=actions,PE01=corrected_purpose,PE02=commit_boundary,
        PE03=purpose_bound,PE04=guided_choice)


if __name__=='__main__':
    if '--child' in sys.argv:
        from pathlib import Path
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from place_suggestion_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
