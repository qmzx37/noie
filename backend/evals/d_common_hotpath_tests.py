"""Frozen hot-path comparisons on guarded product RAM/ASGI, not real-model reasoning."""
import sys
from pathlib import Path


def tool_metrics(c, execute):
    from unittest.mock import patch
    from agent import executor_service
    from d3_joint_tests import providers
    calls=[];get=executor_service.get_executor
    def select(name):
        fn=get(name)
        if fn is None:return None
        def run(context):calls.append(name);return fn(context)
        return run
    with providers(c),patch.object(executor_service,'get_executor',side_effect=select):
        value=execute()
    c.observations.append(dict(executed_tools=calls))
    return value


def object_cases(previous, env):
    from d3_collaboration_tests import cases
    from d2_cross_identity_tests import extend
    from unittest.mock import patch
    from models import ObjectAlias,ObjectMentionIdentityLink,AgentAction
    from models.thing_transition_application import ThingTransitionApplication as Application
    from agent.place_read_scope import read_scope
    from agent.thing_effective_service import replay_effective_history
    from datetime import datetime
    import json
    suite=cases(previous,env);cross=extend({},env)
    def apply(c):
        import agent.thing_correction_service as correction
        meta=json.loads((env['out'].parent/'object-apply.json').read_text('utf8'))
        frozen=datetime.fromisoformat(meta['clock'])
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return frozen.astimezone(tz) if tz else frozen.replace(tzinfo=None)
        with patch.object(correction,'datetime',Clock):tool_metrics(c,lambda:suite['DC91'](c))
        applied=c.rows(Application)[0]
        left=c.read(str(applied.source_identity_id));right=c.read(str(applied.target_identity_id))
        c.assertEqual((left['revision'],right['revision']),(2,2))
        c.assertEqual(left['links'],[]);c.assertEqual(len(right['links']),2)
        c.assertEqual(len(c.rows(ObjectAlias)),2);c.assertEqual(len(c.rows(ObjectMentionIdentityLink)),3)
        action=next(a for a in c.rows(AgentAction) if a.id==applied.agent_action_id)
        c.assertEqual(action.status,'completed');c.assertEqual(action.attempt_count,1)
        c.observations.append(dict(apply_invariants=dict(source=str(applied.source_identity_id),target=str(applied.target_identity_id),
            source_revision=left['revision'],target_revision=right['revision'],source_links=0,target_links=2,
            aliases=2,links=3,action=str(action.action_id),attempts=action.attempt_count,
            binding=action.metadata_['thing_apply_source_binding'])))
    def finalization(c):
        original=c.execute;checked=[]
        def execute(*args,**kw):
            value=original(*args,**kw)
            if value['action']['status']=='failed' and c.rows(Application):
                row=c.rows(Application)[0]
                with c.factory() as db,read_scope(db):
                    replay_effective_history(db,c.uid,row.source_identity_id,require_finalized=False)
                    with c.assertRaises(ValueError):
                        replay_effective_history(db,c.uid,row.source_identity_id,require_finalized=True)
                before=c.fingerprint()
                for ident in (row.source_identity_id,row.target_identity_id):
                    c.request('/objects/things/read',dict(identity_id=str(ident)),404)
                c.assertEqual(c.fingerprint(),before);checked.append(True)
            return value
        with patch.object(c,'execute',side_effect=execute):cross['X08'](c)
        c.assertEqual(checked,[True])
        c.observations.append(dict(finalization='Unfinalized recovery proof must not authorize finalized read, even inside same read scope'))
    return dict(HOAPPLY=apply,HOFINALIZE=finalization)


