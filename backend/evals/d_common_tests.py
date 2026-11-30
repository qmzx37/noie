"""D common contracts on isolated RAM/ASGI; controlled outputs, not model intelligence."""
import sys
from pathlib import Path


def cases(previous, env):
    import json
    import traceback
    from collections import Counter
    from contextlib import contextmanager
    from datetime import datetime, timedelta, timezone
    from uuid import UUID, uuid4
    from unittest.mock import patch
    from sqlalchemy import event
    from models import Message
    from d3_profile_reconsideration_tests import cases as profiles
    from d3_synthesis_tests import cases as synthesis
    from d3_task_plan_tests import cases as tasks
    from thing_report_tests import cases as things

    result = {}

    @contextmanager
    def profile(c):
        counts, stacks = Counter(), Counter()
        def observe(conn, cursor, statement, parameters, *args):
            key = ' '.join(statement.split())
            counts[key] += 1
            if key.startswith('SELECT'):
                frames = [f for f in traceback.extract_stack(limit=38)
                          if '/agent/' in f.filename.replace('\\', '/')]
                if frames:
                    f = frames[-1]
                    stacks[(Path(f.filename).name, f.name, f.lineno)] += 1
        event.listen(c.engine, 'before_cursor_execute', observe)
        try:
            yield
        finally:
            event.remove(c.engine, 'before_cursor_execute', observe)
            c.observations.append(dict(SQL_profile=dict(total=sum(counts.values()),
                queries=[dict(sql=k, count=v) for k, v in counts.most_common()],
                callers=[dict(file=k[0], function=k[1], line=k[2], count=v)
                         for k, v in stacks.most_common()])))

    def measured(fn):
        def run(c):
            request = c.request
            def counted(path, *args, **kwargs):
                if path != '/chat': return request(path, *args, **kwargs)
                with profile(c): return request(path, *args, **kwargs)
            c.request = counted
            try:
                fn(c)
            finally:
                c.request = request
        return run

    def profile_extension(h):
        def changed_after_model(c):
            from models.thing_report import ThingReport
            from models import Recommendation
            memory=h['setup'](c)
            source_id=c.rows(ThingReport)[0].message_id
            def mutate(c, payload):
                with c.factory() as db:
                    db.get(Message, source_id).content='이전 경험 보고를 변경했어.'
                    db.commit()
            h['h']['send'](c, memory, mutate=mutate, expected=403)
            c.assertEqual(c.rows(Recommendation), [])
        result.update(DCNORMAL=measured(h['tests']['PRPAIRED']),
                      DCREPAIR=h['tests']['PR03'], DCPOLICY=h['tests']['PR05'],
                      DCREPLAY=h['tests']['PR10'], DCLOSS=h['tests']['PRLOSS'],
                      DCPOSTMODEL=changed_after_model, DCEXECUTION=h['tests']['PR07'],
                      DCGUARD=h['tests']['PRGUARD'], DCINDEPENDENT=h['tests']['PR02'])
        return h['tests']
    profiles(previous, {**env, 'profile_extension': profile_extension})

    def synthesis_extension(h):
        result.update(DCSYNTHESIS=measured(h['tests']['DSPAIRED']))
        return h['tests']
    synthesis(previous, {**env, 'synthesis_extension': synthesis_extension})

    def task_extension(h):
        result.update(DCFREEZE=h['tests']['TPSNAPSHOT'], DCTASK=measured(h['tests']['TPPAIRED']))
        return h['tests']
    tasks(previous, {**env, 'requested': env['requested'] or ['DCTASK'], 'task_extension': task_extension})

    def record(c, ids, text, mid=None):
        from agent.thing_report_parser import parse
        from agent.thing_report_schemas import RECORD
        mid = str(c.message(text)) if mid is None else str(mid)
        at = text.index('노트북')
        payload = parse(text)
        c.assertIsNotNone(payload, text)
        args = dict(identity_id=ids['identity_id'], identity_revision=1,
                    target_span=dict(start=at, end=at+3), payload=payload.model_dump(mode='json'))
        plans = c.request('/agent/tool-plan', dict(actions=[dict(type='object', intent=RECORD,
            mode='record', reason='Source-clock ordering contract', confidence=1,
            requires_confirmation=False, execution_order=1, arguments=args)]))['plans']
        row = c.request('/agent/actions/plan', dict(user_id=str(c.uid), conversation_id=str(c.cid),
            message_id=mid, plans=plans), 201)[0]
        return c.execute(row)['action']

    def late(c, disposed=False):
        from agent.thing_report_service import reports, current_use_unavailable
        from models import Activity, DailyLifeEvent, GoalProgressEvent, Memory, PlaceEvent
        ids = c.identity('노트북')[1]
        domains=(Activity, DailyLifeEvent, GoalProgressEvent, Memory, PlaceEvent)
        domain_before=[len(c.rows(model)) for model in domains]
        older = '노트북을 처분했어.' if disposed else '지금 노트북이 고장 나 있어.'
        mid = c.message(older)
        with c.factory() as db:
            # 원천 생성 시각만 통제합니다. 결속 이후의 원문과 시각은 변경하지 않습니다.
            db.get(Message, mid).created_at = datetime.now(timezone.utc)-timedelta(hours=1)
            db.commit()
        newer = '지금 노트북은 내 것이야.' if disposed else '노트북을 수리했어. 지금 노트북은 정상 작동해.'
        record(c, ids, newer)
        record(c, ids, older, mid)
        if not disposed:
            record(c, ids, '노트북은 발열 때문에 불편했어.')
        detail = c.read(ids['identity_id'])
        with c.factory() as db:
            rows = reports(db, c.uid, identity_id=UUID(ids['identity_id']))
            unavailable = current_use_unavailable(rows, detail['report_state'])
        c.observations.append(dict(time_order=dict(reports=rows, state=detail['report_state'],
            unavailable=unavailable, event_time='unknown; source Message report clock only')))
        c.assertEqual(len(rows), 2 if disposed else 3)
        c.assertEqual(detail['report_state'].get('ownership' if disposed else 'condition'),
                      'owns' if disposed else 'working')
        c.assertFalse(unavailable)
        if not disposed:
            from agent.lv4.object_context import read
            with c.factory() as db:
                context = read(db, c.uid, '노트북의 현재 상태와 고장 경험을 알려줘.')
            c.assertEqual(json.loads(context[0].summary)['current']['condition'], 'working')
            prior = c.request('/chat', dict(text='사물 목록을 보여줘', conversation_id=str(c.cid), request_id=str(uuid4())))
            chosen = c.request('/chat', dict(text='1번 사물을 선택할게', conversation_id=str(c.cid),
                request_id=str(uuid4()), object_dialogue_ref=prior['request_id']))
            body = dict(text='이 사물을 교체할지 추천해줘', conversation_id=str(c.cid),
                        request_id=str(uuid4()), object_dialogue_ref=chosen['request_id'])
            reply = c.request('/chat', body)
            c.observations.append(dict(time_reply=reply))
            from models import Recommendation
            c.expected_recommendations = len(c.rows(Recommendation))
            c.assertEqual(c.expected_recommendations, 1)
            c.assertIn('현재 정상 작동한다는', reply['reply'])
            saved = c.fingerprint()
            c.assertEqual(c.request('/chat', body), reply)
            c.assertEqual(c.fingerprint(), saved)
        c.assertEqual([len(c.rows(model)) for model in domains], domain_before)
        c.observations.append(dict(domain_baseline=dict(zip([m.__name__ for m in domains], domain_before)),
                                  automatic_domain_writes=0))

    def scope(c):
        from agent.lv4.object_context import read, revalidate
        from models.thing_report import ThingReport
        ids = c.identity('노트북')[1]
        record(c, ids, '지금 노트북은 정상 작동해.')
        question = '노트북의 현재 상태를 알려줘.'
        with c.factory() as db:
            origin = read(db, c.uid, question)[0]._origin
            c.assertEqual(read(db, c.oid, question), [])
            with c.assertRaises(ValueError): revalidate(db, c.oid, origin)
        with c.factory() as db:
            source_id = c.rows(ThingReport)[0].message_id
            db.get(Message, source_id).content = '이 원문을 변경했어.'
            db.commit()
        with c.factory() as db, c.assertRaises(ValueError): revalidate(db, c.uid, origin)
        c.observations.append(dict(scope_contract='Fresh read rejects changed source, wrong owner; no cross-phase cache'))

    things_tests = things(dict(previous), env)
    def ordered_temporal(c):
        original = c.message
        clock = datetime.now(timezone.utc)-timedelta(minutes=2)
        def observed(text):
            nonlocal clock
            mid = original(text)
            clock += timedelta(seconds=1)
            with c.factory() as db:
                db.get(Message, mid).created_at = clock
                db.commit()
            return mid
        with patch.object(c, 'message', side_effect=observed): things_tests['T12'](c)

    def equal_clock(c):
        ids = c.identity('노트북')[1]
        at = datetime.now(timezone.utc)-timedelta(minutes=1)
        for text in ('지금 노트북이 고장 나 있어.', '지금 노트북은 정상 작동해.'):
            mid = c.message(text)
            with c.factory() as db:
                db.get(Message, mid).created_at = at
                db.commit()
            record(c, ids, text, mid)
        c.assertIsNone(c.read(ids['identity_id'])['report_state']['condition'])
        c.observations.append(dict(equal_source_clock='conflict remains unknown, not acceptance-order tiebreak'))

    def scope_fences(c):
        from agent.place_read_scope import read_scope, memo
        calls = []
        @memo('d_common.test', lambda db, owner: owner)
        def checked(db, owner):
            from sqlalchemy import select
            db.scalar(select(1))
            calls.append(owner)
            return len(calls)
        with c.factory() as db:
            with read_scope(db):
                c.assertEqual(checked(db, c.uid), checked(db, c.uid))
                checked(db, c.oid)
            c.assertEqual(len(calls), 2)
            with read_scope(db): checked(db, c.uid)
            c.assertEqual(len(calls), 3)
            row = db.get(Message, c.message('Dirty writer evidence'))
            row.content = 'Uncommitted user edit'
            with read_scope(db):
                c.assertNotEqual(checked(db, c.uid), checked(db, c.uid))
            c.assertEqual(row.content, 'Uncommitted user edit')
            db.rollback()
            with c.assertRaises(ValueError):
                with read_scope(db):
                    checked(db, c.uid)
                    checked(db, c.uid)
                    db.commit()
                    checked(db, c.uid)
        c.observations.append(dict(fences='owner keys, new phase freshness, dirty writer uncached, transaction change denied'))

    def confidence(c):
        from agent.lv4.schemas import AgentOpinion
        from agent.lv4.arbitrator_context import ArbitratorContext
        from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
        values=[]
        for score in (0.0, None):
            rec=AgentOpinion(agent_name='recommendation', conclusion='판단할 대상이 무엇인가요?',
                confidence=score, result_status='NEEDS_INPUT', needs_user_input=True)
            value=ArbitratorSpecialist()._run(ArbitratorContext(current_utterance='추천해줘.', recommendation_opinion=rec))
            c.assertEqual(value.confidence, score)
            values.append(value.model_dump(mode='json'))
        rec=AgentOpinion(agent_name='recommendation', conclusion='확인되지 않은 후보', confidence=1.0)
        value=ArbitratorSpecialist()._run(ArbitratorContext(current_utterance='추천해줘.', recommendation_opinion=rec))
        c.assertEqual(value.result_status, 'NEEDS_INPUT')
        c.assertEqual(value.suggested_actions, [])
        c.observations.append(dict(confidence_contract=values, high_confidence_missing_evidence=value.model_dump(mode='json'),
                                  scope='Specialist contract only, not model success probability'))

    def scale(c):
        from agent.lv4.object_context import read
        ids = c.identity('노트북')[1]
        samples=[]
        for number in range(1, 11):
            record(c, ids, f'노트북은 발열 때문에 불편했어. 보고 번호 {number}.')
            if number not in (1, 5, 10): continue
            statements=[]
            def observe(conn, cursor, statement, *args): statements.append(statement)
            event.listen(c.engine, 'before_cursor_execute', observe)
            try:
                with c.factory() as db: values=read(db, c.uid, '노트북의 사용 경험과 불편 이유를 알려줘.')
            finally: event.remove(c.engine, 'before_cursor_execute', observe)
            c.assertEqual(len(values), 1)
            c.assertTrue(all(s.startswith('SELECT') for s in statements))
            samples.append(dict(records=number, SQL=len(statements), context_chars=len(values[0].summary)))
        c.assertEqual(len({s['SQL'] for s in samples}), 1)
        c.observations.append(dict(read_scale=samples, scope='one Identity, 1/5/10 report histories; not all product workloads'))

    def security(c):
        import importlib, unittest
        module=importlib.import_module('evals.run_security_thing_management_tests')
        cls=module.ThingManagementTests
        rows=[]
        for name in ('test_corrupt_history_receipt_is_denied', 'test_source_content_changed_after_approval_is_denied',
                     'test_same_revision_different_actions_require_new_confirmation',
                     'test_stale_attempt_cannot_write_all_tools'):
            result=unittest.TestResult();cls(name).run(result)
            rows.append(dict(id=name,status='PASS' if result.wasSuccessful() else 'FAIL',
                             errors=[text for _,text in result.errors+result.failures]))
        c.observations.append(dict(direct_history_security=rows))
        c.assertTrue(all(row['status']=='PASS' for row in rows), rows)

    result.update(DCTIME=late, DCDISPOSE=lambda c: late(c, True), DCSCOPE=scope,
        DCCORRECTION=things_tests['T05'], DCTEMPORAL=things_tests['T12'],
        DCOWNER=things_tests['T13'], DCREPORTRECOVERY=things_tests['T09'],
        DCTEMPORALCLOCK=ordered_temporal, DCTIE=equal_clock, DCFENCES=scope_fences,
        DCCONFIDENCE=confidence, DCSCALE=scale, DCSECURITY=security)
    if env.get('common_extension'): return env['common_extension'](locals())
    # Snapshot preparation and the unchanged coarse-clock diagnostic are explicit opt-ins.
    return result if env['requested'] else {key: value for key, value in result.items()
        if key not in {'DCFREEZE', 'DCNORMAL', 'DCSYNTHESIS', 'DCTASK', 'DCTEMPORAL'}}


if __name__ == '__main__':
    if '--child' in sys.argv:
        sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
        from d2_object_acceptance_tests import run
        raise SystemExit(run(cases))
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
