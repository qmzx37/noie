"""Progress contract cases on the preserved synthetic SQLite/Mock fixtures."""
import contextlib
from datetime import date, datetime, timezone
from decimal import Decimal
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import UUID,uuid4
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'c_goal_daily_links'))
import link_tests as links
prior=links.prior
from sqlalchemy import event,insert,select
from sqlalchemy.exc import IntegrityError
from models import AgentAction,Conversation,DreamGoal,DailyLifeEvent,GoalDailyLink,Message,User
from models.goal_progress_spec import GoalProgressSpec
from models.goal_progress_event import GoalProgressEvent
from agent import goal_progress_service as service
from agent import goal_progress_executor as executor
from agent.goal_progress_schemas import ProgressArguments,ProgressEffect,quantity

DEFINITION=dict(target_quantity='100',unit='page',period_start='2026-01-01',period_end='2026-12-31',timezone='UTC')


class Cases(links.Cases):
    def setUp(self):
        super().setUp()
        import database
        database.Base.metadata.create_all(self.engine,tables=[GoalProgressSpec.__table__,GoalProgressEvent.__table__])
        self.stack.enter_context(patch.object(executor,'SessionLocal',self.factory))
        self.gid,self.did,_,_=self.c_pair()
        self.lid,_,_=self.linked(self.gid,self.did)

    def preview(self,effects=None,definition=None,**kw):
        return service.preview_goal_progress(self.factory,self.principal,self.gid,
            effects or [dict(kind='configure')],definition=definition,**kw)

    def commit_preview(self,preview,*,request=None):
        with self.factory() as db:
            action=service.prepare_goal_progress(db,self.principal,request or uuid4(),preview.arguments)
        with self.factory() as db:
            service.confirm_goal_progress(db,self.principal,action.action_id,action.confirmation_id,preview.arguments.evidence_digest)
        outcome=service.execute_goal_progress(self.principal,action.action_id)
        self.assertEqual(outcome.action.status,'completed',outcome.action.error_message)
        return outcome.action

    def configure(self,**kw):
        return self.commit_preview(self.preview(definition={**DEFINITION,**kw}))

    def effect(self,kind='apply',value='20',root=None,day='2026-11-01',**kw):
        return dict(kind=kind,daily_life_event_id=self.did,performed_on=day,link_id=self.lid,
            quantity_after=value,unit='page',root_event_id=root,user_reported_performed=True,**kw)

    def apply(self,value='20',**kw):
        return self.commit_preview(self.preview([self.effect(value=value,**kw)]))

    def view(self):
        return service.get_goal_progress(self.factory,self.principal,self.gid)

    def root(self):
        return UUID(self.view()['contributions'][0]['root_event_id'])

    def test_GP01_normal_quantity(self):
        before=self.domain_rows()
        self.configure();self.apply()
        view=self.view()
        self.assertEqual((view['reported_total'],view['quantity_progress']['percent']),('20.000','20.0'))
        self.assertEqual(view['reported_state'],'unreported');self.assertFalse(view['independently_verified'])
        self.assertEqual(self.domain_rows(),before)

    def test_GP02_ambiguous_report_has_no_progress(self):
        self.assertEqual(self.view()['status'],'not_configured')
        for values in (dict(kind='apply'),{**self.effect(),'user_reported_performed':False}):
            with self.assertRaises(ValueError): ProgressEffect.model_validate(values)
        with self.factory() as db:self.assertEqual(list(db.scalars(select(GoalProgressEvent))),[])

    def test_GP03_unit_and_period_reject(self):
        self.configure()
        for e in ({**self.effect(),'unit':'minute'},self.effect(day='2027-01-01')):
            with self.assertRaises(service.GoalProgressError):self.preview([e])
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_GP04_replay_and_changed_request(self):
        self.configure();a=self.apply();before=self.view()
        replay=service.execute_goal_progress(self.principal,a.action_id)
        self.assertFalse(replay.executor_called);self.assertEqual(self.view(),before)
        args=ProgressArguments.model_validate(a.arguments)
        args.effects[0].quantity_after='30.000'
        request=UUID(a.metadata_[service.PREVIEW_KEY]['request_id'])
        with self.factory() as db:
            with self.assertRaises(service.GoalProgressError):service.prepare_goal_progress(db,self.principal,request,args)

    def test_GP05_source_changed_before_confirmation(self):
        self.configure();preview=self.preview([self.effect()])
        with self.factory() as db:
            action=service.prepare_goal_progress(db,self.principal,uuid4(),preview.arguments)
        with self.factory() as db:
            mid=db.get(DailyLifeEvent,self.did).message_id;db.get(Message,mid).content='Changed synthetic source';db.commit()
        with self.factory() as db:
            with self.assertRaises(links.ActionConflictError):service.confirm_goal_progress(db,self.principal,action.action_id,action.confirmation_id,preview.arguments.evidence_digest)
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_GP06_absolute_correction_preserves_records(self):
        self.configure();self.apply();root=self.root();before=self.domain_rows()
        preview=self.preview([self.effect('revise','10',root)])
        self.assertEqual((preview.before_quantity,preview.after_quantity),('20.000','10.000'))
        self.commit_preview(preview);self.assertEqual(self.view()['quantity_progress']['percent'],'10.0')
        self.assertEqual(self.domain_rows(),before)
        with self.factory() as db:self.assertEqual(len(list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.root_event_id==root)))),2)

    def test_GP07_unlink_only_and_atomic_withdraw(self):
        self.configure();self.apply();self.unlink(self.lid)
        self.assertEqual(self.view()['reported_total'],'20.000');self.assertFalse(self.view()['needs_review'])
        self.commit_preview(self.preview([self.effect('retract','0',self.root())]))
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_GP08_old_receipt_after_withdrawal(self):
        self.configure();old=self.apply()
        preview=service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid)
        self.commit_preview(preview)
        replay=service.execute_goal_progress(self.principal,old.action_id)
        self.assertFalse(replay.executor_called);self.assertEqual(self.view()['reported_total'],'0.000')
        self.assertEqual(self.read(self.lid).status,'unlinked')

    def test_GP09_new_link_generation_explicit_revision(self):
        self.configure();old=self.apply();root=self.root()
        self.commit_preview(service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid))
        old_link=self.lid;self.lid,_,_=self.linked(self.gid,self.did)
        self.commit_preview(self.preview([self.effect('revise','5',root)]))
        self.assertEqual(self.view()['reported_total'],'5.000')
        self.assertFalse(service.execute_goal_progress(self.principal,old.action_id).executor_called)
        self.assertEqual((self.read(old_link).status,self.read(self.lid).status),('unlinked','active'))

    def test_GP10_completed_downward_choices(self):
        self.configure();self.apply('100')
        self.commit_preview(self.preview([dict(kind='set_state',reported_state_after='completed')]))
        with self.assertRaisesRegex(service.GoalProgressError,'completion_choice_required'):
            self.preview([self.effect('revise','70',self.root())])
        self.commit_preview(self.preview([self.effect('revise','70',self.root())],completion_choice='keep_completed'))
        self.assertEqual((self.view()['reported_state'],self.view()['quantity_progress']['percent']),('completed','70.0'))
        self.commit_preview(self.preview([self.effect('revise','50',self.root())],completion_choice='reopen_to_in_progress'))
        self.assertEqual(self.view()['reported_state'],'in_progress')

    def test_GP11_stale_head_not_native_concurrency(self):
        self.configure();p=self.preview([self.effect()]);self.apply('5',day='2026-11-02')
        with self.factory() as db:
            with self.assertRaisesRegex(service.GoalProgressError,'goal_head_conflict'):service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
        self.assertEqual(self.view()['reported_total'],'5.000')
        self.observations['actual_PostgreSQL_concurrency']='NOT_RUN'

    def test_GP12_stale_bucket_revision_not_native_concurrency(self):
        self.configure();self.apply();root=self.root();p=self.preview([self.effect('revise','15',root)])
        self.commit_preview(self.preview([self.effect('retract','0',root)]))
        with self.factory() as db:
            with self.assertRaises(service.GoalProgressError):service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
        self.assertEqual(self.view()['reported_total'],'0.000')
        self.observations['actual_PostgreSQL_concurrency']='NOT_RUN'

    def test_GP13_finalize_failure_and_explicit_retry(self):
        self.configure();p=self.preview([self.effect()])
        with self.factory() as db:a=service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
        with self.factory() as db:service.confirm_goal_progress(db,self.principal,a.action_id,a.confirmation_id,p.arguments.evidence_digest)
        with patch.object(links.original.common,'_finish_success',side_effect=RuntimeError('synthetic finalize boundary')):
            self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'failed')
        self.assertEqual(self.view()['reported_total'],'20.000')
        self.assertTrue(any(x['status']=='failed' for x in self.view()['delivery']))
        before=self.view()['contributions']
        self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'completed')
        self.assertEqual(self.view()['contributions'],before)

    def test_GP14_failed_receipt_retry_after_retract(self):
        self.configure();p=self.preview([self.effect()])
        with self.factory() as db:a=service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
        with self.factory() as db:service.confirm_goal_progress(db,self.principal,a.action_id,a.confirmation_id,p.arguments.evidence_digest)
        with patch.object(links.original.common,'_finish_success',side_effect=RuntimeError('synthetic finalize boundary')):
            self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'failed')
        self.commit_preview(self.preview([self.effect('retract','0',self.root())]))
        self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'completed')
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_GP15_owner_and_internal_boundary(self):
        from auth_context import AuthPrincipal
        from fastapi import HTTPException
        self.configure()
        with self.assertRaises(HTTPException):service.get_goal_progress(self.factory,None,self.gid)
        with self.assertRaises(service.GoalProgressError):service.get_goal_progress(self.factory,AuthPrincipal(self.oid),self.gid)
        a=self.apply()
        with self.assertRaises(HTTPException):links.original.common.execute_action(a.action_id,self.uid)
        from agent.action_router import get_action_by_id
        with self.factory() as db:
            with self.assertRaises(HTTPException):get_action_by_id(a.action_id,self.uid,self.principal,db)
        from agent.action_router import get_user_agent_actions
        with self.factory() as db:
            rows=get_user_agent_actions(self.uid,self.principal,db)
        self.assertTrue(rows)
        self.assertTrue(all(not service.is_progress(row) for row in rows))

    def test_GP16_same_daily_other_goal(self):
        self.configure();self.apply()
        other,_,_,_=self.c_pair()
        lid,_,_=self.linked(other,self.did)
        old=self.gid,self.lid;self.gid,self.lid=other,lid
        self.configure();self.apply('10')
        self.assertEqual(self.view()['reported_total'],'10.000')
        self.gid,self.lid=old;self.assertEqual(self.view()['reported_total'],'20.000')

    def test_GP17_source_change_and_reconfirm(self):
        self.configure();self.apply();root=self.root()
        with self.factory() as db:
            row=db.get(DailyLifeEvent,self.did);db.get(Message,row.message_id).content='Changed synthetic report';db.commit()
        v=self.view();self.assertEqual(v['evidence_status'],'CHANGED');self.assertIsNone(v['quantity_progress']['percent'])
        self.assertEqual(v['last_approved_percent'],'20.0')
        self.commit_preview(self.preview([self.effect('reconfirm','20',root)]))
        self.assertEqual(self.view()['quantity_progress']['percent'],'20.0')

    def test_GP18_nullable_source_is_not_fabricated(self):
        action=self.c_plan('D')
        with self.factory() as db:
            from agent.action_service import persist_action_plan
            from agent.action_schemas import PersistActionPlanRequest
            saved=persist_action_plan(db,PersistActionPlanRequest(user_id=self.uid,plans=[action]))[0]
        out=links.original.common.execute_action(saved.action_id,self.uid)
        self.did=UUID(out.action.result['data']['daily_event_id']);self.lid,_,_=self.linked(self.gid,self.did)
        self.configure();self.apply()
        self.assertEqual(self.view()['evidence_status'],'UNVERIFIABLE');self.assertFalse(self.view()['independently_verified'])

    def test_GP19_definition_version_requires_zero_and_reopen(self):
        self.configure();self.apply()
        with self.assertRaisesRegex(service.GoalProgressError,'definition_change_requires_zero_balance'):
            self.preview(definition={**DEFINITION,'target_quantity':'200'})
        self.commit_preview(self.preview([self.effect('retract','0',self.root())]))
        self.configure(target_quantity='200')
        self.assertEqual((self.view()['version'],self.view()['target_quantity'],self.view()['reported_total']),(2,'200.000','0.000'))

    def test_GP20_readonly_and_corrupt_cache(self):
        self.configure();a=self.apply();dml=[]
        def trap(conn,cursor,statement,parameters,context,many):
            if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):
                dml.append(statement);raise AssertionError('READ_DML')
        event.listen(self.engine,'before_cursor_execute',trap)
        try:self.view()
        finally:event.remove(self.engine,'before_cursor_execute',trap)
        self.assertEqual(dml,[])
        with self.factory() as db:
            row=db.get(AgentAction,a.id);row.result={'outcome':'goal_progress_applied','data':{'event_ids':[],'spec_id':str(uuid4())}};db.commit()
        with self.assertRaises(service.GoalProgressError):self.view()
        self.observations['reader_DML']=0

    def test_GP21_unlink_withdraw_atomic_rollback(self):
        from agent.executor_registry import get_executor,register_executor
        self.configure();self.apply()
        p=service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid)
        old=get_executor(service.TOOL)
        def broken(context):return executor.execute_goal_progress(context,before_commit=lambda:(_ for _ in ()).throw(RuntimeError('synthetic precommit')))
        register_executor(service.TOOL,broken)
        try:
            with self.factory() as db:a=service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
            with self.factory() as db:service.confirm_goal_progress(db,self.principal,a.action_id,a.confirmation_id,p.arguments.evidence_digest)
            self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'failed')
        finally:register_executor(service.TOOL,old)
        self.assertEqual((self.view()['reported_total'],self.read(self.lid).status),('20.000','active'))
        self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'completed')
        self.assertEqual((self.view()['reported_total'],self.read(self.lid).status),('0.000','unlinked'))

    def test_GP22_explicit_state_below_target_no_automatic_completion(self):
        self.configure();self.apply('100')
        self.assertEqual(self.view()['reported_state'],'unreported')
        self.commit_preview(self.preview([self.effect('revise','20',self.root()),dict(kind='set_state',reported_state_after='completed')]))
        self.assertEqual((self.view()['reported_state'],self.view()['quantity_progress']['percent']),('completed','20.0'))

    def test_GP23_account_purge_preserves_other_owner(self):
        import database,account_lifecycle_service as lifecycle
        from auth_context import AuthPrincipal
        database.Base.metadata.create_all(self.engine)
        lifecycle.validate_inventory();self.configure();self.apply()
        saved=(self.uid,self.cid,self.principal,self.gid,self.did,self.lid)
        with self.factory() as db:
            other_conversation=uuid4();db.add(Conversation(id=other_conversation,user_id=self.oid));db.commit()
        self.uid,self.cid,self.principal=self.oid,other_conversation,AuthPrincipal(self.oid)
        self.gid,self.did,_,_=self.c_pair();self.lid,_,_=self.linked(self.gid,self.did)
        self.configure();self.apply('7');other_goal=self.gid;other_owner=self.uid
        self.uid,self.cid,self.principal,self.gid,self.did,self.lid=saved
        with self.factory() as db:
            db.get(User,self.uid).deleted_at=datetime.now(timezone.utc);db.commit()
            self.assertEqual(lifecycle.purge_deleted_account(db,self.uid),'purged')
            self.assertEqual(list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.user_id==self.uid))),[])
            self.assertEqual(list(db.scalars(select(GoalProgressSpec).where(GoalProgressSpec.user_id==self.uid))),[])
            self.assertIsNotNone(db.get(User,self.oid))
            self.assertEqual(len(list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.user_id==other_owner)))),2)
        self.assertEqual(service.get_goal_progress(self.factory,AuthPrincipal(other_owner),other_goal)['reported_total'],'7.000')

    def test_GP24_two_action_stages_not_atomic_UI(self):
        self.configure();progress=self.apply()
        with self.factory() as db:link=db.get(GoalDailyLink,self.lid);create=db.get(AgentAction,link.create_action_id)
        self.assertNotEqual(create.confirmation_id,progress.confirmation_id)
        self.assertNotEqual(create.action_id,progress.action_id)
        self.observations.update(public_UI='NOT_RUN',single_card_coordinator='NOT_IMPLEMENTED',two_domain_stages='LINK_THEN_PROGRESS_SEPARATELY_APPROVED')

    def seed_buckets(self,count):
        self.configure()
        effects=[self.effect(value='1',day=f'2026-01-{i+1:02d}') for i in range(min(count,31))]
        if count==32:effects.append(self.effect(value='1',day='2026-02-01'))
        self.commit_preview(self.preview(effects))

    def test_X01_same_bucket_increment_vs_absolute(self):
        self.configure();self.apply();root=self.root()
        p=self.preview([self.effect('revise','25',root,intent='increment',increment='5')])
        self.assertEqual((p.before_quantity,p.after_quantity),('20.000','25.000'));self.commit_preview(p)
        self.commit_preview(self.preview([self.effect('revise','5',root)]))
        self.assertEqual(self.view()['reported_total'],'5.000')
        with self.assertRaises(service.GoalProgressError):self.preview([self.effect('revise','20',root,intent='increment',increment='5')])
        with self.assertRaises(service.GoalProgressError):self.preview([self.effect()])

    def test_X02_exact_decimal_and_maximum(self):
        for value in ('NaN','Infinity','-1','1.0001','1000000000000000','1e9999'):
            with self.assertRaises(ValueError):quantity(value)
        self.assertEqual(quantity('1.0000'),'1.000')
        self.configure(target_quantity='999999999999999.999');self.apply('999999999999999.999')
        self.assertEqual(self.view()['reported_total'],'999999999999999.999')
        with self.factory() as db:self.assertEqual(db.scalar(select(GoalProgressEvent.quantity_after).where(GoalProgressEvent.kind=='apply')),Decimal('999999999999999.999'))

    def test_X03_capacity_below_limit(self):
        self.seed_buckets(30)
        p=service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid)
        self.assertEqual(p.effect_count,31);self.commit_preview(p)
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_X04_capacity_at_limit(self):
        self.seed_buckets(31)
        p=service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid)
        self.assertEqual(p.effect_count,32);self.commit_preview(p)
        self.assertEqual((self.view()['reported_total'],self.read(self.lid).status),('0.000','unlinked'))

    def test_X05_capacity_over_limit_has_no_partial_write(self):
        self.seed_buckets(32);before=self.view()
        with self.assertRaisesRegex(service.GoalProgressError,'effect_limit_exceeded:33'):
            service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid)
        self.assertEqual(self.view(),before);self.assertEqual(self.read(self.lid).status,'active')

    def test_X06_state_effect_counts_toward_limit(self):
        self.seed_buckets(31)
        self.commit_preview(self.preview([dict(kind='set_state',reported_state_after='completed')]))
        with self.assertRaisesRegex(service.GoalProgressError,'effect_limit_exceeded:33'):
            service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid,completion_choice='keep_completed')
        self.assertEqual(self.view()['reported_total'],'31.000');self.assertEqual(self.read(self.lid).status,'active')

    def test_X07_restricted_and_unavailable_withdrawal(self):
        from memory_use_policy_service import MemoryUseDenied
        self.configure();self.apply();root=self.root()
        with patch.object(service,'source_view',side_effect=MemoryUseDenied('synthetic')):
            view=self.view();self.assertEqual(view['status'],'evaluation_blocked');self.assertEqual(view['contributions'],[])
            self.commit_preview(self.preview([self.effect('retract','0',root)]))
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_X08_database_constraints_on_real_RAM_connection(self):
        self.configure();self.apply()
        with self.factory() as db:
            row=db.scalar(select(GoalProgressEvent).where(GoalProgressEvent.kind=='apply'))
            values={c.name:getattr(row,c.name) for c in GoalProgressEvent.__table__.columns}
        for change in ({'daily_life_event_id':None},{'user_id':self.oid},{'link_id':uuid4()},{'spec_id':uuid4()},
                       {'root_event_id':uuid4()},{'previous_goal_event_id':None},{'reported_state_after':'verified'}):
            ident=uuid4();data={**values,'id':ident,'root_event_id':ident,'performed_on':date(2026,11,2),
                'goal_sequence':3,'previous_goal_event_id':row.id,'effect_index':31,**change}
            with self.factory() as db:
                self.assertEqual(db.connection().exec_driver_sql('PRAGMA foreign_keys').scalar(),1)
                with self.assertRaises(IntegrityError) as error:db.execute(insert(GoalProgressEvent).values(**data));db.commit()
                self.assertIn(error.exception.orig.sqlite_errorname,('SQLITE_CONSTRAINT_FOREIGNKEY','SQLITE_CONSTRAINT_CHECK'))
                db.rollback()
        self.assertEqual(self.view()['reported_total'],'20.000')

    def test_X09_post_approval_source_change_domain_rejects(self):
        self.configure();p=self.preview([self.effect()])
        with self.factory() as db:a=service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
        with self.factory() as db:service.confirm_goal_progress(db,self.principal,a.action_id,a.confirmation_id,p.arguments.evidence_digest)
        with self.factory() as db:
            mid=db.get(DailyLifeEvent,self.did).message_id;db.get(Message,mid).content='Later synthetic change';db.commit()
        self.assertEqual(service.execute_goal_progress(self.principal,a.action_id).action.status,'failed')
        self.assertEqual(self.view()['reported_total'],'0.000')

    def test_X10_generic_plan_cannot_prepare_progress(self):
        self.configure();p=self.preview([self.effect()])
        from agent.tool_gateway import create_tool_plan
        from agent.tool_schemas import GatewayAction,ToolPlanRequest
        from agent.action_schemas import PersistActionPlanRequest
        from agent.action_service import persist_action_plan,ActionValidationError
        plan=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type='dream_goal',intent=service.TOOL,mode='execute',
            confidence=1,requires_confirmation=True,execution_order=1,reason='synthetic',arguments=p.arguments)])).plans[0]
        with self.factory() as db:
            with self.assertRaises(ActionValidationError):persist_action_plan(db,PersistActionPlanRequest(user_id=self.uid,plans=[plan]))

    def test_X11_corrupt_definition_and_event_payload(self):
        self.configure();self.apply()
        with self.factory() as db:
            row=db.scalar(select(GoalProgressSpec));row.target_quantity=Decimal('200');db.commit()
        with self.assertRaisesRegex(service.GoalProgressError,'definition_integrity_invalid'):self.view()

    def test_X12_ongoing_approval_cannot_change_effects(self):
        self.configure();p=self.preview([self.effect()])
        with self.factory() as db:a=service.prepare_goal_progress(db,self.principal,uuid4(),p.arguments)
        from sqlalchemy.orm.attributes import flag_modified
        with self.factory() as db:
            row=db.get(AgentAction,a.id);row.arguments['effects'][0]['quantity_after']='50.000';flag_modified(row,'arguments');db.commit()
        with self.factory() as db:
            with self.assertRaises(links.ActionConflictError):service.confirm_goal_progress(db,self.principal,a.action_id,a.confirmation_id,p.arguments.evidence_digest)

    def test_X13_unavailable_source_redacted_and_withdrawn(self):
        self.configure();self.apply();root=self.root()
        with self.factory() as db:db.get(Conversation,self.cid).deleted_at=datetime.now(timezone.utc);db.commit()
        v=self.view();self.assertEqual(v['evidence_status'],'UNAVAILABLE');self.assertIsNone(v['reported_total']);self.assertEqual(v['contributions'],[])
        self.commit_preview(self.preview([self.effect('retract','0',root)]))
        with self.factory() as db:
            latest=db.scalar(select(GoalProgressEvent).where(GoalProgressEvent.root_event_id==root).order_by(GoalProgressEvent.goal_sequence.desc()))
            self.assertEqual(latest.quantity_after,Decimal(0))

    def test_X14_completed_at_limit_accounts_for_state(self):
        self.seed_buckets(30)
        self.commit_preview(self.preview([dict(kind='set_state',reported_state_after='completed')]))
        p=service.preview_goal_progress_unlink(self.factory,self.principal,self.gid,self.lid,completion_choice='reopen_to_in_progress')
        self.assertEqual(p.effect_count,32);self.commit_preview(p)
        self.assertEqual((self.view()['reported_total'],self.view()['reported_state'],self.read(self.lid).status),('0.000','in_progress','unlinked'))

    def test_X15_readonly_fingerprint_includes_progress(self):
        self.configure();self.apply()
        def fingerprint():
            with self.factory() as db:
                return prior.digest({m.__tablename__:[dict(r) for r in db.execute(m.__table__.select()).mappings()]
                    for m in (GoalProgressSpec,GoalProgressEvent,GoalDailyLink,DreamGoal,DailyLifeEvent,AgentAction)})
        before=fingerprint();self.view();self.assertEqual(fingerprint(),before)

    def test_X16_normal_finalize_and_state_do_not_drift_sources(self):
        self.configure();self.apply()
        for state in ('in_progress','completed','in_progress'):
            self.commit_preview(self.preview([dict(kind='set_state',reported_state_after=state)]))
            self.assertFalse(self.view()['needs_review']);self.assertEqual(self.view()['quantity_progress']['percent'],'20.0')

    def test_X17_definition_review_and_source_revision(self):
        self.configure();self.apply();root=self.root()
        with self.factory() as db:
            mid=db.get(DreamGoal,self.gid).message_id;db.get(Message,mid).content='Updated synthetic goal context';db.commit()
        self.assertTrue(self.view()['needs_review'])
        self.commit_preview(self.preview([dict(kind='review_definition')]))
        self.assertTrue(self.view()['needs_review'])
        self.commit_preview(self.preview([self.effect('reconfirm','20',root)]))
        self.assertFalse(self.view()['needs_review'])

    def test_X18_unlinked_increase_rejected_decrease_allowed(self):
        self.configure();self.apply();root=self.root();self.unlink(self.lid)
        with self.assertRaisesRegex(service.GoalProgressError,'active_link_required'):self.preview([self.effect('revise','25',root)])
        self.commit_preview(self.preview([self.effect('revise','10',root)]))
        self.assertEqual(self.view()['reported_total'],'10.000')

    def test_X19_plan_record_is_not_performance(self):
        self.gid,self.did,_,_=self.c_pair(content='내일 운동하고 싶어')
        self.lid,_,_=self.linked(self.gid,self.did);self.configure()
        with self.assertRaisesRegex(service.GoalProgressError,'performance_record_required'):self.preview([self.effect()])

    def test_X20_existing_inspection_contract_is_still_fixed(self):
        from agent.tool_registry import find_tool
        result=self.read_c(self.gid,self.did)
        for values in ({'progress_value':10},{'completion_claim':True},{'writes':True},{'model_allowed':True},{'execution_allowed':True}):
            with self.assertRaises(ValueError):type(result).model_validate({**result.model_dump(),**values})
        self.assertTrue(find_tool('dream_goal','update_dream_progress').implemented)
        self.assertFalse(find_tool('dream_goal','confirm_action_dream_link').implemented)

    def test_X21_real_SQL_checks_and_duplicate_bucket(self):
        from sqlalchemy import text
        self.configure();self.apply()
        for sql in ('UPDATE goal_progress_events SET quantity_after=-1 WHERE kind=\'apply\'',
                    'UPDATE goal_progress_events SET quantity_after=1000000000000000000 WHERE kind=\'apply\'',
                    'UPDATE goal_progress_events SET quantity_after=NULL WHERE kind=\'apply\'',
                    'UPDATE goal_progress_specs SET target_quantity=0'):
            with self.factory() as db:
                with self.assertRaises(IntegrityError) as error:db.execute(text(sql));db.commit()
                self.assertEqual(error.exception.orig.sqlite_errorname,'SQLITE_CONSTRAINT_CHECK');db.rollback()
        with self.factory() as db:
            row=db.scalar(select(GoalProgressEvent).where(GoalProgressEvent.kind=='apply'))
            values={c.name:getattr(row,c.name) for c in GoalProgressEvent.__table__.columns}
        ident=uuid4();values.update(id=ident,root_event_id=ident,previous_goal_event_id=row.id,goal_sequence=3,effect_index=31)
        with self.factory() as db:
            with self.assertRaises(IntegrityError) as error:db.execute(insert(GoalProgressEvent).values(**values));db.commit()
            self.assertEqual(error.exception.orig.sqlite_errorname,'SQLITE_CONSTRAINT_UNIQUE');db.rollback()

    def test_X22_history_and_definition_versions_are_readonly(self):
        self.configure();self.apply();root=self.root()
        self.commit_preview(self.preview([self.effect('revise','10',root)]))
        dml=[]
        def trap(conn,cursor,statement,parameters,context,many):
            if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'):dml.append(statement);raise AssertionError('HISTORY_DML')
        event.listen(self.engine,'before_cursor_execute',trap)
        try:history=service.get_goal_progress_history(self.factory,self.principal,self.gid)
        finally:event.remove(self.engine,'before_cursor_execute',trap)
        self.assertEqual(dml,[])
        self.assertEqual([e['quantity_after'] for e in history['events']],[None,'20.000','10.000'])
        self.assertEqual(history['definitions'][0]['target_quantity'],'100.000')

    def test_X23_preview_records_and_history_redaction(self):
        from memory_use_policy_service import MemoryUseDenied
        self.configure();p=self.preview([self.effect()])
        self.assertEqual(p.records[0]['daily_life_event_id'],str(self.did));self.assertIsNotNone(p.records[0]['summary'])
        self.commit_preview(p);root=self.root()
        with patch.object(service,'source_view',side_effect=MemoryUseDenied('synthetic')):
            h=service.get_goal_progress_history(self.factory,self.principal,self.gid)
            self.assertEqual((h['events'],h['definitions']),([],[]))
            p=self.preview([self.effect('retract','0',root)])
            self.assertIsNone(p.before_quantity)
            self.assertIsNone(p.records[0]['summary'])
            self.assertIsNone(p.arguments.effects[0].before_quantity)

    def test_X24_state_preview_respects_restricted_daily(self):
        from memory_use_policy_service import MemoryUseDenied
        self.configure();self.apply()
        with self.factory() as db:mid=db.get(DailyLifeEvent,self.did).message_id
        original=service.source_view
        def restricted(db,owner,message,*args,**kwargs):
            if message.id==mid:raise MemoryUseDenied('synthetic daily restriction')
            return original(db,owner,message,*args,**kwargs)
        with patch.object(service,'source_view',side_effect=restricted):
            self.assertEqual(self.view()['status'],'evaluation_blocked')
            p=self.preview([dict(kind='set_state',reported_state_after='completed')])
            self.assertIsNone(p.before_quantity)
            self.commit_preview(p)

    def test_X25_sum_can_exceed_single_quantity_column_limit(self):
        self.configure(target_quantity='999999999999999.999');self.apply('999999999999999.999')
        try:self.apply('1',day='2026-11-02')
        except ValueError:self.fail('Valid per-bucket amounts must not be rejected by an aggregate serialization limit')
        v=self.view()
        self.assertEqual(v['reported_total'],'1000000000000000.999')
        self.assertEqual(v['quantity_progress']['overage'],'1.000')
        self.assertEqual(v['quantity_progress']['percent'],'100.0')


class Regression(links.Cases):
    """Preserved assertions and fixtures, without the Progress test setup side effects."""
    pass


if __name__=='__main__':
    names=sys.argv[2:] or sorted(n for n in Cases.__dict__ if n.startswith('test_'))
    result=prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Regression(n.split('.',1)[1]) if n.startswith('Regression.') else Cases(n) for n in names).run(result)
    done={r['case'] for r in result.rows}
    expected=[n.split('.',1)[1] if n.startswith('Regression.') else n for n in names]
    result.rows.extend(dict(case=n,status='NOT_RUN') for n in expected if n not in done)
    counts={s:sum(r['status']==s for r in result.rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    report=dict(cases=result.rows,counts=counts,safety=prior.SAFE,scope='RAM_SQLITE_NOT_POSTGRESQL_OR_HTTP',automatic_retries=0)
    (links.original.ROOT/'results'/f'{sys.argv[1]}.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps(dict(counts=counts,safety=prior.SAFE)),flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
