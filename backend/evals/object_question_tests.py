"""Object-owned clarification on actual RAM/ASGI, synthetic structured model only."""
import sys
from pathlib import Path


def cases(previous,env):
    from object_context_tests import cases as context_cases
    previous=context_cases(previous,env)
    import json,os
    from uuid import UUID,uuid4
    from contextlib import ExitStack
    from types import SimpleNamespace
    from unittest.mock import patch
    import main,database,chat_agent_integration_service as integration,lv4_production_service as production
    from agent.schemas import OrchestratorResult
    from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
    from models import Message,AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent,Memory,MemoryEvidence,ChatRequestRecord
    from models.thing_report import ThingReport,ThingReportRevision

    def counts(c):return {m.__name__:len(c.rows(m)) for m in (AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent,ThingReport,ThingReportRevision)}
    def say(c,text,ref=None,*,purpose='experience_followup',change=None,body=None,expected=200,generic=None):
        captured=[]
        original_project=production.project_lv4_decision
        def project(*args,**kwargs):
            try:return original_project(*args,**kwargs)
            except Exception:
                import traceback
                result=args[0]
                c.observations.append(dict(projection_failure=traceback.format_exc(),pipeline=result.model_dump(mode='json'),
                    inputs_complete=getattr(result,'_evidence_inputs_complete',None),links=[dict(domain=x.domain,ref=x.evidence_ref,validity=x.validity) for x in result.evidence_read_links]))
                raise
        def create(**kwargs):
            payload=json.loads(kwargs['input'][1]['content']);captured.append(payload)
            refs=[x['evidence_ref'] for x in payload['recommendation_evidence'] if x['source_type']=='object']
            output=dict(needs_action=False,actions=[],used_evidence_refs=['current',*refs],needs_user_input=bool(refs),input_question=None,
                future_work=None,object_question=dict(purpose=purpose,object_ref=refs[0]) if refs else None)
            if change:output=change(output,payload)
            return SimpleNamespace(output_text=json.dumps(output,ensure_ascii=False),status='completed')
        fake=SimpleNamespace(responses=SimpleNamespace(create=create))
        def analysis(text):
            view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='Synthetic state')
            return dict(input=text,user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based'),'rule_based'
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='true',NOIE_LV4_SHADOW_ENABLED='0'))
            stack.enter_context(patch.object(database,'SessionLocal',c.factory))
            stack.enter_context(patch.object(main,'analyze_text',side_effect=analysis))
            stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',side_effect=generic or (lambda **kw:'기본 대화 응답입니다.')))
            for module in (main,integration):stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',return_value=[]))
            stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=OrchestratorResult(needs_action=False,actions=[])))
            stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
            stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
            stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
            stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
            stack.enter_context(patch.object(production,'OpenAIRecommendationAdapter',return_value=OpenAIRecommendationAdapter(client=fake)))
            stack.enter_context(patch.object(production,'project_lv4_decision',side_effect=project))
            result=c.request('/chat',body or dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()),**({'object_dialogue_ref':ref} if ref else {})),expected)
        c.observations.append(dict(structured_model_input=captured,question_response=result,actual_model='NOT_RUN'))
        return result

    def question(c,q,**kwargs):
        before=counts(c);value=say(c,q,**kwargs);c.assertEqual(counts(c),before)
        c.assertIsNone(value.get('proposal_view'));return value

    def setup(c,name='도구',report='도구는 소음 때문에 불편했어.'):
        ids=c.identity(name)[1];say(c,report);return ids

    def change_report(c,text=None,withdraw=False):
        prior=say(c,'사물 목록을 보여줘');prior=say(c,'1번 사물을 선택할게',prior['request_id'])
        prior=say(c,'사물 기억을 보여줘',prior['request_id']);prior=say(c,'1번 사물 기억을 선택할게',prior['request_id'])
        old=len(c.rows(ThingReportRevision))
        prior=say(c,'이 기억을 철회할게' if withdraw else text,prior['request_id'])
        c.assertEqual(len(c.rows(ThingReportRevision)),old)
        say(c,'이 사물 변경을 승인할게',prior['request_id']);c.assertEqual(len(c.rows(ThingReportRevision)),old+1)

    def original(c):
        setup(c)
        q='도구 사용 경험과 불편 이유를 고려해 추천해줘.'
        value=question(c,q)
        # The original LP01 content assertion, now with an explicitly new model candidate.
        c.assertIn('소음',value['reply']);c.assertIn('도구',value['reply']);c.assertIn('사용 목적',value['reply'])
        c.assertNotIn('보류할게',value['reply']);c.assertIn('원인',value['reply'])
        body=dict(text=q,conversation_id=str(c.cid),request_id=value['request_id'])
        old=c.fingerprint();c.assertEqual(say(c,q,body=body),value);c.assertEqual(c.fingerprint(),old)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
        c.assertEqual(display.status_code,200);c.assertEqual(display.json()['reply'],value['reply'])
        c.observations.append(dict(new_contract_reply=value['reply'],original_input=q,model_change='input_question free text -> object_question purpose/ref; original LP01 free text remains FAIL'))

    def repaired(c):
        setup(c,'노트북','노트북은 발열 때문에 불편했어.')
        say(c,'어제 노트북이 고장 났어.');say(c,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
        v=question(c,'노트북 고장과 수리 경험을 고려해 추천해줘.',purpose='condition_check')
        c.assertIn('현재 정상 작동',v['reply']);c.assertNotIn('현재 고장 상태라는',v['reply']);c.assertIn('노트북',v['reply'])

    def separate(c):
        setup(c,'이전 노트북','이전 노트북은 발열 때문에 불편했어.')
        setup(c,'새 노트북','새 노트북은 무게 때문에 불편했어.')
        v=question(c,'새 노트북 사용 경험과 불편 이유를 고려해 추천해줘.')
        c.assertIn('새 노트북',v['reply']);c.assertIn('무게',v['reply']);c.assertNotIn('발열',v['reply']);c.assertNotIn('이전 노트북',v['reply'])

    def wish(c):
        setup(c,'노트북','노트북을 사고 싶어. 지금 노트북은 내 것이 아니야.')
        v=question(c,'노트북 구매 희망과 소유 관계를 고려해 추천해줘.',purpose='ownership_check')
        c.assertIn('본인 소유가 아니라는',v['reply']);c.assertIn('구매 희망',v['reply']);c.assertNotIn('구매 완료',v['reply'])

    def correction(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.';old=question(c,q)
        change_report(c,'기억을 정정할게. 도구는 진동 때문에 불편했어.')
        v=question(c,q);c.assertIn('진동',v['reply']);c.assertNotIn('소음',v['reply'])
        body=dict(text=q,conversation_id=str(c.cid),request_id=old['request_id'])
        say(c,q,body=body,expected=409)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={old["user_message_id"]}')
        c.assertEqual(display.status_code,200);c.assertEqual(display.json()['state'],'restricted')
        c.observations.append(dict(old_display=display.json(),new_reply=v['reply']))

    def withdrawal(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.';old=question(c,q)
        change_report(c,withdraw=True)
        v=question(c,q);c.assertNotIn('소음',v['reply'])
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={old["user_message_id"]}')
        c.assertEqual(display.status_code,200);c.assertEqual(display.json()['state'],'restricted')
        c.assertEqual(len(c.rows(ThingReport)),1)

    def invalid(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.'
        mutations=[lambda o,p:{**o,'object_question':dict(purpose='experience_followup',object_ref='object_99')},
            lambda o,p:{**o,'object_question':dict(purpose='experience_followup',object_ref='object_0',price=100)},
            lambda o,p:{**o,'object_question':dict(purpose='replacement_check',object_ref='object_0')},
            lambda o,p:{**o,'used_evidence_refs':['current']}]
        for mutation in mutations:
            v=question(c,q,change=mutation);c.assertNotIn('직접 보고하신',v['reply'])
        other=c.principal
        from auth_context import AuthPrincipal
        c.principal=AuthPrincipal(c.oid)
        try:v=question(c,q);c.assertNotIn('소음',v['reply'])
        finally:c.principal=other

    def restricted(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.';old=question(c,q)
        from memory_use_policy_service import update_policy,bind_provenance,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        row=c.rows(ThingReport)[0]
        with c.factory() as db:
            memory=Memory(user_id=c.uid,kind='fact',content=db.get(Message,row.message_id).content,metadata_={});db.add(memory);db.flush()
            db.add(MemoryEvidence(memory_id=memory.id,message_id=row.message_id));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,c.principal,memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),expected_use_policy_revision=memory.use_policy_revision,
                content_version=content_hash(memory.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        v=question(c,q);c.assertNotIn('소음',v['reply'])
        say(c,q,body=dict(text=q,conversation_id=str(c.cid),request_id=old['request_id']),expected=409)

    def lost(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.'
        body=dict(text=q,conversation_id=str(c.cid),request_id=str(uuid4()));complete=main.complete_chat_request
        def drop(*args,**kwargs):complete(*args,**kwargs);raise main.AuthenticatedOwnershipError()
        before=counts(c)
        with patch.object(main,'complete_chat_request',side_effect=drop):say(c,q,body=body,expected=403)
        v=say(c,q,body=body);c.assertIn('소음',v['reply']);c.assertEqual(counts(c),before)
        record=next(r for r in c.rows(ChatRequestRecord) if str(r.request_id)==body['request_id'])
        c.assertEqual(sum(m.id==record.assistant_message_id for m in c.rows(Message)),1)
        fingerprint=c.fingerprint();c.assertEqual(say(c,q,body=body),v);c.assertEqual(c.fingerprint(),fingerprint)
        c.observations.append(dict(loss='Post-commit safe exception produces 403 in RAM; exact replay 200; not physical network loss'))

    def ordinary(c):
        setup(c)
        history=[dict(role='user',content='어제는 바빴어.'),dict(role='assistant',content='오늘은 어떤가요?')]
        body=dict(text='오늘의 인사를 해줘.',conversation_id=str(c.cid),request_id=str(uuid4()),messages=history)
        def normal(**kw):
            c.assertEqual([{k:m[k] for k in ('role','content')} for m in kw['messages']],history)
            c.assertFalse(any('Object user reports' in x for x in kw['relevant_memories']))
            return '안녕하세요. 오늘 이야기를 이어가요.'
        v=question(c,body['text'],body=body,generic=normal);c.assertEqual(v['reply'],'안녕하세요. 오늘 이야기를 이어가요.')

    def tamper(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.';v=question(c,q)
        from agent.object_question_binding import KEY
        with c.factory() as db:
            record=db.get(ChatRequestRecord,UUID(v['request_id']));assistant=db.get(Message,record.assistant_message_id)
            assistant.metadata_={k:x for k,x in assistant.metadata_.items() if k!=KEY};db.commit()
        say(c,q,body=dict(text=q,conversation_id=str(c.cid),request_id=v['request_id']),expected=409)
        display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={v["user_message_id"]}')
        c.assertEqual(display.status_code,200);c.assertEqual(display.json()['state'],'restricted')

    def race(c):
        setup(c);q='도구 사용 경험과 불편 이유를 고려해 추천해줘.'
        def change(o,p):
            with c.factory() as db:
                report=db.query(ThingReport).one();db.get(Message,report.message_id).content='보고를 정정할게.';db.commit()
            return o
        before=counts(c);say(c,q,change=change,expected=403);c.assertEqual(counts(c),before)
    def heat_followup(c):
        setup(c,'노트북','노트북은 발열 때문에 불편했어.')
        v=question(c,'지금 노트북 문제가 있는데 과거 사용 경험과 불편 이유를 고려해 추천해줘.')
        c.assertIn('발열',v['reply']);c.assertIn('현재 고장 여부나 원인을 확정하지',v['reply'])
        c.assertIn('지금의 사용 목적',v['reply']);c.assertNotIn('발열이 원인',v['reply'])
    def purpose(c):
        setup(c)
        v=question(c,'도구로 만들 프로젝트를 추천해줘.')
        c.assertNotIn('직접 보고하신',v['reply']);c.assertNotIn('소음',v['reply'])
    def purchased_target(c):
        setup(c,'이전 노트북','이전 노트북은 발열 때문에 불편했어.')
        c.identity('새 노트북');say(c,'새 노트북을 샀어.');say(c,'새 노트북은 무게 때문에 불편했어.')
        c.assertEqual(len(c.rows(ThingReport)),3)
        c.assertTrue(any(f['facet']=='purchase' and f['value']=='bought' for r in c.rows(ThingReport) for f in r.payload['facts']))
        v=question(c,'새 노트북 사용 경험과 불편 이유를 고려해 추천해줘.')
        c.assertIn('새 노트북',v['reply']);c.assertIn('무게',v['reply']);c.assertNotIn('발열',v['reply'])
        c.assertNotIn('본인 소유라는 현재 보고',v['reply'])
    previous.update(OQ01=original,OQ02=repaired,OQ03=separate,OQ04=wish,OQ05=correction,OQ06=withdrawal,
        OQ07=invalid,OQ08=restricted,OQ09=lost,OQ10=ordinary,OQ11=tamper,OQ12=race,OQ13=heat_followup,OQ14=purpose,OQ15=purchased_target)
    return previous


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
