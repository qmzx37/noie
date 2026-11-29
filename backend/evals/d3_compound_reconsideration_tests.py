"""General compound repair consumes the same bounded loop and request budget."""
import sys
from pathlib import Path


def cases(previous, env):
    from d3_reconsideration_tests import cases as existing

    def extend(h):
        from contextlib import contextmanager
        from unittest.mock import patch
        from models import Recommendation
        from agent.schemas import OrchestratorResult
        from agent.lv4 import reconsideration
        import chat_agent_integration_service as integration

        @contextmanager
        def planned(c):
            runtime = []
            original = integration.prepare_chat_recommendation
            def prepare(mid, *a, **kw):
                message, _, _ = integration._load_user_message(mid)
                text = message.content
                value = OrchestratorResult.model_validate(dict(needs_action=False, actions=[], task_plan=dict(
                    version='request-tasks-v1', tasks=[
                        dict(task_id='memory', kind='read', source='memory', start=0, end=len(text),
                            text=text, depends_on=[], action_order=None),
                        dict(task_id='judge', kind='judge', source='current', start=0, end=len(text),
                            text=text, depends_on=['memory'], action_order=None)])))
                with patch.object(integration, 'orchestrate_with_openai', return_value=value):
                    result = original(mid, *a, **kw)
                runtime.append(getattr(result[0], '_task_runtime', None))
                return result
            with patch.object(integration, 'prepare_chat_recommendation', side_effect=prepare):
                yield runtime
            c.observations.append(dict(task_plans=[r.audit() if r is not None else None for r in runtime]))

        def run(c, mode='repair'):
            h['seed'](c)
            with planned(c) as runtimes:
                value, calls = h['send'](c, mode)
            c.assertIsNotNone(runtimes[0])
            c.assertEqual(len(calls), 1 if mode in {'normal', 'independent'} else 2)
            c.assertEqual(len(c.rows(Recommendation)), 0 if mode == 'repeat' else 1)
            if len(calls) == 2:
                c.assertTrue(calls[1]['reconsideration']['task_plan_sha256'])
                c.assertEqual(calls[1]['reconsideration']['execution_authority'], 'none')
            return value

        def changed(c):
            from agent.task_plan import current_task_plan
            h['seed'](c)
            prepare = reconsideration.prepare_reconsideration
            def mutate(*a, **kw):
                value = prepare(*a, **kw)
                if value is not None:
                    current_task_plan().tasks['memory'] = 'failed'
                return value
            with planned(c), patch.object(reconsideration, 'prepare_reconsideration', side_effect=mutate):
                _, calls = h['send'](c, expected=403)
            c.assertEqual(len(calls), 1)
            c.assertEqual(c.rows(Recommendation), [])

        def existing_boundary(c, name):
            with planned(c):
                h['tests'][name](c)

        return dict(GR01=lambda c:run(c,'normal'), GR02=run,
            GR03=lambda c:run(c,'independent'), GR04=lambda c:run(c,'repeat'), GR05=changed,
            GR06=lambda c:existing_boundary(c,'OR13'), GR07=lambda c:existing_boundary(c,'OR11'),
            GR08=lambda c:existing_boundary(c,'ORRACE'), GR09=lambda c:existing_boundary(c,'ORLOSS'),
            GR10=h['tests']['OR02'], GR11=lambda c:existing_boundary(c,'OR14'))

    return existing(previous, {**env, 'resumed_extension': extend})


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
