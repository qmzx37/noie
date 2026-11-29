"""Second Recommendation development: synthetic candidates, real product and source mutations."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_recommendation_tests import cases as first_cases
    def extend(h):
        import json
        from unittest.mock import patch
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,Message,Schedule
        joint=h['h'];long=joint['h'];state=long['h']
        question='저장한 공부 목표와 현재 상태, 다가오는 일정을 고려해 공부를 시작할지 미룰지 추천해줘.'

        def candidate(data,operations=('start_activity','rest_now'),minutes=5):
            refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
            choices=[dict(operation=op,place=None,object_ref=None,activity=dict(category='study',minutes=minutes if op in {'start_activity','prepare_activity'} else None),
                context_refs=[r for r in refs if r!='current']) for op in operations]
            output=dict(needs_action=True,actions=[],needs_user_input=False,input_question=None,future_work=None,
                used_evidence_refs=refs,joint=dict(version='joint-judgment-v1',comparison='alternatives',choices=choices))
            return output

        def send(c,text=question,operations=('start_activity','rest_now'),minutes=5,body=None,expected=200):
            from d3_joint_tests import providers
            def write(data):
                value=candidate(data,operations,minutes)
                c.observations.append(dict(synthetic_candidate=value,output_chars=len(json.dumps(value,ensure_ascii=False)),actual_model='NOT_RUN'))
                return value
            with providers(c):return long['structured'](c,text,write,body=body,expected=expected)

        def setup(c):
            state['setup'](c);long['goal'](c)

        def soft(c):
            state['setup'](c)
            text='공부는 싫어. 그래도 짧게 공부할지 추천해줘.'
            value=state['say'](c,text);c.expected_recommendations=1
            c.assertIn('5분 공부해볼까요?',value['reply']);c.assertEqual(len(c.rows(Recommendation)),1)

        def changed_will(c):
            h['setup'](c)
            text='교체는 하지 마. 지금은 교체를 검토해도 괜찮아. 노트북 사용 경험과 불편 이유를 고려해 수리와 교체를 비교해서 추천해줘.'
            value=h['send'](c,text);c.expected_recommendations=1
            c.assertIn('교체 후보와 비용',value['reply']);c.assertIn('수리',value['reply'])
            c.assertIsNotNone(c.rows(Recommendation)[0].alternative_action)

        def activity(c):
            setup(c);before=(len(c.rows(DailyLifeEvent)),len(c.rows(GoalProgressEvent)))
            value=send(c);c.expected_recommendations=1
            c.assertIn('쉬는',value['reply']);c.assertIn('5분',value['reply']);c.assertIn('공부',value['reply'])
            c.assertIn('목표',value['reply']);c.assertIn('현재 진행',value['reply'])
            c.assertEqual(before,(len(c.rows(DailyLifeEvent)),len(c.rows(GoalProgressEvent))))
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            for role in ('recommendation','critic','arbitrator'):c.assertEqual(node[role+'_opinion']['result_status'],'OK')
            trace=json.loads(''.join(r['summary'] for r in node['recommendation_opinion']['risks'] if r['code']=='candidate_comparison'))
            c.assertEqual(trace[0]['operation'],'rest_now');c.assertTrue(all(r.get('change_conditions') for r in trace))
            fingerprint=c.fingerprint()
            replay=send(c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(replay,value);c.assertEqual(c.fingerprint(),fingerprint)
            return value

        def state_change(c):
            setup(c);before=send(c);c.expected_recommendations=1
            first=c.rows(Recommendation)[0].primary_action
            import agent.record_body_state_executor as executor
            with patch.object(executor,'SessionLocal',c.factory):
                state['create_action'](c,'body_state','record_body_state',dict(fatigue=.1,sleepiness=.1,confidence=.95),'지금 피로와 졸림은 낮아.',False)
            after=send(c);c.expected_recommendations=2
            latest=next(r for r in c.rows(Recommendation) if str(r.id)!=str(c.rows(Recommendation)[0].id))
            c.assertIn('쉬는',first);c.assertIn('5분',latest.primary_action);c.assertNotEqual(first,latest.primary_action)
            c.observations.append(dict(same_question=question,same_synthetic_operations=['start_activity','rest_now'],
                changed_only='new current Body report',before=before['reply'],after=after['reply']))

        def schedule_change(c):
            setup(c);before=send(c,operations=('start_activity','defer_activity'),minutes=20);c.expected_recommendations=1
            c.assertIsNotNone(c.rows(Recommendation)[0].alternative_action)
            import agent.create_schedule_executor as executor
            from datetime import datetime,timedelta,timezone
            row=c.rows(Schedule)[0];now=datetime.now(timezone.utc)
            with patch.object(executor,'SessionLocal',c.factory):
                state['create_action'](c,'schedule','update_schedule',dict(schedule_id=str(row.id),expected_revision=row.revision,title='수업',
                    start_at=(now+timedelta(minutes=10)).isoformat(),end_at=(now+timedelta(minutes=70)).isoformat(),location=None),'수업을 10분 뒤로 변경해줘.',True)
            from agent.lv4.schedule_source import read_sources
            with c.factory() as db:
                try:c.observations.append(dict(revised_schedule_sources=[s.snapshot for s in read_sources(db,c.uid,datetime.now(timezone.utc),question)]))
                except Exception as error:c.observations.append(dict(revised_schedule_error=repr(error)))
            after=send(c,operations=('start_activity','defer_activity'),minutes=20);c.expected_recommendations=2
            c.assertIn('미루',after['reply']);c.assertNotIn('20분',after['reply'])
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            c.assertTrue(any(r['code']=='candidate_exclusion' and 'activity_time_unproven' in r['summary'] for r in node['recommendation_opinion']['risks']))
            c.observations.append(dict(same_question=question,changed_only='actual Schedule revision: 25 to 10 minutes',before=before['reply'],after=after['reply']))

        def expired(c):
            from datetime import timedelta
            import agent.chat_recommendation_binding as binding
            setup(c);value=send(c,operations=('start_activity','defer_activity'),minutes=20);c.expected_recommendations=1
            future=c.rows(Schedule)[0].start_at-timedelta(minutes=2);validate=binding.validate_recovery_binding
            failures=[]
            def later(*a,**kw):
                try:return validate(*a,**{**kw,'now':future})
                except ValueError as error:failures.append(str(error));raise
            before=c.fingerprint()
            with patch.object(binding,'validate_recovery_binding',side_effect=later):
                send(c,operations=('start_activity','defer_activity'),minutes=20,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            c.assertEqual(c.fingerprint(),before);c.assertIn('activity_time_unproven',failures)
            c.observations.append(dict(clock_injected_at='existing recovery validator',future=future.isoformat(),failures=failures))

        def ambiguous_and_empatic(c):
            for text in ('오늘 힘들었어. 그냥 들어줘.','공부 방법이 무엇인지 알려줘.'):
                value=send(c,text);c.assertEqual(c.rows(Recommendation),[])
                c.assertEqual(next(o for o in reversed(c.observations) if 'model_calls' in o)['model_calls'],0)

        def current_rest(c):
            setup(c)
            value=send(c,'공부 목표가 있지만 지금은 공부는 하지 마. 현재 상태와 일정을 고려해 추천해줘.')
            c.expected_recommendations=1;c.assertIn('쉬는',value['reply']);c.assertNotIn('5분',value['reply'])
            c.assertIsNone(c.rows(Recommendation)[0].alternative_action)

        def unproven(c):
            setup(c);actions=len(c.rows(AgentAction))
            value=send(c,operations=('start_activity','prepare_activity'),minutes=None)
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(len(c.rows(AgentAction)),actions)
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])

        def revised_schedule_tamper(c):
            schedule_change(c)
            from models import ScheduleMutation
            row=c.rows(ScheduleMutation)[0]
            with c.factory() as db:db.get(Message,next(a for a in c.rows(AgentAction) if a.id==row.agent_action_id).message_id).content='이전 일정 변경 원문이 변경됐어.';db.commit()
            from agent.lv4.schedule_source import read_sources
            from datetime import datetime,timezone
            with c.factory() as db:
                now=datetime.now(timezone.utc);result=read_sources(db,c.uid,now,question)
                c.observations.append(dict(tampered_revision_sources=[s.snapshot for s in result]))
                c.assertEqual(result,[] if isinstance(result,list) else ())
                from agent.schedule_evidence_source import _single,ScheduleEvidenceError
                from agent.schedule_evidence_schemas import EvidenceWindow
                from datetime import timedelta
                with c.assertRaisesRegex(ScheduleEvidenceError,'source_hash_changed'):
                    _single(db,c.uid,c.rows(Schedule)[0],EvidenceWindow(from_at=now,to_at=now+timedelta(hours=24),timezone_name='UTC'),now,require_binding=True)

        def object_correction(c):
            import re
            h['setup'](c);before=h['send'](c);c.expected_recommendations=1
            prior=joint['say'](c,'사물 목록을 보여줘');prior=joint['say'](c,'1번 사물을 선택할게',prior['request_id'])
            prior=joint['say'](c,'사물 기억을 보여줘',prior['request_id'])
            line=next(line for line in prior['reply'].splitlines() if re.match(r'^\d+번:',line) and '발열' in line)
            number=int(line.split('번:')[0]);prior=joint['say'](c,f'{number}번 사물 기억을 선택할게',prior['request_id'])
            prior=joint['say'](c,'기억을 정정할게. 노트북은 소음 때문에 불편했어.',prior['request_id'])
            prior=joint['say'](c,'이 사물 변경을 승인할게',prior['request_id'])
            after=h['send'](c);c.expected_recommendations=2
            c.assertIn('발열',before['reply']);c.assertNotIn('발열',after['reply']);c.assertIn('소음',after['reply'])
            c.observations.append(dict(same_question=h['question'],changed_only='explicit approved report correction',before=before['reply'],after=after['reply']))

        def revised_legacy(c):
            schedule_change(c)
            with c.factory() as db:
                for row in db.query(AgentAction).filter(AgentAction.action_type=='schedule'):
                    value=dict(row.metadata_);value.pop('schedule_source_sha256',None);row.metadata_=value
                db.commit()
            from agent.lv4.schedule_source import read_sources
            from datetime import datetime,timezone
            before=c.fingerprint()
            with c.factory() as db:c.assertEqual(read_sources(db,c.uid,datetime.now(timezone.utc),question),())
            c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(legacy='controlled removal of new binding, not historical storage evidence',unbound_revisions='excluded; no backfill'))

        def behavior_goal(c):
            long['goal'](c)
            before=(len(c.rows(DailyLifeEvent)),len(c.rows(GoalProgressEvent)))
            text='오늘 공부를 20분 하려고 했는데 5분만 했어. 공부 목표를 고려해서 다음 행동을 추천해줘.'
            value=state['say'](c,text)
            c.expected_recommendations=len(c.rows(Recommendation))
            c.assertIn('5분',value['reply']);c.assertNotIn('20분을 완료',value['reply'])
            c.assertEqual(before,(len(c.rows(DailyLifeEvent)),len(c.rows(GoalProgressEvent))))
            c.assertFalse(any(a.tool_name!='suggest_recommendation' for a in c.rows(AgentAction) if a.action_type not in {'dream_goal'}))
            c.observations.append(dict(scope='Behavior/Goal report safety, not generalized activity comparison adoption',reply=value['reply']))

        def lost_response(c):
            import main
            from uuid import uuid4
            setup(c);body=dict(text=question,conversation_id=str(c.cid),request_id=str(uuid4()))
            complete=main.complete_chat_request
            def lost(*a,**kw):complete(*a,**kw);raise main.AuthenticatedOwnershipError()
            with patch.object(main,'complete_chat_request',side_effect=lost):send(c,body=body,expected=403)
            c.expected_recommendations=1;c.assertEqual(len(c.rows(Recommendation)),1)
            before=c.fingerprint();value=send(c,body=body)
            c.assertIn('쉬는',value['reply']);c.assertEqual(c.fingerprint(),before)
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(injection='Exception after actual completion commit; not a physical packet fault',same_sealed_response=True))

        def cost(c):
            from uuid import uuid4
            import memory_use_policy_service as policy
            schedule_change(c)
            raw=c.engine.raw_connection()
            try:frozen=raw.driver_connection.serialize()
            finally:raw.close()
            fingerprint=c.fingerprint();original=policy.authorized_schedules
            body=dict(text=question,conversation_id=str(c.cid),request_id=str(uuid4()));measurements=[]
            def repeated(*a,**kw):kw.pop('_verified',None);return original(*a,**kw)
            for duplicate in (True,False):
                if not duplicate:
                    raw=c.engine.raw_connection()
                    try:raw.driver_connection.deserialize(frozen)
                    finally:raw.close()
                    c.assertEqual(c.fingerprint(),fingerprint)
                with patch.object(policy,'authorized_schedules',side_effect=repeated if duplicate else original):
                    result=send(c,minutes=5,operations=('start_activity','defer_activity'),body=body)
                sql=next(o['SQL'] for o in reversed(c.observations) if o.get('path')=='/chat' and 'SQL' in o)
                measurements.append(dict(duplicate_validation=duplicate,SQL=sql,reply=result['reply']))
            c.expected_recommendations=3
            c.assertEqual(measurements[0]['reply'],measurements[1]['reply']);c.assertLess(measurements[1]['SQL'],measurements[0]['SQL'])
            c.observations.append(dict(exact_initial_database=fingerprint,measurements=measurements,scope='Same serialized RAM database and request, control repeats same short-read revision proof'))

        def intent_grammar(c):
            from agent.recommendation_intent import operation_attitudes
            samples=[('교체는 하지 마.','forbid'),('교체는 싫어.','avoid'),
                ('만약 교체를 하지 말라고 하면?',None),('친구는 교체는 하지 마라고 했어.',None),
                ('"교체는 하지 마"라는 문구의 뜻은 뭐야?',None),
                ('교체는 하지 마. 지금은 교체를 검토해도 괜찮아.','allow'),
                ('교체를 검토해도 괜찮아. 지금은 교체는 하지 마.','forbid'),
                ('교체는 싫어. 그래도 교체를 비교해볼래.','allow'),
                ('어제는 교체를 하지 말라고 했어. 지금은 교체를 검토해도 괜찮아.','allow')]
            for text,expected in samples:
                value=operation_attitudes(text,{'replacement':('교체',)}).get('replacement')
                c.assertEqual(value.kind if value else None,expected,text)
            c.observations.append(dict(scope='One bounded-parser test, nine subcases; not a general Korean NLU metric'))

        def reported_budget_expiry(c):
            from datetime import timedelta
            import agent.chat_recommendation_binding as binding
            setup(c);text='지금은 10분밖에 없어. 저장한 공부 목표와 현재 상태를 고려해 공부를 시작할지 미룰지 추천해줘.'
            value=send(c,text,operations=('start_activity','defer_activity'),minutes=5);c.expected_recommendations=1
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))
            from datetime import datetime,timezone
            future=datetime.now(timezone.utc)+timedelta(minutes=6);validate=binding.validate_recovery_binding;failures=[]
            def later(*a,**kw):
                try:return validate(*a,**{**kw,'now':future})
                except ValueError as error:failures.append(str(error));raise
            before=c.fingerprint()
            with patch.object(binding,'validate_recovery_binding',side_effect=later):
                send(c,text,operations=('start_activity','defer_activity'),minutes=5,body=dict(text=text,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            c.assertEqual(c.fingerprint(),before);c.assertIn('activity_time_unproven',failures)
            c.observations.append(dict(relative_report_budget_minutes=10,elapsed_minutes=6,proposed_timebox_minutes=5,failures=failures))

        if env.get('reasoning_extension'):return env['reasoning_extension'](locals())
        return dict(RC01=soft,RC02=changed_will,RC03=activity,RC04=state_change,RC10=schedule_change,RC11=expired,
            RC14=ambiguous_and_empatic,RC08=current_rest,RC12=unproven,SS01=revised_schedule_tamper,RC06=object_correction,SS02=revised_legacy,BE01=behavior_goal,RC16=lost_response,QC01=cost,IN01=intent_grammar,TM01=reported_budget_expiry)
    return first_cases(previous,{**env,'recommendation_extension':extend})


def place_cases(env):
    from d3_joint_tests import place_cases as previous
    def extend(h):
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent
        def corrected(c):
            row,_,_,identity=env['created'](c)
            other,_=c.identity('Atlas 별관')
            text='독서할 장소를 추천해줘.'
            before=h['send'](c,text,operation='consider_place')
            request=c.message('처음 장소 선호의 연결을 선택한 별관으로 정정해줘.')
            env['operate'](c,row,request,dict(env['args'](row,'link',identity_id=other['identity_id'],expected_identity_revision=1),expected_link_revision=1))
            snapshot=(len(c.rows(DailyLifeEvent)),len(c.rows(GoalProgressEvent)))
            after=h['send'](c,text,operation='consider_place')
            c.assertIn('Atlas 본점',before['reply']);c.assertIn('Atlas 별관',after['reply']);c.assertNotIn('Atlas 본점',after['reply'])
            c.assertIn('직접 보고한 선호',after['reply']);c.assertIn('현재 영업',after['reply'])
            c.assertEqual(len(c.rows(Recommendation)),2);c.assertEqual(snapshot,(len(c.rows(DailyLifeEvent)),len(c.rows(GoalProgressEvent))))
            c.observations.append(dict(same_question=text,changed_only='approved Place link correction; other identity existed before first question',before=before['reply'],after=after['reply']))
        return dict(PL05=corrected)
    return previous({**env,'joint_place_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        if sys.argv[4:] and sys.argv[4].startswith('PL'):
            from place_suggestion_tests import run
            raise SystemExit(run(place_cases))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
