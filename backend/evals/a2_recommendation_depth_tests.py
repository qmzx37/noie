"""Bounded prerequisites and missing information: actual ASGI, synthetic generation only."""
import sys
from pathlib import Path

LEGACY_REVISION='3bd48617daae0519b20d8c37503886811ec96bd3'
LEGACY_PATH=LEGACY_REVISION+':backend/agent/joint_judgment.py'
LEGACY_SOURCE=None


def cases(previous,env):
    from a2_recommendation_reasoning_tests import cases as previous_cases
    def extend(h):
        import json
        from models import Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent
        question=h['question']
        def missing_time(c):
            h['setup'](c);before=len(c.rows(AgentAction))
            value=h['send'](c,operations=('start_activity','prepare_activity'),minutes=None)
            c.assertIn('시간 범위',value['reply']);c.assertNotIn('근거와 형식을 확인하지 못해',value['reply'])
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(len(c.rows(AgentAction)),before)
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            return value
        def detailed(c):
            h['setup'](c);value=h['send'](c);c.expected_recommendations=1
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            rows=json.loads(''.join(r['summary'] for r in node['recommendation_opinion']['risks'] if r['code']=='candidate_comparison'))
            c.assertEqual(len(rows),2)
            for row in rows:
                premises={p['kind']:p for p in row['preconditions']}
                c.assertEqual(premises['capacity']['status'],'unknown')
                c.assertTrue({'goal_0','body_source','schedule_0'}<=set(row['evidence_refs']))
                c.assertEqual(premises['time_window']['status'],'reported')
                c.assertGreater(premises['time_window']['value'],0)
                c.assertEqual(premises['time_window']['unit'],'seconds')
                c.assertEqual(premises['duration']['unit'],'seconds')
                c.assertIn('schedule_0',premises['time_window']['refs'])
                c.assertEqual(row['execution_authority'],'none')
            c.assertIn('무리가 없다면',value['reply'])
            fingerprint=c.fingerprint()
            c.assertEqual(h['send'](c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id'])),value)
            c.assertEqual(c.fingerprint(),fingerprint)
            return value
        def unknown_window(c):
            h['long']['goal'](c)
            text='저장한 공부 목표를 참고해 공부를 시작할지 미룰지 추천해줘.'
            value=h['send'](c,text,operations=('start_activity','defer_activity'),minutes=None);c.expected_recommendations=1
            c.assertNotIn('그 시간을',value['reply']);c.assertIn('시간과 부담을 확인',value['reply'])
            c.assertIn('확인하지',value['reply']);c.assertEqual(len(c.rows(Recommendation)),1)
        def independent(c):
            h['setup'](c)
            value=h['send'](c,operations=('start_activity','rest_now'),minutes=None);c.expected_recommendations=1
            c.assertIn('쉬는',value['reply']);c.assertNotIn('시간 범위',value['reply'])
            c.assertIsNone(c.rows(Recommendation)[0].alternative_action)
        def stale_question(c):
            from models import BodyStateEvent,Message
            value=missing_time(c);row=c.rows(BodyStateEvent)[0]
            with c.factory() as db:db.get(Message,row.message_id).content='원래 상태 보고를 정정했어.';db.commit()
            before=c.fingerprint()
            h['send'](c,operations=('start_activity','prepare_activity'),minutes=None,
                body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.status_code,200);c.assertEqual(display.json()['state'],'restricted')
            c.assertEqual(c.fingerprint(),before)
        def relationship_state(c):
            from unittest.mock import patch
            from memory_schemas import SelectedMemory
            from models import Memory,MemoryEvidence
            from memory_use_policy_service import bind_provenance
            import agent.record_relationship_event_executor as rel
            import agent.record_body_state_executor as body
            state=h['state'];report='지난주 그 친구와 다퉜어.'
            with patch.object(rel,'SessionLocal',c.factory):
                mid=state['create_action'](c,'relationship','record_relationship_event',dict(records=[dict(person_label='그 친구',
                    identity_kind='temporary',record_kind='observation',relationship_type=None,meaning_relation_type=None,
                    relationship_statement=report,temporal_scope='past',confidence=.95)]),report,False)
            with c.factory() as db:
                memory=Memory(user_id=c.uid,kind='fact',content=report,metadata_={});db.add(memory);db.flush()
                db.add(MemoryEvidence(memory_id=memory.id,message_id=mid));db.flush();bind_provenance(db,memory);db.commit()
                selected=SelectedMemory(memory_id=memory.id,content=report,relevance=.95,confidence=.95,
                    reason='Related attributed history, not present relationship state',evidence_message_ids=frozenset({mid}))
            text='그 친구에게 연락할지, 쉬는 것도 고려해 추천해줘.'
            def writer(data):
                refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
                target=next(r for r in refs if r.startswith('relationship_'))
                return dict(profile='relationship-semantic-v1',status='recommend',rationale=None,confidence=.95,clarification=None,
                    used_evidence_refs=refs,choices=[dict(candidate_id=ident,kind=kind,target_ref=target,channel='message',brief=True,
                        low_burden=True,first=False,defer_now=False,review_condition='none') for ident,kind in [('primary','greeting'),('alternative','draft')]])
            outputs=[]
            for fatigue in (.85,.1):
                with patch.object(body,'SessionLocal',c.factory):
                    state['create_action'](c,'body_state','record_body_state',dict(fatigue=fatigue,confidence=.95),
                        '지금 피로가 높아.' if fatigue>.5 else '지금 피로는 낮아.',False)
                value=h['long']['structured'](c,text,writer,memories=[selected]);c.expected_recommendations=len(outputs)+1
                rows=c.rows(Recommendation);latest=next(r for r in rows if str(r.message_id)==value['user_message_id'])
                outputs.append(dict(reply=value['reply'],primary=latest.primary_action))
                c.assertNotIn('화해해야',value['reply']);c.assertNotIn('기다리고 있어',value['reply'])
            c.assertIn('초안',outputs[0]['primary']);c.assertIn('안부',outputs[1]['primary'])
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.observations.append(dict(same_question=text,same_candidates=['greeting','draft'],history_memory_unchanged=True,
                changed_only='actual Body report high -> low',outputs=outputs))
        def legacy(c):
            import hashlib,types
            from unittest.mock import patch
            import agent.joint_judgment as current
            source=LEGACY_PATH;raw=LEGACY_SOURCE
            c.assertIsNotNone(raw,'Read-only legacy Git source must be loaded before the no-subprocess test guard')
            old=types.ModuleType('legacy_joint_3bd4861');sys.modules[old.__name__]=old
            exec(compile(raw.decode('utf8'),source,'exec'),old.__dict__)
            h['setup'](c)
            def compile_old(plan,*args,**kwargs):return old.compile_material(old.JointPlan.model_validate(plan.model_dump()),*args,**kwargs)
            with patch.object(current,'compile_material',side_effect=compile_old):value=h['send'](c)
            c.expected_recommendations=1
            saved=next(a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation')
            c.assertNotIn('expression_version',saved.metadata_['chat_delivery']['decision']['joint_judgment'])
            before=c.fingerprint()
            c.assertEqual(h['send'](c,body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id'])),value)
            c.assertEqual(c.fingerprint(),before)
            c.observations.append(dict(legacy_writer=source,source_sha256=hashlib.sha256(raw).hexdigest(),
                scope='Actual adopted Git source compiler serialization, not fields removed from a modern fixture',reply=value['reply']))
        def zero_window(c):
            h['setup'](c)
            text='지금은 0분밖에 없어. 공부 목표를 고려해서 다음 행동을 추천해줘.'
            value=h['send'](c,text,operations=('start_activity','prepare_activity'),minutes=None)
            c.assertNotIn('시간 범위',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        def untrusted_conditions(c):
            h['setup'](c)
            def write(data):
                value=h['candidate'](data);value['joint']['choices'][0]['activity']['capacity_confirmed']=True
                return value
            before=len(c.rows(AgentAction));value=h['long']['structured'](c,question,write)
            c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(len(c.rows(AgentAction)),before)
            c.assertNotIn('무리가 없다면',value['reply'])
        def forged_question(c):
            from agent.activity_comparison import READINESS_QUESTION
            h['setup'](c)
            def writer(data):return dict(needs_action=False,actions=[],needs_user_input=True,input_question=READINESS_QUESTION,
                future_work=None,used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
            value=h['long']['structured'](c,question,writer)
            c.assertNotEqual(value['reply'],READINESS_QUESTION);c.assertEqual(c.rows(Recommendation),[])
        def missing_source(c):
            h['setup'](c)
            def writer(data):
                value=h['candidate'](data,('start_activity','prepare_activity'),None)
                for choice in value['joint']['choices']:choice['context_refs']=[r for r in choice['context_refs'] if r!='schedule_0']
                return value
            value=h['long']['structured'](c,question,writer)
            c.assertNotIn('시간 범위',value['reply']);c.assertEqual(c.rows(Recommendation),[])
        if env.get('depth_extension'):return env['depth_extension'](locals())
        return dict(DP01=missing_time,DP02=detailed,DP03=unknown_window,DP04=independent,DP05=stale_question,DP06=relationship_state,
            DP07=legacy,DP08=zero_window,DP09=untrusted_conditions,DP10=forged_question,DP11=missing_source)
    return previous_cases(previous,{**env,'reasoning_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        if not sys.argv[4:] or 'DP07' in sys.argv[4:]:
            import subprocess
            # Source fixture preparation precedes the existing no-subprocess RAM guard.
            root=Path(__file__).resolve().parents[2]
            loaded=subprocess.run(['git','-c','safe.directory='+root.as_posix(),'show',LEGACY_PATH],cwd=root,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            if loaded.returncode:raise RuntimeError(loaded.stderr.decode('utf8',errors='replace'))
            LEGACY_SOURCE=loaded.stdout
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
