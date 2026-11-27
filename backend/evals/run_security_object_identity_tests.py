"""Synthetic SQLite/Mock and offline DDL, not live PostgreSQL concurrency evidence."""

from copy import deepcopy
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import StringIO
import importlib
import os
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, MetaData, Table, create_engine, delete, event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker

import account_lifecycle_service as lifecycle
from agent import executor_service
from agent import create_object_identity_executor as creating
from agent import object_identity_service as service
from agent.action_schemas import ConfirmationRequest, PersistActionPlanRequest
from agent.action_service import ActionConflictError, ActionValidationError, confirm_action, persist_action_plan
from agent.executor_registry import ExecutorContext
from agent.object_identity_schemas import CreateObjectIdentityArguments
from agent.schemas import OrchestratorAction
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest
from evals import run_security_object_mention_tests as mention_fixture
from evals.run_object_reference_tests import captured_output
from models.activity import Activity
from models.agent_action import AgentAction
from models.conversation import Conversation
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention import ObjectMention
from models.object_mention_identity_link import ObjectMentionIdentityLink


MODELS = (ObjectIdentity, ObjectAlias, ObjectMentionIdentityLink)


class ObjectIdentityTests(unittest.TestCase):
    record = mention_fixture.ObjectMentionTests.record
    request = mention_fixture.ObjectMentionTests.request

    def setUp(self):
        mention_fixture.ObjectMentionTests.setUp(self)
        self.stack.enter_context(patch.dict(os.environ, {"NOIE_OBJECT_IDENTITY_ENABLED": "true"}))
        self.stack.enter_context(patch.object(creating, "SessionLocal", self.factory))
        self.mention = self.new_mention()
        self.arguments = CreateObjectIdentityArguments(mention_id=self.mention.id,
                                                       alias="My NOIE", naming_basis="user_label")

    def tearDown(self):
        mention_fixture.ObjectMentionTests.tearDown(self)

    def count(self, model=ObjectMention):
        return mention_fixture.fixture.ActivityOwnershipTests.count(self, model)

    def counts(self):
        self.db.expire_all()
        return tuple(self.count(model) for model in MODELS)

    def new_mention(self, kind="project"):
        action = mention_fixture.ObjectMentionTests.plan(self, self.args.model_copy(update={"kind": kind}))
        result = executor_service.execute_action(action.action_id, action.user_id)
        self.assertEqual(result.action.status, "completed")
        self.db.expire_all()
        return self.db.get(ObjectMention, UUID(result.action.result["data"]["mention_id"]))

    def plan(self, arguments=None, *, confirm=True, action_id=None, user_id=None):
        plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=action_id or uuid4(),
            type="object", intent=service.TOOL_NAME, mode="execute", reason="Explicit user selection",
            confidence=.9, requires_confirmation=False, execution_order=1,
            arguments=arguments or self.arguments)])).plans[0]
        self.assertEqual(plan.status, "pending_confirmation")
        action = persist_action_plan(self.db, PersistActionPlanRequest(user_id=user_id or self.aid,
            conversation_id=self.ca.id, message_id=self.message.id, plans=[plan]))[0]
        if confirm and action.status == "pending_confirmation":
            action = confirm_action(self.db, action.action_id,
                ConfirmationRequest(user_id=self.aid, confirmation_id=action.confirmation_id))
        return action

    def execute(self, action, status="completed"):
        result = executor_service.execute_action(action.action_id, self.aid)
        self.assertEqual(result.action.status, status)
        self.db.expire_all()
        return result

    def test_four_kinds_are_taken_from_mention(self):
        for kind in ("person", "place", "thing", "project"):
            mention = self.new_mention(kind)
            self.execute(self.plan(self.arguments.model_copy(update={"mention_id": mention.id})))
            self.assertEqual(self.db.scalar(select(ObjectIdentity.kind).join(ObjectMentionIdentityLink,
                ObjectMentionIdentityLink.identity_id == ObjectIdentity.id)
                .where(ObjectMentionIdentityLink.mention_id == mention.id)), kind)
        self.assertEqual(self.counts(), (4, 4, 4))

    def test_temporary_alias_is_not_a_claimed_real_name(self):
        args = self.arguments.model_copy(update={"alias": "Person at cafe", "naming_basis": "temporary"})
        self.execute(self.plan(args))
        alias = self.db.scalar(select(ObjectAlias))
        self.assertEqual((alias.label, alias.naming_basis, alias.is_primary), (args.alias, "temporary", True))
        self.assertEqual(self.db.get(ObjectMention, self.mention.id).identity_status, "unresolved")

    def test_unicode_alias_is_preserved_without_normalization(self):
        alias = "\U0001f4da e\u0301 \uce74\ud398"
        self.execute(self.plan(self.arguments.model_copy(update={"alias": alias})))
        self.assertEqual(self.db.scalar(select(ObjectAlias.label)), alias)

    def test_identical_names_on_different_identities_are_allowed(self):
        self.execute(self.plan())
        other = self.new_mention()
        self.execute(self.plan(self.arguments.model_copy(update={"mention_id": other.id})))
        self.assertEqual(self.counts(), (2, 2, 2))
        self.assertEqual(len(set(self.db.scalars(select(ObjectAlias.identity_id)))), 2)

    def test_confirmation_is_forced_and_no_unconfirmed_writes(self):
        action = self.plan(confirm=False)
        self.assertTrue(action.requires_confirmation)
        with self.assertRaises(executor_service.ExecutorConflictError):
            executor_service.execute_action(action.action_id, self.aid)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_default_flag_is_off(self):
        with patch.dict(os.environ, {"NOIE_OBJECT_IDENTITY_ENABLED": ""}):
            self.assertFalse(service.object_identities_enabled())
            with self.assertRaises(ActionValidationError):
                self.plan()
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_disabled_after_confirmation_blocks_execution(self):
        action = self.plan()
        with patch.dict(os.environ, {"NOIE_OBJECT_IDENTITY_ENABLED": "false"}):
            with self.assertRaises(executor_service.ExecutorConflictError):
                executor_service.execute_action(action.action_id, self.aid)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_schema_forbids_kind_owner_identity_and_blank_alias(self):
        base = self.arguments.model_dump()
        for changes in ({"kind": "person"}, {"user_id": self.bid}, {"identity_id": uuid4()},
                        {"alias": "  "}, {"alias": "\x00"}, {"alias": "x" * 501}, {"naming_basis": "verified"}):
            with self.subTest(changes=list(changes)), self.assertRaises(ValidationError):
                CreateObjectIdentityArguments.model_validate({**base, **changes})

    def test_orchestrator_is_unchanged_and_gateway_rejects_other_domains(self):
        with self.assertRaises(ValidationError):
            OrchestratorAction(type="object", intent=service.TOOL_NAME, mode="execute",
                reason="Explicit", confidence=.9, requires_confirmation=True, execution_order=1)
        for kind, intent, mode in (("object", service.TOOL_NAME, "record"),
                                   ("place", service.TOOL_NAME, "execute"), ("object", "save_object_mention", "execute")):
            with self.assertRaises(ValidationError):
                GatewayAction(type=kind, intent=intent, mode=mode, reason="Explicit", confidence=.9,
                    requires_confirmation=True, execution_order=1, arguments=self.arguments)

    def test_forged_ready_plan_is_rejected(self):
        plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type="object", intent=service.TOOL_NAME,
            mode="execute", reason="Explicit", confidence=.9, requires_confirmation=True,
            execution_order=1, arguments=self.arguments)])).plans[0]
        with self.assertRaises(ActionValidationError):
            persist_action_plan(self.db, PersistActionPlanRequest(user_id=self.aid, conversation_id=self.ca.id,
                message_id=self.message.id, plans=[plan.model_copy(update={"status": "ready", "requires_confirmation": False})]))

    def test_same_plan_reuses_confirmation(self):
        first = self.plan(confirm=False)
        again = self.plan(confirm=False, action_id=first.action_id)
        self.assertEqual((first.id, first.confirmation_id), (again.id, again.confirmation_id))

    def test_same_action_changed_alias_is_rejected(self):
        action = self.plan()
        with self.assertRaises(ActionConflictError):
            self.plan(self.arguments.model_copy(update={"alias": "Changed"}), action_id=action.action_id)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_tampering_before_confirmation_is_rejected(self):
        action = self.plan(confirm=False)
        action.arguments = {**action.arguments, "alias": "Changed"}
        self.db.commit()
        with self.assertRaises(ActionConflictError):
            confirm_action(self.db, action.action_id, ConfirmationRequest(user_id=self.aid, confirmation_id=action.confirmation_id))

    def test_tampering_after_confirmation_is_rejected(self):
        action = self.plan()
        action.arguments = {**action.arguments, "mention_id": str(uuid4())}
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorConflictError):
            self.execute(action)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_other_account_cannot_plan_or_execute(self):
        with self.assertRaises(ActionValidationError):
            self.plan(user_id=self.bid)
        action = self.plan()
        with self.assertRaises(executor_service.ExecutorNotFoundError):
            executor_service.execute_action(action.action_id, self.bid)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_foreign_mention_is_rejected(self):
        self.mention.user_id = self.bid
        self.db.commit()
        with self.assertRaises(ActionValidationError):
            self.plan()

    def test_inactive_account_cannot_execute(self):
        action = self.plan()
        self.a.deleted_at = datetime.now(timezone.utc)
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorDatabaseError):
            self.execute(action)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_deleted_conversation_blocks_execution(self):
        action = self.plan()
        self.ca.deleted_at = datetime.now(timezone.utc)
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorNotFoundError):
            self.execute(action)

    def test_source_author_mismatch_blocks_execution(self):
        action = self.plan()
        self.message.user_id = self.bid
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorNotFoundError):
            self.execute(action)

    def test_deleted_mention_or_damaged_evidence_blocks_plan(self):
        self.activity.metadata_ = {}
        self.db.commit()
        with self.assertRaises(ActionValidationError):
            self.plan()

    def test_deleted_mention_blocks_plan(self):
        self.mention.deleted_at = datetime.now(timezone.utc)
        self.db.commit()
        with self.assertRaises(ActionValidationError):
            self.plan()

    def test_changed_source_snapshot_is_rejected_before_confirmation(self):
        action = self.plan(confirm=False)
        self.message.content += " Additional note."
        self.db.commit()
        with self.assertRaises(ActionConflictError):
            confirm_action(self.db, action.action_id, ConfirmationRequest(user_id=self.aid, confirmation_id=action.confirmation_id))

    def test_source_action_confirmation_is_rechecked(self):
        action = self.plan()
        original = self.db.get(AgentAction, self.mention.agent_action_id)
        original.confirmation_status = "rejected"
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorConflictError):
            self.execute(action)

    def test_completed_action_is_cached_without_duplicate_bundle(self):
        action = self.plan()
        first = deepcopy(self.execute(action).action.result)
        result = self.execute(action)
        self.assertFalse(result.executor_called)
        self.assertEqual(first, result.action.result)
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_competing_approved_actions_cannot_create_two_identities(self):
        first, second = self.plan(), self.plan()
        self.execute(first)
        with self.assertRaises(executor_service.ExecutorConflictError):
            self.execute(second)
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_sqlite_two_connections_conflict_leaves_one_complete_bundle(self):
        """Actual SQLite contention; PostgreSQL row locks still need separate verification."""
        actions = [self.plan(), self.plan()]
        contexts = []
        for action in actions:
            _, lease = executor_service._acquire_lease(action.action_id, self.aid)
            contexts.append(ExecutorContext(str(action.action_id), str(self.aid), service.TOOL_NAME, lease.attempt_count))
        self.db.close()
        with TemporaryDirectory(prefix="noie-identity-sqlite-") as directory:
            path = Path(directory) / "test.sqlite"
            with closing(sqlite3.connect(path)) as destination, self.engine.connect() as source:
                source.connection.driver_connection.backup(destination)
            engine = create_engine("sqlite:///" + path.as_posix(), connect_args={"timeout": 2})
            @event.listens_for(engine, "connect")
            def enable_fk(connection, record):
                connection.execute("PRAGMA foreign_keys=ON")
            factory = sessionmaker(engine, expire_on_commit=False)
            ready = Barrier(2)
            def run(context):
                ready.wait(timeout=10)
                try:
                    return creating.create_object_identity_executor(context).outcome
                except service.ObjectIdentityError:
                    return "conflict"
            try:
                with patch.object(creating, "SessionLocal", factory), ThreadPoolExecutor(max_workers=2) as pool:
                    outcomes = list(pool.map(run, contexts))
                self.assertCountEqual(outcomes, ["object_identity_created", "conflict"])
                with factory() as db:
                    self.assertEqual(tuple(db.scalar(select(func.count()).select_from(model)) for model in MODELS), (1, 1, 1))
            finally:
                engine.dispose()

    def test_before_commit_failure_rolls_back_all_three_and_retry_succeeds(self):
        action = self.plan()
        def fail(context):
            def before_commit():
                raise RuntimeError("SYNTHETIC_PASSWORD_TOKEN")
            return creating.create_object_identity_executor(context, before_commit=before_commit)
        with patch.object(executor_service, "get_executor", return_value=fail), captured_output() as output:
            result = self.execute(action, "failed")
        self.assertEqual(self.counts(), (0, 0, 0))
        self.assertNotIn("SYNTHETIC_PASSWORD_TOKEN", output.getvalue() + result.action.error_message)
        self.execute(action)
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_partial_flush_failure_rolls_back_identity_and_alias(self):
        action = self.plan()
        with patch.object(service, "_saved_bundle", side_effect=[None, None, service.ObjectIdentityError()]):
            self.execute(action, "failed")
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_finalize_loss_retry_reuses_same_bundle(self):
        action = self.plan()
        with patch.object(executor_service, "_finish_success", side_effect=RuntimeError("PRIVATE_FAILURE")):
            self.execute(action, "failed")
        ids = tuple(self.db.scalar(select(model.id)) for model in MODELS)
        result = self.execute(action)
        self.assertTrue(result.action.result["data"]["reused"])
        self.assertEqual(ids, tuple(self.db.scalar(select(model.id)) for model in MODELS))
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_stale_attempt_cannot_write(self):
        action = self.plan()
        _, lease = executor_service._acquire_lease(action.action_id, self.aid)
        self.db.expire_all()
        self.db.get(AgentAction, action.id).attempt_count += 1
        self.db.commit()
        with self.assertRaises(service.ObjectIdentityError):
            creating.create_object_identity_executor(ExecutorContext(str(action.action_id), str(self.aid),
                service.TOOL_NAME, lease.attempt_count))
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_corrupt_saved_kind_blocks_cached_result(self):
        action = self.plan()
        self.execute(action)
        self.db.scalar(select(ObjectIdentity)).kind = "person"
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorConflictError):
            self.execute(action)

    def test_corrupt_saved_alias_owner_blocks_cached_result(self):
        action = self.plan()
        self.execute(action)
        self.db.scalar(select(ObjectAlias)).user_id = self.bid
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorConflictError):
            self.execute(action)

    def test_partial_saved_bundle_is_not_recreated(self):
        action = self.plan()
        self.execute(action)
        self.db.execute(delete(ObjectAlias))
        self.db.commit()
        with self.assertRaises(executor_service.ExecutorConflictError):
            self.execute(action)
        self.assertEqual(self.counts(), (1, 0, 1))

    def test_primary_alias_unique_constraint(self):
        action = self.plan()
        self.execute(action)
        identity = self.db.scalar(select(ObjectIdentity))
        other_action = self.db.get(AgentAction, self.mention.agent_action_id)
        self.db.add(ObjectAlias(user_id=self.aid, identity_id=identity.id, agent_action_id=other_action.id,
                                label="Another alias", naming_basis="temporary"))
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_active_mention_link_unique_constraint(self):
        action = self.plan()
        self.execute(action)
        identity = self.db.scalar(select(ObjectIdentity))
        self.db.add(ObjectMentionIdentityLink(user_id=self.aid, identity_id=identity.id,
            mention_id=self.mention.id, agent_action_id=self.mention.agent_action_id))
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_original_message_activity_mention_are_unchanged(self):
        models = (Message, Activity, ObjectMention)
        before = [list(self.db.execute(select(model.__table__)).mappings()) for model in models]
        self.execute(self.plan())
        after = [list(self.db.execute(select(model.__table__)).mappings()) for model in models]
        self.assertEqual(before, after)

    def test_database_failure_has_no_private_output_or_partial_bundle(self):
        action = self.plan()
        with patch.object(service, "validate_identity_source", side_effect=SQLAlchemyError("PRIVATE_DB_PASSWORD")), captured_output() as output:
            with self.assertRaises(executor_service.ExecutorDatabaseError) as error:
                self.execute(action)
        self.assertNotIn("PRIVATE_DB_PASSWORD", str(error.exception) + output.getvalue())
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_success_has_no_private_logs_or_sdk_calls(self):
        with captured_output() as output:
            result = self.execute(self.plan())
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn(self.arguments.alias, str(result.action.result))
        self.sdk.assert_not_called()

    def test_account_purge_removes_bundle_before_original_sources(self):
        self.execute(self.plan())
        self.execute(self.plan(self.arguments.model_copy(update={"mention_id": self.new_mention().id})))
        aliases = list(self.db.scalars(select(ObjectAlias)))
        links = list(self.db.scalars(select(ObjectMentionIdentityLink)))
        # Only synthetic history references; Phase 1 offers no history-changing tool.
        aliases[1].supersedes_alias_id = aliases[0].id
        links[1].supersedes_link_id = links[0].id
        self.db.commit()
        lifecycle.validate_inventory()
        lifecycle.deactivate_account(self.db, self.principal)
        self.assertEqual(lifecycle.purge_deleted_account(self.db, self.aid), "purged")
        self.assertEqual(self.counts(), (0, 0, 0))
        self.assertIsNotNone(self.db.get(Conversation, self.cb.id))

    def test_cross_account_reference_aborts_purge_without_touching_other_user(self):
        self.execute(self.plan())
        self.db.scalar(select(ObjectAlias)).user_id = self.bid
        self.db.commit()
        lifecycle.deactivate_account(self.db, self.principal)
        with self.assertRaises(lifecycle.AccountLifecycleError) as error:
            lifecycle.purge_deleted_account(self.db, self.aid)
        self.assertEqual(error.exception.code, "CROSS_ACCOUNT_REFERENCE")
        self.assertEqual(self.counts(), (1, 1, 1))
        self.assertIsNotNone(self.db.get(Message, self.message.id))

    def test_parent_fk_restrict_is_enforced(self):
        self.execute(self.plan())
        for model in (ObjectMention, ObjectIdentity):
            with self.assertRaises(IntegrityError):
                self.db.execute(delete(model))
                self.db.commit()
            self.db.rollback()


