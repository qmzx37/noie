"""Real RAM/ASGI arbitration, storage and approval boundaries; synthetic model only."""
import sys
from pathlib import Path


def cases(previous,env):
    from a2_arbitrator_tests import cases as arbitration_cases
    def extend(h):
        import json
        from uuid import uuid4
        from unittest.mock import patch
        from agent.lv4.critic_specialist import CriticSpecialist
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,Message,Schedule
        from memory_schemas import SelectedMemory
        from memory_use_policy_service import bind_provenance
        from models import Memory,MemoryEvidence
        p=h['h'];base=p['h'];q=base['q'];good=base['good']

        def seed(c,historical=False):
            base['seed'](c)
            if historical:
                text='지난달 오래 공부한 뒤 피로했어.';source=c.message(text)
                with c.factory() as db:
                    m=Memory(user_id=c.uid,kind='experience',content=text,metadata_={});db.add(m);db.flush()
                    db.add(MemoryEvidence(memory_id=m.id,message_id=source));db.flush();bind_provenance(db,m);db.commit()
                    c.logic_memory=SelectedMemory(memory_id=m.id,content=text,relevance=.95,reason='Explicit historical experience',
                        confidence=.9,evidence_message_ids=frozenset({source}))

        def send(c,mode='conflict',body=None,expected=200):
            from sqlalchemy import event
            from collections import Counter
            measured=[];reviews=[];sql=[];review=CriticSpecialist._run;arbitrate=ArbitratorSpecialist._run
            def count(conn,cursor,statement,*args):sql.append(' '.join(statement.split()))
            def critic(self,request):
                value=review(self,request)
                if mode=='stale':
                    value=value.model_copy(update={'claim_reviews':tuple(r.model_copy(update={'input_sha256':'0'*64}) for r in value.claim_reviews)})
                if mode=='missing_review':value=value.model_copy(update={'claim_reviews':()})
                reviews.append(dict(candidates=len(request.recommendation_opinion.suggested_actions),claim_frames=len(value.claim_reviews)))
                return value
            def counted(self,request):
                value=arbitrate(self,request)
                measured.append(dict(input_chars=len(json.dumps(request.model_dump(mode='json'),ensure_ascii=False)),
                    output_chars=len(json.dumps(value.model_dump(mode='json'),ensure_ascii=False)),result=value.model_dump(mode='json')))
                return value
            def writer(data):
                first=('2시간 공부해볼까요?' if mode=='history' else '몸이 피곤하니 5분 공부해볼까요?' if mode=='conflict' else good)
                value=dict(needs_action=True,needs_user_input=False,input_question=None,future_work=None,reasoning_checks=[],
                    actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',reason='Synthetic original candidate replay',
                        confidence=.9,requires_confirmation=False,execution_order=1,
                        arguments=dict(primary_action=first,alternative_action=good if first!=good else None,
                            rationale='현재 목적을 위한 선택 후보입니다.',confidence=.9,recommendation_kind='tradeoff' if first!=good else 'direct'))],
                    used_evidence_refs=[e['evidence_ref'] for e in data['recommendation_evidence']])
                c.observations.append(dict(synthetic_model_output=value));return value
            event.listen(c.engine,'before_cursor_execute',count)
            try:
                with base['providers'](c),patch.object(CriticSpecialist,'_run',critic),patch.object(ArbitratorSpecialist,'_run',counted):
                    value=base['long']['structured'](c,q,writer,body=body,expected=expected,memories=[c.logic_memory])
            finally:event.remove(c.engine,'before_cursor_execute',count)
            c.observations.append(dict(arbitrator_calls=len(measured),arbitrator_measurements=measured,
                critic_calls=len(reviews),reviewed_candidates=reviews,SQL_statements=dict(Counter(sql))))
            c.expected_recommendations=len(c.rows(Recommendation))
            return value

        def assert_saved(c,value,expected):
            c.assertEqual(len(c.rows(Recommendation)),1,value)
            stored=c.rows(Recommendation)[0]
            c.assertEqual([stored.primary_action]+([stored.alternative_action] if stored.alternative_action else []),expected)
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.assertEqual(len([a for a in c.rows(AgentAction) if a.tool_name=='suggest_recommendation']),1)
            for text in expected:c.assertIn(text,value['reply'])

        def conflict(c):
            seed(c);value=send(c);assert_saved(c,value,[good]);c.assertNotIn('몸이 피곤하니',value['reply'])
            node=next(o for o in reversed(c.observations) if o.get('pipeline'))['pipeline'][0]['result']
            c.assertIn('opinion_conflict',{r['code'] for r in node['critic_opinion']['risks']})
            return value

        def history(c):
            seed(c,True);value=send(c,'history');assert_saved(c,value,['2시간 공부해볼까요?',good])
            c.assertIn('보장하지 않습니다',value['reply']);return value

        def stale(c,mode='stale'):
            seed(c);value=send(c,mode);c.assertEqual(c.rows(Recommendation),[])
            c.assertNotIn(good,value['reply']);c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])

        def replay(c):
            value=conflict(c);before=c.fingerprint()
            # The response is intentionally discarded by this transport consumer, not rolled back.
            again=send(c,body=dict(text=q,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(again,value);c.assertEqual(c.fingerprint(),before)
            display=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(display.status_code,200);c.assertEqual(display.json()['reply'],value['reply'])
            c.assertEqual(c.fingerprint(),before)
            calls=[x['model_calls'] for x in c.observations if 'model_calls' in x];c.assertEqual(calls[-1],0)

        def restricted(c):
            value=conflict(c);p['restrict'](c);before=c.fingerprint()
            send(c,body=dict(text=q,conversation_id=str(c.cid),request_id=value['request_id']),expected=409)
            r=c.call('GET',f'/recommendations/display?conversation_id={c.cid}&message_id={value["user_message_id"]}')
            c.assertEqual(r.status_code,200);c.assertEqual(r.json()['state'],'restricted')
            c.assertEqual(c.fingerprint(),before)

        def normal(c):
            seed(c);value=send(c,'normal');assert_saved(c,value,[good]);return value

        def approval(c):
            from datetime import datetime,timedelta,timezone
            import agent.create_schedule_executor as executor
            def plan(label):
                mid=c.message(label+' 일정을 등록해줘.')
                plans=c.request('/agent/tool-plan',dict(actions=[dict(type='schedule',intent='create_schedule',mode='execute',
                    reason='Explicit owner request',confidence=.9,requires_confirmation=True,execution_order=1,
                    arguments=dict(title=label,start_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()))]))['plans']
                return c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(mid),plans=plans),201)[0]
            first=plan('첫 번째');second=plan('변경된 두 번째')
            confirmed=c.confirm(first)
            c.observations.append(dict(confirmed_first=confirmed,second_pending=second))
            # Reuse another action's real approval, never an invented confirmation token.
            token=confirmed.get('confirmation_id') or confirmed.get('confirmation',{}).get('id')
            c.assertIsNotNone(token,confirmed)
            c.request(f'/agent/actions/{second["action_id"]}/confirm',dict(user_id=str(c.uid),confirmation_id=token),403)
            c.request(f'/agent/actions/{second["action_id"]}/execute',dict(user_id=str(c.uid)),409)
            with patch.object(executor,'SessionLocal',c.factory):
                approved=c.confirm(second);c.execute(approved)
            c.assertEqual(len(c.rows(Schedule)),1);c.assertEqual(c.rows(Schedule)[0].title,'변경된 두 번째')
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])

        tests=dict(AP01=conflict,AP02=history,AP03=stale,AP04=replay,AP05=restricted,AR15=approval,
            AP06=lambda c:stale(c,'missing_review'),AP07=normal)
        if env.get('arbitrator_product_extension'):return env['arbitrator_product_extension'](locals())
        return tests
    return arbitration_cases(previous,{**env,'arbitrator_extension':extend})


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'));sys.path.append(str(Path(__file__).parent))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
