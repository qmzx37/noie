"""D-2 explicit Thing contracts on guarded RAM/ASGI; never live model evidence."""
import json
import os
from pathlib import Path
import sys


def run(extend_cases=None):
    out, subject, requested = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]
    sys.path.insert(0, str(subject / 'backend/evals'))
    from proposal_view_tests import build
    Base = build(subject)
    import hashlib
    import importlib
    import traceback
    import unittest
    from contextlib import ExitStack
    from unittest.mock import patch
    from uuid import UUID, uuid4
    from sqlalchemy import event, select
    import database
    import main
    import relationship_regression as safety
    import chat_agent_integration_service as integration
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from agent.schemas import OrchestratorResult
    from models import (AgentAction, Message, Activity, ObjectMention, ObjectIdentity, ObjectAlias,
                        ObjectMentionIdentityLink, Recommendation, DailyLifeEvent, GoalProgressEvent)

    class Fixture(Base):
        def setUp(self):
            super().setUp()
            for name in ('save_object_mention_executor', 'create_object_identity_executor', 'thing_management_executor','thing_transition_executor','thing_report_executor'):
                try:
                    module = importlib.import_module('agent.' + name)
                except ModuleNotFoundError as error:
                    if error.name != 'agent.' + name:
                        raise
                    continue
                self.stack.enter_context(patch.object(module, 'SessionLocal', self.factory))
            self.stack.enter_context(patch.dict(os.environ, NOIE_ACTIVITY_RECORDER_ENABLED='true',
                NOIE_OBJECT_MENTION_ENABLED='true', NOIE_OBJECT_IDENTITY_ENABLED='true',
                NOIE_AUTH_ENABLED='true', NOIE_RATE_LIMIT_ENABLED='false'))
            original = self.app
            self.app = main.app
            self.stack.enter_context(patch.dict(main.app.dependency_overrides, {
                **original.dependency_overrides, require_core_principal: lambda: self.principal,
                main.resolve_auth_principal: lambda: self.principal}))
            self.observations = []

        def request(self, path, body, expected=200):
            import time
            started=time.perf_counter()
            sql = []
            def observe(conn, cursor, statement, *args):
                sql.append(statement.split()[0].upper())
            event.listen(self.engine, 'before_cursor_execute', observe)
            try:
                response = self.call('POST', path, body)
            finally:
                event.remove(self.engine, 'before_cursor_execute', observe)
            self.observations.append(dict(path=path, request=body, http=response.status_code,
                response=response.json(), SQL=len(sql), DML=sum(op in ('INSERT', 'UPDATE', 'DELETE') for op in sql),elapsed_ms=round((time.perf_counter()-started)*1000,2)))
            self.assertEqual(response.status_code, expected, response.text)
            return response.json()

        def fingerprint(self):
            with self.factory() as db:
                rows = {t.name: sorted([dict(r) for r in db.execute(t.select()).mappings()],
                    key=lambda r: str(r.get('id', ''))) for t in database.Base.metadata.sorted_tables}
            return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()

        def chat(self, text):
            view = dict(primary_axis=dict(like='Mid', dislike='Low'),
                emotion_axis={a:'Low' for a in 'FADJCGTR'}, state_summary='합성 상태')
            analysis = dict(input=text, user_view=view, admin_view=dict(primary_axis=dict(like=.4, dislike=.1),
                emotion_axis={a:.1 for a in 'FADJCGTR'}), source='rule_based')
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, NOIE_LV4_PRODUCTION_ENABLED='false', NOIE_LV4_SHADOW_ENABLED='0'))
                stack.enter_context(patch.object(main, 'analyze_text', return_value=(analysis, 'rule_based')))
                stack.enter_context(patch.object(main, 'generate_chat_reply_with_openai', return_value='말씀하신 내용을 확인했어요.'))
                stack.enter_context(patch.object(main, 'retrieve_relevant_memories_safe', return_value=[]))
                stack.enter_context(patch.object(integration, 'retrieve_relevant_memories_safe', return_value=[]))
                stack.enter_context(patch.object(integration, 'orchestrate_with_openai', return_value=OrchestratorResult(needs_action=False, actions=[])))
                stack.enter_context(patch.object(main, 'prepare_chat_recommendation', integration.prepare_chat_recommendation))
                stack.enter_context(patch.object(main, 'run_chat_agent_integration', integration.run_chat_agent_integration))
                stack.enter_context(patch.object(main, 'run_memory_extraction_background', return_value=None))
                stack.enter_context(patch.object(main, 'schedule_shadow', return_value=None))
                result = self.request('/chat', dict(text=text, conversation_id=str(self.cid), request_id=str(uuid4())))
            return result['user_message_id']

        def plan(self, intent, arguments, message_id, expected=201):
            daily = intent == 'record_daily_trace'
            plans = self.request('/agent/tool-plan', dict(actions=[dict(type='daily_life' if daily else 'object',
                intent=intent, mode='record' if daily else 'execute', reason='Explicit synthetic user selection',
                confidence=.95, requires_confirmation=False, execution_order=1, arguments=arguments)]))['plans']
            result = self.request('/agent/actions/plan', dict(user_id=str(self.uid), conversation_id=str(self.cid),
                message_id=message_id, plans=plans), expected)
            return result[0] if expected == 201 else result

        def confirm(self, action):
            return self.request(f"/agent/actions/{action['action_id']}/confirm", dict(user_id=str(self.uid),
                confirmation_id=action['confirmation_id']))

        def execute(self, action, expected='completed'):
            result = self.request(f"/agent/actions/{action['action_id']}/execute", dict(user_id=str(self.uid)))
            self.assertEqual(result['action']['status'], expected, result)
            return result

        def approved(self, intent, args, mid):
            action = self.plan(intent, args, mid)
            self.assertEqual(action['status'], 'pending_confirmation')
            before = self.fingerprint()
            self.request(f"/agent/actions/{action['action_id']}/execute", dict(user_id=str(self.uid)), 409)
            self.assertEqual(self.fingerprint(), before)
            return self.execute(self.confirm(action))

        def mention(self):
            mid = self.chat('기타 연습했어')
            before = len(self.rows(Activity))
            daily = self.plan('record_daily_trace', dict(summary='기타 연습했어', category=None), mid)
            self.execute(daily)
            activities = [r for r in self.rows(Activity) if str(r.message_id) == mid]
            self.assertEqual(len(activities), 1)
            self.assertEqual(len(self.rows(Activity)), before + 1)
            result = self.approved('save_object_mention', dict(activity_id=str(activities[0].id), kind='thing',
                label='기타', source_span=dict(start=0, end=2)), mid)
            return mid, result['action']['result']['data']['mention_id'], str(activities[0].id)

        def identity(self, alias='연습용 기타'):
            mid, mention, activity = self.mention()
            result = self.approved('create_object_identity_from_mention', dict(mention_id=mention,
                alias=alias, naming_basis='user_label'), mid)
            return mid, result['action']['result']['data'], result['action']

        def read(self, identity):
            before = self.fingerprint()
            value = self.request('/objects/things/read', dict(identity_id=identity))
            self.assertEqual(self.observations[-1]['DML'], 0)
            self.assertEqual(before, self.fingerprint())
            return value

    def source_chain(c):
        mid, ids, action = c.identity()
        value = c.read(ids['identity_id'])
        c.assertEqual(value['reference']['identity_id'], ids['identity_id'])
        with c.factory() as db:
            link = db.get(ObjectMentionIdentityLink, UUID(ids['link_id']))
            mention = db.get(ObjectMention, link.mention_id)
            activity = db.get(Activity, mention.activity_id)
            c.assertEqual((str(mention.message_id), str(activity.message_id)), (mid, mid))
        before = c.fingerprint()
        replay = c.execute(action)
        c.assertFalse(replay['executor_called'])
        c.assertEqual(replay['action']['result'], action['result'])
        c.assertEqual(c.fingerprint(), before)

    def same_names(c):
        _, first, _ = c.identity('연습용')
        _, second, _ = c.identity('연습용')
        c.assertNotEqual(first['identity_id'], second['identity_id'])
        before = c.fingerprint()
        catalog = c.request('/objects/things/search', dict(query='연습용'))
        c.assertEqual({r['identity_id'] for r in catalog['identities']}, {first['identity_id'], second['identity_id']})
        c.assertEqual(c.fingerprint(), before)
        for ids in (first, second):
            c.assertEqual(c.read(ids['identity_id'])['links'][0]['link_id'], ids['link_id'])

    def aliases(c):
        mid, ids, creation = c.identity()
        identity = ids['identity_id']
        mid = c.chat('이 기타의 별칭을 연습 도구로 정할게.')
        added = c.approved('add_thing_identity_alias', dict(identity_id=identity, expected_revision=1,
            alias='연습 도구', naming_basis='user_label'), mid)
        alias = added['action']['result']['data']['record_id']
        c.assertEqual(c.read(identity)['reference']['primary_alias'], '연습용 기타')
        c.approved('set_thing_primary_alias', dict(identity_id=identity, expected_revision=2, alias_id=alias), mid)
        c.assertEqual(c.read(identity)['reference']['primary_alias'], '연습 도구')
        c.assertEqual(len(c.rows(ObjectIdentity)), 1)
        c.assertEqual(len(c.rows(ObjectAlias)), 2)
        old = c.execute(creation)
        c.assertEqual(old['action']['result'], creation['result'])

    def subsequent_link(c):
        _, ids, _ = c.identity()
        mid, mention, _ = c.mention()
        c.assertEqual(len(c.rows(ObjectMentionIdentityLink)), 1)
        c.approved('link_thing_identity_mention', dict(identity_id=ids['identity_id'], mention_id=mention,
            expected_revision=1), mid)
        c.assertEqual(len(c.read(ids['identity_id'])['links']), 2)
        c.assertEqual(len(c.rows(ObjectIdentity)), 1)

    def correction(c):
        _, ids, _ = c.identity()
        def save(text, value, revision, previous):
            mid = c.chat(text)
            start = text.index(value)
            return c.approved('record_thing_detail', dict(identity_id=ids['identity_id'], expected_revision=revision,
                field='model', value=value, evidence_span=dict(start=0,end=len(text)),
                value_span=dict(start=start,end=start+len(value)), supersedes_record_id=previous), mid)
        first = save('모델은 G1이야.', 'G1', 1, None)
        save('정정할게. 모델은 G2야.', 'G2', 2, first['action']['result']['data']['record_id'])
        details = c.read(ids['identity_id'])['information']['details']
        c.assertEqual([(r['value'], r['is_current'], r['knowledge_status']) for r in details],
            [('G1',False,'user_reported'), ('G2',True,'user_reported')])

    def owner(c):
        _, ids, _ = c.identity()
        before = c.fingerprint()
        c.principal = AuthPrincipal(c.oid)
        foreign = c.request('/objects/things/read', dict(identity_id=ids['identity_id']), 404)
        empty = c.request('/objects/things/search', dict(query='연습용 기타'))
        c.assertEqual(empty['identities'], [])
        c.assertEqual(empty['mentions'], [])
        c.assertEqual(empty['pending'], [])
        invalid = c.request('/objects/things/read', dict(identity_id=str(uuid4())), 404)
        c.assertEqual(foreign, invalid)
        c.assertEqual(c.fingerprint(), before)

    def nonfacts(c):
        texts = ['기타를 사고 싶어.', '친구의 기타가 고장 났어.', '기타가 고장 나면 어떻게 해?',
                 '그걸 수리했어.', '기타를 처분했어.']
        for text in texts:
            c.chat(text)
        for model in (AgentAction, Activity, ObjectMention, ObjectIdentity, ObjectAlias, ObjectMentionIdentityLink, DailyLifeEvent):
            c.assertEqual(c.rows(model), [])
        c.observations.append(dict(scope='Correct no-action replay, NOT NLP classification or physical ownership proof'))

    def recovery(c):
        _, ids, _ = c.identity()
        from agent import executor_service as common
        executing = importlib.import_module('agent.thing_management_executor')
        def plan(label, revision):
            mid = c.chat('이 기타의 별칭을 정할게.')
            return c.confirm(c.plan('add_thing_identity_alias', dict(identity_id=ids['identity_id'],
                expected_revision=revision, alias=label, naming_basis='user_label'), mid))
        action = plan('복구 전', 1)
        def fail(ctx):
            def hook():
                raise RuntimeError('synthetic-before-commit')
            return executing.thing_management_executor(ctx, before_commit=hook)
        with patch.object(common, 'get_executor', return_value=fail):
            c.execute(action, 'failed')
        c.assertEqual(len(c.rows(ObjectAlias)), 1)
        c.assertEqual(c.read(ids['identity_id'])['revision'], 1)
        c.execute(action)
        c.assertEqual(len(c.rows(ObjectAlias)), 2)
        action = plan('응답 복구', 2)
        with patch.object(common, '_finish_success', side_effect=RuntimeError('synthetic-finalize-loss')):
            c.execute(action, 'failed')
        c.assertEqual(len(c.rows(ObjectAlias)), 3)
        done = c.execute(action)
        c.assertTrue(done['action']['result']['data']['reused'])
        before = c.fingerprint()
        c.execute(action)
        c.assertEqual(c.fingerprint(), before)
        c.assertEqual(c.read(ids['identity_id'])['revision'], 3)

    def usage(c):
        mid, ids, _ = c.identity('기타')
        activity = next(r for r in c.rows(Activity) if str(r.message_id) == mid)
        arguments = dict(identity_id=ids['identity_id'], expected_revision=1, label='기타',
            source_span=dict(start=0,end=2), behavior_span=dict(start=3,end=7), activity_id=str(activity.id))
        c.approved('link_thing_usage_experience', arguments, mid)
        experiences = c.read(ids['identity_id'])['information']['experiences']
        c.assertEqual(experiences, [dict(action='연습', basis='user_reported')])
        for text in ('기타로 연습 안 했어', '친구가 기타로 연습했어', '기타로 연습할까?', '기타로 연습할 거야'):
            source = c.chat(text)
            start = text.index('기타')
            args = dict(identity_id=ids['identity_id'], expected_revision=2, label='기타',
                source_span=dict(start=start,end=start+2), behavior_span=dict(start=start+4,end=len(text)), activity_id=None)
            before = c.fingerprint()
            c.plan('link_thing_usage_experience', args, source, 400)
            c.assertEqual(c.fingerprint(), before)
        c.assertEqual(c.read(ids['identity_id'])['information']['experiences'], experiences)

    def stale_approval(c):
        mid, ids, _ = c.identity()
        first = c.plan('add_thing_identity_alias', dict(identity_id=ids['identity_id'], expected_revision=1,
            alias='이전 승인', naming_basis='temporary'), mid)
        c.approved('add_thing_identity_alias', dict(identity_id=ids['identity_id'], expected_revision=1,
            alias='현재 승인', naming_basis='temporary'), mid)
        before = c.fingerprint()
        c.request(f"/agent/actions/{first['action_id']}/confirm", dict(user_id=str(c.uid),
            confirmation_id=first['confirmation_id']), 409)
        c.assertEqual(c.fingerprint(), before)
        c.assertEqual(c.read(ids['identity_id'])['revision'], 2)

    def focused_regressions(c):
        selections = {
            ('run_security_object_action_scope_tests', 'ObjectActionScopeTests'): [
                'test_rebound_source_owner_hides_action_detail', 'test_rebound_source_owner_hides_action_list',
                'test_rebound_source_owner_denies_confirmation_as_missing'],
            ('run_security_thing_management_tests', 'ThingManagementTests'): [
                'test_gateway_denies_wrong_domain_mode_and_argument_tool',
                'test_mention_linked_elsewhere_is_not_moved', 'test_foreign_alias_cannot_become_primary',
                'test_same_revision_different_actions_require_new_confirmation',
                'test_changed_arguments_after_confirmation_is_denied', 'test_flag_off_denies_all_new_tools',
                'test_stale_attempt_cannot_write_all_tools', 'test_corrupt_history_receipt_is_denied',
                'test_source_content_changed_after_approval_is_denied',
                'test_primary_mid_switch_failure_restores_previous_primary'],
            ('run_security_thing_information_tests', 'ThingInformationTests'): [
                'test_unknown_is_not_inferred', 'test_missing_predecessor_is_rejected',
                'test_wrong_predecessor_is_rejected', 'test_other_field_predecessor_is_rejected',
                'test_detail_outside_evidence_is_rejected', 'test_usage_wrong_activity_is_rejected',
                'test_cross_account_read_is_rejected', 'test_private_input_is_rejected_without_log',
                'test_changed_saved_source_blocks_read', 'test_read_contains_no_raw_source_or_metadata',
                'test_finalize_loss_is_hidden_until_safe_receipt_retry',
                'test_before_commit_rollback_and_retry_both_tools']}
        rows = []
        for (module, klass), methods in selections.items():
            cls = getattr(importlib.import_module('evals.' + module), klass)
            for name in methods:
                result = unittest.TestResult()
                cls(name).run(result)
                rows.append(dict(id=module+'.'+klass+'.'+name, status='PASS' if result.wasSuccessful() else 'FAIL',
                    errors=[detail for _,detail in result.failures + result.errors]))
        c.observations.append(dict(existing_tests=rows))
        c.assertTrue(all(row['status'] == 'PASS' for row in rows), rows)

    def approval_message_change(c):
        _, ids, _ = c.identity()
        mid = c.chat('이 기타의 별칭을 연습 도구로 정할게.')
        action = c.plan('add_thing_identity_alias', dict(identity_id=ids['identity_id'], expected_revision=1,
            alias='연습 도구', naming_basis='user_label'), mid)
        # Deliberate RAM fault injection; the API itself must not rewrite the original.
        with c.factory() as db:
            db.get(Message, UUID(mid)).content = '별칭을 바꾸지 않을게.'
            db.commit()
        before = c.fingerprint()
        c.request(f"/agent/actions/{action['action_id']}/confirm", dict(user_id=str(c.uid),
            confirmation_id=action['confirmation_id']), 409)
        c.assertEqual(c.fingerprint(), before)
        c.assertEqual(len(c.rows(ObjectAlias)), 1)

    def changed_completed_request(c):
        _, ids, _ = c.identity()
        mid = c.chat('이 기타의 별칭을 연습 도구로 정할게.')
        saved = c.approved('add_thing_identity_alias', dict(identity_id=ids['identity_id'], expected_revision=1,
            alias='연습 도구', naming_basis='user_label'), mid)
        c.assertEqual(c.read(ids['identity_id'])['revision'], 2)
        with c.factory() as db:
            db.get(Message, UUID(mid)).content = '앞선 별칭 요청을 철회할게.'
            db.commit()
        before = c.fingerprint()
        c.request('/objects/things/read', dict(identity_id=ids['identity_id']), 404)
        c.request(f"/agent/actions/{saved['action']['action_id']}/execute", dict(user_id=str(c.uid)), 409)
        c.assertEqual(c.fingerprint(), before)
        c.assertEqual(len(c.rows(ObjectAlias)), 2, 'Invalidated source must not delete existing history')

    def common_impact(c):
        rows = []
        for domain, scenario in [('D','plan_normal'), ('D','plan_message'), ('D','cache_normal'), ('G','cache_normal')]:
            nested = Base('test_PV05_current_user_report_not_relabelled_as_proposal')
            try:
                nested.setUp()
                with patch.dict(os.environ, NOIE_ACTIVITY_RECORDER_ENABLED='false',
                        NOIE_OBJECT_MENTION_ENABLED='false', NOIE_OBJECT_IDENTITY_ENABLED='false'):
                    nested.c_case(domain, scenario)
                rows.append(dict(domain=domain, scenario=scenario, status='PASS'))
            finally:
                nested.tearDown()
                nested.doCleanups()
        c.observations.append(dict(common_impact=rows))

    cases = dict(D01=source_chain, D02=same_names, D03=aliases, D04=subsequent_link,
                 D05=correction, D06=owner, D07=nonfacts, D08=recovery, D09=usage, D10=stale_approval,
                 D11=approval_message_change, D12=changed_completed_request, R01=focused_regressions, R02=common_impact)
    if extend_cases:
        cases=extend_cases(cases,locals())
    requested = requested or list(cases)
    results = []
    for key in requested:
        c = Fixture('test_PV05_current_user_report_not_relabelled_as_proposal')
        error = None
        try:
            c.setUp()
            cases[key](c)
            c.assertEqual(len(c.rows(Recommendation)),getattr(c,'expected_recommendations',0))
            c.assertEqual(c.rows(GoalProgressEvent), [])
        except Exception:
            error = traceback.format_exc()
        finally:
            if hasattr(c, 'stack'):
                c.tearDown()
                c.doCleanups()
        results.append(dict(id=key, status='FAIL' if error else 'PASS', error=error,
            observations=getattr(c, 'observations', [])))
        print(key, results[-1]['status'], flush=True)
    (out/'EVIDENCE.json').write_text(json.dumps(dict(subject=str(subject), results=results,
        guards=safety.SAFE, actual_model='NOT_RUN', scope='Actual product RAM/ASGI with synthetic callbacks'),
        ensure_ascii=False, indent=2), encoding='utf8')
    return int(any(r['status'] != 'PASS' for r in results))


if __name__ == '__main__':
    if '--child' in sys.argv:
        raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
