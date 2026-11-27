"""Real read/creation services on synthetic SQLite; no live DB or SDK evidence."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
from io import StringIO
import os
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError

from agent import thing_reference_service as service
from agent.thing_reference_schemas import ThingIdentityReference
from auth_context import AuthPrincipal
from evals import run_security_object_identity_tests as fixture
from models.agent_action import AgentAction
from models.object_alias import ObjectAlias
from models.object_identity import ObjectIdentity
from models.object_mention_identity_link import ObjectMentionIdentityLink


class ThingReferenceTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.ObjectIdentityTests(methodName="runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.mention = self.f.new_mention("thing")
        self.action = self.f.plan(self.f.arguments.model_copy(update={"mention_id": self.mention.id,
                                                                    "alias": "My equipment"}))
        outcome = self.f.execute(self.action)
        self.identity_id = UUID(outcome.action.result["data"]["identity_id"])
        self.alias = self.f.db.scalar(select(ObjectAlias).where(ObjectAlias.identity_id == self.identity_id))
        self.link = self.f.db.scalar(select(ObjectMentionIdentityLink).where(
            ObjectMentionIdentityLink.identity_id == self.identity_id))

    @contextmanager
    def readonly(self):
        statements = []
        def capture(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)
        event.listen(self.f.engine, "before_cursor_execute", capture)
        try:
            with patch.object(self.f.db, "flush", side_effect=AssertionError("Read must not flush")), \
                    patch.object(self.f.db, "commit", side_effect=AssertionError("Read must not commit")), \
                    patch.object(self.f.db, "rollback", side_effect=AssertionError("Read must not rollback")):
                yield
        finally:
            event.remove(self.f.engine, "before_cursor_execute", capture)
            self.assertTrue(all(sql.lstrip().upper().startswith("SELECT ") for sql in statements))
            self.f.sdk.assert_not_called()

    def read(self, *, principal=None, identity_id=None):
        with self.readonly():
            return service.read_thing_identity_reference(self.f.db,
                self.f.principal if principal is None else principal,
                identity_id=self.identity_id if identity_id is None else identity_id)

    def denied(self, status=404, **kwargs):
        output, error = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(error), self.assertRaises(HTTPException) as caught:
            self.read(**kwargs)
        self.assertEqual(caught.exception.status_code, status)
        self.assertEqual((output.getvalue(), error.getvalue()), ("", ""))
        self.assertNotIn("synthetic-secret", str(caught.exception))
        return caught.exception

    def test_active_thing_returns_only_minimum_fields_without_writes_or_sdk(self):
        output, error = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            response = self.read()
        self.assertIsInstance(response, ThingIdentityReference)
        self.assertEqual(response.model_dump(), dict(identity_id=self.identity_id, kind="thing",
            primary_alias="My equipment", naming_basis="user_label"))
        self.assertEqual((output.getvalue(), error.getvalue()), ("", ""))

    def test_temporary_alias_remains_user_assigned_not_a_verified_name(self):
        mention = self.f.new_mention("thing")
        action = self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id,
            "alias": "Unnamed equipment", "naming_basis": "temporary"}))
        result = self.f.execute(action)
        response = self.read(identity_id=UUID(result.action.result["data"]["identity_id"]))
        self.assertEqual((response.primary_alias, response.naming_basis), ("Unnamed equipment", "temporary"))

    def test_other_three_kinds_are_denied_without_changing_common_creation(self):
        for kind in ("person", "place", "project"):
            with self.subTest(kind=kind):
                mention = self.f.new_mention(kind)
                result = self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id})))
                self.denied(identity_id=UUID(result.action.result["data"]["identity_id"]))

    def test_other_account_and_missing_identity_have_same_denial(self):
        other = self.denied(principal=AuthPrincipal(self.f.bid))
        missing = self.denied(identity_id=uuid4())
        self.assertEqual(other.detail, missing.detail)

    def test_principal_required(self):
        self.denied(401, principal="synthetic-secret-token")

    def test_invalid_identity_input_has_fixed_422(self):
        error = self.denied(422, identity_id="synthetic-secret-password")
        self.assertEqual(error.detail, "Invalid Thing identity reference")

    def test_identity_flag_off_is_unavailable(self):
        with patch.dict(os.environ, {"NOIE_OBJECT_IDENTITY_ENABLED": "false"}):
            self.denied(503)

    def test_mention_flag_off_is_unavailable(self):
        with patch.dict(os.environ, {"NOIE_OBJECT_MENTION_ENABLED": "false"}):
            self.denied(503)

    def test_inactive_account_is_denied(self):
        self.f.a.deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        self.denied()

    def test_deleted_conversation_is_denied(self):
        self.f.ca.deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        self.denied()

    def test_message_owner_mismatch_is_denied(self):
        self.f.message.user_id = self.f.bid
        self.f.db.commit()
        self.denied()

    def test_non_user_message_is_denied(self):
        self.f.message.role = "assistant"
        self.f.db.commit()
        self.denied()

    def test_deleted_mention_is_denied(self):
        self.mention.deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        self.denied()

    def test_db_valid_damaged_mention_is_denied(self):
        self.mention.label = "XXXX"
        self.f.db.commit()
        self.denied()

    def test_damaged_activity_evidence_is_denied(self):
        self.f.activity.metadata_ = {"synthetic-secret-token": "synthetic-secret-password"}
        self.f.db.commit()
        self.denied()

    def test_source_text_change_is_denied_without_reflection(self):
        self.f.message.content += " synthetic-secret-password synthetic-secret-token"
        self.f.db.commit()
        self.denied()

    def test_identity_archived_or_deleted_is_denied(self):
        identity = self.f.db.get(ObjectIdentity, self.identity_id)
        for status, deleted in (("archived", None), ("active", datetime.now(timezone.utc))):
            identity.status, identity.deleted_at = status, deleted
            self.f.db.commit()
            self.denied()

    def test_alias_deleted_retracted_or_nonprimary_is_denied(self):
        for status, deleted, primary in (("active", datetime.now(timezone.utc), True),
                                        ("retracted", None, True), ("active", None, False)):
            self.alias.status, self.alias.deleted_at, self.alias.is_primary = status, deleted, primary
            self.f.db.commit()
            self.denied()

    def test_link_deleted_retracted_or_foreign_is_denied(self):
        for status, deleted, owner in (("active", datetime.now(timezone.utc), self.f.aid),
                                     ("retracted", None, self.f.aid), ("active", None, self.f.bid)):
            self.link.status, self.link.deleted_at, self.link.user_id = status, deleted, owner
            self.f.db.commit()
            self.denied()

    def missing_row(self, model):
        from sqlalchemy import delete

        with self.f.factory() as db:
            db.execute(delete(model).where(model.identity_id == self.identity_id))
            db.commit()
        self.denied()
        self.f.db.expire_all()

    def test_missing_alias_is_denied_not_repaired(self):
        self.missing_row(ObjectAlias)
        self.assertEqual(self.f.counts(), (1, 0, 1))

    def test_missing_link_is_denied_not_repaired(self):
        self.missing_row(ObjectMentionIdentityLink)
        self.assertEqual(self.f.counts(), (1, 1, 0))

    def test_cross_account_alias_is_denied(self):
        self.alias.user_id = self.f.bid
        self.f.db.commit()
        self.denied()

    def test_kind_mismatch_is_denied(self):
        self.f.db.get(ObjectIdentity, self.identity_id).kind = "person"
        self.f.db.commit()
        self.denied()

    def test_creation_action_must_be_completed_and_confirmed(self):
        for status, confirmation in (("failed", "confirmed"), ("completed", "rejected")):
            self.action.status, self.action.confirmation_status = status, confirmation
            self.f.db.commit()
            self.denied()

    def test_changed_approved_alias_and_binding_are_denied(self):
        self.action.arguments = {**self.action.arguments, "alias": "synthetic-secret-token"}
        self.f.db.commit()
        self.denied()

    def test_changed_source_binding_is_denied(self):
        self.action.metadata_ = {**self.action.metadata_, "object_identity_source_binding": "synthetic-secret-token"}
        self.f.db.commit()
        self.denied()

    def test_stored_alias_must_match_approved_alias(self):
        self.alias.label = "synthetic-secret-password"
        self.f.db.commit()
        self.denied()

    def test_metadata_and_action_fields_are_not_returned(self):
        self.action.metadata_ = {**self.action.metadata_, "private": "synthetic-secret-token"}
        self.f.db.commit()
        response = self.read().model_dump(mode="json")
        self.assertEqual(set(response), {"identity_id", "kind", "primary_alias", "naming_basis"})
        encoded = str(response)
        for private in (self.f.message.content, "synthetic-secret", str(self.action.action_id),
                        str(self.f.message.id), str(self.f.ca.id), str(self.f.aid)):
            self.assertNotIn(private, encoded)

    def test_query_failure_is_fixed_503_without_private_output(self):
        with patch.object(self.f.db, "execute", side_effect=SQLAlchemyError("synthetic-secret-password")):
            error = self.denied(503)
        self.assertEqual(error.detail, "Thing identity reference unavailable")
        self.assertTrue(error.__suppress_context__)

    def test_pending_orm_changes_are_not_flushed_or_used_as_source(self):
        with self.f.db.no_autoflush:
            self.action.arguments = {**self.action.arguments, "alias": "synthetic-secret-pending"}
            self.f.message.content = "synthetic-secret-pending"
        response = self.read()
        self.assertEqual(response.primary_alias, "My equipment")
        self.assertTrue(self.f.db.is_modified(self.f.message))
        self.assertTrue(self.f.db.is_modified(self.action))

    def test_db_valid_source_span_corruption_is_denied(self):
        self.mention.source_start += 1
        self.mention.source_end += 1
        self.f.db.commit()
        self.denied()

    def test_creation_action_owner_mismatch_is_denied(self):
        self.action.user_id = self.f.bid
        self.f.db.commit()
        self.denied()

    def test_source_mention_approval_is_rechecked(self):
        source = self.f.db.get(AgentAction, self.mention.agent_action_id)
        source.confirmation_status = "rejected"
        self.f.db.commit()
        self.denied()

    def test_link_to_other_identity_is_denied(self):
        mention = self.f.new_mention("thing")
        result = self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id})))
        self.link.identity_id = UUID(result.action.result["data"]["identity_id"])
        self.f.db.commit()
        self.denied()

    def test_alias_to_other_identity_is_denied(self):
        mention = self.f.new_mention("thing")
        result = self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id})))
        self.alias.is_primary = False
        self.alias.identity_id = UUID(result.action.result["data"]["identity_id"])
        self.f.db.commit()
        self.denied()

    def test_repeated_reads_preserve_all_database_rows(self):
        def snapshot():
            return tuple(deepcopy([dict(row) for row in self.f.db.execute(select(table)).mappings()])
                         for table in fixture.lifecycle.Base.metadata.sorted_tables)
        before = snapshot()
        self.assertEqual(self.read(), self.read())
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