def place_cases(env):
    import hashlib, json
    from collections import Counter
    from uuid import UUID, uuid4
    from sqlalchemy import event
    from auth_context import AuthPrincipal
    from models import Recommendation, DailyLifeEvent, GoalProgressEvent
    root=env['out'].parent

    def freeze(c):
        env['flow'](c)
        raw=c.engine.raw_connection()
        try:data=raw.driver_connection.serialize()
        finally:raw.close()
        (root/'place-latest.sqlite').write_bytes(data)
        (root/'place-latest.json').write_text(json.dumps(dict(owner=str(c.uid),other=str(c.oid),conversation=str(c.cid),
            fingerprint=c.fingerprint(),sha256=hashlib.sha256(data).hexdigest(),body=dict(text='독서할 장소를 추천해줘.',
                conversation_id=str(c.cid),request_id=str(uuid4()))),ensure_ascii=False,indent=2),'utf8')

    def paired(c):
        data=(root/'place-latest.sqlite').read_bytes();meta=json.loads((root/'place-latest.json').read_text('utf8'))
        c.assertEqual(hashlib.sha256(data).hexdigest(),meta['sha256'])
        raw=c.engine.raw_connection()
        try:raw.driver_connection.deserialize(data)
        finally:raw.close()
        c.uid,c.oid,c.cid=map(UUID,(meta['owner'],meta['other'],meta['conversation']));c.principal=AuthPrincipal(c.uid)
        c.assertEqual(c.fingerprint(),meta['fingerprint'])
        sql=Counter();leaves=Counter();boundary=[]
        def trace(conn,cursor,statement,*args):
            sql[' '.join(statement.split())]+=1
            frame=sys._getframe(1)
            while frame:
                file=frame.f_code.co_filename.replace('\\','/')
                if '/backend/' in file and '/evals/' not in file:
                    leaves[Path(file).name+':'+frame.f_code.co_name]+=1;break
                frame=frame.f_back
        received=[];choose=env['choose'](c,received)
        def model(request,evidence):
            value=choose(request,evidence)
            boundary.append(dict(input_chars=len(request.model_dump_json())+sum(len(e.model_dump_json()) for e in evidence),
                output_chars=len(value.model_dump_json()),refs=[e.evidence_ref for e in evidence]))
            return value
        event.listen(c.engine,'before_cursor_execute',trace)
        try:reply=tool_metrics(c,lambda:c.recommend(meta['body']['text'],reasoner=model,body_override=meta['body']))
        finally:event.remove(c.engine,'before_cursor_execute',trace)
        c.observations.append(dict(snapshot_sha256=meta['sha256'],input_fingerprint=meta['fingerprint'],body=meta['body'],
            profile='place-latest',SQL=sum(sql.values()),DML=sum(n for q,n in sql.items() if q.split()[0] in {'INSERT','UPDATE','DELETE'}),
            leaves=dict(leaves),queries=[dict(sql=q,count=n) for q,n in sql.most_common()],model_boundary=boundary,received=received))
        c.assertIn('Atlas 별관',reply['reply']);c.assertIn('사람이 많아 불편한 경험',reply['reply'])
        c.assertNotIn('Atlas 본점',reply['reply']);c.assertEqual(len(c.rows(Recommendation)),1)
        c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
        before=c.fingerprint();count=len(boundary)
        replay_sql=[]
        def replay_trace(conn,cursor,statement,*args):replay_sql.append(statement.split()[0].upper())
        event.listen(c.engine,'before_cursor_execute',replay_trace)
        try:again=tool_metrics(c,lambda:c.recommend(meta['body']['text'],reasoner=model,body_override=meta['body']))
        finally:event.remove(c.engine,'before_cursor_execute',replay_trace)
        c.assertEqual(again,reply);c.assertEqual(c.fingerprint(),before);c.assertEqual(len(boundary),count)
        c.observations.append(dict(replay_SQL=len(replay_sql),replay_DML=sum(s in {'INSERT','UPDATE','DELETE'} for s in replay_sql),
                                  model_calls=len(boundary),reply=reply,net_replay_change=0))

    return dict(HPFREEZE=freeze, HPPLACE=paired)


if __name__=='__main__':
    if '--child' in sys.argv:
        sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
        if len(sys.argv)<=4:raise SystemExit('Explicit hot-path case IDs required; snapshot generation is never implicit')
        if sys.argv[4].startswith('HO'):
            from d2_object_acceptance_tests import run
            raise SystemExit(run(object_cases))
        from place_suggestion_tests import run
        raise SystemExit(run(place_cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
