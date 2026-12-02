"""Offline isolation boundary checks; never connect to a DB, issuer or model."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from integration_environment import (integration_enabled, model_calls_blocked,
    readiness, require_synthetic_subject, validate_integration)
from resource_budget import ResourceBudgetExceeded, create_model_response

SUBJECT = "10000000-0000-4000-8000-000000000001"


def environment():
    database = Path(tempfile.gettempdir()) / "noie-iphone-integration" / "iphone-test" / "test.sqlite3"
    return {"NOIE_RUNTIME_ENV": "integration", "NOIE_TEST_ENV_ID": "iphone-test",
        "PYTHON_DOTENV_DISABLED": "1", "NOIE_TEST_SYNTHETIC_ONLY": "1",
        "NOIE_TEST_AUTH_ISOLATED": "1", "NOIE_AUTH_ENABLED": "1",
        "SUPABASE_URL": "https://192.168.1.20:8444",
        "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_SYNTHETIC",
        "NOIE_TEST_AUTH_SUBJECTS": SUBJECT, "DATABASE_URL": "sqlite:///" + database.as_posix()}


class IphoneIsolationTests(unittest.TestCase):
    def test_legacy_defaults_are_unchanged(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(integration_enabled())
            self.assertFalse(model_calls_blocked())
            self.assertIsNone(validate_integration("postgresql://not-used"))
            self.assertIsNone(readiness())

    def test_valid_configuration_is_read_only_and_ready(self):
        with patch.dict(os.environ, environment(), clear=True):
            with patch("socket.socket", side_effect=AssertionError("no network")):
                config = validate_integration(os.environ["DATABASE_URL"])
                self.assertEqual(config["subjects"], frozenset({SUBJECT}))
                value = readiness()
                self.assertEqual(value["model_calls"], "blocked")
                self.assertEqual(value["database"], "isolated_sqlite")
                self.assertNotIn("subjects", value)
                self.assertNotIn("SUPABASE_PUBLISHABLE_KEY", value)

    def test_missing_flags_and_auth_are_rejected(self):
        for key in environment():
            if key in {"NOIE_RUNTIME_ENV", "DATABASE_URL"}:
                continue
            with self.subTest(key=key), patch.dict(os.environ, environment(), clear=True):
                del os.environ[key]
                with self.assertRaises(ValueError):
                    validate_integration(os.environ["DATABASE_URL"])

    def test_other_database_and_auth_targets_are_rejected(self):
        for change in [{"DATABASE_URL": "postgresql://not-used/db"},
            {"DATABASE_URL": "sqlite:///existing.sqlite3"}, {"DATABASE_URL": "sqlite:///:memory:"},
            {"SUPABASE_URL": "https://example.supabase.co"}, {"SUPABASE_URL": "http://192.168.1.20"},
            {"SUPABASE_URL": "https://user:pass@192.168.1.20"}, {"NOIE_AUTH_ENABLED": "0"},
            {"NOIE_TEST_AUTH_SUBJECTS": "not-a-subject"}]:
            with self.subTest(change=change), patch.dict(os.environ, {**environment(), **change}, clear=True):
                with self.assertRaises(ValueError):
                    validate_integration(os.environ["DATABASE_URL"])

    def test_only_allowlisted_verified_subject_is_accepted(self):
        with patch.dict(os.environ, environment(), clear=True):
            require_synthetic_subject(SUBJECT)
            with self.assertRaises(ValueError):
                require_synthetic_subject("10000000-0000-4000-8000-000000000002")

    def test_model_block_precedes_sdk_transport_and_reservation(self):
        for transport in ("responses", "local_chat_completions"):
            with self.subTest(transport=transport), patch.dict(os.environ,
                    {**environment(), "NOIE_MODEL_TRANSPORT": transport, "NOIE_MODEL_CALLS_DISABLED": "0"}, clear=True):
                client = Mock()
                with patch("resource_budget.ModelBudget.reserve") as reserve:
                    with self.assertRaises(ResourceBudgetExceeded):
                        create_model_response(client, model="SYNTHETIC", input="SYNTHETIC")
                    reserve.assert_not_called()
                self.assertEqual(client.mock_calls, [])

    def test_explicit_block_and_unknown_mode_cannot_dispatch(self):
        for env in ({"NOIE_MODEL_CALLS_DISABLED": "1"}, {"NOIE_RUNTIME_ENV": "typo"}):
            with patch.dict(os.environ, env, clear=True):
                client = Mock()
                with self.assertRaises(ValueError):
                    create_model_response(client, model="SYNTHETIC", input="SYNTHETIC")
                self.assertEqual(client.mock_calls, [])

    def test_legacy_mock_model_dispatch_remains_available(self):
        with patch.dict(os.environ, {}, clear=True):
            client = Mock()
            client.responses.create.return_value.output_text = "SYNTHETIC"
            client.responses.create.return_value.status = "completed"
            create_model_response(client, model="SYNTHETIC", input="SYNTHETIC", max_output_tokens=16)
            client.responses.create.assert_called_once()

    def test_readiness_asgi_is_not_authentication_and_hides_configuration_errors(self):
        # No application DB is configured during imports; no schema is created.
        with patch.dict(os.environ, {"PYTHON_DOTENV_DISABLED": "1", "DATABASE_URL": ""}, clear=True):
            import main
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(client.get("/integration-test/ready").status_code, 404)
        with patch.dict(os.environ, environment(), clear=True):
            response = client.get("/integration-test/ready")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), readiness())
            self.assertEqual(response.headers["cache-control"], "no-store")
            # A readiness marker cannot bypass existing Bearer authentication.
            self.assertEqual(client.get("/account").status_code, 401)
            os.environ["NOIE_TEST_SYNTHETIC_ONLY"] = "0"
            response = client.get("/integration-test/ready")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("DATABASE_URL", response.text)


if __name__ == "__main__":
    unittest.main()
