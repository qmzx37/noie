"""Opt-in, disposable iPhone environment. No DB or network operations here."""

import ipaddress
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from uuid import UUID


def integration_enabled():
    mode = os.getenv("NOIE_RUNTIME_ENV", "legacy")
    if mode not in {"legacy", "integration"}:
        raise ValueError("invalid_runtime_environment")
    return mode == "integration"


def model_calls_blocked():
    return integration_enabled() or os.getenv("NOIE_MODEL_CALLS_DISABLED") == "1"


def _private_https(value):
    parsed = urlsplit(value)
    try:
        address = ipaddress.IPv4Address(parsed.hostname)
        local = address.is_loopback or any(address in ipaddress.IPv4Network(net) for net in
            ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    except (ValueError, TypeError):
        local = parsed.hostname == "localhost"
    if (not local or parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment or value != value.strip()):
        raise ValueError("invalid_integration_origin")
    parsed.port  # Reject malformed ports without resolving a hostname.
    return value.rstrip("/")


def validate_integration(database_url):
    if not integration_enabled():
        return None
    env_id = os.getenv("NOIE_TEST_ENV_ID", "")
    if (not re.fullmatch(r"[a-z][a-z0-9-]{2,31}", env_id)
            or os.getenv("PYTHON_DOTENV_DISABLED") != "1"
            or os.getenv("NOIE_TEST_SYNTHETIC_ONLY") != "1"
            or os.getenv("NOIE_TEST_AUTH_ISOLATED") != "1"
            or os.getenv("NOIE_AUTH_ENABLED") != "1"):
        raise ValueError("incomplete_integration_configuration")
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError
    try:
        url = make_url(database_url)
    except ArgumentError:
        raise ValueError("invalid_integration_database") from None
    expected = Path(tempfile.gettempdir()) / "noie-iphone-integration" / env_id / "test.sqlite3"
    if (url.drivername != "sqlite" or url.host or url.username or url.password or url.query
            or not url.database or Path(url.database).resolve() != expected.resolve()):
        raise ValueError("integration_database_must_be_disposable")
    auth_origin = _private_https(os.getenv("SUPABASE_URL", ""))
    if not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", os.getenv("SUPABASE_PUBLISHABLE_KEY", "")):
        raise ValueError("missing_integration_auth_configuration")
    subjects = os.getenv("NOIE_TEST_AUTH_SUBJECTS", "").split(",")
    try:
        if not 1 <= len(subjects) <= 10 or any(str(UUID(s)) != s or UUID(s).int == 0 for s in subjects):
            raise ValueError
    except ValueError:
        raise ValueError("synthetic_account_allowlist_required") from None
    return {"environment_id": env_id, "auth_origin": auth_origin, "subjects": frozenset(subjects)}


def require_synthetic_subject(subject):
    if integration_enabled():
        config = validate_integration(os.getenv("DATABASE_URL", ""))
        if subject not in config["subjects"]:
            raise ValueError("integration_account_not_allowed")


def readiness():
    config = validate_integration(os.getenv("DATABASE_URL", ""))
    if config is None:
        return None
    return {"version": "noie-integration-v1", "environment_id": config["environment_id"],
            "auth_origin": config["auth_origin"], "model_calls": "blocked",
            "database": "isolated_sqlite", "synthetic_only": True}
