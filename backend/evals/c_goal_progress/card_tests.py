"""Real internal GP24 coordinator on the preserved FK-enabled RAM fixture."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
import progress_tests as original
from sqlalchemy import event, select
from models import AgentAction, GoalDailyLink, Message, DailyLifeEvent
from auth_context import AuthPrincipal
from agent import goal_progress_card_service as card, executor_service as common
from agent import goal_progress_service as service, goal_progress_executor as executor
from agent import goal_daily_link_executor as link_executor
from agent.executor_registry import get_executor, register_executor


class Cases(original.Cases):
    def setUp(self):
        super().setUp()
        self.gid,self.did,_,_=self.c_pair()
        self.configure()

    def card_preview(self, *, request=None, effects=None, completion_choice=None):
        return card.preview_card(self.factory,self.principal,request or uuid4(),self.gid,self.did,
            effects if effects is not None else [dict(kind='apply',daily_life_event_id=self.did,
                performed_on='2026-11-01',quantity_after='20',unit='page',user_reported_performed=True)],
            completion_choice=completion_choice)

    def prepared(self, **kw):
        p=self.card_preview(**kw)
        return p,card.prepare_card(self.factory,self.principal,p)

    def confirmed(self, **kw):
        p,r=self.prepared(**kw)
        return p,card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,r['confirmation_digest'])

    def run_card(self,p):
        return card.execute_card(self.factory,self.principal,p.request_id,p.card_digest)

    def test_new_pair_one_confirmation_and_real_resolution(self):
        p,r=self.confirmed()
        self.assertEqual(len(r['confirmations']),2)
        self.assertNotEqual(*[x['confirmation_id'] for x in r['confirmations']])
        self.assertIsNone(r['link_id'])
        args_before=p.progress.arguments.model_dump(mode='json')
        done=self.run_card(p)
        self.assertEqual(done['state'],'COMPLETED')
        self.assertEqual(done['current']['reported_total'],'20.000')
        self.assertFalse(done['atomic_across_actions'])
        self.assertEqual(done['review']['progress']['arguments'],args_before)
        with self.factory() as db:
            row=db.get(GoalDailyLink,UUID(done['link_id']))
            producer=db.get(AgentAction,row.create_action_id)
            self.assertEqual(producer.action_id,p.link_action_id)
        self.observations.update(real_coordinator=True,actual_link_resolved=True,PostgreSQL='NOT_RUN',UI='NOT_RUN')

    def test_existing_pair_reuse_and_explicit_completed_below_target(self):
        self.lid,_,_=self.linked(self.gid,self.did)
        count=self.link_count()
        effects=[dict(kind='apply',daily_life_event_id=self.did,performed_on='2026-11-01',quantity_after='20',
            unit='page',user_reported_performed=True),dict(kind='set_state',reported_state_after='completed')]
        p,r=self.confirmed(effects=effects)
        self.assertIsNone(p.link_action_id);self.assertEqual(len(r['confirmations']),1)
        done=self.run_card(p)
        self.assertEqual((done['current']['reported_total'],done['current']['reported_state']),('20.000','completed'))
        self.assertEqual(self.link_count(),count)

    def test_preview_and_get_are_readonly(self):
        before=self.fingerprint();writes=[]
        def trap(conn,cursor,statement,params,context,many):
            if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):
                writes.append(statement.split()[0]);raise AssertionError('READ_DML')
        event.listen(self.engine,'before_cursor_execute',trap)
        try:p=self.card_preview()
        finally:event.remove(self.engine,'before_cursor_execute',trap)
        self.assertEqual(self.fingerprint(),before)
        card.prepare_card(self.factory,self.principal,p)
        before=self.fingerprint()
        event.listen(self.engine,'before_cursor_execute',trap)
        try:card.get_card(self.factory,self.principal,p.request_id)
        finally:event.remove(self.engine,'before_cursor_execute',trap)
        self.assertEqual(writes,[]);self.assertEqual(before,self.fingerprint())
        self.observations.update(reader_DML=0,preview_DML=0)

    def test_unconfirmed_and_single_confirmation_cannot_execute_directly(self):
        p,r=self.prepared();before=self.link_count()
        with self.assertRaises(ValueError):self.run_card(p)
        with patch.object(service,'confirm_goal_progress',side_effect=RuntimeError('synthetic second confirmation')):
            with self.assertRaises(RuntimeError):
                card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,r['confirmation_digest'])
        with self.assertRaises(ValueError):self.run_card(p)
        with self.assertRaises(common.ExecutorConflictError):original.links.service.execute_goal_daily_operation(self.principal,p.link_action_id)

    def test_changed_display_is_rejected_before_registration(self):
        p=self.card_preview();before=self.fingerprint()
        bad=p.model_copy(deep=True);bad.progress.after_quantity='99.000'
        bad=bad.model_copy(update={'card_digest':card.digest(bad.model_dump(mode='json',exclude={'card_digest'}))})
        with self.assertRaisesRegex(card.CardError,'card_display_changed'):card.prepare_card(self.factory,self.principal,bad)
        self.assertEqual(before,self.fingerprint())

    def test_wrong_producer_pk_rejected_before_link_write(self):
        p,r=self.confirmed();before=self.link_count()
        with self.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.user_id==self.uid,AgentAction.tool_name==service.TOOL,
                AgentAction.action_id==card.identities(self.uid,p.request_id)[1]))
            row.metadata_={**row.metadata_,card.KEY:{**row.metadata_[card.KEY],'producer_pk':str(uuid4())}};db.commit()
        with self.assertRaisesRegex(card.CardError,'card_producer_pk_changed'):self.run_card(p)
        self.assertEqual(before,self.link_count())

    def test_partial_registration_is_inert_and_same_review_can_resume(self):
        p=self.card_preview();before=self.link_count()
        with patch.object(service,'prepare_goal_progress',side_effect=RuntimeError('synthetic preparation')):
            with self.assertRaises(RuntimeError):card.prepare_card(self.factory,self.principal,p)
        with self.assertRaises(common.ExecutorConflictError):original.links.service.execute_goal_daily_operation(self.principal,p.link_action_id)
        self.assertEqual(before,self.link_count())
        r=card.prepare_card(self.factory,self.principal,p)
        card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,r['confirmation_digest'])
        self.assertEqual(self.run_card(p)['state'],'COMPLETED')

    def test_progress_domain_rollback_keeps_link_and_original_data(self):
        effects=[dict(kind='apply',daily_life_event_id=self.did,performed_on='2026-11-01',quantity_after='20',
            unit='page',user_reported_performed=True),dict(kind='set_state',reported_state_after='completed')]
        p,r=self.confirmed(effects=effects);old=self.domain_rows();previous=get_executor(service.TOOL)
        def inject():raise RuntimeError('synthetic domain precommit')
        def fail(context):return executor.execute_goal_progress(context,before_commit=inject)
        register_executor(service.TOOL,fail)
        try:done=self.run_card(p)
        finally:register_executor(service.TOOL,previous)
        self.assertEqual(done['state'],'LINKED_NOT_APPLIED')
        self.assertEqual((self.view()['reported_total'],self.view()['reported_state']),('0.000','unreported'))
        self.assertEqual(self.domain_rows(),old)
        self.assertEqual(self.run_card(p)['current']['reported_state'],'completed')

    def test_old_card_after_retract_unlink_and_new_link_never_restores(self):
        p,r=self.confirmed();done=self.run_card(p);self.lid=UUID(done['link_id'])
        root=self.root()
        self.commit_preview(self.preview([self.effect('retract','0',root)]))
        self.unlink(self.lid)
        newer,_,_=self.linked(self.gid,self.did)
        old=self.run_card(p)
        self.assertEqual(old['state'],'HISTORICAL_COMPLETION')
        self.assertEqual(old['current']['reported_total'],'0.000')
        self.assertEqual(self.read(newer).status,'active');self.assertEqual(self.read(self.lid).status,'unlinked')

    def test_downward_completed_requires_choice_and_old_card_cannot_restore(self):
        effects=[dict(kind='apply',daily_life_event_id=self.did,performed_on='2026-11-01',quantity_after='20',
            unit='page',user_reported_performed=True),dict(kind='set_state',reported_state_after='completed')]
        p,r=self.confirmed(effects=effects);done=self.run_card(p)
        revise=dict(kind='revise',daily_life_event_id=self.did,performed_on='2026-11-01',quantity_after='10',
            unit='page',user_reported_performed=True,root_event_id=self.root())
        with self.assertRaisesRegex(service.GoalProgressError,'completion_choice_required'):self.card_preview(effects=[revise])
        q,s=self.confirmed(effects=[revise],completion_choice='reopen_to_in_progress')
        now=self.run_card(q)
        self.assertEqual((now['current']['reported_total'],now['current']['reported_state']),('10.000','in_progress'))
        self.assertEqual(self.run_card(p)['current']['reported_total'],'10.000')

    def test_source_change_after_confirmation_does_not_create_link(self):
        p,r=self.confirmed();before=self.link_count()
        with self.factory() as db:
            daily=db.get(DailyLifeEvent,self.did);db.get(Message,daily.message_id).content='Changed after approval';db.commit()
        with self.assertRaises(ValueError):self.run_card(p)
        done=card.get_card(self.factory,self.principal,p.request_id)
        self.assertEqual(done['state'],'NOT_EXECUTED')
        self.assertEqual(self.link_count(),before)
        self.assertEqual(self.link_count(),before)

    def test_cancel_is_terminal_without_domain_effects(self):
        p,r=self.confirmed();before=self.link_count()
        cancelled=card.cancel_card(self.factory,self.principal,p.request_id,p.card_digest)
        self.assertEqual(cancelled['state'],'CANCELLED')
        with self.assertRaises(ValueError):self.run_card(p)
        self.assertEqual(self.link_count(),before);self.assertEqual(self.view()['reported_total'],'0.000')

    def test_changed_review_or_request_is_rejected(self):
        p,r=self.prepared()
        bad=p.model_copy(deep=True);bad.progress.arguments.effects[0].quantity_after='99.000'
        with self.assertRaises(ValueError):card.prepare_card(self.factory,self.principal,bad)
        other=self.card_preview(request=p.request_id,effects=[dict(kind='apply',daily_life_event_id=self.did,
            performed_on='2026-11-01',quantity_after='30',unit='page',user_reported_performed=True)])
        with self.assertRaises(ValueError):card.prepare_card(self.factory,self.principal,other)
        with self.assertRaises(ValueError):card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,'0'*64)
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_source_change_before_confirm_rejects(self):
        p,r=self.prepared()
        with self.factory() as db:
            daily=db.get(DailyLifeEvent,self.did);db.get(Message,daily.message_id).content='Changed synthetic source';db.commit()
        with self.assertRaises(ValueError):card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,r['confirmation_digest'])
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_foreign_principal_and_cross_pair_input_rejected(self):
        p,r=self.prepared()
        with self.assertRaises(ValueError):card.prepare_card(self.factory,AuthPrincipal(self.oid),p)
        with self.assertRaises(ValueError):card.get_card(self.factory,AuthPrincipal(self.oid),p.request_id)
        _,other,_,_=self.c_pair()
        with self.assertRaises(ValueError):self.card_preview(effects=[dict(kind='apply',daily_life_event_id=other,
            performed_on='2026-11-01',quantity_after='20',unit='page',user_reported_performed=True)])

    def test_duplicate_confirm_execute_and_persistent_retry_no_extra_effect(self):
        p,r=self.confirmed();done=self.run_card(p);before=self.fingerprint()
        card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,r['confirmation_digest'])
        again=self.run_card(p)
        self.assertEqual(again['event_ids'],done['event_ids']);self.assertEqual(before,self.fingerprint())
        self.assertEqual(card.prepare_card(self.factory,self.principal,p)['event_ids'],done['event_ids'])

    def test_link_failure_progress_not_started(self):
        p,r=self.confirmed();previous=get_executor('link_goal_daily')
        def fail(context):raise RuntimeError('synthetic link failure')
        register_executor('link_goal_daily',fail)
        try:done=self.run_card(p)
        finally:register_executor('link_goal_daily',previous)
        self.assertEqual(done['state'],'LINK_FAILED_PROGRESS_NOT_RUN')
        self.assertEqual(next(x for x in done['steps'] if x['tool']==service.TOOL)['attempt_count'],0)
        self.assertEqual(self.run_card(p)['state'],'COMPLETED')

    def test_link_committed_finalize_failure_then_explicit_retry(self):
        p,r=self.confirmed();finish=common._finish_success
        def fail(lease,result):
            if lease.tool_name=='link_goal_daily':raise RuntimeError('synthetic link finalize')
            return finish(lease,result)
        with patch.object(common,'_finish_success',side_effect=fail):done=self.run_card(p)
        self.assertEqual(done['state'],'LINK_COMMITTED_FINALIZE_FAILED')
        link=done['link_id'];self.assertEqual(done['current']['reported_total'],'0.000')
        retried=self.run_card(p)
        self.assertEqual(retried['state'],'COMPLETED');self.assertEqual(retried['link_id'],link)

    def test_link_success_progress_failure_then_explicit_retry(self):
        p,r=self.confirmed();previous=get_executor(service.TOOL)
        def fail(context):raise RuntimeError('synthetic progress failure')
        register_executor(service.TOOL,fail)
        try:done=self.run_card(p)
        finally:register_executor(service.TOOL,previous)
        self.assertEqual(done['state'],'LINKED_NOT_APPLIED');link=done['link_id']
        retried=self.run_card(p)
        self.assertEqual(retried['state'],'COMPLETED');self.assertEqual(retried['link_id'],link)
        self.assertEqual(retried['current']['reported_total'],'20.000')

    def test_progress_committed_finalize_failure_no_double_apply(self):
        p,r=self.confirmed();finish=common._finish_success
        def fail(lease,result):
            if lease.tool_name==service.TOOL:raise RuntimeError('synthetic progress finalize')
            return finish(lease,result)
        with patch.object(common,'_finish_success',side_effect=fail):done=self.run_card(p)
        self.assertEqual(done['state'],'APPLIED_FINALIZE_PENDING')
        self.assertEqual(done['current']['reported_total'],'20.000')
        retry=self.run_card(p)
        self.assertEqual(retry['event_ids'],done['event_ids']);self.assertEqual(retry['current']['reported_total'],'20.000')

    def test_effect_limit_rejected_before_registration_or_link(self):
        before=self.fingerprint()
        effects=[dict(kind='set_state',reported_state_after='completed') for _ in range(33)]
        with self.assertRaises(ValueError):self.card_preview(effects=effects)
        self.assertEqual(self.fingerprint(),before)

    def test_removed_card_metadata_does_not_bypass_pair_guard(self):
        p,r=self.confirmed()
        with self.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==p.link_action_id))
            row.metadata_={k:v for k,v in row.metadata_.items() if k!=card.KEY};db.commit()
        with self.assertRaises(common.ExecutorConflictError):original.links.service.execute_goal_daily_operation(self.principal,p.link_action_id)

    def test_corrupt_completed_link_receipt_is_not_successful_read(self):
        p,r=self.confirmed();self.run_card(p)
        with self.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==p.link_action_id))
            row.result={'outcome':'goal_daily_linked','data':{'link_id':str(uuid4())}};db.commit()
        with self.assertRaises(ValueError):card.get_card(self.factory,self.principal,p.request_id)

    def test_corrupt_completed_progress_receipt_is_not_successful_read(self):
        p,r=self.confirmed();self.run_card(p)
        with self.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==card.identities(self.uid,p.request_id)[1]))
            row.result={'outcome':'goal_progress_applied','data':{'event_ids':[]}};db.commit()
        with self.assertRaises(ValueError):card.get_card(self.factory,self.principal,p.request_id)

    def test_existing_public_action_routes_cannot_expose_card_actions(self):
        from agent.action_router import get_action_by_id
        from fastapi import HTTPException
        p,r=self.confirmed()
        for item in r['confirmations']:
            with self.factory() as db:
                with self.assertRaises(HTTPException):get_action_by_id(UUID(item['action_id']),self.uid,self.principal,db)
            with self.assertRaises(HTTPException):common.execute_action(UUID(item['action_id']),self.uid)

    def test_initial_definition_apply_and_completed_in_one_card(self):
        self.gid,self.did,_,_=self.c_pair()
        effects=[dict(kind='configure'),dict(kind='apply',daily_life_event_id=self.did,
            performed_on='2026-11-01',quantity_after='20',unit='page',user_reported_performed=True),
            dict(kind='set_state',reported_state_after='completed')]
        p=card.preview_card(self.factory,self.principal,uuid4(),self.gid,self.did,effects,definition=original.DEFINITION)
        r=card.prepare_card(self.factory,self.principal,p)
        card.confirm_card(self.factory,self.principal,p.request_id,p.card_digest,r['confirmation_digest'])
        done=self.run_card(p)
        self.assertEqual((done['current']['reported_total'],done['current']['reported_state']),('20.000','completed'))
        self.assertEqual(p.progress.effect_count,3)

    def test_unlink_withdraw_card_retains_single_progress_atomicity(self):
        p,r=self.confirmed();done=self.run_card(p);self.lid=UUID(done['link_id'])
        self.apply('30',day='2026-11-02')
        q=card.preview_unlink_card(self.factory,self.principal,uuid4(),self.gid,self.lid)
        self.assertIsNone(q.link_action_id);self.assertEqual(q.progress.effect_count,3)
        staged=card.prepare_card(self.factory,self.principal,q)
        card.confirm_card(self.factory,self.principal,q.request_id,q.card_digest,staged['confirmation_digest'])
        previous=get_executor(service.TOOL)
        def inject():raise RuntimeError('synthetic two root rollback')
        def fail(context):return executor.execute_goal_progress(context,before_commit=inject)
        register_executor(service.TOOL,fail)
        try:failed=self.run_card(q)
        finally:register_executor(service.TOOL,previous)
        self.assertEqual((failed['current']['reported_total'],failed['link_status']),('50.000','active'))
        after=self.run_card(q)
        self.assertEqual((after['current']['reported_total'],after['link_status']),('0.000','unlinked'))
        self.assertEqual(after['state'],'COMPLETED')
        self.assertFalse(after['receipt_is_historical'])

    def test_restricted_source_hides_stored_card_display(self):
        from memory_use_policy_service import MemoryUseDenied
        p,r=self.confirmed();self.run_card(p)
        with patch.object(service,'source_view',side_effect=MemoryUseDenied('synthetic restriction')):
            result=card.get_card(self.factory,self.principal,p.request_id)
        self.assertTrue(result.get('review_redacted'))
        self.assertIsNone(result['review']['progress'])
        self.assertIsNone(result['current']['quantity_progress'])
        self.assertTrue(all(s['result'] is None for s in result['steps']))

    def test_pending_card_display_also_respects_source_restriction(self):
        from memory_use_policy_service import MemoryUseDenied
        p,r=self.prepared()
        with patch.object(service,'source_view',side_effect=MemoryUseDenied('synthetic restriction')):
            result=card.get_card(self.factory,self.principal,p.request_id)
        self.assertTrue(result.get('review_redacted'))
        self.assertIsNone(result['review']['progress'])

    def test_public_confirm_reject_execute_and_list_hide_internal_card(self):
        from fastapi import HTTPException
        from agent import action_router as routes
        from agent.action_schemas import ConfirmationRequest, ExecuteActionRequest
        p,r=self.prepared();before=self.link_count()
        for item in r['confirmations']:
            ident=UUID(item['action_id'])
            confirmation=ConfirmationRequest(user_id=self.uid,confirmation_id=UUID(item['confirmation_id']),
                preview_digest=item['preview_digest'])
            with self.factory() as db:
                with self.assertRaises(HTTPException):routes.post_confirm_action(ident,confirmation,self.principal,db)
            with self.factory() as db:
                with self.assertRaises(HTTPException):routes.post_reject_action(ident,confirmation,self.principal,db)
            with self.assertRaises(HTTPException):routes.post_execute_action(ident,ExecuteActionRequest(user_id=self.uid),self.principal)
        with self.factory() as db:
            visible=routes.get_user_agent_actions(self.uid,self.principal,db)
            self.assertFalse(any(card.is_card(row) for row in visible))
        self.assertEqual(self.link_count(),before)
        self.assertTrue(all(s['status']=='pending_confirmation' for s in card.get_card(self.factory,self.principal,p.request_id)['steps']))

    def test_completed_action_without_domain_evidence_is_not_success(self):
        p,r=self.prepared()
        with self.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==card.identities(self.uid,p.request_id)[1]))
            row.status='completed';db.commit()
        with self.assertRaisesRegex(card.CardError,'card_progress_history_missing'):
            card.get_card(self.factory,self.principal,p.request_id)

    def test_changed_consumer_seal_blocks_before_predecessor_writes(self):
        p,r=self.confirmed();before=self.link_count()
        with self.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==card.identities(self.uid,p.request_id)[1]))
            seal={**row.metadata_[service.PREVIEW_KEY],'arguments_sha256':'0'*64}
            row.metadata_={**row.metadata_,service.PREVIEW_KEY:seal};db.commit()
        with self.assertRaises(ValueError):self.run_card(p)
        self.assertEqual(self.link_count(),before)

    def test_post_execute_observation_failure_is_unknown_not_zero_or_rollback(self):
        p,r=self.confirmed()
        with patch.object(card,'get_card',side_effect=service.GoalProgressError('history_integrity_invalid')):
            result=self.run_card(p)
        self.assertEqual(result['state'],'UNKNOWN')
        self.assertIsNone(result['current']);self.assertIsNone(result['progress_domain_committed'])
        self.assertEqual(self.view()['reported_total'],'20.000')


if __name__=='__main__':
    names=sys.argv[2:] or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    result=original.prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Cases(n) for n in names).run(result)
    done={r['case'] for r in result.rows}
    result.rows.extend(dict(case=n,status='NOT_RUN') for n in names if n not in done)
    counts={s:sum(r['status']==s for r in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    report=dict(cases=result.rows,counts=counts,safety=original.prior.SAFE,scope='GP24_INTERNAL_RAM_NOT_HTTP_UI_NATIVE',automatic_retries=0)
    path=original.links.original.ROOT/'results'/f'{sys.argv[1]}.json'
    with path.open('x',encoding='utf8') as stream:json.dump(report,stream,ensure_ascii=True,indent=2)
    print(json.dumps(dict(counts=counts,safety=original.prior.SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
