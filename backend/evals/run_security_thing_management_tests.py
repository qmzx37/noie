"""Synthetic SQLite/Mock only; SQLite contention is not PostgreSQL row-lock evidence."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

import account_lifecycle_service as lifecycle
from agent import executor_service as common, thing_management_executor as executing
from agent import thing_management_service as service
from agent.action_schemas import ConfirmationRequest, PersistActionPlanRequest
from agent.action_service import ActionConflictError, ActionValidationError, confirm_action, persist_action_plan
from agent.executor_registry import ExecutorContext
from agent.object_identity_service import ObjectIdentityError
from agent.thing_management_schemas import (
    ARGUMENTS, ADD_ALIAS_TOOL, LINK_TOOL, PRIMARY_TOOL,
    AddThingAliasArguments, LinkThingMentionArguments, SetThingPrimaryAliasArguments,
)
from agent.thing_reference_service import read_thing_identity_reference
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest
from evals.run_object_reference_tests import captured_output
from evals import run_security_object_identity_tests as identity_fixture
from models.activity import Activity
from models.agent_action import AgentAction
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention import ObjectMention
from models.object_mention_identity_link import ObjectMentionIdentityLink


class ThingManagementTests(unittest.TestCase):
    def setUp(self):
        self.f = identity_fixture.ObjectIdentityTests()
        self.f.setUp()
        self.f.stack.enter_context(patch.object(executing, "SessionLocal", self.f.factory))
        mention = self.f.new_mention("thing")
        self.creation = self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id}))
        result = self.f.execute(self.creation)
        self.identity_id = UUID(result.action.result["data"]["identity_id"])
        self.original_alias_id = UUID(result.action.result["data"]["alias_id"])

    def tearDown(self):
        self.f.tearDown()

    def identity(self):
        self.f.db.expire_all()
        return self.f.db.get(ObjectIdentity, self.identity_id)

    def args(self, tool, **kwargs):
        return ARGUMENTS[tool](identity_id=self.identity_id, expected_revision=self.identity().revision, **kwargs)

    def link_args(self, mention=None):
        mention = mention or self.f.new_mention("thing")
        return self.args(LINK_TOOL, mention_id=mention.id)

    def add_args(self, alias="Second label", naming_basis="temporary"):
        return self.args(ADD_ALIAS_TOOL, alias=alias, naming_basis=naming_basis)

    def primary_args(self, alias_id):
        return self.args(PRIMARY_TOOL, alias_id=alias_id)

    def plan(self, tool, arguments, *, confirm=True, action_id=None):
        plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=action_id or uuid4(),
            type="object", intent=tool, mode="execute", reason="Explicit synthetic selection",
            confidence=.9, requires_confirmation=False, execution_order=1, arguments=arguments)])).plans[0]
        self.assertEqual(plan.status, "pending_confirmation")
        action = persist_action_plan(self.f.db, PersistActionPlanRequest(user_id=self.f.aid,
            conversation_id=self.f.ca.id, message_id=self.f.message.id, plans=[plan]))[0]
        if confirm and action.status == "pending_confirmation":
            action = confirm_action(self.f.db, action.action_id,
                ConfirmationRequest(user_id=self.f.aid, confirmation_id=action.confirmation_id))
        return action

    def execute(self, tool, arguments, **kwargs):
        return self.f.execute(self.plan(tool, arguments, **kwargs))

    def add(self, label="Second label"):
        return UUID(self.execute(ADD_ALIAS_TOOL, self.add_args(label)).action.result["data"]["record_id"])

    def primary(self):
        self.f.db.expire_all()
        return self.f.db.scalar(select(ObjectAlias).where(ObjectAlias.identity_id == self.identity_id,
            ObjectAlias.is_primary.is_(True), ObjectAlias.status == "active", ObjectAlias.deleted_at.is_(None)))

    def originals(self):
        self.f.db.expire_all()
        return [list(self.f.db.execute(select(m.__table__)).mappings()) for m in (Message, Activity, ObjectMention)]

    def state(self):
        self.f.db.expire_all()
        return (self.identity().revision, self.primary().id,
            tuple(self.f.count(m) for m in (ObjectIdentity, ObjectAlias, ObjectMentionIdentityLink)))

    def test_link_new_mention_preserves_originals(self):
        args = self.link_args()
        before = self.originals()
        result = self.execute(LINK_TOOL, args)
        self.assertTrue(result.action.result["data"]["created"])
        self.assertEqual(self.f.count(ObjectMentionIdentityLink), 2)
        self.assertEqual(self.originals(), before)
        self.assertEqual(self.identity().revision, 2)

    def test_add_alias_keeps_primary_and_naming_basis(self):
        alias_id = self.add()
        alias = self.f.db.get(ObjectAlias, alias_id)
        self.assertEqual((alias.label, alias.naming_basis, alias.is_primary), ("Second label", "temporary", False))
        self.assertEqual(self.primary().id, self.original_alias_id)

    def test_set_primary_keeps_all_alias_evidence(self):
        alias_id = self.add()
        old = self.f.db.get(ObjectAlias, self.original_alias_id)
        evidence = (old.label, old.naming_basis, old.agent_action_id)
        self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        self.assertEqual(self.primary().id, alias_id)
        old = self.f.db.get(ObjectAlias, self.original_alias_id)
        self.assertEqual((old.label, old.naming_basis, old.agent_action_id), evidence)
        self.assertEqual(old.status, "active")
        self.assertFalse(old.is_primary)

    def test_thing_read_returns_current_primary_with_four_fields(self):
        alias_id = self.add()
        self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        result = read_thing_identity_reference(self.f.db, self.f.principal, identity_id=self.identity_id)
        self.assertEqual(set(result.model_dump()), {"identity_id", "kind", "primary_alias", "naming_basis"})
        self.assertEqual(result.primary_alias, "Second label")
        self.assertEqual(result.naming_basis, "temporary")

    def test_primary_a_to_b_to_a_keeps_ordered_action_history(self):
        alias_id = self.add()
        self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        self.execute(PRIMARY_TOOL, self.primary_args(self.original_alias_id))
        self.assertEqual((self.primary().id, self.identity().revision), (self.original_alias_id, 4))
        receipts = [a.metadata_["thing_receipt"] for a in self.f.db.scalars(
            select(AgentAction).where(AgentAction.tool_name.in_(tuple(ARGUMENTS))))
            if "thing_receipt" in a.metadata_]
        self.assertEqual(sorted(r["revision"] for r in receipts), [2, 3, 4])

    def test_duplicate_alias_new_action_reuses_original_alias(self):
        first = self.add()
        result = self.execute(ADD_ALIAS_TOOL, self.add_args())
        self.assertFalse(result.action.result["data"]["created"])
        self.assertEqual(UUID(result.action.result["data"]["record_id"]), first)
        self.assertEqual(self.f.count(ObjectAlias), 2)

    def test_duplicate_link_new_action_reuses_link(self):
        args = self.link_args()
        first = self.execute(LINK_TOOL, args).action.result["data"]
        next_args = self.args(LINK_TOOL, mention_id=args.mention_id)
        second = self.execute(LINK_TOOL, next_args).action.result["data"]
        self.assertEqual(second["record_id"], first["record_id"])
        self.assertFalse(second["created"])
        self.assertEqual(self.f.count(ObjectMentionIdentityLink), 2)

    def test_identical_alias_on_other_identity_is_not_merged(self):
        label = self.f.arguments.alias
        self.execute(ADD_ALIAS_TOOL, self.add_args(label, naming_basis="user_label"))
        other = self.f.new_mention("thing")
        self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": other.id})))
        self.assertEqual(self.f.count(ObjectIdentity), 2)

    def test_same_alias_different_naming_basis_is_conflict(self):
        self.add()
        with self.assertRaises(ActionValidationError):
            self.plan(ADD_ALIAS_TOOL, self.add_args(naming_basis="user_label"))
        self.assertEqual(self.f.count(ObjectAlias), 2)

    def test_all_tools_require_confirmation_before_writes(self):
        alias_id = self.add()
        cases = [(LINK_TOOL, self.link_args()), (ADD_ALIAS_TOOL, self.add_args("Third")),
                 (PRIMARY_TOOL, self.primary_args(alias_id))]
        before = self.state()
        for tool, args in cases:
            with self.subTest(tool=tool):
                action = self.plan(tool, args, confirm=False)
                with self.assertRaises(common.ExecutorConflictError):
                    common.execute_action(action.action_id, self.f.aid)
                self.assertEqual(self.state(), before)

    def test_all_tools_same_action_is_cached(self):
        alias_id = self.add()
        for tool, args in [(LINK_TOOL, self.link_args()), (ADD_ALIAS_TOOL, self.add_args("Third")),
                           (PRIMARY_TOOL, self.primary_args(alias_id))]:
            args = args.model_copy(update={"expected_revision": self.identity().revision})
            action = self.plan(tool, args)
            original = deepcopy(self.f.execute(action).action.result)
            state = self.state()
            cached = self.f.execute(action)
            self.assertFalse(cached.executor_called)
            self.assertEqual(cached.action.result, original)
            self.assertEqual(self.state(), state)

    def test_old_creation_cached_reply_survives_legitimate_alias_changes(self):
        original = deepcopy(self.creation.result)
        alias_id = self.add()
        self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        cached = self.f.execute(self.creation)
        self.assertFalse(cached.executor_called)
        self.assertEqual(cached.action.result, original)

    def test_old_operation_cached_reply_survives_later_revision(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        original = deepcopy(self.f.execute(action).action.result)
        self.add("Third")
        self.assertEqual(self.f.execute(action).action.result, original)

    def test_finalize_loss_retry_reuses_receipt_for_all_tools(self):
        alias_id = self.add()
        for tool, args in [(LINK_TOOL, self.link_args()), (ADD_ALIAS_TOOL, self.add_args("Third")),
                           (PRIMARY_TOOL, self.primary_args(alias_id))]:
            args = args.model_copy(update={"expected_revision": self.identity().revision})
            action = self.plan(tool, args)
            with patch.object(common, "_finish_success", side_effect=RuntimeError("synthetic-private-token")):
                self.f.execute(action, "failed")
            state = self.state()
            result = self.f.execute(action)
            self.assertTrue(result.action.result["data"]["reused"])
            self.assertEqual(self.state(), state)

    def test_before_commit_failure_rolls_back_all_tools(self):
        alias_id = self.add()
        cases = [(LINK_TOOL, self.link_args()), (ADD_ALIAS_TOOL, self.add_args("Third")),
                 (PRIMARY_TOOL, self.primary_args(alias_id))]
        for tool, args in cases:
            args = args.model_copy(update={"expected_revision": self.identity().revision})
            action = self.plan(tool, args)
            before = self.state()
            def fail(context):
                def hook(): raise RuntimeError("synthetic-password-token")
                return executing.thing_management_executor(context, before_commit=hook)
            with patch.object(common, "get_executor", return_value=fail), captured_output() as output:
                result = self.f.execute(action, "failed")
            self.assertEqual(output.getvalue(), "")
            self.assertNotIn("synthetic-password-token", result.action.error_message)
            self.assertEqual(self.state(), before)
            self.assertNotIn("thing_receipt", self.f.db.get(AgentAction, action.id).metadata_)
            self.f.execute(action)

    def test_alias_insert_failure_has_no_receipt_or_revision_change(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        before = self.state()
        def fail(*a): raise RuntimeError("synthetic-token")
        event.listen(ObjectAlias, "before_insert", fail)
        try: self.f.execute(action, "failed")
        finally: event.remove(ObjectAlias, "before_insert", fail)
        self.assertEqual(self.state(), before)

    def test_primary_mid_switch_failure_restores_previous_primary(self):
        alias_id = self.add()
        action = self.plan(PRIMARY_TOOL, self.primary_args(alias_id))
        before = self.state()
        def fail(mapper, connection, row):
            if row.id == alias_id and row.is_primary: raise RuntimeError("synthetic-token")
        event.listen(ObjectAlias, "before_update", fail)
        try: self.f.execute(action, "failed")
        finally: event.remove(ObjectAlias, "before_update", fail)
        self.assertEqual(self.state(), before)

    def test_stale_attempt_cannot_write_all_tools(self):
        alias_id = self.add()
        for tool, args in [(LINK_TOOL, self.link_args()), (ADD_ALIAS_TOOL, self.add_args("Third")),
                           (PRIMARY_TOOL, self.primary_args(alias_id))]:
            action = self.plan(tool, args)
            _, lease = common._acquire_lease(action.action_id, self.f.aid)
            self.f.db.expire_all()
            self.f.db.get(AgentAction, action.id).attempt_count += 1
            self.f.db.commit()
            before = self.state()
            with self.assertRaises(ObjectIdentityError):
                executing.thing_management_executor(ExecutorContext(str(action.action_id), str(self.f.aid),
                    tool, lease.attempt_count))
            self.assertEqual(self.state(), before)

    def test_same_revision_different_actions_require_new_confirmation(self):
        args = self.add_args()
        first = self.plan(ADD_ALIAS_TOOL, args)
        second = self.plan(ADD_ALIAS_TOOL, args.model_copy(update={"alias": "Alternate"}))
        self.f.execute(first)
        with self.assertRaises(common.ExecutorConflictError):
            self.f.execute(second)
        self.assertEqual(self.f.count(ObjectAlias), 2)

    def test_revision_changed_before_confirmation_is_denied(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args(), confirm=False)
        self.add("Alternate")
        with self.assertRaises(ActionConflictError):
            confirm_action(self.f.db, action.action_id,
                ConfirmationRequest(user_id=self.f.aid, confirmation_id=action.confirmation_id))

    def test_changed_arguments_before_confirmation_is_denied(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args(), confirm=False)
        action.arguments = {**action.arguments, "alias": "Changed"}
        self.f.db.commit()
        with self.assertRaises(ActionConflictError):
            confirm_action(self.f.db, action.action_id,
                ConfirmationRequest(user_id=self.f.aid, confirmation_id=action.confirmation_id))

    def test_changed_arguments_after_confirmation_is_denied(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        action.arguments = {**action.arguments, "alias": "Changed"}
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)

    def test_same_action_changed_arguments_conflict(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        with self.assertRaises(ActionConflictError):
            self.plan(ADD_ALIAS_TOOL, self.add_args("Changed"), action_id=action.action_id)

    def test_cross_account_cannot_execute_or_select_identity(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        with self.assertRaises(common.ExecutorNotFoundError):
            common.execute_action(action.action_id, self.f.bid)
        self.identity().user_id = self.f.bid
        self.f.db.commit()
        with self.assertRaises(ActionValidationError):
            self.plan(ADD_ALIAS_TOOL, self.add_args())

    def test_inactive_after_lease_denied_without_writes(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        _, lease = common._acquire_lease(action.action_id, self.f.aid)
        self.f.db.expire_all()
        self.f.db.get(type(self.f.a), self.f.aid).deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        with self.assertRaises(ObjectIdentityError):
            executing.thing_management_executor(ExecutorContext(str(action.action_id), str(self.f.aid),
                ADD_ALIAS_TOOL, lease.attempt_count))
        self.assertEqual(self.f.count(ObjectAlias), 1)

    def test_deleted_identity_is_denied(self):
        self.identity().deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        with self.assertRaises(ActionValidationError): self.plan(ADD_ALIAS_TOOL, self.add_args())

    def test_other_three_kinds_are_denied(self):
        for kind in ("person", "place", "project"):
            mention = self.f.new_mention(kind)
            result = self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id})))
            args = self.add_args().model_copy(update={"identity_id": UUID(result.action.result["data"]["identity_id"])})
            with self.subTest(kind=kind), self.assertRaises(ActionValidationError):
                self.plan(ADD_ALIAS_TOOL, args)

    def test_nonthing_mention_is_denied(self):
        for kind in ("person", "place", "project"):
            with self.subTest(kind=kind), self.assertRaises(ActionValidationError):
                self.plan(LINK_TOOL, self.link_args(self.f.new_mention(kind)))

    def test_mention_linked_elsewhere_is_not_moved(self):
        mention = self.f.new_mention("thing")
        self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id})))
        with self.assertRaises(ActionValidationError): self.plan(LINK_TOOL, self.link_args(mention))
        self.assertEqual(self.f.count(ObjectIdentity), 2)
        self.assertEqual(self.f.count(ObjectMentionIdentityLink), 2)

    def test_damaged_new_mention_is_denied(self):
        mention = self.f.new_mention("thing")
        args = self.link_args(mention)
        action = self.plan(LINK_TOOL, args)
        mention.label = "XXXX"
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)
        self.assertEqual(self.f.count(ObjectMentionIdentityLink), 1)

    def test_deleted_new_mention_is_denied(self):
        mention = self.f.new_mention("thing")
        args = self.link_args(mention)
        action = self.plan(LINK_TOOL, args)
        mention.deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)

    def test_damaged_linked_mention_blocks_read_and_later_writes(self):
        args = self.link_args()
        self.execute(LINK_TOOL, args)
        self.f.db.get(ObjectMention, args.mention_id).label = "XXXX"
        self.f.db.commit()
        with self.assertRaises(HTTPException):
            read_thing_identity_reference(self.f.db, self.f.principal, identity_id=self.identity_id)
        with self.assertRaises(ActionValidationError): self.plan(ADD_ALIAS_TOOL, self.add_args())

    def test_missing_history_is_not_accepted_as_revision(self):
        result = self.execute(ADD_ALIAS_TOOL, self.add_args())
        action = self.f.db.get(AgentAction, result.action.id)
        action.metadata_ = {k:v for k,v in action.metadata_.items() if k != "thing_receipt"}
        self.f.db.commit()
        with self.assertRaises(HTTPException):
            read_thing_identity_reference(self.f.db, self.f.principal, identity_id=self.identity_id)

    def test_corrupt_history_receipt_is_denied(self):
        result = self.execute(ADD_ALIAS_TOOL, self.add_args())
        action = self.f.db.get(AgentAction, result.action.id)
        action.metadata_ = {**action.metadata_, "thing_receipt": {**action.metadata_["thing_receipt"], "revision": 50}}
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)

    def test_unrecorded_primary_change_is_denied(self):
        alias_id = self.add()
        self.primary().is_primary = False
        self.f.db.flush()
        self.f.db.get(ObjectAlias, alias_id).is_primary = True
        self.f.db.commit()
        with self.assertRaises(HTTPException):
            read_thing_identity_reference(self.f.db, self.f.principal, identity_id=self.identity_id)

    def test_foreign_alias_cannot_become_primary(self):
        other = self.f.new_mention("thing")
        result = self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": other.id})))
        with self.assertRaises(ActionValidationError):
            self.plan(PRIMARY_TOOL, self.primary_args(UUID(result.action.result["data"]["alias_id"])))

    def test_flag_off_denies_all_new_tools(self):
        args = self.add_args()
        with patch.dict(os.environ, {"NOIE_OBJECT_IDENTITY_ENABLED": "false"}):
            with self.assertRaises(ActionValidationError): self.plan(ADD_ALIAS_TOOL, args)

    def test_schema_rejects_implicit_kind_revision_and_invalid_alias(self):
        base = self.add_args().model_dump()
        for change in ({"kind":"place"}, {"user_id":self.f.bid}, {"expected_revision":True},
                       {"expected_revision":0}, {"alias":" "}, {"alias":"\x00"}, {"naming_basis":"official"}):
            with self.subTest(field=list(change)), self.assertRaises(ValidationError):
                AddThingAliasArguments.model_validate({**base, **change})

    def test_gateway_denies_wrong_domain_mode_and_argument_tool(self):
        for domain, mode, tool in (("place", "execute", ADD_ALIAS_TOOL),
                                   ("object", "record", ADD_ALIAS_TOOL),
                                   ("object", "execute", LINK_TOOL)):
            with self.assertRaises(ValidationError):
                GatewayAction(type=domain, intent=tool, mode=mode, confidence=.9,
                    reason="Explicit", requires_confirmation=True, execution_order=1, arguments=self.add_args())

    def test_originals_stay_unchanged_for_alias_add_and_primary_change(self):
        before = self.originals()
        alias_id = self.add()
        self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        self.assertEqual(self.originals(), before)

    def test_private_labels_no_logs_no_sdk_and_no_result_text(self):
        label = "synthetic-password-token"
        with captured_output() as output:
            alias_id = self.add(label)
            result = self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn(label, str(result.action.result))
        self.f.sdk.assert_not_called()

    def test_purge_preserves_other_account_and_removes_new_history_rows(self):
        self.execute(LINK_TOOL, self.link_args())
        alias_id = self.add()
        self.execute(PRIMARY_TOOL, self.primary_args(alias_id))
        lifecycle.deactivate_account(self.f.db, self.f.principal)
        self.assertEqual(lifecycle.purge_deleted_account(self.f.db, self.f.aid), "purged")
        self.assertEqual(self.f.counts(), (0, 0, 0))

    def test_foreign_mention_is_denied(self):
        mention = self.f.new_mention("thing")
        args = self.link_args(mention)
        mention.user_id = self.f.bid
        self.f.db.commit()
        with self.assertRaises(ActionValidationError): self.plan(LINK_TOOL, args)

    def test_source_content_changed_after_approval_is_denied(self):
        action = self.plan(LINK_TOOL, self.link_args())
        self.f.message.content += " changed synthetic source"
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)
        self.assertEqual(self.f.count(ObjectMentionIdentityLink), 1)

    def test_deleted_conversation_blocks_all_existing_results(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        self.f.ca.deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        with self.assertRaises(common.ExecutorNotFoundError): self.f.execute(action)

    def test_corrupt_alias_owner_blocks_followup_and_read(self):
        alias_id = self.add()
        self.f.db.get(ObjectAlias, alias_id).user_id = self.f.bid
        self.f.db.commit()
        with self.assertRaises(ActionValidationError): self.plan(PRIMARY_TOOL, self.primary_args(alias_id))
        with self.assertRaises(HTTPException):
            read_thing_identity_reference(self.f.db, self.f.principal, identity_id=self.identity_id)

    def test_rejected_historical_approval_is_not_valid_history(self):
        result = self.execute(ADD_ALIAS_TOOL, self.add_args())
        self.f.db.get(AgentAction, result.action.id).confirmation_status = "rejected"
        self.f.db.commit()
        with self.assertRaises(HTTPException):
            read_thing_identity_reference(self.f.db, self.f.principal, identity_id=self.identity_id)

    def test_changed_primary_target_after_confirmation_is_denied(self):
        alias_id = self.add()
        action = self.plan(PRIMARY_TOOL, self.primary_args(alias_id))
        action.arguments = {**action.arguments, "alias_id": str(self.original_alias_id)}
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)
        self.assertEqual(self.primary().id, self.original_alias_id)

    def test_stale_finalize_does_not_overwrite_newer_attempt(self):
        action = self.plan(ADD_ALIAS_TOOL, self.add_args())
        original_finish = common._finish_success
        def newer_attempt(lease, result):
            with self.f.factory() as db:
                row = db.scalar(select(AgentAction).where(AgentAction.action_id == lease.action_id))
                row.attempt_count += 1
                db.commit()
            return original_finish(lease, result)
        with patch.object(common, "_finish_success", side_effect=newer_attempt):
            result = common.execute_action(action.action_id, self.f.aid)
        self.assertTrue(result.fenced)
        self.assertIsNone(result.action.result)
        self.assertEqual(result.action.status, "processing")

    def test_malformed_history_receipt_is_fail_closed(self):
        result = self.execute(ADD_ALIAS_TOOL, self.add_args())
        row = self.f.db.get(AgentAction, result.action.id)
        row.metadata_ = {**row.metadata_, "thing_receipt": {"identity_id":"invalid", "revision":True}}
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(row)

    def test_result_contains_only_receipt_not_label_or_source(self):
        result = self.execute(ADD_ALIAS_TOOL, self.add_args())
        self.assertEqual(set(result.action.result["data"]),
                         {"identity_id", "record_id", "revision", "created", "reused"})
        self.assertNotIn(self.f.message.content, str(result.action.result))

    def concurrent(self, tool, args, *, same_action=False):
        actions = [self.plan(tool, a) for a in (args[:1] if same_action else args)]
        contexts = []
        for action in actions:
            _, lease = common._acquire_lease(action.action_id, self.f.aid)
            contexts.append(ExecutorContext(str(action.action_id), str(self.f.aid), tool, lease.attempt_count))
        if same_action:
            contexts *= 2
        self.f.db.close()
        with TemporaryDirectory(prefix="noie-thing-sqlite-") as directory:
            path = Path(directory)/"test.sqlite"
            with closing(sqlite3.connect(path)) as dest, self.f.engine.connect() as source:
                source.connection.driver_connection.backup(dest)
            engine = create_engine("sqlite:///"+path.as_posix(), connect_args={"timeout":10})
            @event.listens_for(engine, "connect")
            def configure(connection, record):
                connection.isolation_level = None
                connection.execute("PRAGMA foreign_keys=ON")
            @event.listens_for(engine, "begin")
            def begin(connection): connection.exec_driver_sql("BEGIN IMMEDIATE")
            factory = sessionmaker(engine, expire_on_commit=False)
            barrier = Barrier(2)
            def run(context):
                barrier.wait(timeout=10)
                try: return executing.thing_management_executor(context).outcome
                except ObjectIdentityError: return "conflict"
            try:
                with patch.object(executing, "SessionLocal", factory), ThreadPoolExecutor(max_workers=2) as pool:
                    outcomes = list(pool.map(run, contexts))
                self.assertCountEqual(outcomes, ["thing_operation_completed",
                                               "thing_operation_completed" if same_action else "conflict"])
                with factory() as db:
                    self.assertEqual(db.get(ObjectIdentity, self.identity_id).revision, args[0].expected_revision+1)
                    self.assertEqual(db.scalar(select(func.count()).select_from(ObjectAlias).where(
                        ObjectAlias.identity_id == self.identity_id, ObjectAlias.is_primary.is_(True))), 1)
                    self.assertEqual(db.scalar(select(func.count()).select_from(ObjectMentionIdentityLink).where(
                        ObjectMentionIdentityLink.mention_id == args[0].mention_id)) if tool == LINK_TOOL else 1, 1)
                    if tool == ADD_ALIAS_TOOL:
                        self.assertEqual(db.scalar(select(func.count()).select_from(ObjectAlias).where(
                            ObjectAlias.identity_id == self.identity_id, ObjectAlias.label == args[0].alias)), 1)
            finally: engine.dispose()

    def test_sqlite_two_connection_same_mention_competition(self):
        args = self.link_args()
        self.concurrent(LINK_TOOL, [args, args])

    def test_sqlite_two_connection_primary_change_competition(self):
        a, b = self.add(), self.add("Third")
        self.concurrent(PRIMARY_TOOL, [self.primary_args(a), self.primary_args(b)])

    def test_sqlite_two_connection_same_action_retry(self):
        args = self.link_args()
        self.concurrent(LINK_TOOL, [args], same_action=True)

    def test_sqlite_two_connection_alias_add_competition(self):
        args = self.add_args()
        self.concurrent(ADD_ALIAS_TOOL, [args, args])


if __name__ == "__main__":
    unittest.main()
