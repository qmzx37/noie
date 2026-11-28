"""D-3 bounded collaboration, actual RAM/ASGI and synthetic model callbacks."""
import sys
from pathlib import Path


def cases(previous, env):
    from object_question_tests import cases as object_cases
    previous = object_cases(previous, env)
    from unittest.mock import patch
    import agent.record_body_state_executor as body_executor
    from models import BodyStateEvent
    from agent.lv4.context_bridge import Lv4ContextBridge
    from d2_cross_identity_tests import extend as cross_cases
    cross = cross_cases({}, env)
    from sqlalchemy import event
    from collections import Counter
    import json, hashlib
    from uuid import UUID
    from auth_context import AuthPrincipal

    def unrelated_state(c):
        original = c.identity

        def identity(*args, **kwargs):
            result = original(*args, **kwargs)
            mid = c.message('지금 몸이 피곤하고 졸려.')
            plans = c.request('/agent/tool-plan', dict(actions=[dict(
                type='body_state', intent='record_body_state', mode='record',
                reason='Explicit current body report', confidence=.95,
                requires_confirmation=False, execution_order=1,
                arguments=dict(fatigue=.85, sleepiness=.8, confidence=.95))]))['plans']
            action = c.request('/agent/actions/plan', dict(user_id=str(c.uid),
                conversation_id=str(c.cid), message_id=str(mid), plans=plans), 201)[0]
            with patch.object(body_executor, 'SessionLocal', c.factory):
                c.execute(action)
            c.assertEqual(len(c.rows(BodyStateEvent)), 1)
            return result

        build = Lv4ContextBridge.build
        def observe(bridge, **kwargs):
            result = build(bridge, **kwargs)
            c.observations.append(dict(context_diagnostics=result.model_dump(mode='json')))
            return result
        with patch.object(c, 'identity', side_effect=identity), patch.object(Lv4ContextBridge, 'build', observe):
            previous['OQ01'](c)
        c.assertEqual(len(c.rows(BodyStateEvent)), 1)

    def selection(c):
        from datetime import datetime, timezone
        from agent.lv4.context_bridge import ContextProviders
        calls = []
        def provider(name):
            def read(*args):
                calls.append(name)
                return []
            return read
        bridge = Lv4ContextBridge(ContextProviders(**{n: provider(n) for n in ContextProviders.__dataclass_fields__}))
        for text, required, excluded in (
            ('도구 사용 경험과 불편 이유를 고려해 추천해줘.', {'object','memory'}, {'body','emotion','cognitive','schedule','place'}),
            ('피곤한데 오늘 공부할까 쉴까? 일정도 고려해줘.', {'body','emotion','cognitive','schedule','memory'}, {'place'}),
            ('독서할 장소를 추천해줘.', {'body','emotion','cognitive','schedule','place','memory'}, set()),
            ('내 일정에 맞춰 추천해줘.', {'schedule','memory'}, {'body','emotion','cognitive','place'}),
            ('안녕.', set(), {'body','emotion','cognitive','schedule','place','memory','object'}),
        ):
            calls.clear()
            result = bridge.build(user_id=c.uid, current_utterance=text, reference_time=datetime.now(timezone.utc))
            c.observations.append(dict(selection=text, called=list(calls), diagnostics=[d.model_dump() for d in result.diagnostics]))
            c.assertTrue(required <= set(calls), (text,calls))
            c.assertFalse(excluded & set(calls), (text,calls))

    def scope_safety(c):
        from agent.place_read_scope import read_scope
        from agent.thing_management_service import validated_thing_target
        from models import Message
        from fastapi import HTTPException
        from agent.object_identity_service import ObjectIdentityError
        original, ids, _ = c.identity('검증용 도구')
        ident=UUID(ids['identity_id'])
        with c.factory() as db:
            queries=[]
            def trace(*args):queries.append(1)
            event.listen(c.engine,'before_cursor_execute',trace)
            try:
                with read_scope(db):
                    first=validated_thing_target(db,c.uid,ident)
                    count=len(queries)
                    c.assertEqual(validated_thing_target(db,c.uid,ident),first)
                    c.assertEqual(len(queries),count)
                    with c.assertRaises(ObjectIdentityError):validated_thing_target(db,c.oid,ident)
                with read_scope(db):
                    validated_thing_target(db,c.uid,ident)
                    c.assertGreater(len(queries),count)
            finally:event.remove(c.engine,'before_cursor_execute',trace)
        with c.factory() as db:
            with c.assertRaisesRegex(ValueError,'transaction_changed'):
                with read_scope(db):
                    validated_thing_target(db,c.uid,ident)
                    db.commit()
                    validated_thing_target(db,c.uid,ident)
        with c.factory() as db:
            source=db.get(Message,UUID(original));source.content='기존 원문을 수정했어.'
            db.commit()
        with c.factory() as db:
            with read_scope(db), c.assertRaises((ObjectIdentityError,HTTPException)):
                validated_thing_target(db,c.uid,ident)
        c.observations.append(dict(scope='one clean read only',same_read_reused=True,
            new_read_reverified=True,owner_rejected=True,commit_rejected=True,source_change_rejected=True))

    def partial_provider(c):
        from datetime import datetime, timezone
        from agent.lv4.context_bridge import ContextProviders
        def failure(*args):raise RuntimeError('synthetic provider failure')
        def empty(*args):return []
        result=Lv4ContextBridge(ContextProviders(memory=empty,body=failure,schedule=empty,object=empty)).build(
            user_id=c.uid,current_utterance='피곤한데 공부할까 쉴까?',reference_time=datetime.now(timezone.utc))
        c.assertEqual(result.bridge_status,'PARTIAL')
        statuses={d.source:d.status for d in result.diagnostics}
        c.assertEqual(statuses['body'],'failed');c.assertEqual(statuses['schedule'],'empty')
        c.assertIsNone(result.context.state_context.body)
        c.observations.append(dict(partial_context=result.model_dump(mode='json'),
            scope='Provider read failure isolation, not independent write transaction success'))

    def reviewed_question(c, reject=False):
        import lv4_production_service as production
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.schemas import OpinionRisk
        from models import AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent
        from models.thing_report import ThingReport,ThingReportRevision
        project=production.project_lv4_decision
        def observe(result,*args,**kwargs):
            c.observations.append(dict(actual_product_pipeline=result.model_dump(mode='json'),
                evidence_complete=getattr(result,'_evidence_inputs_complete',None)))
            return project(result,*args,**kwargs)
        if not reject:
            with patch.object(production,'project_lv4_decision',side_effect=observe):previous['OQ01'](c)
            result=next(x['actual_product_pipeline'] for x in c.observations if 'actual_product_pipeline' in x)
            c.assertEqual(result['pipeline_status'],'COMPLETED')
            c.assertEqual(result['critic_opinion']['result_status'],'NEEDS_INPUT')
            c.assertEqual(result['arbitrator_opinion']['conclusion'],result['recommendation_opinion']['conclusion'])
            return
        class ObservedRejection(Exception):pass
        request=c.request;critic=CriticSpecialist._run
        models=(AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent,ThingReport,ThingReportRevision)
        def concern(agent,context):
            result=critic(agent,context)
            return result.model_copy(update={'risks':[*result.risks,OpinionRisk(
                code='unsupported_state_inference',summary='Synthetic critical review concern')]})
        def send(path,body,expected=200):
            if path!='/chat' or body['text']!='도구 사용 경험과 불편 이유를 고려해 추천해줘.':return request(path,body,expected)
            before=[len(c.rows(m)) for m in models]
            response=c.call('POST',path,body)
            c.assertEqual(response.status_code,403,response.text)
            c.assertEqual(before,[len(c.rows(m)) for m in models])
            c.observations.append(dict(review_rejection=response.json(),http=response.status_code,
                domain_writes=0,scope='Critical review fault injection; no claim of model semantic accuracy'))
            raise ObservedRejection
        # OQ01 supplies unchanged setup/model input. Only this D-3 rejection check
        # replaces its successful-response assertion; OQ01 itself is not counted here.
        with patch.object(c,'request',side_effect=send),patch.object(CriticSpecialist,'_run',concern),patch.object(production,'project_lv4_decision',side_effect=observe):
            with c.assertRaises(ObservedRejection):previous['OQ01'](c)

    def model_cost(c):
        from types import SimpleNamespace
        import agent.lv4.recommendation_adapter as adapter
        original=adapter.budgeted_client
        captured=[]
        request=c.request;queries=0
        def trace_request(path,body,expected=200):
            nonlocal queries
            if path=='/chat' and body['text']=='도구 사용 경험과 불편 이유를 고려해 추천해줘.':
                queries+=1
                return measured(c,lambda:request(path,body,expected),
                    'object-clarification' if queries==1 else 'object-clarification-replay')
            return request(path,body,expected)
        def instrument(client):
            bounded=original(client)
            def create(**kwargs):
                inputs=json.dumps(kwargs['input'],ensure_ascii=False)
                schema=json.dumps(kwargs['text']['format']['schema'],ensure_ascii=False,sort_keys=True)
                captured.append(dict(input_chars=len(inputs),input_utf8_bytes=len(inputs.encode()),
                    schema_chars=len(schema),schema_sha256=hashlib.sha256(schema.encode()).hexdigest()))
                return bounded.responses.create(**kwargs)
            return SimpleNamespace(responses=SimpleNamespace(create=create))
        with patch.object(adapter,'budgeted_client',side_effect=instrument),patch.object(c,'request',side_effect=trace_request):unrelated_state(c)
        c.assertEqual(len(captured),1)
        c.observations.append(dict(synthetic_recommendation_calls=len(captured),model_cost=captured,
            actual_model='NOT_RUN',scope='characters/bytes, not tokenizer or real model latency'))

    def direct_regressions(c):
        import unittest
        from run_context_bridge_tests import BridgeTests
        from run_critic_specialist_tests import CriticTests
        from run_arbitrator_specialist_tests import ArbitratorTests
        selected=[
            (BridgeTests,'test_place_question_receives_fresh_state_evidence'),
            (BridgeTests,'test_current_decision_no_provider_calls'),
            (BridgeTests,'test_foreign_owner_failed'),
            (BridgeTests,'test_future_and_stale_state'),
            (BridgeTests,'test_failure_vs_empty'),
            (BridgeTests,'test_schedule_time_filter_precedes_limit'),
            (CriticTests,'test_rest_decision_violation'),
            (CriticTests,'test_unknown_energy_cannot_infer_fatigue'),
            (ArbitratorTests,'test_current_decision'),
            (ArbitratorTests,'test_min_confidence')]
        for cls,name in selected:
            result=unittest.TestResult();cls(name).run(result)
            c.observations.append(dict(unit=cls.__name__+'.'+name,status='PASS' if result.wasSuccessful() else 'FAIL',
                failures=[text for _,text in result.errors+result.failures],scope='typed unit regression, not RAM ASGI scenario'))
            c.assertTrue(result.wasSuccessful(),result.errors+result.failures)

    def independent_records(c):
        import os
        from contextlib import ExitStack
        from uuid import uuid4
        import main, database, chat_agent_integration_service as integration
        import agent.record_place_event_executor as place_executor
        from agent.schemas import OrchestratorResult
        from agent.executor_registry import get_executor, register_executor
        from models import PlaceEvent, AgentAction, Recommendation, DailyLifeEvent, GoalProgressEvent
        text='지금 도서관에 있어. 몸이 피곤해.'
        routing=OrchestratorResult.model_validate(dict(needs_action=True,actions=[
            dict(type='body_state',intent='record_body_state',mode='record',reason='Direct body clause',confidence=.95,
                requires_confirmation=False,execution_order=1,arguments=dict(fatigue=.85,confidence=.95)),
            dict(type='place',intent='record_place_event',mode='record',reason='Direct place clause',confidence=.95,
                requires_confirmation=False,execution_order=2,arguments=dict(place_name='도서관',kind='context',preference=None,occurred_at=None))]))
        analysis=dict(input=text,user_view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={a:'Low' for a in 'FADJCGTR'},state_summary='Synthetic state'),
            admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={a:.1 for a in 'FADJCGTR'}),source='rule_based')
        body=dict(text=text,conversation_id=str(c.cid),request_id=str(uuid4()))
        original=get_executor('record_body_state')
        def fail(context):raise RuntimeError('synthetic_body_failure')
        register_executor('record_body_state',fail)
        try:
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='false',NOIE_LV4_SHADOW_ENABLED='0'))
                stack.enter_context(patch.object(database,'SessionLocal',c.factory))
                stack.enter_context(patch.object(place_executor,'SessionLocal',c.factory))
                stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
                stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='말씀하신 현재 장소 보고를 확인했어요.'))
                for module in (main,integration):stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',return_value=[]))
                stack.enter_context(patch.object(integration,'orchestrate_with_openai',return_value=routing))
                stack.enter_context(patch.object(main,'prepare_chat_recommendation',integration.prepare_chat_recommendation))
                stack.enter_context(patch.object(main,'run_chat_agent_integration',integration.run_chat_agent_integration))
                stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
                stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
                answer=c.request('/chat',body)
                c.assertEqual(len(c.rows(PlaceEvent)),1)
                c.assertEqual(c.rows(PlaceEvent)[0].place_name,'도서관')
                c.assertEqual(c.rows(BodyStateEvent),[])
                states={r.tool_name:r.status for r in c.rows(AgentAction)}
                c.assertEqual(states,dict(record_body_state='failed',record_place_event='completed'))
                old=c.fingerprint();c.assertEqual(c.request('/chat',body),answer);c.assertEqual(c.fingerprint(),old)
                for model in (Recommendation,DailyLifeEvent,GoalProgressEvent):c.assertEqual(c.rows(model),[])
                c.observations.append(dict(compound=text,action_states=states,place_count=1,body_count=0,
                    replay_unchanged=True,scope='actual /chat background Gateway/Executor, synthetic routing and first-domain execution fault'))
        finally:register_executor('record_body_state',original)

    def snapshot_profile(c):
        from datetime import datetime, timezone
        from models.thing_transition_application import ThingTransitionApplication as Application
        from models.thing_identity_transition import ThingIdentityTransition as Plan
        root = env['out'].parent
        request = c.request
        saved = False
        def observe(path, body, expected=200):
            nonlocal saved
            if (not saved and path == '/chat' and body['text']=='이 사물 변경을 승인할게'
                    and c.rows(Plan) and not c.rows(Application)):
                saved = True
                raw = c.engine.raw_connection()
                try:data = raw.driver_connection.serialize()
                finally:raw.close()
                (root/'object-apply.sqlite').write_bytes(data)
                (root/'object-apply.json').write_text(json.dumps(dict(owner=str(c.uid),other=str(c.oid),
                    conversation=str(c.cid),body=body,clock=datetime.now(timezone.utc).isoformat(),
                    fingerprint=c.fingerprint(),sha256=hashlib.sha256(data).hexdigest()),ensure_ascii=False,indent=2),'utf8')
                return measured(c, lambda: request(path,body,expected), 'original-natural-apply')
            return request(path,body,expected)
        with patch.object(c,'request',side_effect=observe):cross['X07'](c)
        c.assertTrue(saved)

    def measured(c, execute, label):
        sqls, leaves = Counter(), Counter()
        def trace(conn,cursor,statement,*args):
            sqls[statement] += 1
            frame=sys._getframe(1)
            while frame:
                if '/backend/' in frame.f_code.co_filename.replace('\\','/') and '/evals/' not in frame.f_code.co_filename.replace('\\','/'):
                    leaves[Path(frame.f_code.co_filename).name+':'+frame.f_code.co_name] += 1
                    break
                frame=frame.f_back
        event.listen(c.engine,'before_cursor_execute',trace)
        try:return execute()
        finally:
            event.remove(c.engine,'before_cursor_execute',trace)
            c.observations.append(dict(profile=label,SQL=sum(sqls.values()),
                queries=[dict(sql=q,count=n) for q,n in sqls.most_common()],leaves=dict(leaves)))

    def replay_profile(c):
        from datetime import datetime
        import agent.object_dialogue as dialogue
        root=env['out'].parent
        data=(root/'object-apply.sqlite').read_bytes()
        metadata=json.loads((root/'object-apply.json').read_text('utf8'))
        c.assertEqual(hashlib.sha256(data).hexdigest(),metadata['sha256'])
        raw=c.engine.raw_connection()
        try:raw.driver_connection.deserialize(data)
        finally:raw.close()
        c.uid,c.oid,c.cid=map(UUID,(metadata['owner'],metadata['other'],metadata['conversation']))
        c.principal=AuthPrincipal(c.uid)
        c.assertEqual(c.fingerprint(),metadata['fingerprint'])
        frozen=datetime.fromisoformat(metadata['clock'])
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return frozen.astimezone(tz) if tz else frozen.replace(tzinfo=None)
        with patch.object(dialogue,'datetime',Clock):
            value=measured(c,lambda:c.request('/chat',metadata['body']), 'same-snapshot-natural-apply')
            c.assertIn('적용했어요',value['reply'])
            after=c.fingerprint()
            c.assertEqual(c.request('/chat',metadata['body']),value)
            c.assertEqual(after,c.fingerprint())
        from models.thing_transition_application import ThingTransitionApplication as Application
        c.assertEqual(len(c.rows(Application)),1)
        c.observations.append(dict(exact_snapshot=metadata['sha256'],input_fingerprint=metadata['fingerprint'],request=metadata['body'],logical_clock=metadata['clock']))

    def growth_snapshots(c):
        from models import ObjectIdentity
        root=env['out'].parent
        for size in (1,3,6):
            while len(c.rows(ObjectIdentity))<size:c.identity('도구 '+str(len(c.rows(ObjectIdentity))+1))
            raw=c.engine.raw_connection()
            try:data=raw.driver_connection.serialize()
            finally:raw.close()
            (root/f'growth-{size}.sqlite').write_bytes(data)
            (root/f'growth-{size}.json').write_text(json.dumps(dict(owner=str(c.uid),other=str(c.oid),
                conversation=str(c.cid),identity=str(c.rows(ObjectIdentity)[0].id),
                sha256=hashlib.sha256(data).hexdigest(),fingerprint=c.fingerprint())), 'utf8')
        c.observations.append(dict(growth_snapshots=[1,3,6],purpose='same DB snapshots for paired reads'))

    def growth_read(c):
        root=env['out'].parent
        for size in (1,3,6):
            data=(root/f'growth-{size}.sqlite').read_bytes()
            metadata=json.loads((root/f'growth-{size}.json').read_text('utf8'))
            c.assertEqual(hashlib.sha256(data).hexdigest(),metadata['sha256'])
            raw=c.engine.raw_connection()
            try:raw.driver_connection.deserialize(data)
            finally:raw.close()
            c.uid,c.oid,c.cid=map(UUID,(metadata['owner'],metadata['other'],metadata['conversation']))
            c.principal=AuthPrincipal(c.uid)
            c.assertEqual(c.fingerprint(),metadata['fingerprint'])
            before=c.fingerprint()
            measured(c,lambda:c.request('/objects/things/read',dict(identity_id=metadata['identity'])),f'detail-{size}')
            c.assertEqual(c.fingerprint(),before)
            measured(c,lambda:c.request('/objects/things/search',dict(query='')),f'catalog-{size}')
            c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(size=size,snapshot_sha256=metadata['sha256'],input_fingerprint=metadata['fingerprint']))

    current = dict(DC01=unrelated_state, DC02=selection, DC03=scope_safety, DC04=partial_provider,
        DC05=reviewed_question, DC06=lambda c:reviewed_question(c,True), DC07=model_cost, DC08=direct_regressions,
        DC09=independent_records,
        DC90=snapshot_profile, DC91=replay_profile, DC92=growth_snapshots, DC93=growth_read)
    # Legacy regressions and snapshot generators require explicit case IDs.
    # A bare run must not silently re-execute the old acceptance suites.
    if env['requested']:
        return {**previous, **current}
    return {key: current[key] for key in [f'DC{i:02}' for i in range(1,10)]}


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
