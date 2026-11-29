"""Bounded task dependencies through actual RAM/ASGI, controlled routing/model only."""
import sys
from pathlib import Path


def cases(previous, env):
    from d3_judgment_tests import cases as existing

    def extend(h):
        from unittest.mock import patch
        from models import BodyStateEvent, Recommendation, DailyLifeEvent, GoalProgressEvent, AgentAction
        from agent.schemas import OrchestratorResult
        import chat_agent_integration_service as integration
        import main
        import agent.record_body_state_executor as body_executor
        from agent.lv4.context_bridge import Lv4ContextBridge, ContextProviders

        q = '지금 몸이 피곤해. 일정을 확인한 다음 공부할지 쉴지 추천해줘.'

        def node(key, kind, phrase, source='current', deps=(), order=None):
            start = q.index(phrase)
            return dict(task_id=key, kind=kind, source=source, start=start, end=start+len(phrase),
                text=phrase, depends_on=list(deps), action_order=order)

        def routing(mode):
            tasks = [node('schedule', 'read', '일정을 확인', 'schedule'),
                node('judge', 'judge', '공부할지 쉴지 추천해줘.', deps=['schedule'])]
            actions = []
            if mode in {'record', 'record_failure'}:
                actions = [dict(type='body_state', intent='record_body_state', mode='record',
                    reason='Explicit current report', confidence=.95, requires_confirmation=False,
                    execution_order=1, arguments=dict(fatigue=.85, confidence=.95))]
                tasks.insert(0, node('body', 'record', '지금 몸이 피곤해.', 'body', order=1))
                tasks.insert(1, node('body_read', 'read', '지금 몸이 피곤해.', 'body', deps=['body']))
                tasks[-1]['depends_on'].append('body_read')
            if mode == 'cycle': tasks[0]['depends_on'] = ['judge']
            if mode == 'duplicate': tasks.append(dict(tasks[0]))
            if mode == 'unrequested': tasks[0]['text'] = '다른 사람의 비밀 기억'
            if mode == 'bad_end':
                tasks[0].update(end=len(q)+99, text=q[tasks[0]['start']:])
            if mode == 'repeated_source':
                tasks.append(node('schedule_again', 'read', q, 'schedule', deps=['schedule']))
            if mode == 'approval':
                from datetime import datetime, timedelta, timezone
                now = datetime.now(timezone.utc)
                actions = [dict(type='schedule', intent='create_schedule', mode='execute',
                    reason='Controlled attempted escalation', confidence=.95, requires_confirmation=True,
                    execution_order=1, arguments=dict(title='수업', start_at=(now+timedelta(hours=1)).isoformat(),
                        end_at=None, location=None))]
                tasks.insert(0, node('change', 'change', '일정을 확인', 'schedule', order=1))
                tasks[-1]['depends_on'].append('change')
            if mode == 'read_chain':
                tasks[0]['depends_on'] = ['state']
                tasks.insert(0, node('state', 'read', '지금 몸이 피곤해.', 'body'))
            if mode == 'clarify':
                tasks.insert(0, node('clarify', 'clarify', '일정을 확인'))
                tasks[-1]['depends_on'].append('clarify')
            if mode == 'independent_failure':
                tasks.append(node('unrelated', 'read', '지금 몸이 피곤해.', 'body'))
            return OrchestratorResult.model_validate(dict(needs_action=bool(actions), actions=actions,
                task_plan=dict(version='request-tasks-v1', tasks=tasks)))

        def send(c, mode='read', body=None, expected=200):
            saved = []
            provider_calls = {}
            actual = integration.prepare_chat_recommendation
            def prepare(*a, **kw):
                if mode == 'adapter':
                    import os, json
                    from types import SimpleNamespace
                    import agent.orchestrator as orchestrator
                    calls = []
                    def create(**kwargs):
                        calls.append(kwargs)
                        return SimpleNamespace(status='completed', output_text=json.dumps(routing(mode).model_dump(mode='json'), ensure_ascii=False))
                    client = SimpleNamespace(responses=SimpleNamespace(create=create))
                    with patch.dict(os.environ, OPENAI_API_KEY='synthetic-not-a-credential'), \
                            patch.object(orchestrator, 'OpenAI', return_value=client), \
                            patch.object(integration, 'orchestrate_with_openai', orchestrator.orchestrate_with_openai):
                        value = actual(*a, **kw)
                    c.assertEqual(len(calls), 1)
                    c.observations.append(dict(synthetic_routing_adapter=calls, actual_model='NOT_RUN'))
                else:
                    with patch.object(integration, 'orchestrate_with_openai', return_value=routing(mode)):
                        value = actual(*a, **kw)
                saved.append(getattr(value[0], '_task_runtime', None))
                return value
            build = Lv4ContextBridge.build
            def readers(self, **kw):
                values = vars(self._providers).copy()
                if mode == 'read_failure':
                    values['schedule'] = lambda *a: (_ for _ in ()).throw(RuntimeError('controlled read failure'))
                if mode == 'independent_failure':
                    values['body'] = lambda *a: (_ for _ in ()).throw(RuntimeError('controlled unrelated failure'))
                for name, reader in list(values.items()):
                    if reader is None:
                        continue
                    def counted(*a, _name=name, _reader=reader, **kw):
                        provider_calls[_name] = provider_calls.get(_name, 0) + 1
                        return _reader(*a, **kw)
                    values[name] = counted
                return build(Lv4ContextBridge(ContextProviders(**values)), **kw)
            def observe(c, payload):
                c.observations.append(dict(at_model_body_rows=len(c.rows(BodyStateEvent))))
            with patch.object(integration, 'prepare_chat_recommendation', side_effect=prepare), \
                    patch.object(body_executor, 'SessionLocal', c.factory), \
                    patch.object(Lv4ContextBridge, 'build', readers):
                if mode == 'record_failure':
                    with patch.object(integration, 'execute_action', side_effect=RuntimeError('controlled executor failure')) as executor:
                        value = h['say'](c, q, body=body, mutate=observe, expected=expected)
                    c.assertEqual(executor.call_count, 1, 'Failed prerequisite must not auto-retry in background')
                else:
                    value = h['say'](c, q, body=body, mutate=observe, expected=expected)
            trace = saved[0].audit() if saved and saved[0] is not None else None
            c.observations.append(dict(task_plan=trace, provider_calls=provider_calls))
            c.expected_recommendations = len(c.rows(Recommendation))
            c.assertEqual(c.rows(DailyLifeEvent), [])
            c.assertEqual(c.rows(GoalProgressEvent), [])
            return value, trace

        def read(c):
            h['setup'](c)
            value, trace = send(c)
            c.assertIsNotNone(trace, 'Active /chat must consume the source-bound task plan')
            c.assertEqual(trace['tasks']['schedule'], 'completed')
            c.assertEqual(trace['tasks']['judge'], 'completed')
            c.assertLess(trace['order'].index('schedule'), trace['order'].index('judge'))
            c.assertIn('5분 공부', value['reply'])
            c.assertEqual(len(c.rows(Recommendation)), 1)

        def record(c):
            h['setup'](c)
            value, trace = send(c, 'record')
            c.assertIsNotNone(trace)
            c.assertEqual(trace['tasks']['body'], 'completed')
            c.assertTrue(all(o['at_model_body_rows'] == 2 for o in c.observations if 'at_model_body_rows' in o))
            c.assertEqual(len(c.rows(BodyStateEvent)), 2)
            before = c.fingerprint()
            repeated, _ = send(c, 'record', body=dict(text=q, conversation_id=str(c.cid), request_id=value['request_id']))
            c.assertEqual(value, repeated)
            c.assertEqual(c.fingerprint(), before)

        def blocked(c, mode):
            h['setup'](c)
            before = len(c.rows(BodyStateEvent))
            _, trace = send(c, mode)
            c.assertIsNotNone(trace)
            c.assertEqual(c.rows(Recommendation), [])
            c.assertEqual(len(c.rows(BodyStateEvent)), before)
            models = next(o for o in reversed(c.observations) if 'model_calls' in o)
            c.assertEqual(models['model_calls'], 0)

        def independent(c):
            h['setup'](c)
            _, trace = send(c, 'independent_failure')
            c.assertIsNotNone(trace)
            c.assertEqual(trace['tasks']['unrelated'], 'failed')
            c.assertEqual(trace['tasks']['judge'], 'completed')
            c.assertEqual(len(c.rows(Recommendation)), 1)

        def chain(c):
            h['setup'](c)
            _, trace = send(c, 'read_chain')
            c.assertEqual(trace['tasks']['state'], 'completed')
            c.assertEqual(trace['tasks']['schedule'], 'completed')
            c.assertEqual(trace['tasks']['judge'], 'completed')

        def adapter(c):
            h['setup'](c)
            value, trace = send(c, 'adapter')
            c.assertIsNotNone(trace)
            c.assertEqual(trace['tasks']['judge'], 'completed')
            c.assertIn('5분 공부', value['reply'])

        def loss(c):
            from uuid import uuid4
            h['setup'](c)
            request = dict(text=q, conversation_id=str(c.cid), request_id=str(uuid4()))
            complete = main.complete_chat_request
            def lost(*a, **kw):
                complete(*a, **kw)
                raise main.AuthenticatedOwnershipError()
            with patch.object(main, 'complete_chat_request', side_effect=lost):
                send(c, 'record', body=request, expected=403)
            c.assertEqual(len(c.rows(BodyStateEvent)), 2)
            c.assertEqual(len(c.rows(Recommendation)), 1)
            before = c.fingerprint()
            send(c, 'record', body=request)
            c.assertEqual(c.fingerprint(), before)
            model = next(o for o in reversed(c.observations) if 'model_calls' in o)
            c.assertEqual(model['model_calls'], 0)

        def snapshot(c):
            import json, hashlib
            from uuid import uuid4
            h['setup'](c)
            raw = c.engine.raw_connection()
            try:
                data = raw.driver_connection.serialize()
            finally:
                raw.close()
            root = env['out'].parent
            (root/'task-normal.sqlite').write_bytes(data)
            (root/'task-normal.json').write_text(json.dumps(dict(uid=str(c.uid), oid=str(c.oid), cid=str(c.cid),
                fingerprint=c.fingerprint(), sha256=hashlib.sha256(data).hexdigest(),
                body=dict(text=q, conversation_id=str(c.cid), request_id=str(uuid4()))), indent=2), 'utf8')

        def paired(c):
            import json, hashlib
            from uuid import UUID
            from auth_context import AuthPrincipal
            root = env['out'].parent
            data = (root/'task-normal.sqlite').read_bytes()
            meta = json.loads((root/'task-normal.json').read_text('utf8'))
            c.assertEqual(hashlib.sha256(data).hexdigest(), meta['sha256'])
            raw = c.engine.raw_connection()
            try:
                raw.driver_connection.deserialize(data)
            finally:
                raw.close()
            c.uid, c.oid, c.cid = map(UUID, (meta['uid'], meta['oid'], meta['cid']))
            c.principal = AuthPrincipal(c.uid)
            c.assertEqual(c.fingerprint(), meta['fingerprint'])
            c.observations.append(dict(exact_snapshot=meta))
            value, trace = send(c, body=meta['body'])
            c.assertIsNotNone(trace)
            c.assertIn('5분 공부', value['reply'])
            c.assertEqual(len(c.rows(Recommendation)), 1)

        tests = dict(TP01=read, TP02=record, TP03=lambda c:blocked(c,'read_failure'),
            TP04=lambda c:blocked(c,'record_failure'), TP05=lambda c:blocked(c,'cycle'),
            TP06=lambda c:blocked(c,'duplicate'), TP07=lambda c:blocked(c,'unrequested'), TP08=independent,
            TP09=lambda c:blocked(c,'approval'), TP10=chain, TP11=loss,
            TP12=lambda c:blocked(c,'clarify'), TP13=adapter,
            TP14=lambda c:blocked(c,'bad_end'), TP15=lambda c:blocked(c,'repeated_source'))
        if env['requested']:
            tests.update(TPSNAPSHOT=snapshot, TPPAIRED=paired)
        return env['task_extension'](locals()) if env.get('task_extension') else tests

    return existing(previous, {**env, 'joint_extension': extend})


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
