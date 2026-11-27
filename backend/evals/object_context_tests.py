"""Bounded Object collaboration and model adapter; RAM/ASGI, not real-model intelligence."""
import sys
from pathlib import Path


def cases(previous,env):
    from thing_report_tests import cases as report_cases
    previous=report_cases(previous,env)
    import json,os
    from contextlib import ExitStack
    from unittest.mock import patch
    from uuid import UUID,uuid4
    from datetime import datetime,timezone
    from models import AgentAction,DailyLifeEvent,Activity,Recommendation,Message
    from models.thing_report import ThingReport,ThingReportRevision
    from agent.schemas import OrchestratorResult
    import main,chat_agent_integration_service as integration

    def say(c,text,ref=None,*,candidate=None,callback=None,expected=200,body=None,routing=None,lv4=False):
        view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='Synthetic state')
        analysis=dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
        def reply(**kw):
            c.observations.append(dict(model_input=kw['relevant_memories'],model_history=kw['messages']))
            return callback(kw) if callback else '질문을 확인했어요.'
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='true' if lv4 else 'false',NOIE_LV4_SHADOW_ENABLED='0'))
            stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
            stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',side_effect=reply))
            for module in (main,integration):stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',return_value=[]))
            stack.enter_context(patch.object(integration,'orchestrate_with_openai',**(dict(side_effect=routing) if routing else dict(return_value=OrchestratorResult(needs_action=False,actions=[],object_candidate=candidate)))))
            stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
            stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
            stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
            stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
            return c.request('/chat',body or dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()),**({'object_dialogue_ref':ref} if ref else {})),expected)

    def prompt(kw):
        rows=[s for s in kw['relevant_memories'] if s.startswith('Object user reports')]
        if not rows:return []
        return json.loads(rows[0].split(': ',1)[1])

    def read(c,q,purpose='GENERAL_PERSONALIZATION'):
        from agent.lv4.object_context import read
        with c.factory() as db:return read(db,c.uid,q,purpose=purpose)

    def no_domain_writes(c,run):
        before={m.__name__:len(c.rows(m)) for m in (ThingReport,ThingReportRevision,AgentAction,Activity,DailyLifeEvent,Recommendation)}
        result=run()
        c.assertEqual(before,{m.__name__:len(c.rows(m)) for m in (ThingReport,ThingReportRevision,AgentAction,Activity,DailyLifeEvent,Recommendation)})
        return result

    def ownership(c):
        c.identity('업무기기');c.identity('희망기기')
        say(c,'지금 업무기기는 내 것이야.');say(c,'희망기기를 사고 싶어.')
        def model(kw):
            values=prompt(kw);c.assertEqual(len(values),1)
            data=json.loads(values[0]['summary']);c.assertEqual(data['current'],{'ownership':'owns'})
            c.assertNotIn('희망기기',str(values));return '사용자 보고상 업무기기는 현재 본인 소유예요. 구매 희망과는 구분해요.'
        result=no_domain_writes(c,lambda:say(c,'업무기기의 현재 소유 관계는 뭐야?',callback=model))
        c.assertIn('현재 본인 소유',result['reply'])
        values=read(c,'희망기기 구매 계획은 뭐야?');c.assertNotIn('owns',values[0].summary)

    def chronology(c):
        c.identity('휴대기기')
        say(c,'어제 휴대기기가 고장 났어.');say(c,'휴대기기를 수리했어. 지금 휴대기기는 정상 작동해.')
        def model(kw):
            data=json.loads(prompt(kw)[0]['summary']);c.assertEqual(data['current']['condition'],'working')
            c.assertTrue(all(x['scope']!='current' for x in data['history'] if x['value']=='broken'))
            return '현재 정상 작동한다는 보고가 있어요. 과거 고장과 수리 경험은 현재 상태와 구분해요.'
        result=no_domain_writes(c,lambda:say(c,'휴대기기의 고장과 현재 작동 상태를 알려줘?',callback=model))
        c.assertIn('현재 정상 작동',result['reply'])

    def homonyms(c):
        c.identity('공용기기');say(c,'공용기기는 발열 때문에 불편했어.');c.identity('공용기기')
        c.assertEqual(read(c,'공용기기의 사용 경험은 어땠어?'),[])
        def model(kw):c.assertEqual(prompt(kw),[]);return '같은 이름의 사물이 있어 어느 사물인지 확인이 필요해요.'
        result=no_domain_writes(c,lambda:say(c,'공용기기의 사용 경험은 어땠어?',callback=model))
        c.assertIn('먼저 선택',result['reply'])

    def evaluation(c):
        c.identity('작업기기');say(c,'작업기기는 소음 때문에 불편했어.')
        def model(kw):
            values=prompt(kw);data=json.loads(values[0]['summary']);fact=next(f for f in data['history'] if f['kind']=='evaluation')
            c.assertIn('소음',fact['reason'])
            return f"사용자가 {fact['quote']}라고 보고했어요. 독서 목적에서는 그 소음 불편 이유를 함께 고려할 수 있어요. 객관적 소음 수치는 확인하지 않았어요."
        value=no_domain_writes(c,lambda:say(c,'독서할 때 작업기기 사용 경험과 불편 이유가 뭐였어?',callback=model))
        c.assertIn('독서',value['reply']);c.assertIn('소음',value['reply'])
        body=dict(text='독서할 때 작업기기 사용 경험과 불편 이유가 뭐였어?',conversation_id=str(c.cid),request_id=value['request_id'])
        fingerprint=c.fingerprint();c.assertEqual(say(c,body['text'],body=body),value);c.assertEqual(fingerprint,c.fingerprint())

    def revision(c):
        c.identity('노트북');say(c,'노트북은 발열 때문에 불편했어.')
        prior=say(c,'사물 목록을 보여줘');prior=say(c,'1번 사물을 선택할게',prior['request_id'])
        prior=say(c,'사물 기억을 보여줘',prior['request_id']);prior=say(c,'1번 사물 기억을 선택할게',prior['request_id'])
        prior=say(c,'기억을 정정할게. 노트북은 소음 때문에 불편했어.',prior['request_id'])
        c.assertEqual(c.rows(ThingReportRevision),[])
        prior=say(c,'이 사물 변경을 승인할게',prior['request_id'])
        def model(kw):
            data=str(prompt(kw));c.assertIn('소음',data);c.assertNotIn('발열',data);return '사용자가 정정한 소음 불편 경험을 확인했어요.'
        result=say(c,'노트북의 사용 경험과 이유를 알려줘?',callback=model)
        with c.factory() as db:
            report=db.query(ThingReport).one();rid=str(report.id)
        prior=say(c,'사물 기억을 보여줘',prior['request_id']);prior=say(c,'1번 사물 기억을 선택할게',prior['request_id'])
        prior=say(c,'이 기억을 철회할게',prior['request_id']);say(c,'이 사물 변경을 승인할게',prior['request_id'])
        c.assertEqual(read(c,'노트북의 사용 경험과 이유를 알려줘?'),[])
        body=dict(text='노트북의 사용 경험과 이유를 알려줘?',conversation_id=str(c.cid),request_id=result['request_id'])
        say(c,body['text'],body=body,expected=409)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={result["user_message_id"]}')
        c.assertEqual(display.status_code,200);c.assertEqual(display.json()['state'],'restricted')
        c.observations.append(dict(withdrawn_report=rid,restore=display.json()))

    def relevance(c):
        c.identity('작업기기');say(c,'작업기기는 소음 때문에 불편했어.')
        for text in ('오늘 날씨 이야기를 해볼까?','그 기기는 어땠어?','작업기기가 언급된 농담을 해줘?'):
            no_domain_writes(c,lambda:say(c,text,callback=lambda kw:(c.assertEqual(prompt(kw),[]) or '대상 기억을 추측하지 않아요.')))

    def isolation(c):
        from agent.lv4.object_context import read as load
        c.identity('개인기기');say(c,'개인기기는 소음 때문에 불편했어.')
        with c.factory() as db:c.assertEqual(load(db,c.oid,'개인기기 사용 경험은 뭐야?'),[])
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import content_hash,bind_provenance,update_policy
        from memory_schemas import MemoryUsePolicyRequest
        report=c.rows(ThingReport)[0]
        with c.factory() as db:
            memory=Memory(user_id=c.uid,content=db.get(Message,report.message_id).content,kind='fact',metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=report.message_id));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                content_version=content_hash(memory.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        no_domain_writes(c,lambda:say(c,'개인기기 사용 경험은 뭐야?',callback=lambda kw:(c.assertEqual(prompt(kw),[]) or '허용된 근거가 없어 경험을 확정하지 않아요.')))

    def coexist(c):
        from agent.lv4.context_bridge import ContextProviders,Lv4ContextBridge
        from agent.lv4.object_context import provider
        from agent.lv4.read_providers import read_evidence_links
        from agent.lv4.recommendation_context import RecommendationContext
        from agent.lv4.recommendation_specialist import prepare_evidence
        c.identity('작업기기');say(c,'작업기기는 소음 때문에 불편했어.')
        now=datetime.now(timezone.utc);q='도서관에서 작업기기를 사용할 때 불편 이유를 고려해 추천해줘.'
        seen=[]
        def place(*args):seen.append('place');return []
        bridge=Lv4ContextBridge(ContextProviders(object=provider(c.factory),place=place)).build(user_id=c.uid,current_utterance=q,reference_time=now)
        c.assertEqual(len(bridge.context.objects),1);c.assertEqual(seen,['place'])
        evidence=prepare_evidence(RecommendationContext(current_utterance=q,reference_time=now,objects=bridge.context.objects))
        c.assertEqual([e.source_type for e in evidence],['utterance','object'])
        origins=tuple(x._origin for x in bridge.context.objects)
        links=read_evidence_links(session_factory=c.factory,user_id=c.uid,memories=(),evidence=evidence,reference_time=now,question=q,object_origins=origins)
        c.assertEqual(links[0].domain,'object');c.assertEqual(links[0].validity,'VERIFIED_SOURCE')
        c.assertNotIn(origins[0]['identity'],bridge.model_dump_json())
        c.observations.append(dict(bridge=bridge.model_dump(mode='json'),evidence=[e.model_dump(mode='json') for e in evidence]))

    def adapter(c):
        from agent.thing_report_parser import parse
        from agent.thing_candidate_adapter import ObjectCandidate
        c.identity('휴대기기');text='휴대기기를 사고 싶어.'
        candidate=ObjectCandidate(operation='record',target_span=dict(start=0,end=4),payload=parse(text))
        result=say(c,text,candidate=candidate);c.assertIn('원문에서 확인한',result['reply'])
        c.assertEqual(len(c.rows(ThingReport)),1);c.assertEqual(c.rows(ThingReport)[0].payload['facts'][0]['value'],'wish')
        before=c.fingerprint();say(c,text,body=dict(text=text,conversation_id=str(c.cid),request_id=result['request_id']));c.assertEqual(c.fingerprint(),before)
        payload=candidate.model_dump(mode='json');payload['payload']['facts'][0].update(facet='purchase',value='bought',temporal='past')
        invalid=ObjectCandidate.model_validate(payload)
        old=len(c.rows(AgentAction));response=say(c,text,candidate=invalid);c.assertIn('실행하지 않았어요',response['reply'])
        c.assertEqual(len(c.rows(ThingReport)),1);c.assertEqual(len(c.rows(AgentAction)),old)
        for field in ('identity_id','revision','approved'):
            with c.assertRaises(ValueError):ObjectCandidate.model_validate({**candidate.model_dump(),field:'invented'})

    def real_coexist(c):
        from agent import record_place_event_executor
        from agent.lv4.read_providers import make_read_providers,read_evidence_links
        from agent.lv4.context_bridge import Lv4ContextBridge
        from agent.lv4.recommendation_context import RecommendationContext
        from agent.lv4.recommendation_specialist import prepare_evidence
        from models import PlaceEvent
        c.identity('작업기기');say(c,'작업기기는 소음 때문에 불편했어.')
        mid=str(c.message('지금 도서관에 있어.'))
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type='place',intent='record_place_event',mode='record',reason='Synthetic current report',
            confidence=1,requires_confirmation=False,execution_order=1,arguments=dict(place_name='도서관',kind='context',occurred_at=None))]))['plans']
        action=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=mid,plans=plans),201)[0]
        with patch.object(record_place_event_executor,'SessionLocal',c.factory):c.execute(action)
        c.assertEqual(len(c.rows(PlaceEvent)),1)
        q='도서관에서 작업기기를 사용할 때 불편 이유를 고려해 추천해줘.';now=datetime.now(timezone.utc);before=c.fingerprint()
        bridge=Lv4ContextBridge(make_read_providers(session_factory=c.factory)).build(user_id=c.uid,current_utterance=q,reference_time=now)
        c.assertEqual(len(bridge.context.objects),1);c.assertEqual(len(bridge.context.places),1,bridge.model_dump())
        evidence=prepare_evidence(RecommendationContext(current_utterance=q,reference_time=now,objects=bridge.context.objects,places=bridge.context.places))
        c.assertEqual({e.source_type for e in evidence},{'utterance','place','object'})
        links=read_evidence_links(session_factory=c.factory,user_id=c.uid,memories=(),evidence=evidence,reference_time=now,question=q,
            object_origins=tuple(x._origin for x in bridge.context.objects),place_origins=tuple(x._source_origin for x in bridge.context.places))
        c.assertEqual({x.domain for x in links},{'place','object'});c.assertTrue(all(x.validity=='VERIFIED_SOURCE' for x in links))
        c.assertEqual(c.fingerprint(),before)
        c.observations.append(dict(actual_coexist=bridge.model_dump(mode='json'),read_writes=0))

    def stale_history(c):
        c.identity('작업기기');say(c,'작업기기는 발열 때문에 불편했어.')
        prior=say(c,'사물 목록을 보여줘');prior=say(c,'1번 사물을 선택할게',prior['request_id'])
        prior=say(c,'사물 기억을 보여줘',prior['request_id']);prior=say(c,'1번 사물 기억을 선택할게',prior['request_id'])
        prior=say(c,'기억을 정정할게. 작업기기는 소음 때문에 불편했어.',prior['request_id']);say(c,'이 사물 변경을 승인할게',prior['request_id'])
        q='작업기기의 사용 경험과 불편 이유는 뭐야?'
        body=dict(text=q,conversation_id=str(c.cid),request_id=str(uuid4()),messages=[
            dict(role='user',content='작업기기는 발열 때문에 불편했어.'),dict(role='assistant',content='작업기기 사용에서 발열이 불편하다는 보고가 있어요.')])
        def model(kw):
            c.assertEqual(kw['messages'],[],'ID-less client history must not bypass current Object proof')
            c.assertIn('소음',str(prompt(kw)));c.assertNotIn('발열',str(prompt(kw)))
            return '정정된 사용자 보고에서 소음 불편 이유를 확인했어요.'
        result=no_domain_writes(c,lambda:say(c,q,body=body,callback=model))
        c.assertIn('소음',result['reply']);c.assertNotIn('발열',result['reply'])

    def source_race(c):
        c.identity('작업기기');say(c,'작업기기는 소음 때문에 불편했어.')
        def model(kw):
            c.assertTrue(prompt(kw))
            with c.factory() as db:
                report=db.query(ThingReport).one();db.get(Message,report.message_id).content='원문 변경';db.commit()
            return '소음 경험을 사용한 응답'
        say(c,'작업기기의 사용 경험을 알려줘?',callback=model,expected=403)
        c.assertFalse(any(m.role=='assistant' and m.content=='소음 경험을 사용한 응답' for m in c.rows(Message)))

    def adapter_revision(c):
        from agent.thing_candidate_adapter import ObjectCandidate
        from agent.thing_report_parser import parse
        c.identity('작업기기');say(c,'작업기기는 발열 때문에 불편했어.')
        prior=say(c,'사물 목록을 보여줘');prior=say(c,'1번 사물을 선택할게',prior['request_id'])
        prior=say(c,'사물 기억을 보여줘',prior['request_id']);prior=say(c,'1번 사물 기억을 선택할게',prior['request_id'])
        text='기억을 정정할게. 작업기기는 소음 때문에 불편했어.';start=text.index('작업기기')
        candidate=ObjectCandidate(operation='correct',target_span=dict(start=start,end=start+4),payload=parse(text))
        pending=say(c,text,prior['request_id'],candidate=candidate)
        c.assertIn('승인',pending['reply']);c.assertEqual(c.rows(ThingReportRevision),[])
        done=say(c,'이 사물 변경을 승인할게',pending['request_id'])
        c.assertEqual(len(c.rows(ThingReportRevision)),1)
        values=read(c,'작업기기의 사용 경험은 뭐야?');c.assertIn('소음',values[0].summary);c.assertNotIn('발열',values[0].summary)
        say(c,'이 사물 변경을 승인할게',pending['request_id']);c.assertEqual(len(c.rows(ThingReportRevision)),1)

    def cost(c):
        from sqlalchemy import event
        from agent.lv4.object_context import read as load
        c.identity('도구');rows=[]
        for n in range(1,11):
            say(c,'도구는 소음 때문에 불편했어.')
            if n not in (1,5,10):continue
            sql=[]
            def observe(conn,cursor,statement,*_):sql.append(statement.split()[0])
            event.listen(c.engine,'before_cursor_execute',observe)
            try:
                with c.factory() as db:values=load(db,c.uid,'도구의 사용 경험과 이유는 뭐야?')
            finally:event.remove(c.engine,'before_cursor_execute',observe)
            c.assertEqual(len(values),1);size=len(values[0].model_dump_json().encode('utf8'))
            c.assertLessEqual(len(values[0].summary),500);c.assertTrue(all(op=='SELECT' for op in sql))
            rows.append(dict(records=n,SQL=len(sql),model_bytes=size))
        c.assertEqual(len({r['SQL'] for r in rows}),1)
        c.observations.append(dict(object_provider_cost=rows,actual_model_calls=0))

    def evidence_binding(c):
        from agent.lv4.object_context import read,revalidate
        from agent.chat_recommendation_binding import SourceBinding,_source_snapshot,digest as binding_digest
        c.identity('도구');say(c,'도구는 소음 때문에 불편했어.')
        q='도구를 교체할지 추천해줘.'
        with c.factory() as db:
            value=read(db,c.uid,q,purpose='RECOMMENDATION')[0];o=value._origin
            source=SourceBinding(domain='object',evidence_ref='object_0',owner_id=c.uid,record_id=UUID(o['identity']),
                message_ids=tuple(UUID(x) for x in o['messages']),snapshot_sha256=binding_digest((o,)),usage='MODEL_REPORTED_USED')
            c.assertEqual(_source_snapshot(db,source,datetime.now(timezone.utc),question=q),(o,))
        c.observations.append(dict(binding='Current source proof, not a free-string Suggest permission'))

    def schema_boundary(c):
        from agent.orchestrator import orchestrate_with_openai,ORCHESTRATOR_OUTPUT_SCHEMA,recommendation_output_schema
        from agent.thing_report_parser import parse
        from types import SimpleNamespace
        text='도구를 수리했어.'
        payload=dict(needs_action=False,actions=[],object_candidate=dict(operation='record',target_span=dict(start=0,end=2),payload=parse(text).model_dump(mode='json')))
        captured=[]
        def create(*args,**kwargs):captured.append(kwargs);return SimpleNamespace(output_text=json.dumps(payload,ensure_ascii=False))
        with patch.dict(os.environ,OPENAI_API_KEY='synthetic-not-network'),patch('agent.orchestrator.OpenAI'),patch('agent.orchestrator.create_model_response',side_effect=create):
            routing=orchestrate_with_openai(text,[])
        c.assertEqual(routing.object_candidate.payload.facts[0].facet,'repair')
        c.assertIn('object_candidate',captured[0]['text']['format']['schema']['properties'])
        c.assertNotIn('object_candidate',recommendation_output_schema()['properties'])
        c.observations.append(dict(model_boundary='Synthetic JSON through actual Orchestrator parser/schema; no real model'))

    def malformed_model(c):
        from agent.orchestrator import orchestrate_with_openai
        from agent.thing_report_parser import parse
        from types import SimpleNamespace
        c.identity('도구');text='도구를 샀어.'
        payload=dict(needs_action=False,actions=[],object_candidate=dict(operation='record',target_span=dict(start=0,end=2),payload=parse(text).model_dump(mode='json'),identity_id=str(uuid4())))
        with patch.dict(os.environ,OPENAI_API_KEY='synthetic-not-network'),patch('agent.orchestrator.OpenAI'),patch('agent.orchestrator.create_model_response',return_value=SimpleNamespace(output_text=json.dumps(payload,ensure_ascii=False))):
            before=len(c.rows(AgentAction));say(c,text,routing=orchestrate_with_openai,expected=503)
        c.assertEqual(c.rows(ThingReport),[]);c.assertEqual(len(c.rows(AgentAction)),before)

    def lv4_delivery(c,safe=False):
        import database,lv4_production_service as production
        from types import SimpleNamespace
        from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
        c.identity('도구');say(c,'도구는 소음 때문에 불편했어.')
        captured=[]
        def create(**kwargs):
            payload=json.loads(kwargs['input'][1]['content']);captured.append(payload)
            source=next(x for x in payload['recommendation_evidence'] if x['source_type']=='object')
            c.assertIn('소음',source['summary']);c.assertNotIn(str(c.uid),str(payload))
            result=dict(needs_action=False,actions=[],used_evidence_refs=['current','object_0'],needs_user_input=True,
                input_question='현재 질문에 연결된 추천 근거를 확인해볼까요?' if safe else '보고한 소음 불편이 지금 목적에서도 이어지는지 확인해도 될까요?',future_work=None)
            return SimpleNamespace(output_text=json.dumps(result,ensure_ascii=False),status='completed')
        fake=SimpleNamespace(responses=SimpleNamespace(create=create))
        with patch.object(database,'SessionLocal',c.factory),patch.object(production,'OpenAIRecommendationAdapter',return_value=OpenAIRecommendationAdapter(client=fake)):
            result=no_domain_writes(c,lambda:say(c,'도구 사용 경험과 불편 이유를 고려해 추천해줘.',lv4=True))
        c.assertEqual(len(captured),1)
        if safe:c.assertEqual(result['reply'],'현재 질문에 연결된 추천 근거를 확인해볼까요?')
        else:c.assertIn('소음',result['reply'])
        c.observations.append(dict(lv4_final_reply=result['reply'],meaning='Provider plus actual four-stage pipeline and synthetic Responses adapter; clarification only, not concrete recommendation success'))

    previous.update(OCTX01=ownership,OCTX02=chronology,OCTX03=homonyms,OCTX04=evaluation,OCTX05=revision,OCTX06=relevance,OCTX07=isolation,OCTX08=coexist,OCTX09=real_coexist,HS01=stale_history,MA01=adapter,MA02=schema_boundary,MA03=adapter_revision,MA04=malformed_model,LP01=lv4_delivery,LP02=lambda c:lv4_delivery(c,True),SA01=source_race,CP01=cost,EV01=evidence_binding)
    return previous


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