class ObjectIdentityMigrationTests(unittest.TestCase):
    def test_model_migration_columns_constraints_indexes_match(self):
        migration = importlib.import_module("migrations.versions.20261010_0023_add_object_identities")
        class Capture:
            def __init__(self):
                from database import Base
                self.meta = MetaData(naming_convention=Base.metadata.naming_convention)
                self.indexes = {}
            def create_table(self, name, *items):
                Table(name, self.meta, *items)
            def create_index(self, name, table, columns, **kwargs):
                self.indexes[name] = (table, tuple(columns), kwargs.get("unique", False),
                                      str(kwargs.get("postgresql_where", "")))
        capture = Capture()
        with patch.object(migration, "op", capture):
            migration.upgrade()
        for model in MODELS:
            expected, actual = model.__table__, capture.meta.tables[model.__tablename__]
            def columns(table):
                return {c.name: (str(c.type.compile(dialect=postgresql.dialect())), c.nullable,
                    str(c.server_default.arg) if c.server_default else None) for c in table.columns}
            def constraints(table):
                result = {}
                for c in table.constraints:
                    if isinstance(c, CheckConstraint):
                        value = str(c.sqltext)
                    elif hasattr(c, "elements"):
                        value = (c.ondelete, tuple(e.target_fullname for e in c.elements), tuple(e.parent.name for e in c.elements))
                    else:
                        value = tuple(col.name for col in c.columns)
                    result[c.name] = (type(c).__name__, value)
                return result
            self.assertEqual(columns(actual), columns(expected))
            self.assertEqual(constraints(actual), constraints(expected))
        expected_indexes = {i.name: (model.__tablename__, tuple(c.name for c in i.columns), i.unique,
            str(i.dialect_options["postgresql"].get("where")) if i.dialect_options["postgresql"].get("where") is not None else "")
            for model in MODELS for i in model.__table__.indexes}
        self.assertEqual(capture.indexes, expected_indexes)
        self.assertEqual(migration.down_revision, "20261009_0022")

    def test_offline_upgrade_has_only_three_new_tables_and_single_head(self):
        from alembic.script import ScriptDirectory
        from contextlib import redirect_stdout, redirect_stderr
        root = Path(__file__).resolve().parents[1]
        output = StringIO()
        config = Config(str(root / "alembic.ini"), output_buffer=output)
        config.set_main_option("script_location", str(root / "migrations"))
        scripts = ScriptDirectory.from_config(config)
        self.assertEqual(scripts.get_heads(), ["20261011_0025"])
        self.assertEqual(scripts.get_revision("20261011_0025").down_revision, "20261010_0024")
        self.assertEqual(scripts.get_revision("20261010_0024").down_revision, "20261010_0023")
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://offline:offline@invalid/offline"}), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            command.upgrade(config, "20261009_0022:20261010_0023", sql=True)
        sql = output.getvalue()
        for table in ("object_identities", "object_aliases", "object_mention_identity_links"):
            self.assertIn("CREATE TABLE " + table, sql)
        self.assertEqual(sql.count("CREATE TABLE "), 3)
        self.assertIn("WHERE status = 'active' AND deleted_at IS NULL", sql)
        self.assertNotIn("ALTER TABLE object_mentions", sql)
        self.assertNotIn("UPDATE messages", sql)


if __name__ == "__main__":
    unittest.main()
