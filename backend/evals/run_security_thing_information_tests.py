"""Bundle B uses synthetic SQLite, approved tools and the real fenced executor."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID, uuid4
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError

from auth_context import AuthPrincipal
from agent import executor_service as common, thing_management_executor as executing
from agent.action_service import ActionConflictError, ActionValidationError, confirm_action
from agent.action_schemas import ConfirmationRequest
from agent.executor_registry import ExecutorContext
from agent.object_identity_service import ObjectIdentityError
from agent.object_reference_schemas import SourceSpan
from agent.thing_information_service import read_thing_information
from agent.thing_management_schemas import DETAIL_TOOL, EXPERIENCE_TOOL
from evals import run_security_thing_management_tests as fixture
from evals.run_object_reference_tests import captured_output
from models.agent_action import AgentAction
from models.message import Message
from models.object_alias import ObjectAlias
from models.object_mention import ObjectMention
from evals import run_object_reference_tests as preview_fixture


class ThingInformationTests(unittest.TestCase):
    def setUp(self):
        self.t = fixture.ThingManagementTests()
        self.t.setUp()
        self.f = self.t.f
        self.original_message = self.f.message
        self.t.add("갤럭시북")

    def tearDown(self):
        self.t.tearDown()

    def source(self, text, *, owner=None, conversation=None, role="user"):
        row = Message(user_id=owner or self.f.aid, conversation_id=conversation or self.f.ca.id,
            role=role, content=text, metadata_={}, created_at=datetime.now(timezone.utc))
        self.f.db.add(row)
        self.f.db.commit()
        self.f.message = row
        return row

    def detail(self, text="모델은 Book4야", value="Book4", field="model", previous=None):
        self.source(text)
        start = text.index(value) if value is not None and value in text else 0
        return self.t.args(DETAIL_TOOL, field=field, value=value,
            evidence_span=SourceSpan(start=0, end=len(text)),
            value_span=SourceSpan(start=start, end=start + len(value)) if value else None,
            supersedes_record_id=previous)

    def usage(self, text="갤럭시북으로 NOIE 개발했어"):
        self.source(text)
        start = text.index("갤럭시북")
        behavior = text.index(" ", start + len("갤럭시북")) + 1
        return self.t.args(EXPERIENCE_TOOL, label="갤럭시북",
            source_span=SourceSpan(start=start, end=start + len("갤럭시북")),
            behavior_span=SourceSpan(start=behavior, end=len(text)))

    def read(self, principal=None, **kwargs):
        return read_thing_information(self.f.db, principal or self.f.principal,
            self.t.identity_id, **kwargs)

    def saved(self, tool, args):
        result = self.t.execute(tool, args)
        return UUID(result.action.result["data"]["record_id"])

    def assert_denied(self, tool, args):
        before = self.t.identity().revision
        with self.assertRaises(ActionValidationError):
            self.t.plan(tool, args)
        self.assertEqual(self.t.identity().revision, before)

    def test_detail_exact_value_and_bounded_read(self):
        record = self.saved(DETAIL_TOOL, self.detail())
        detail = self.read().details[0]
        self.assertEqual((detail.record_id, detail.value, detail.is_current), (record, "Book4", True))
        self.assertEqual(set(detail.model_dump()), {"record_id", "field", "value", "knowledge_status", "is_current"})

    def test_detail_all_four_user_selected_fields(self):
        for field in ("product_name", "model", "purchase_time", "feature"):
            self.saved(DETAIL_TOOL, self.detail(field=field))
        self.assertEqual({d.field for d in self.read().details}, {"product_name", "model", "purchase_time", "feature"})

    def test_unknown_is_not_inferred(self):
        self.saved(DETAIL_TOOL, self.detail("구입 시기는 몰라", None, "purchase_time"))
        detail = self.read().details[0]
        self.assertIsNone(detail.value)
        self.assertEqual(detail.knowledge_status, "unknown")

    def test_correction_keeps_first_arguments_and_evidence(self):
        first = self.saved(DETAIL_TOOL, self.detail())
        before = deepcopy(self.f.db.get(AgentAction, first).arguments)
        self.saved(DETAIL_TOOL, self.detail("모델은 Book5야", "Book5", previous=first))
        self.assertEqual(self.f.db.get(AgentAction, first).arguments, before)
        self.assertEqual([(d.value, d.is_current) for d in self.read().details],
                         [("Book4", False), ("Book5", True)])

    def test_missing_predecessor_is_rejected(self):
        self.saved(DETAIL_TOOL, self.detail())
        self.assert_denied(DETAIL_TOOL, self.detail("모델은 Book5야", "Book5"))

    def test_wrong_predecessor_is_rejected(self):
        self.assert_denied(DETAIL_TOOL, self.detail(previous=uuid4()))

    def test_other_field_predecessor_is_rejected(self):
        first = self.saved(DETAIL_TOOL, self.detail())
        self.assert_denied(DETAIL_TOOL, self.detail(field="feature", previous=first))

    def test_detail_label_mismatch_is_rejected(self):
        self.assert_denied(DETAIL_TOOL, self.detail().model_copy(update={"value": "Invented"}))

    def test_detail_outside_evidence_is_rejected(self):
        self.assert_denied(DETAIL_TOOL, self.detail().model_copy(
            update={"evidence_span": SourceSpan(start=0, end=2)}))

    def test_detail_missing_value_span_is_rejected(self):
        self.assert_denied(DETAIL_TOOL, self.detail().model_copy(update={"value_span": None}))

    def test_unknown_with_value_span_is_rejected(self):
        self.assert_denied(DETAIL_TOOL, self.detail().model_copy(update={"value": None}))

    def test_unicode_uses_codepoints(self):
        self.saved(DETAIL_TOOL, self.detail("🙂 제품명은 갤럭시북이야", "갤럭시북", "product_name"))
        self.assertEqual(self.read().details[0].value, "갤럭시북")

    def test_usage_message_only_report(self):
        self.saved(EXPERIENCE_TOOL, self.usage())
        usage = self.read().experiences[0]
        self.assertEqual(usage.action, "NOIE 개발")
        self.assertIsNone(usage.activity_id)
        self.assertEqual(usage.basis, "user_reported")

    def test_usage_explicit_first_person(self):
        self.saved(EXPERIENCE_TOOL, self.usage("나는 갤럭시북으로 공부했어"))
        self.assertEqual(len(self.read().experiences), 1)

    def test_usage_future_is_rejected(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage("갤럭시북으로 공부할 거야"))

    def test_usage_negative_is_rejected(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage("갤럭시북으로 공부 안 했어"))

    def test_usage_question_is_rejected(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage("갤럭시북으로 공부했어?"))

    def test_usage_ongoing_is_not_completed_experience(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage("갤럭시북으로 공부하고 있어"))

    def test_usage_third_person_is_rejected(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage("친구가 갤럭시북으로 공부했어"))

    def test_usage_multiple_reports_are_rejected(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage("갤럭시북으로 공부했어. 운동했어"))

    def test_usage_unknown_alias_is_rejected(self):
        args = self.usage().model_copy(update={"label": "다른 물건"})
        self.assert_denied(EXPERIENCE_TOOL, args)

    def test_usage_wrong_activity_is_rejected(self):
        self.assert_denied(EXPERIENCE_TOOL, self.usage().model_copy(update={"activity_id": self.f.activity.id}))

    def activity_usage(self):
        self.t.add("기타")
        activity, message = preview_fixture.ObjectReferenceTests.record(self.f, "기타 연습했어")
        self.f.message = message
        return self.t.args(EXPERIENCE_TOOL, label="기타", source_span=SourceSpan(start=0, end=2),
            behavior_span=SourceSpan(start=3, end=len(message.content)), activity_id=activity.id)

    def test_existing_activity_is_reused_without_new_activity(self):
        from models.activity import Activity
        args = self.activity_usage()
        before = self.t.originals()
        count = self.f.count(Activity)
        self.saved(EXPERIENCE_TOOL, args)
        self.assertEqual(self.read().experiences[0].activity_id, args.activity_id)
        self.assertEqual(self.f.count(Activity), count)
        self.assertEqual(self.t.originals(), before)

    def test_existing_activity_cannot_be_ignored(self):
        args = self.activity_usage().model_copy(update={"activity_id": None})
        self.assert_denied(EXPERIENCE_TOOL, args)

    def test_damaged_activity_report_is_rejected(self):
        from models.activity import Activity
        args = self.activity_usage()
        self.f.db.get(Activity, args.activity_id).metadata_ = {}
        self.f.db.commit()
        with self.assertRaises((ActionValidationError, HTTPException)):
            self.t.plan(EXPERIENCE_TOOL, args)

    def test_usage_span_does_not_accept_partial_report(self):
        args = self.usage()
        self.assert_denied(EXPERIENCE_TOOL, args.model_copy(
            update={"behavior_span": SourceSpan(start=args.behavior_span.start, end=args.behavior_span.end - 1)}))

    def test_same_source_other_action_reuses_experience_record(self):
        args = self.usage()
        first = self.saved(EXPERIENCE_TOOL, args)
        args = args.model_copy(update={"expected_revision": self.t.identity().revision})
        second = self.t.execute(EXPERIENCE_TOOL, args).action.result["data"]
        self.assertEqual(UUID(second["record_id"]), first)
        self.assertFalse(second["created"])
        self.assertEqual(len(self.read().experiences), 1)

    def test_same_action_is_cached_for_both_tools(self):
        for tool, args in ((DETAIL_TOOL, self.detail()),):
            action = self.t.plan(tool, args)
            first = self.f.execute(action).action.result
            again = self.f.execute(action).action.result
            self.assertEqual(first, again)
        args = self.usage()
        action = self.t.plan(EXPERIENCE_TOOL, args)
        first = self.f.execute(action).action.result
        self.assertEqual(first, self.f.execute(action).action.result)
        self.assertEqual((len(self.read().details), len(self.read().experiences)), (1, 1))

    def test_confirmation_required_for_both_tools(self):
        for tool in (DETAIL_TOOL, EXPERIENCE_TOOL):
            args = self.detail() if tool == DETAIL_TOOL else self.usage()
            action = self.t.plan(tool, args, confirm=False)
            with self.assertRaises(common.ExecutorConflictError):
                common.execute_action(action.action_id, self.f.aid)
        self.assertEqual((len(self.read().details), len(self.read().experiences)), (0, 0))

    def test_changed_approval_is_rejected(self):
        action = self.t.plan(DETAIL_TOOL, self.detail(), confirm=False)
        action.arguments = {**action.arguments, "value": "Modified"}
        self.f.db.commit()
        with self.assertRaises(ActionConflictError):
            confirm_action(self.f.db, action.action_id,
                ConfirmationRequest(user_id=self.f.aid, confirmation_id=action.confirmation_id))

    def test_cross_account_read_is_rejected(self):
        self.saved(DETAIL_TOOL, self.detail())
        with self.assertRaises(HTTPException) as error:
            self.read(AuthPrincipal(user_id=self.f.bid))
        self.assertEqual(error.exception.status_code, 404)

    def test_other_account_source_is_rejected(self):
        args = self.detail()
        self.f.message.user_id = self.f.bid
        self.f.db.commit()
        self.assert_denied(DETAIL_TOOL, args)

    def test_assistant_source_is_rejected(self):
        args = self.detail()
        self.f.message.role = "assistant"
        self.f.db.commit()
        self.assert_denied(DETAIL_TOOL, args)

    def test_inactive_account_blocks_read_and_write(self):
        args = self.detail()
        self.f.db.get(type(self.f.a), self.f.aid).deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        self.assert_denied(DETAIL_TOOL, args)
        with self.assertRaises(HTTPException): self.read()

    def test_deleted_identity_blocks_write(self):
        args = self.detail()
        self.t.identity().deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        self.assert_denied(DETAIL_TOOL, args)

    def test_other_three_kinds_blocked(self):
        for kind in ("person", "place", "project"):
            self.f.message = self.original_message
            mention = self.f.new_mention(kind)
            result = self.f.execute(self.f.plan(self.f.arguments.model_copy(update={"mention_id": mention.id})))
            args = self.detail().model_copy(update={"identity_id": UUID(result.action.result["data"]["identity_id"])})
            self.assert_denied(DETAIL_TOOL, args)

    def test_damaged_root_mention_blocks_read(self):
        self.saved(DETAIL_TOOL, self.detail())
        mention = self.f.db.scalar(select(ObjectMention).where(ObjectMention.kind == "thing"))
        mention.label = "XXXX"
        self.f.db.commit()
        with self.assertRaises(HTTPException): self.read()

    def test_changed_source_blocks_read_and_execute(self):
        action = self.t.plan(DETAIL_TOOL, self.detail())
        self.f.message.content = "모델은 Book5야"
        self.f.db.commit()
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(action)

    def test_changed_saved_source_blocks_read(self):
        self.saved(DETAIL_TOOL, self.detail())
        self.f.message.content += " changed"
        self.f.db.commit()
        with self.assertRaises(HTTPException): self.read()

    def test_deleted_source_conversation_blocks_read(self):
        self.saved(DETAIL_TOOL, self.detail())
        self.f.ca.deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        with self.assertRaises(HTTPException): self.read()

    def test_originals_unchanged(self):
        args = self.usage()
        before = self.t.originals()
        self.saved(EXPERIENCE_TOOL, args)
        self.assertEqual(self.t.originals(), before)

    def test_rollback_has_no_receipt_or_revision(self):
        action = self.t.plan(DETAIL_TOOL, self.detail())
        before = self.t.identity().revision
        # Inject at the real transaction flush boundary.
        def fail_update(mapper, connection, row):
            if row.revision > before: raise RuntimeError("synthetic-only-error")
        event.listen(type(self.t.identity()), "before_update", fail_update)
        try: self.f.execute(action, "failed")
        finally: event.remove(type(self.t.identity()), "before_update", fail_update)
        self.f.db.expire_all()
        self.assertEqual(self.t.identity().revision, before)
        self.assertNotIn("thing_receipt", self.f.db.get(AgentAction, action.id).metadata_)
        self.assertEqual(len(self.read().details), 0)

    def test_stale_attempt_cannot_write(self):
        action = self.t.plan(EXPERIENCE_TOOL, self.usage())
        _, lease = common._acquire_lease(action.action_id, self.f.aid)
        self.f.db.expire_all()
        self.f.db.get(AgentAction, action.id).attempt_count += 1
        self.f.db.commit()
        before = self.t.identity().revision
        with self.assertRaises(ObjectIdentityError):
            executing.thing_management_executor(ExecutorContext(str(action.action_id), str(self.f.aid),
                EXPERIENCE_TOOL, lease.attempt_count))
        self.assertEqual(self.t.identity().revision, before)

    def test_competing_approved_revision_requires_reapproval(self):
        args = self.detail()
        first = self.t.plan(DETAIL_TOOL, args)
        second = self.t.plan(DETAIL_TOOL, args)
        self.f.execute(first)
        with self.assertRaises(common.ExecutorConflictError): self.f.execute(second)
        self.assertEqual(len(self.read().details), 1)

    def test_sqlite_two_connection_detail_competition(self):
        args = self.detail()
        self.t.concurrent(DETAIL_TOOL, [args, args])

    def test_sqlite_two_connection_usage_competition(self):
        args = self.usage()
        self.t.concurrent(EXPERIENCE_TOOL, [args, args])

    def test_sqlite_two_connection_same_action_detail_retry(self):
        args = self.detail()
        self.t.concurrent(DETAIL_TOOL, [args], same_action=True)

    def test_sqlite_two_connection_same_action_usage_retry(self):
        args = self.usage()
        self.t.concurrent(EXPERIENCE_TOOL, [args], same_action=True)

    def test_finalize_loss_is_hidden_until_safe_receipt_retry(self):
        for tool in (DETAIL_TOOL, EXPERIENCE_TOOL):
            args = self.detail() if tool == DETAIL_TOOL else self.usage()
            action = self.t.plan(tool, args)
            with patch.object(common, "_finish_success", side_effect=RuntimeError("synthetic-error")):
                self.f.execute(action, "failed")
            before = self.t.identity().revision
            with self.assertRaises(HTTPException): self.read()
            result = self.f.execute(action)
            self.assertTrue(result.action.result["data"]["reused"])
            self.assertEqual(self.t.identity().revision, before)
        self.assertEqual((len(self.read().details), len(self.read().experiences)), (1, 1))

    def test_before_commit_rollback_and_retry_both_tools(self):
        for tool in (DETAIL_TOOL, EXPERIENCE_TOOL):
            args = self.detail() if tool == DETAIL_TOOL else self.usage()
            action = self.t.plan(tool, args)
            before = self.t.identity().revision
            def fail(context):
                def hook(): raise RuntimeError("synthetic-password")
                return executing.thing_management_executor(context, before_commit=hook)
            with patch.object(common, "get_executor", return_value=fail), captured_output() as output:
                self.f.execute(action, "failed")
            self.assertNotIn("synthetic-password", output.getvalue())
            self.assertEqual(self.t.identity().revision, before)
            self.assertNotIn("thing_receipt", self.f.db.get(AgentAction, action.id).metadata_)
            self.f.execute(action)
            self.assertEqual(self.t.identity().revision, before + 1)

    def test_stale_finalize_cannot_publish_private_result(self):
        action = self.t.plan(DETAIL_TOOL, self.detail())
        finish = common._finish_success
        def newer(lease, result):
            with self.f.factory() as db:
                row = db.scalar(select(AgentAction).where(AgentAction.action_id == lease.action_id))
                row.attempt_count += 1
                db.commit()
            return finish(lease, result)
        with patch.object(common, "_finish_success", side_effect=newer):
            result = common.execute_action(action.action_id, self.f.aid)
        self.assertTrue(result.fenced)
        self.assertIsNone(result.action.result)
        with self.assertRaises(HTTPException): self.read()

    def test_read_cannot_flush_pending_changes(self):
        self.saved(DETAIL_TOOL, self.detail())
        self.f.message.content = "pending secret"
        with patch.object(self.f.db, "flush", side_effect=AssertionError("no_write")), \
             patch.object(self.f.db, "commit", side_effect=AssertionError("no_write")):
            self.assertEqual(self.read().details[0].value, "Book4")
        self.f.db.rollback()

    def test_private_input_is_rejected_without_log(self):
        args = self.detail("내 비밀번호는 synthetic-secret-789", "synthetic-secret-789")
        with captured_output() as output:
            self.assert_denied(DETAIL_TOOL, args)
        self.assertNotIn("synthetic-secret-789", output.getvalue())

    def test_read_contains_no_raw_source_or_metadata(self):
        self.saved(DETAIL_TOOL, self.detail("모델은 Book4야 다른 원문 내용", "Book4"))
        dumped = self.read().model_dump_json()
        for forbidden in ("다른 원문 내용", "metadata", "thing_binding", "message_id", "confirmation_id"):
            self.assertNotIn(forbidden, dumped)

    def test_read_limit_is_strict_and_bounded(self):
        for limit in (0, 101, True, "5"):
            with self.assertRaises(HTTPException): self.read(limit=limit)

    def test_authenticated_principal_is_required(self):
        with self.assertRaises(HTTPException) as error:
            read_thing_information(self.f.db, None, self.t.identity_id)
        self.assertEqual(error.exception.status_code, 401)

    def test_receipt_corruption_is_fail_closed(self):
        record = self.saved(DETAIL_TOOL, self.detail())
        row = self.f.db.get(AgentAction, record)
        row.metadata_ = {**row.metadata_, "thing_receipt": {
            **row.metadata_["thing_receipt"], "record_id": str(uuid4())}}
        self.f.db.commit()
        with self.assertRaises(HTTPException): self.read()

    def test_alias_corruption_is_fail_closed(self):
        self.saved(EXPERIENCE_TOOL, self.usage())
        row = self.f.db.scalar(select(ObjectAlias).where(ObjectAlias.label == "갤럭시북"))
        row.label = "Changed"
        self.f.db.commit()
        with self.assertRaises(HTTPException): self.read()

    def test_db_failure_has_fixed_response_without_private_exception(self):
        with patch.object(self.f.db, "execute", side_effect=SQLAlchemyError("synthetic-private-token")), \
             captured_output() as output, self.assertRaises(HTTPException) as error:
            self.read()
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail, "thing_information_unavailable")
        self.assertNotIn("synthetic-private-token", output.getvalue())

    def test_success_emits_no_source_or_uuid_logs(self):
        args = self.usage()
        text = self.f.message.content
        with captured_output() as output:
            self.saved(EXPERIENCE_TOOL, args)
            self.read()
        for value in (text, str(self.f.message.id), str(self.f.aid), str(self.t.identity_id)):
            self.assertNotIn(value, output.getvalue())

    def test_information_purge_reuses_existing_account_inventory(self):
        import account_lifecycle_service as lifecycle
        self.saved(DETAIL_TOOL, self.detail())
        self.saved(EXPERIENCE_TOOL, self.usage())
        self.f.db.get(type(self.f.a), self.f.aid).deleted_at = datetime.now(timezone.utc)
        self.f.db.commit()
        self.assertEqual(lifecycle.purge_deleted_account(self.f.db, self.f.aid), "purged")
        self.assertEqual(self.f.db.scalars(select(AgentAction).where(
            AgentAction.user_id == self.f.aid)).all(), [])
        self.assertIsNotNone(self.f.db.get(type(self.f.b), self.f.bid))

    def test_no_sdk_calls_during_both_tools_and_reads(self):
        import openai
        with patch.object(openai.resources.responses.Responses, "create",
                side_effect=AssertionError("SDK_FORBIDDEN")) as sdk:
            self.saved(DETAIL_TOOL, self.detail())
            self.saved(EXPERIENCE_TOOL, self.usage())
            self.read()
        sdk.assert_not_called()

    def test_snapshot_read_limit_preserves_history_in_database(self):
        first = self.saved(DETAIL_TOOL, self.detail())
        self.saved(DETAIL_TOOL, self.detail("모델은 Book5야", "Book5", previous=first))
        self.assertEqual([d.value for d in self.read(limit=1).details], ["Book5"])
        self.assertEqual(len(self.read(limit=100).details), 2)


if __name__ == "__main__":
    unittest.main()
