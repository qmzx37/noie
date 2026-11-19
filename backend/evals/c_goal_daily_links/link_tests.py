"""Actual RAM SQLite link lifecycle and constraints; not PostgreSQL/HTTP evidence."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'c_goal_daily'))
import c_regression as original
prior = original.prior
import contextlib
from datetime import datetime, timezone
import importlib.util
import io
import json
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4
from sqlalchemy import event, insert, select
from sqlalchemy.exc import IntegrityError
from models import AgentAction, DailyLifeEvent, DreamGoal, GoalDailyLink, Message, User
from auth_context import AuthPrincipal
from fastapi import HTTPException
from agent import goal_daily_link_service as service
from agent import goal_daily_link_executor as executor
from agent.executor_service import ExecutorConflictError
from agent.executor_registry import get_executor, register_executor
from agent.action_service import ActionConflictError, ActionValidationError, persist_action_plan
from agent.action_schemas import PersistActionPlanRequest, ConfirmationRequest, ExecuteActionRequest
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest


class Cases(original.Cases):
    def setUp(self):
        super().setUp()
        import database
        with self.engine.connect() as connection:
            self.assertEqual(connection.exec_driver_sql('PRAGMA foreign_keys').scalar(), 1)
        database.Base.metadata.create_all(self.engine, tables=[GoalDailyLink.__table__])
        self.stack.enter_context(patch.object(executor, 'SessionLocal', self.factory))
        self.principal = AuthPrincipal(self.uid)
        self.checkouts = []
        def verify_connection(connection, record, proxy):
            flag = connection.execute('PRAGMA foreign_keys').fetchone()[0]
            self.assertEqual(flag, 1)
            self.checkouts.append(flag)
        event.listen(self.engine, 'checkout', verify_connection)
        self.addCleanup(lambda: event.remove(self.engine, 'checkout', verify_connection))

    def fingerprint(self):
        base = super().fingerprint()
        # The parent setup runs before the new table exists; explicit calls start afterwards.
        with self.factory() as db:
            rows = [dict(r) for r in db.execute(GoalDailyLink.__table__.select()).mappings()]
        return prior.digest(dict(base=base, links=rows))

    def prepare(self, gid=None, did=None, request=None):
        if gid is None:
            gid, did, _, _ = self.c_pair()
        preview = service.preview_goal_daily_link(self.factory, self.principal, gid, did)
        with self.factory() as db:
            action = service.prepare_goal_daily_link(db, self.principal, request or uuid4(), gid, did, preview.evidence_digest)
        return action, preview

    def approve_link(self, action, preview):
        with self.factory() as db:
            return service.confirm_goal_daily_operation(db, self.principal, action.action_id,
                action.confirmation_id, preview.evidence_digest)

    def execute_link(self, action):
        return service.execute_goal_daily_operation(self.principal, action.action_id)

    def linked(self, gid=None, did=None, request=None):
        action, preview = self.prepare(gid, did, request)
        self.approve_link(action, preview)
        outcome = self.execute_link(action)
        self.assertEqual(outcome.action.status, 'completed')
        return UUID(outcome.action.result['data']['link_id']), action, preview

    def unlink(self, ident, request=None):
        preview = service.preview_goal_daily_unlink(self.factory, self.principal, ident)
        with self.factory() as db:
            action = service.prepare_goal_daily_unlink(db, self.principal, request or uuid4(), ident, preview.evidence_digest)
        self.approve_link(action, preview)
        self.assertEqual(self.execute_link(action).action.status, 'completed')
        return action, preview

    def read(self, ident):
        before = self.fingerprint()
        dml = []
        def trap(conn, cursor, statement, parameters, context, many):
            if statement.lstrip().split()[0].upper() in {'INSERT', 'UPDATE', 'DELETE'}:
                dml.append(1)
                raise AssertionError('READ_DML_FORBIDDEN')
        event.listen(self.engine, 'before_cursor_execute', trap)
        try:
            result = service.get_goal_daily_link(self.factory, self.principal, ident)
        finally:
            event.remove(self.engine, 'before_cursor_execute', trap)
        self.assertEqual(dml, [])
        self.assertEqual(self.fingerprint(), before)
        self.observations.update(reader_DML=0, all_data_unchanged=True, FK_on_every_checkout=all(self.checkouts))
        return result

    def link_count(self):
        with self.factory() as db:
            return len(list(db.scalars(select(GoalDailyLink))))

    def raw_values(self):
        action, preview = self.prepare()
        with self.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == action.action_id))
            return dict(id=uuid4(), user_id=self.uid, goal_id=preview.goal_id,
                daily_life_event_id=preview.daily_life_event_id, create_action_id=row.id,
                basis='user_confirmed', status='active', snapshot_version=service.VERSION,
                approved_evidence_sha256=preview.evidence_digest)

    def rejected_insert(self, values):
        before = self.link_count()
        with self.factory() as db:
            self.assertEqual(db.connection().exec_driver_sql('PRAGMA foreign_keys').scalar(), 1)
            with self.assertRaises(IntegrityError):
                db.execute(insert(GoalDailyLink).values(**values)); db.commit()
            db.rollback()
        self.assertEqual(self.link_count(), before)

    def test_L01_owned_full_lifecycle_preserves_sources(self):
        gid, did, _, _ = self.c_pair(); before = self.domain_rows()
        ident, action, preview = self.linked(gid, did)
        view = self.read(ident)
        self.assertEqual(self.read_c(gid, did).status, 'verified_read_only')
        self.assertEqual((view.status, view.evidence_status), ('active', 'MATCHED'))
        self.assertIsNone(view.progress_value); self.assertIsNone(view.completion_claim)
        self.assertEqual(view.performance_verification, 'not_independently_verified')
        self.unlink(ident)
        self.assertEqual(self.read(ident).status, 'unlinked')
        self.assertEqual(self.domain_rows(), before)

    def test_L02_no_confirmation_no_link(self):
        action, preview = self.prepare()
        with self.assertRaises(ExecutorConflictError): self.execute_link(action)
        self.assertEqual(self.link_count(), 0)

    def test_L03_principal_required_before_any_query(self):
        factory = unittest.mock.Mock()
        for principal in (None, self.uid, object()):
            with self.assertRaises(HTTPException) as error:
                service.preview_goal_daily_link(factory, principal, uuid4(), uuid4())
            self.assertEqual(error.exception.status_code, 401)
        factory.assert_not_called()

    def test_L04_foreign_targets_and_read_rejected(self):
        gid, did, _, _ = self.c_pair()
        with self.assertRaises(service.GoalDailyLinkError):
            service.preview_goal_daily_link(self.factory, AuthPrincipal(self.oid), gid, did)
        for g, d in ((uuid4(), did), (gid, uuid4())):
            with self.assertRaises(service.GoalDailyLinkError):
                service.preview_goal_daily_link(self.factory, self.principal, g, d)
        ident, _, _ = self.linked(gid, did)
        with self.assertRaises(service.GoalDailyLinkError):
            service.get_goal_daily_link(self.factory, AuthPrincipal(self.oid), ident)

    def test_L05_generic_gateway_cannot_prepare_link(self):
        gid, did, _, _ = self.c_pair()
        preview = service.preview_goal_daily_link(self.factory, self.principal, gid, did)
        plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type='dream_goal', intent='link_goal_daily',
            mode='execute', confidence=1, requires_confirmation=True, execution_order=1, reason='synthetic',
            arguments=dict(goal_id=gid, daily_life_event_id=did, evidence_digest=preview.evidence_digest))])).plans[0]
        with self.factory() as db:
            with self.assertRaises(ActionValidationError):
                persist_action_plan(db, PersistActionPlanRequest(user_id=self.uid, plans=[plan]))
        self.assertEqual(self.link_count(), 0)

    def test_L06_same_request_replay_is_no_write(self):
        request = uuid4(); ident, action, preview = self.linked(request=request)
        before = self.fingerprint()
        with self.factory() as db:
            same = service.prepare_goal_daily_link(db, self.principal, request, preview.goal_id,
                preview.daily_life_event_id, preview.evidence_digest)
        self.assertEqual(same.action_id, action.action_id)
        self.assertFalse(self.execute_link(action).executor_called)
        self.assertEqual(self.link_count(), 1); self.assertEqual(self.fingerprint(), before)

    def test_L07_same_request_cannot_switch_targets_or_operation(self):
        request = uuid4(); ident, action, preview = self.linked(request=request)
        _, _, _, other = self.c_row('G', completed=True)
        with self.factory() as db:
            with self.assertRaises(service.GoalDailyLinkError):
                service.prepare_goal_daily_link(db, self.principal, request, other, preview.daily_life_event_id, preview.evidence_digest)
        unlink = service.preview_goal_daily_unlink(self.factory, self.principal, ident)
        with self.factory() as db:
            with self.assertRaises(service.GoalDailyLinkError):
                service.prepare_goal_daily_unlink(db, self.principal, request, ident, unlink.evidence_digest)
        self.assertEqual(self.read(ident).status, 'active')

    def test_L08_changed_message_before_prepare_rejected(self):
        gid, did, _, mid = self.c_pair()
        preview = service.preview_goal_daily_link(self.factory, self.principal, gid, did)
        with self.factory() as db:
            db.get(Message, mid).content = 'Changed synthetic report'; db.commit()
        with self.factory() as db:
            with self.assertRaises(service.GoalDailyLinkError):
                service.prepare_goal_daily_link(db, self.principal, uuid4(), gid, did, preview.evidence_digest)
        self.assertEqual(self.link_count(), 0)

    def test_L09_changed_content_before_confirm_rejected(self):
        action, preview = self.prepare()
        with self.factory() as db:
            row = db.get(DailyLifeEvent, preview.daily_life_event_id)
            db.get(Message, row.message_id).content = 'Changed synthetic source'; db.commit()
        with self.assertRaises(ActionConflictError): self.approve_link(action, preview)
        self.assertEqual(self.link_count(), 0)

    def test_L10_changed_content_after_confirm_rejected(self):
        action, preview = self.prepare(); self.approve_link(action, preview)
        with self.factory() as db:
            db.get(DreamGoal, preview.goal_id).statement = 'Changed synthetic goal'; db.commit()
        self.assertEqual(self.execute_link(action).action.status, 'failed')
        self.assertEqual(self.link_count(), 0)

    def test_L11_source_drift_visible_without_query_writes(self):
        ident, _, preview = self.linked()
        with self.factory() as db:
            db.get(DreamGoal, preview.goal_id).statement = 'Changed synthetic goal'; db.commit()
        self.assertEqual(self.read(ident).evidence_status, 'CHANGED')
        self.assertEqual(self.read(ident).status, 'active')

    def test_L12_unlink_replay_and_old_create_never_resurrect(self):
        ident, creator, preview = self.linked(); unlinker, _ = self.unlink(ident)
        before = self.fingerprint()
        self.assertFalse(self.execute_link(creator).executor_called)
        self.assertFalse(self.execute_link(unlinker).executor_called)
        self.assertEqual(self.fingerprint(), before)
        with self.assertRaises(ActionConflictError): self.approve_link(creator, preview)
        self.assertEqual(self.read(ident).status, 'unlinked')

    def test_L13_new_confirmation_relinks_as_new_generation(self):
        ident, creator, preview = self.linked(); unlinker, _ = self.unlink(ident)
        new, _, _ = self.linked(preview.goal_id, preview.daily_life_event_id)
        self.assertNotEqual(ident, new)
        self.execute_link(creator); self.execute_link(unlinker)
        self.assertEqual(self.read(ident).status, 'unlinked')
        self.assertEqual(self.read(new).status, 'active'); self.assertEqual(self.link_count(), 2)

    def test_L14_same_pair_new_active_approval_conflicts(self):
        ident, _, preview = self.linked()
        action, again = self.prepare(preview.goal_id, preview.daily_life_event_id)
        self.approve_link(action, again)
        self.assertEqual(self.execute_link(action).action.status, 'failed')
        self.assertEqual(self.link_count(), 1); self.assertEqual(self.read(ident).status, 'active')

    def test_L15_pair_not_global_one_to_one(self):
        first, _, preview = self.linked()
        _, _, _, other_goal = self.c_row('G', completed=True)
        _, _, _, other_daily = self.c_row('D', completed=True)
        self.linked(other_goal, preview.daily_life_event_id)
        self.linked(preview.goal_id, other_daily)
        self.assertEqual(self.link_count(), 3)

    def fault(self, action, tool):
        original_executor = get_executor(tool); hits = []
        def fail(): hits.append(1); raise RuntimeError('synthetic link precommit')
        try:
            register_executor(tool, lambda c: executor.execute_goal_daily_link(c, before_commit=fail))
            self.assertEqual(self.execute_link(action).action.status, 'failed')
        finally:
            register_executor(tool, original_executor)
        self.assertEqual(hits, [1]); self.observations['precommit_faults'] = 1

    def test_L16_link_rollback_and_explicit_retry_preserve_seven_domains(self):
        self.five_domain_request(); gid, did, _, _ = self.c_pair(); before = self.domain_rows()
        action, preview = self.prepare(gid, did); self.approve_link(action, preview)
        self.fault(action, 'link_goal_daily'); self.assertEqual(self.link_count(), 0)
        self.assertEqual(self.domain_rows(), before)
        self.assertEqual(self.execute_link(action).action.status, 'completed')
        self.assertEqual(self.domain_rows(), before); self.assertEqual(self.link_count(), 1)

    def test_L17_unlink_failure_preserves_active_relationship(self):
        ident, _, _ = self.linked(); before = self.domain_rows()
        preview = service.preview_goal_daily_unlink(self.factory, self.principal, ident)
        with self.factory() as db:
            action = service.prepare_goal_daily_unlink(db, self.principal, uuid4(), ident, preview.evidence_digest)
        self.approve_link(action, preview); self.fault(action, 'unlink_goal_daily')
        self.assertEqual(self.read(ident).status, 'active')
        with self.factory() as db:
            self.assertIsNone(db.get(GoalDailyLink, ident).unlink_action_id)
        self.assertEqual(self.execute_link(action).action.status, 'completed')
        self.assertEqual(self.read(ident).status, 'unlinked'); self.assertEqual(self.domain_rows(), before)

    def test_L18_failed_finalize_then_unlink_and_creator_retry(self):
        action, preview = self.prepare(); self.approve_link(action, preview)
        with patch.object(original.common, '_finish_success', side_effect=RuntimeError('synthetic finalize loss')):
            self.assertEqual(self.execute_link(action).action.status, 'failed')
        with self.factory() as db:
            ident = db.scalar(select(GoalDailyLink.id))
        self.assertIsNotNone(ident); self.unlink(ident)
        self.assertEqual(self.execute_link(action).action.status, 'completed')
        self.assertEqual(self.read(ident).status, 'unlinked'); self.assertEqual(self.link_count(), 1)

    def test_L19_nullable_source_link_has_no_invented_evidence(self):
        gid, did, _, _ = self.c_pair(nullable='G')
        ident, _, preview = self.linked(gid, did)
        self.assertEqual(preview.source_status, 'unverifiable')
        self.assertEqual(self.read(ident).evidence_status, 'UNVERIFIABLE')

    def test_L20_completed_cache_corruption_rejected(self):
        ident, action, _ = self.linked()
        with self.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == action.action_id))
            row.result = {'outcome': 'goal_daily_linked', 'data': {'link_id': str(uuid4())}}; db.commit()
        with self.assertRaises(ExecutorConflictError): self.execute_link(action)
        self.assertEqual(self.link_count(), 1)

    def test_L21_record_link_tool_reclassification_rejected(self):
        ident, action, _ = self.linked()
        with self.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == action.action_id))
            row.tool_name = 'record_dream_goal'; db.commit()
        with self.assertRaises(ExecutorConflictError): self.execute_link(action)
        plan, _, _, _ = self.c_row('G', completed=True)
        with self.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == plan.action_id))
            row.tool_name = 'link_goal_daily'; db.commit()
        with service.operation_principal(self.principal):
            with self.assertRaises(ExecutorConflictError): original.common.execute_action(plan.action_id, self.uid)

    def test_L22_anonymous_existing_action_routes_rejected(self):
        from agent import action_router as router
        action, preview = self.prepare()
        with self.factory() as db:
            for function in (
                lambda: router.get_action_by_id(action.action_id, self.uid, None, db),
                lambda: router.get_user_agent_actions(self.uid, None, db),
                lambda: router.post_confirm_action(action.action_id, ConfirmationRequest(user_id=self.uid,
                    confirmation_id=action.confirmation_id, preview_digest=preview.evidence_digest), None, db)):
                with self.assertRaises(HTTPException) as error: function()
                self.assertEqual(error.exception.status_code, 401)
                db.rollback()
        self.approve_link(action, preview)
        with self.assertRaises(HTTPException) as error:
            router.post_execute_action(action.action_id, ExecuteActionRequest(user_id=self.uid), None)
        self.assertEqual(error.exception.status_code, 401); self.assertEqual(self.link_count(), 0)

    def test_L23_source_use_policy_revocation_redacts_read(self):
        from models import Memory, MemoryEvidence
        from memory_use_policy_service import bind_provenance, update_policy, content_hash
        from memory_schemas import MemoryUsePolicyRequest
        ident, _, preview = self.linked()
        with self.factory() as db:
            daily = db.get(DailyLifeEvent, preview.daily_life_event_id); source = db.get(Message, daily.message_id)
            memory = Memory(user_id=self.uid, content=source.content, kind='fact', metadata_={})
            db.add(memory); db.flush(); db.add(MemoryEvidence(memory_id=memory.id, message_id=source.id))
            db.flush(); bind_provenance(db, memory); db.commit()
            update_policy(db, self.principal, memory.id, MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision, content_version=content_hash(memory.content),
                action='RESTRICT', policy='PERSONALIZATION_RESTRICTED'))
        self.assertEqual(self.read(ident).evidence_status, 'RESTRICTED')
        with self.assertRaises(service.GoalDailyLinkError):
            service.preview_goal_daily_link(self.factory, self.principal, preview.goal_id, preview.daily_life_event_id)
        self.unlink(ident); self.assertEqual(self.read(ident).status, 'unlinked')

    def test_L24_link_wrapper_cannot_execute_other_tools(self):
        plan, _, _, _ = self.c_row('G', completed=True)
        with patch.object(original.common, 'execute_action') as execute:
            with self.assertRaises(ExecutorConflictError):
                service.execute_goal_daily_operation(self.principal, plan.action_id)
            execute.assert_not_called()

    def test_L25_malformed_preview_seal_rejected(self):
        ident, action, _ = self.linked()
        with self.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == action.action_id))
            metadata = dict(row.metadata_); seal = dict(metadata[service.PREVIEW_KEY])
            seal['request_id'] = 17; metadata[service.PREVIEW_KEY] = seal
            row.metadata_ = metadata; db.commit()
        with self.assertRaises(ExecutorConflictError): self.execute_link(action)
        self.assertEqual(self.link_count(), 1)

    def test_L26_exact_preview_digest_is_required(self):
        from agent.action_service import ActionConfirmationError
        action, preview = self.prepare()
        with self.assertRaises(ActionConfirmationError):
            self.approve_link(action, preview.model_copy(update={'evidence_digest': '0'*64}))
        self.assertEqual(self.link_count(), 0)
        self.approve_link(action, preview)
        self.assertEqual(self.execute_link(action).action.status, 'completed')

    def test_L27_read_database_error_is_redacted(self):
        from sqlalchemy.exc import OperationalError
        with patch.object(service, 'readonly_session', side_effect=OperationalError('redacted', None, RuntimeError())):
            with self.assertRaises(service.GoalDailyLinkError) as error:
                service.preview_goal_daily_link(self.factory, self.principal, uuid4(), uuid4())
        self.assertEqual(str(error.exception), 'database_unavailable')

    def test_L28_new_duplicate_unlink_preserves_first_provenance(self):
        ident, _, _ = self.linked(); first, _ = self.unlink(ident)
        with self.factory() as db:
            before = dict(db.execute(GoalDailyLink.__table__.select()).mappings().one())
        later, _ = self.unlink(ident)
        self.assertNotEqual(first.action_id, later.action_id)
        with self.factory() as db:
            after = dict(db.execute(GoalDailyLink.__table__.select()).mappings().one())
        self.assertEqual(before, after); self.assertEqual(self.read(ident).status, 'unlinked')

    def test_L29_failed_duplicate_approval_cannot_create_after_unlink(self):
        ident, _, preview = self.linked()
        blocked, approval = self.prepare(preview.goal_id, preview.daily_life_event_id)
        self.approve_link(blocked, approval)
        self.assertEqual(self.execute_link(blocked).action.status, 'failed')
        self.unlink(ident)
        self.assertEqual(self.execute_link(blocked).action.status, 'failed')
        self.assertEqual(self.link_count(), 1); self.assertEqual(self.read(ident).status, 'unlinked')

    def test_L30_unexecuted_old_approval_cannot_relink_after_cycle(self):
        old, preview = self.prepare(); self.approve_link(old, preview)
        ident, _, _ = self.linked(preview.goal_id, preview.daily_life_event_id)
        self.unlink(ident)
        self.assertEqual(self.execute_link(old).action.status, 'failed')
        self.assertEqual(self.link_count(), 1); self.assertEqual(self.read(ident).status, 'unlinked')

    def test_D01_missing_references_rejected_with_FK_enabled(self):
        values = self.raw_values()
        for field in ('user_id', 'goal_id', 'daily_life_event_id', 'create_action_id'):
            with self.subTest(field=field): self.rejected_insert({**values, field: uuid4()})

    def test_D02_required_reference_nulls_rejected(self):
        values = self.raw_values()
        for field in ('user_id', 'goal_id', 'daily_life_event_id', 'create_action_id'):
            with self.subTest(field=field): self.rejected_insert({**values, field: None})

    def test_D03_cross_owner_goal_FK_rejected(self):
        values = self.raw_values()
        with self.factory() as db:
            db.get(DreamGoal, values['goal_id']).user_id = self.oid; db.commit()
        self.rejected_insert(values)

    def test_D04_cross_owner_daily_FK_rejected(self):
        values = self.raw_values()
        with self.factory() as db:
            db.get(DailyLifeEvent, values['daily_life_event_id']).user_id = self.oid; db.commit()
        self.rejected_insert(values)

    def test_D05_cross_owner_action_FK_rejected(self):
        values = self.raw_values()
        with self.factory() as db:
            db.get(AgentAction, values['create_action_id']).user_id = self.oid; db.commit()
        self.rejected_insert(values)

    def test_D06_active_pair_and_create_action_unique(self):
        values = self.raw_values()
        with self.factory() as db:
            db.execute(insert(GoalDailyLink).values(**values)); db.commit()
        self.rejected_insert({**values, 'id': uuid4()})
        other = self.raw_values()
        self.rejected_insert({**other, 'goal_id': values['goal_id'], 'daily_life_event_id': values['daily_life_event_id']})

    def test_D07_lifecycle_basis_digest_constraints(self):
        values = self.raw_values()
        for update in ({'status': 'unlinked'}, {'status': 'other'}, {'basis': 'inferred'},
                       {'snapshot_version': 'other'}, {'approved_evidence_sha256': 'A'*64},
                       {'approved_evidence_sha256': '0'*63}, {'unlink_action_id': values['create_action_id']}):
            with self.subTest(fields=sorted(update)): self.rejected_insert({**values, **update})

    def test_D08_source_deletion_restricted_while_link_exists(self):
        ident, _, preview = self.linked()
        for model, key in ((DreamGoal, preview.goal_id), (DailyLifeEvent, preview.daily_life_event_id)):
            with self.factory() as db:
                with self.assertRaises(IntegrityError):
                    db.delete(db.get(model, key)); db.commit()
                db.rollback()
        self.assertEqual(self.read(ident).status, 'active')

    def test_D09_cross_owner_unlink_action_FK_rejected(self):
        values = self.raw_values(); other = self.raw_values()
        with self.factory() as db:
            db.get(AgentAction, other['create_action_id']).user_id = self.oid; db.commit()
        self.rejected_insert({**values, 'status': 'unlinked', 'unlink_action_id': other['create_action_id'],
                              'unlinked_at': datetime.now(timezone.utc)})

    def test_D10_unlink_action_cannot_be_reused_across_links(self):
        first, second, unlink = self.raw_values(), self.raw_values(), self.raw_values()
        changed = dict(status='unlinked', unlink_action_id=unlink['create_action_id'], unlinked_at=datetime.now(timezone.utc))
        with self.factory() as db:
            db.execute(insert(GoalDailyLink).values(**{**first, **changed})); db.commit()
        self.rejected_insert({**second, **changed})

    def test_M01_migration_head_offline_DDL_matches_approved_shape(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from alembic.script import ScriptDirectory
        from sqlalchemy.dialects.postgresql import dialect
        from sqlalchemy.schema import CreateTable
        import database
        backend = Path(__file__).resolve().parents[2]
        scripts = ScriptDirectory(str(backend/'migrations'))
        self.assertEqual(scripts.get_heads(), ['20261119_0031'])
        spec = importlib.util.spec_from_file_location('gdl_migration', backend/'migrations/versions/20261119_0031_goal_daily_links.py')
        migration = importlib.util.module_from_spec(spec); spec.loader.exec_module(migration)
        self.assertEqual(migration.down_revision, '20261102_0030')
        output = io.StringIO()
        migration.op = Operations(MigrationContext.configure(dialect_name='postgresql', opts={'as_sql': True, 'output_buffer': output}))
        migration.upgrade(); sql = output.getvalue()
        self.assertEqual(sql.count('CREATE TABLE'), 1); self.assertEqual(sql.count('ADD CONSTRAINT'), 3)
        self.assertIn('WHERE status = \'active\'', sql)
        compiled = str(CreateTable(GoalDailyLink.__table__).compile(dialect=dialect()))
        self.assertIn("approved_evidence_sha256 ~ '^[0-9a-f]{64}$'", compiled)
        self.assertNotIn('GLOB', compiled)
        for name in ('fk_gdl_goal_owner','fk_gdl_daily_owner','fk_gdl_create_owner','fk_gdl_unlink_owner'):
            self.assertIn(name, sql); self.assertIn(name, compiled)
        self.observations['migration_execution'] = 'OFFLINE_DDL_ONLY_NO_POSTGRESQL'

    def test_M02_account_purge_inventory_and_order(self):
        import account_lifecycle_service as lifecycle
        lifecycle.validate_inventory()
        self.assertLess(lifecycle.PURGE_ORDER.index('goal_daily_links'), lifecycle.PURGE_ORDER.index('dream_goals'))
        self.assertLess(lifecycle.PURGE_ORDER.index('goal_daily_links'), lifecycle.PURGE_ORDER.index('agent_actions'))

    def test_M03_downgrade_refuses_offline_and_populated_table(self):
        from types import SimpleNamespace
        backend = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location('gdl_down', backend/'migrations/versions/20261119_0031_goal_daily_links.py')
        migration = importlib.util.module_from_spec(spec); spec.loader.exec_module(migration)
        migration.context = SimpleNamespace(is_offline_mode=lambda: True)
        migration.op = unittest.mock.Mock()
        with self.assertRaises(RuntimeError): migration.downgrade()
        migration.op.get_bind.assert_not_called()
        migration.context = SimpleNamespace(is_offline_mode=lambda: False)
        migration.op.get_bind.return_value.scalar.return_value = True
        with self.assertRaises(RuntimeError): migration.downgrade()
        migration.op.drop_table.assert_not_called()

    def test_M04_account_purge_in_RAM_handles_new_owner_FKs(self):
        import database
        import account_lifecycle_service as lifecycle
        database.Base.metadata.create_all(self.engine)
        ident, _, preview = self.linked(); self.unlink(ident)
        with self.factory() as db:
            db.get(User, self.uid).deleted_at = datetime.now(timezone.utc); db.commit()
            self.assertEqual(lifecycle.purge_deleted_account(db, self.uid), 'purged')
            self.assertIsNone(db.get(GoalDailyLink, ident))
            self.assertIsNone(db.get(DreamGoal, preview.goal_id)); self.assertIsNone(db.get(DailyLifeEvent, preview.daily_life_event_id))
            self.assertIsNotNone(db.get(User, self.oid))


if __name__ == '__main__':
    names = sys.argv[2:] or sorted(name for name in Cases.__dict__ if name.startswith('test_'))
    result = prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(Cases(name) for name in names).run(result)
    done = {r['case'] for r in result.rows}
    result.rows.extend(dict(case=name, status='NOT_RUN') for name in names if name not in done)
    counts = {state: sum(row['status'] == state for row in result.rows) for state in ('PASS','FAIL','ERROR','NOT_RUN')}
    report = dict(cases=result.rows, counts=counts, safety=prior.SAFE,
        scope='NEW_LINK_FUNCTIONS_RAM_SQLITE_NOT_POSTGRESQL_HTTP_OR_DEVICE', automatic_retries=0)
    with (original.ROOT/'results'/f'{sys.argv[1]}.json').open('x', encoding='utf8') as stream:
        json.dump(report, stream, indent=2)
    print(json.dumps(dict(counts=counts, safety=prior.SAFE)), flush=True)
    raise SystemExit(0 if result.wasSuccessful() else 1)
