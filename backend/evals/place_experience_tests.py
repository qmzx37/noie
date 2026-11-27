"""Place reporting/personalization on real RAM/ASGI paths; model callbacks are synthetic."""
import json
from pathlib import Path
import sys


def run():
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    sys.path.insert(0, str(subject/'backend/evals'))
    from proposal_view_tests import build
    Base = build(subject)
    import importlib
    import inspect
    import os
    import traceback
    from contextlib import ExitStack
    from datetime import datetime, timezone
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from sqlalchemy import select, event
    import main
    import chat_agent_integration_service as integration
    import lv4_production_service as production
    import relationship_regression as safety
    from auth_ownership import require_core_principal
    from models import PlaceEvent, Message, Recommendation, DailyLifeEvent, GoalProgressEvent
    from agent.schemas import OrchestratorResult
    from agent.lv4.read_providers import make_read_providers, read_evidence_links
    from agent.lv4.context_bridge import Lv4ContextBridge
    from agent.lv4.recommendation_context import RecommendationContext
    from agent.lv4.recommendation_specialist import prepare_evidence, RecommendationSpecialist, RecommendationDecision
    from agent.chat_recommendation_binding import SourceBinding, digest, _source_snapshot

    class Fixture(Base):
        def setUp(self):
            super().setUp()
            self.stack.enter_context(patch.object(importlib.import_module('agent.record_place_event_executor'), 'SessionLocal', self.factory))
            original = self.app
            self.app = main.app
            self.stack.enter_context(patch.dict(main.app.dependency_overrides, {**original.dependency_overrides,
                require_core_principal:lambda:self.principal, main.resolve_auth_principal:lambda:self.principal}))
            self.stack.enter_context(patch.dict(os.environ, NOIE_AUTH_ENABLED='true', NOIE_RATE_LIMIT_ENABLED='false'))
            self.observations = []

        def chat(self, text, args=None, *, reasoner=None, request=None, expected_http=200):
            actions = [] if args is None else [dict(type='place', intent='record_place_event', mode='record',
                reason='Synthetic source-bound Place candidate', confidence=.95, requires_confirmation=False,
                execution_order=1, arguments=args)]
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

        def record(self, text, name, kind='preference', direction='like', *, detailed=False, purpose=None):
            args = dict(place_name=name,kind=kind,preference=direction if kind=='preference' else None,occurred_at=None)
            if detailed:
                start=text.index(name)
                args['report_spans']=dict(statement=dict(start=0,end=len(text)), target=dict(start=start,end=start+len(name)),
                    purpose=dict(start=text.index(purpose),end=text.index(purpose)+len(purpose)) if purpose else None)
            before=len(self.rows(PlaceEvent))
            response=self.chat(text,args)
            rows=[r for r in self.rows(PlaceEvent) if str(r.message_id)==response['user_message_id']]
            self.assertEqual(len(rows),1,self.observations)
            self.assertEqual(len(self.rows(PlaceEvent)),before+1)
            return rows[0]

        def context(self, question):
            sql=[]
            def observe(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
            event.listen(self.engine,'before_cursor_execute',observe)
            try:
                result=Lv4ContextBridge(make_read_providers(session_factory=self.factory,memory_provider=lambda *a:[])).build(
                    user_id=self.uid,current_utterance=question,reference_time=datetime.now(timezone.utc))
            finally:event.remove(self.engine,'before_cursor_execute',observe)
            dml=sum(op in ('INSERT','UPDATE','DELETE') for op in sql)
            self.assertEqual(dml,0)
            self.observations.append(dict(bridge=result.model_dump(mode='json'),SQL=len(sql),DML=dml))
            return result.context

        def links(self, context):
            evidence=prepare_evidence(RecommendationContext(current_utterance=context.current_utterance,
                reference_time=context.reference_time,places=context.places))
            kwargs=dict(session_factory=self.factory,user_id=self.uid,memories=[],evidence=evidence,
                reference_time=datetime.now(timezone.utc),question=context.current_utterance)
            if 'place_origins' in inspect.signature(read_evidence_links).parameters:
                kwargs['place_origins']=tuple(getattr(p,'_source_origin',None) for p in context.places)
            links=read_evidence_links(**kwargs)
            self.observations.append(dict(links=[dict(domain=l.domain,validity=l.validity,record=str(l.record_id)) for l in links]))
            return evidence,links

    def source_proof(c):
        row=c.record('나는 카페를 좋아해.','카페')
        context=c.context('카페 갈까 도서관 갈까?')
        _,links=c.links(context)
        c.assertTrue(any(link.validity=='VERIFIED_SOURCE' and link.record_id==row.id for link in links),c.observations)
        link=next(l for l in links if l.domain=='place')
        binding=SourceBinding(domain='place',evidence_ref=link.evidence_ref,owner_id=c.uid,record_id=row.id,
            message_ids=link.message_ids,snapshot_sha256=digest(link.snapshot),usage='SUPPLIED_TO_ADAPTER')
        with c.factory() as db:
            c.assertEqual(digest(_source_snapshot(db,binding,datetime.now(timezone.utc),question=context.current_utterance)),binding.snapshot_sha256)

    def representative(c, *, approved_question=False, structured=False):
        preference=c.record('나는 독서할 때 조용한 카페를 좋아해.','조용한 카페',detailed=True,purpose='독서')
        visit=c.record('나는 독서할 때 큰카페에서 사람이 많아 불편한 경험을 겪었어.','큰카페','visit',detailed=True,purpose='독서')
        question='독서할 장소를 추천해줘.'
        context=c.context(question)
        c.assertEqual(len(context.places),2)
        evidence,links=c.links(context)
        c.assertEqual({l.record_id for l in links if l.validity=='VERIFIED_SOURCE'},{preference.id,visit.id})
        received=[]
        clarification=('현재 질문에 연결된 추천 근거를 확인해볼까요?' if approved_question
            else '현재 조용한 장소인지 확인한 뒤 고를까요?')
        def fake(request,evidence):
            received.append([json.loads(e.summary) for e in evidence if e.source_type=='place'])
            c.assertTrue(any('사람이 많아 불편' in p.get('report',{}).get('quote','') for p in received[-1]))
            c.assertTrue(any(p['kind']=='preference' and p['preference']=='like' for p in received[-1]))
            c.assertTrue(all(p['report']['basis']=='USER_REPORTED' for p in received[-1]))
            if structured:
                from agent.lv4.place_question import PlaceQuestion
                refs={json.loads(e.summary)['kind']:e.evidence_ref for e in evidence if e.source_type=='place'}
                return RecommendationDecision(recommendation=None,needs_user_input=True,
                    place_question=PlaceQuestion(purpose='reading',preference_ref=refs['preference'],experience_ref=refs['visit']),
                    used_evidence_refs=['current',refs['preference'],refs['visit']])
            return RecommendationDecision(recommendation=None,needs_user_input=True,input_question=clarification,
                used_evidence_refs=[e.evidence_ref for e in evidence])
        response=c.chat(question,reasoner=fake)
        c.assertTrue(received,'Actual product reasoner callback not reached')
        if structured:
            expected=('독서 장소를 고를 때, 직접 보고하신 선호 "나는 독서할 때 조용한 카페를 좋아해."'
                '와 경험 "나는 독서할 때 큰카페에서 사람이 많아 불편한 경험을 겪었어."'
                '를 참고했어요. 과거 보고가 현재 장소의 상태를 증명하지는 않아요. 지금도 이 선호를 적용하고 현재 조건을 확인한 뒤 고를까요?')
            c.assertEqual(response['reply'],expected)
            c.observations.append(dict(original_E02_assertion='PASS' if response['reply']==clarification else 'FAIL',
                new_contract='Attribution and purpose preserved; wording differs'))
        else:
            c.assertEqual(response['reply'],clarification,response)
        c.assertEqual(c.context('개발할 장소를 추천해줘.').places,[])
        c.observations.append(dict(model_input=received,decision='Historical crowded experience leads to asking about current quietness; not a current crowd/venue fact'))

    def conflicts(c):
        c.record('나는 카페를 좋아해.','카페',detailed=True)
        c.record('나는 카페를 싫어해.','카페',direction='dislike',detailed=True)
        context=c.context('카페 갈까?')
        c.assertEqual(len(context.places),2)
        c.assertTrue(all(p.preference_status=='conflict' for p in context.places))
        def forbidden(*args):
            raise AssertionError('Unresolved same-name conflict must not reach the model')
        decision=RecommendationSpecialist(forbidden).run(RecommendationContext(current_utterance='카페 갈까?',
            reference_time=context.reference_time,places=context.places))
        c.assertTrue(decision.needs_user_input)
        c.assertEqual(len(c.rows(PlaceEvent)),2)
        c.observations.append(dict(decision=decision.model_dump(mode='json')))

    def changed_source(c):
        row=c.record('나는 독서할 때 조용한 카페를 좋아해.','조용한 카페',detailed=True,purpose='독서')
        context=c.context('독서할 장소를 추천해줘.')
        evidence,links=c.links(context)
        c.assertEqual(links[0].validity,'VERIFIED_SOURCE')
        with c.factory() as db:
            db.get(Message,row.message_id).content='앞선 보고를 정정할게.'
            db.commit()
        c.assertEqual(c.context('독서할 장소를 추천해줘.').places,[])
        with c.assertRaises(PermissionError):
            c.links(context)
        c.assertEqual(len(c.rows(PlaceEvent)),1)

    def wrong_subject(c):
        samples=['친구는 카페를 좋아해.','"나는 카페를 좋아해."','나는 카페를 좋아해?',
                 '나는 카페를 좋아하지 않아.','나는 내일 카페를 좋아할 거야.']
        for text in samples:
            args=dict(place_name='카페',kind='preference',preference='like',occurred_at=None,
                report_spans=dict(statement=dict(start=0,end=len(text)),target=dict(start=text.index('카페'),end=text.index('카페')+2),purpose=None))
            c.chat(text,args)
            c.assertEqual(c.rows(PlaceEvent),[])

    def source_restriction(c):
        row=c.record('나는 독서할 때 조용한 카페를 좋아해.','조용한 카페',detailed=True,purpose='독서')
        context=c.context('독서할 장소를 추천해줘.')
        c.assertEqual(len(context.places),1)
        from models import Memory,MemoryEvidence
        from memory_use_policy_service import update_policy, bind_provenance, content_hash
        from memory_schemas import MemoryUsePolicyRequest
        c.stack.enter_context(patch.dict(os.environ, NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,row.message_id).content,metadata_={})
            db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=row.message_id));db.flush()
            bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        c.assertEqual(c.context('독서할 장소를 추천해줘.').places,[])
        with c.assertRaises(PermissionError):
            c.links(context)

    def current_over_history(c):
        c.record('나는 카페를 좋아해.','카페',detailed=True)
        c.record('나는 카페를 싫어해.','카페',direction='dislike',detailed=True)
        text='나는 카페를 싫어해. 카페 갈까?'
        context=c.context(text)
        supplied=[]
        def fake(request,evidence):
            supplied.extend(evidence)
            c.assertFalse(any(e.source_type=='place' for e in evidence))
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                input_question='현재 질문에 연결된 추천 근거를 확인해볼까요?',used_evidence_refs=['current'])
        result=RecommendationSpecialist(fake).run(RecommendationContext(current_utterance=text,
            reference_time=context.reference_time,places=context.places))
        c.assertTrue(supplied)
        c.assertEqual(result.result_status,'NEEDS_INPUT')
        c.assertEqual(len(c.rows(PlaceEvent)),2)
        c.observations.append(dict(current_report_preferred=True,old_conflicting_records_supplied=False))

    def foreign_evidence(c):
        c.record('나는 카페를 좋아해.','카페')
        context=c.context('카페 갈까?')
        evidence,_=c.links(context)
        with c.assertRaises(PermissionError):
            read_evidence_links(session_factory=c.factory,user_id=c.oid,memories=[],evidence=evidence,
                reference_time=datetime.now(timezone.utc),question=context.current_utterance,
                place_origins=tuple(p._source_origin for p in context.places))
        c.observations.append(dict(foreign_origin='DENIED'))

    def sealed_replay(c):
        from agent.recommendation_schemas import RecommendationArguments
        row=c.record('나는 카페를 좋아해.','카페')
        calls=[]
        def fake(request,evidence):
            calls.append([e.evidence_ref for e in evidence])
            return RecommendationDecision(recommendation=RecommendationArguments(primary_action='독서해볼까요?',
                rationale='기존 제안을 선택 후보로 정리했습니다. 최종 선택은 사용자에게 있습니다.',
                confidence=.7,recommendation_kind='direct'),used_evidence_refs=[e.evidence_ref for e in evidence])
        request=uuid4()
        first=c.chat('카페에서 독서할까?',reasoner=fake,request=request)
        c.assertEqual(len(c.rows(Recommendation)),1,first)
        c.assertEqual(c.chat('카페에서 독서할까?',reasoner=fake,request=request),first)
        c.assertEqual(len(calls),1)
        with c.factory() as db:
            db.get(Message,row.message_id).content='이전 장소 보고를 철회할게.'
            db.commit()
        c.chat('카페에서 독서할까?',reasoner=fake,request=request,expected_http=409)
        c.assertEqual(len(calls),1)
        c.assertEqual(len(c.rows(Recommendation)),1)
        c.observations.append(dict(model_calls=len(calls),scope='Receipt/source replay only, not a venue selection quality PASS'))

    def binding_and_time(c):
        from agent.place_experience_service import report_metadata
        row=c.record('나는 카페를 좋아해.','카페',detailed=True)
        from models.agent_action import AgentAction
        replacement=c.message('다른 원문입니다.')
        with c.factory() as db:
            action=db.get(AgentAction,row.agent_action_id)
            args=dict(action.arguments,occurred_at=datetime.now(timezone.utc).isoformat())
            with c.assertRaisesRegex(ValueError,'place_report_time_unconfirmed'):
                report_metadata(args,db.get(Message,row.message_id))
            action.message_id=replacement
            db.commit()
        c.assertEqual(c.context('카페 갈까?').places,[])
        c.assertEqual(len(c.rows(PlaceEvent)),1)
        c.observations.append(dict(mismatched_action='DENIED',unverified_time='DENIED',existing_row_preserved=True))

    def reader_cost(c):
        from time import perf_counter
        c.record('나는 카페를 좋아해.','카페')
        for _ in range(3):
            started=perf_counter()
            context=c.context('카페 갈까 도서관 갈까?')
            c.assertEqual(len(context.places),1)
            c.observations.append(dict(reader_ms=(perf_counter()-started)*1000))

    def question_replay(c, *, restricted=False):
        from agent.lv4.place_question import PlaceQuestion
        from models.agent_action import AgentAction
        row=c.record('나는 공부할 때 조용한 카페를 좋아해.','조용한 카페',detailed=True,purpose='공부')
        action_count=len(c.rows(AgentAction))
        calls=[]
        def fake(request,evidence):
            calls.append(1)
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='study',preference_ref=ref),used_evidence_refs=['current',ref])
        request=uuid4()
        first=c.chat('공부할 장소를 추천해줘.',reasoner=fake,request=request)
        c.assertIn('직접 보고하신 선호 "나는 공부할 때 조용한 카페를 좋아해."',first['reply'])
        c.assertNotIn('proposal_view',first)
        c.assertEqual(c.chat('공부할 장소를 추천해줘.',reasoner=fake,request=request),first)
        c.assertEqual(len(calls),1)
        if restricted:
            from models import Memory,MemoryEvidence
            from memory_use_policy_service import update_policy,bind_provenance,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            c.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,row.message_id).content,metadata_={})
                db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=row.message_id));db.flush()
                bind_provenance(db,memory);db.commit()
                update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                    action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        else:
            with c.factory() as db:
                db.get(Message,row.message_id).content='이전 선호 보고를 철회할게.'
                db.commit()
        c.chat('공부할 장소를 추천해줘.',reasoner=fake,request=request,expected_http=409)
        c.assertEqual(len(calls),1)
        c.assertEqual(len(c.rows(AgentAction)),action_count)
        c.observations.append(dict(question_new_actions=0,recommendations=len(c.rows(Recommendation)),
            daily=len(c.rows(DailyLifeEvent)),goal_progress=len(c.rows(GoalProgressEvent))))

    def wrong_question(c):
        from agent.lv4.place_question import PlaceQuestion
        c.record('나는 독서할 때 조용한 카페를 좋아해.','조용한 카페',detailed=True,purpose='독서')
        def fake(request,evidence):
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='rest',preference_ref=ref),used_evidence_refs=['current',ref])
        response=c.chat('독서할 장소를 추천해줘.',reasoner=fake)
        c.assertNotIn('직접 보고하신 선호',response['reply'])
        with c.assertRaises(ValueError):
            PlaceQuestion.model_validate(dict(purpose='reading',preference_ref='place_0',verified=True))

    def rest_question(c):
        from agent.lv4.place_question import PlaceQuestion
        c.record('나는 휴식할 때 공원을 좋아해.','공원',detailed=True,purpose='휴식')
        def fake(request,evidence):
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='rest',preference_ref=ref),used_evidence_refs=['current',ref])
        response=c.chat('휴식할 장소를 추천해줘.',reasoner=fake)
        c.assertIn('휴식 장소를 고를 때, 직접 보고하신 선호 "나는 휴식할 때 공원을 좋아해."',response['reply'])

    def missing_question_receipt(c):
        from agent.lv4.place_question import PlaceQuestion
        from agent.place_question_binding import KEY
        from models.chat_request import ChatRequestRecord
        c.record('나는 독서할 때 카페를 좋아해.','카페',detailed=True,purpose='독서')
        calls=[]
        def fake(request,evidence):
            calls.append(1)
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='reading',preference_ref=ref),used_evidence_refs=['current',ref])
        request=uuid4()
        response=c.chat('독서할 장소를 추천해줘.',reasoner=fake,request=request)
        with c.factory() as db:
            saved=db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id==request))
            assistant=db.get(Message,saved.assistant_message_id)
            metadata=dict(assistant.metadata_)
            metadata.pop(KEY)
            metadata['recommendation_decision']={k:v for k,v in metadata['recommendation_decision'].items() if k!='place_question'}
            assistant.metadata_=metadata;db.commit()
        c.chat('독서할 장소를 추천해줘.',reasoner=fake,request=request,expected_http=409)
        c.assertEqual(len(calls),1)
        display=c.call('GET',f"/recommendations/display?conversation_id={c.cid}&message_id={response['user_message_id']}")
        c.assertEqual(display.status_code,200,display.text)
        c.assertEqual(display.json()['state'],'restricted')
        c.observations.append(dict(display=display.json()))

    def actual_adapter_contract(c):
        from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
        from types import SimpleNamespace
        c.record('나는 독서할 때 카페를 좋아해.','카페',detailed=True,purpose='독서')
        calls=[]
        def create(**kwargs):
            calls.append(kwargs)
            payload=json.loads(kwargs['input'][1]['content'])
            ref=next(e['evidence_ref'] for e in payload['recommendation_evidence'] if e['source_type']=='place')
            output=dict(needs_action=False,actions=[],needs_user_input=True,input_question=None,
                future_work=None,place_question=dict(purpose='reading',preference_ref=ref,experience_ref=None),used_evidence_refs=['current',ref])
            return SimpleNamespace(output_text=json.dumps(output),status='completed')
        adapter=OpenAIRecommendationAdapter(SimpleNamespace(responses=SimpleNamespace(create=create)))
        response=c.chat('독서할 장소를 추천해줘.',reasoner=adapter)
        c.assertIn('직접 보고하신 선호',response['reply'])
        c.assertEqual(len(calls),1)
        schema=calls[0]['text']['format']['schema']['properties']['place_question']['anyOf'][0]
        c.assertEqual(set(schema['required']),set(schema['properties']))
        c.observations.append(dict(sdk='Fake responses.create; actual adapter parser, not actual model',calls=len(calls)))

    def question_response_loss(c):
        from agent.lv4.place_question import PlaceQuestion
        from models.chat_request import ChatRequestRecord
        c.record('나는 독서할 때 카페를 좋아해.','카페',detailed=True,purpose='독서')
        calls=[]
        def fake(request,evidence):
            calls.append(1)
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='reading',preference_ref=ref),used_evidence_refs=['current',ref])
        complete=main.complete_chat_request
        def lost(*args,**kwargs):
            result=complete(*args,**kwargs)
            c.assertTrue(result)
            raise RuntimeError('synthetic_response_lost_after_commit')
        request=uuid4()
        with patch.object(main,'complete_chat_request',side_effect=lost),c.assertRaisesRegex(RuntimeError,'synthetic_response_lost_after_commit'):
            c.chat('독서할 장소를 추천해줘.',reasoner=fake,request=request)
        with c.factory() as db:
            saved=db.scalar(select(ChatRequestRecord).where(ChatRequestRecord.request_id==request))
            c.assertEqual(saved.status,'completed')
            expected=saved.response
        before=len(c.rows(Message))
        c.assertEqual(c.chat('독서할 장소를 추천해줘.',reasoner=fake,request=request),expected)
        c.assertEqual(len(c.rows(Message)),before)
        c.assertEqual(len(calls),1)
        c.observations.append(dict(after_commit_loss='reused sealed completed question',model_calls=len(calls)))

    def old_adapter_impact(c):
        import unittest
        from run_recommendation_specialist_tests import AdapterTests
        names=['test_fake_client_schema_and_prompt_reuse','test_empty_output','test_needs_input','test_needs_input_contract']
        result=unittest.TestResult()
        unittest.TestSuite(AdapterTests(name) for name in names).run(result)
        c.observations.append(dict(legacy_adapter_cases=names,failures=[str(x) for x in result.failures],errors=[str(x) for x in result.errors]))
        c.assertTrue(result.wasSuccessful(),str(result.failures+result.errors))

    def daily_source_withdrawal(c):
        from agent.lv4.place_question import PlaceQuestion
        from agent import daily_revision_executor as writer
        c.stack.enter_context(patch.object(writer,'SessionLocal',c.factory))
        row=c.record('나는 독서할 때 카페를 좋아해.','카페',detailed=True,purpose='독서')
        def request(method,path,body=None,expected=200):
            result=c.call(method,path,body)
            c.observations.append(dict(path=path,http=result.status_code,response=result.json()))
            c.assertEqual(result.status_code,expected,result.text)
            return result.json()
        def plan(intent,args,mid=None):
            plans=request('POST','/agent/tool-plan',dict(actions=[dict(type='daily_life',intent=intent,
                mode='record' if intent=='record_daily_trace' else 'execute',requires_confirmation=intent!='record_daily_trace',
                reason='Explicit synthetic user source withdrawal',confidence=.95,execution_order=1,arguments=args)]))['plans']
            return request('POST','/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),
                message_id=mid,plans=plans),201)[0]
        action=plan('record_daily_trace',dict(summary='나는 독서할 때 카페를 좋아해.',category=None),str(row.message_id))
        saved=request('POST',f"/agent/actions/{action['action_id']}/execute",dict(user_id=str(c.uid)))
        ident=saved['action']['result']['data']['daily_event_id']
        calls=[]
        def fake(request,evidence):
            calls.append(1)
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='reading',preference_ref=ref),used_evidence_refs=['current',ref])
        rid=uuid4()
        first=c.chat('독서할 장소를 추천해줘.',reasoner=fake,request=rid)
        c.assertIn('직접 보고하신 선호',first['reply'])
        current=request('GET',f'/daily-life-events/{ident}?user_id={c.uid}')
        revision=plan('revise_daily_life_event',dict(daily_life_event_id=ident,operation='withdraw',
            expected_revision_id=current['revision_id'],expected_digest=current['revision_digest'],summary=None,category=None))
        request('POST',f"/agent/actions/{revision['action_id']}/execute",dict(user_id=str(c.uid)),409)
        unchanged=request('GET',f'/daily-life-events/{ident}?user_id={c.uid}')
        c.assertEqual(unchanged['revision_id'],current['revision_id'])
        request('POST',f"/agent/actions/{revision['action_id']}/confirm",dict(user_id=str(c.uid),
            confirmation_id=revision['confirmation_id'],preview_digest=revision['daily_revision_review']['preview_digest']))
        result=request('POST',f"/agent/actions/{revision['action_id']}/execute",dict(user_id=str(c.uid)))
        c.assertEqual(result['action']['status'],'completed')
        c.assertEqual(c.context('독서할 장소를 추천해줘.').places,[])
        c.chat('독서할 장소를 추천해줘.',reasoner=fake,request=rid,expected_http=409)
        c.assertEqual(len(calls),1)
        c.assertEqual(len(c.rows(PlaceEvent)),1)
        with c.factory() as db:c.assertEqual(db.get(Message,row.message_id).content,'나는 독서할 때 카페를 좋아해.')
        c.observations.append(dict(original_place_preserved=True,original_message_preserved=True,
            scope='Existing Daily source withdrawal, not a new Place correction API'))


    def rejected_identity_candidate_guard(c):
        from agent.activity_recorder import analyze_activity
        from agent.behavior_schemas import BehaviorContext
        for text in ('친구가카페에서 독서했어.','저는 친구가카페에서 독서했어요.'):
            result=analyze_activity(BehaviorContext(current_utterance=text,observed_at=datetime.now(timezone.utc)))
            c.assertEqual(result.activities,[])
            c.observations.append(dict(input=text,activities=0,scope='Final original Activity source, rejected candidate not applied'))

    def current_report_authority(c):
        from agent.lv4.place_question import PlaceQuestion
        c.record('나는 독서할 때 카페를 좋아해.','카페',detailed=True,purpose='독서')
        def fake(request,evidence):
            ref=next(e.evidence_ref for e in evidence if e.source_type=='place')
            return RecommendationDecision(recommendation=None,needs_user_input=True,
                place_question=PlaceQuestion(purpose='reading',preference_ref=ref),used_evidence_refs=['current',ref])
        for text in ('나는 카페를 싫어해. 독서할 장소를 추천해줘.','나는 카페를 좋아하지 않아. 독서할 장소를 추천해줘.'):
            result=c.chat(text,reasoner=fake)
            c.assertNotIn('지금도 이 선호를 적용',result['reply'])
            c.assertNotIn('직접 보고하신 선호 "나는 독서할 때 카페를 좋아해."',result['reply'])
        c.observations.append(dict(scope='Safety rejection, not personalized recommendation quality PASS'))

    cases=dict(E01=source_proof,E02=representative,E03=conflicts,E04=changed_source,E05=wrong_subject,
        E06=source_restriction,E07=lambda c:representative(c,approved_question=True),E08=current_over_history,
        E09=foreign_evidence,E10=sealed_replay,E11=binding_and_time,P01=reader_cost,
        S01=lambda c:representative(c,structured=True),S02=question_replay,S03=wrong_question,S04=rest_question,
        S05=missing_question_receipt,S06=actual_adapter_contract,S07=question_response_loss,S08=old_adapter_impact,
        S09=lambda c:question_replay(c,restricted=True),S10=current_report_authority,
        R01=daily_source_withdrawal,R02=rejected_identity_candidate_guard)
    results=[]
    for key in requested or cases:
        c=Fixture('test_PV05_current_user_report_not_relabelled_as_proposal')
        error=None
        try:
            c.setUp();cases[key](c)
            for model in (DailyLifeEvent,GoalProgressEvent):
                if key!='R01' or model!=DailyLifeEvent:c.assertEqual(c.rows(model),[])
            if key=='R01':c.assertEqual(len(c.rows(DailyLifeEvent)),1)
            if key!='E10':c.assertEqual(c.rows(Recommendation),[])
        except Exception:error=traceback.format_exc()
        finally:
            if hasattr(c,'stack'):c.tearDown();c.doCleanups()
        results.append(dict(id=key,status='FAIL' if error else 'PASS',error=error,observations=getattr(c,'observations',[])))
        print(key,results[-1]['status'],flush=True)
    (out/'EVIDENCE.json').write_text(json.dumps(dict(subject=str(subject),results=results,guards=safety.SAFE,
        actual_model='NOT_RUN',mode='Real RAM/ASGI; synthetic Orchestrator/Recommendation callbacks'),ensure_ascii=False,indent=2),encoding='utf8')
    return int(any(r['status']!='PASS' for r in results))


if __name__=='__main__':
    if '--child' in sys.argv:raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
