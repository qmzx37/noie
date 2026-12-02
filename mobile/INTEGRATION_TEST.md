# Isolated iPhone Preparation

This is configuration and offline boundary validation, not native acceptance.
SDK48 / RN0.71.14 remain unchanged. No new UI, credentials, account, DB, TLS
certificate, infrastructure or native binary is created by this change.

## App

The integration app uses `dev.noie.integration`, scheme/slug
`noie-integration-test`, a separate storage prefix and Keychain service per
environment. OTA updates are disabled. Existing legacy configuration and storage
remain unchanged; no production credentials or conversations are migrated.

Set these public configuration values in the build/development process, not in
the operating app. Do not put passwords, API secrets or real user data in them:

| Variable | Required Value |
| --- | --- |
| `NOIE_APP_VARIANT` | `integration` |
| `NOIE_TEST_ENV_ID` | Stable ID, e.g. `iphone-test` |
| `NOIE_TEST_API_ORIGIN` | Trusted local HTTPS backend origin |
| `NOIE_TEST_AUTH_ORIGIN` | Separate local test auth HTTPS origin |
| `NOIE_TEST_DAILY_ORIGIN` | Exactly the test API origin |
| `NOIE_TEST_GP24_ORIGIN` | Exactly the test API origin |
| `NOIE_TEST_AUTH_PUBLISHABLE_KEY` | Test issuer's public `sb_publishable_...` key |
| `NOIE_TEST_SYNTHETIC_ONLY` | `1` |

Only RFC1918 IPv4/loopback/localhost HTTPS origins are accepted; API and auth
must have the same hostname. On iPhone, use the PC's private LAN IP, not localhost.
Certificates must be trusted by both device and PC. No HTTP/ATS bypass or tunnel
is configured. No public endpoint fallback is available in integration mode.
Every request first checks the backend's environment/model-block marker without
credentials. The marker is configuration evidence, not authentication or DB health.
OAuth is disabled in integration mode; use only a synthetic test password account.

`npm run start:integration` forces integration mode and offline CLI operation,
validates settings, and refuses to start if the development-client dependency is
absent. It does not install dependencies or build an app. Native build commands
must also explicitly set all integration variables; generic `npm start` remains
the existing legacy workflow. Do not use it for iPhone isolation testing.

## Backend

Use a separate process with `NOIE_RUNTIME_ENV=integration`, `PYTHON_DOTENV_DISABLED=1`,
`NOIE_AUTH_ENABLED=1`, `NOIE_TEST_SYNTHETIC_ONLY=1`, `NOIE_TEST_AUTH_ISOLATED=1`, and
the same `NOIE_TEST_ENV_ID`. Supply a genuinely separate local HTTPS Supabase-
compatible test issuer via `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`; do not
copy operating settings. `NOIE_TEST_AUTH_SUBJECTS` must list 1-10 verified UUID
subjects belonging only to synthetic accounts on that issuer. This is an explicit
operator assertion, not automatic proof that account contents are synthetic.

The only permitted DB is the disposable SQLite file
`%TEMP%/noie-iphone-integration/<environment-id>/test.sqlite3`, expressed as an
absolute SQLAlchemy SQLite URL. Missing settings, auth bypass and other DB targets
are rejected before engine creation. No existing DB is migrated or copied.
Schema initialization of this new disposable DB remains a separate preparation
step; the readiness marker does not claim its schema/data are ready.

All product model dispatch is blocked before SDK transport/reservation, including
background calls and injected clients. No paid or local LLM can be enabled by
changing the transport in integration mode. Without a model this is an isolation,
fallback and storage test environment, not a real-intelligence validation.
Existing Bearer signature/ownership checks remain in force; only allowlisted
verified subjects may reach mapping/bootstrap. Never seed real user records.

## Current Gate

No test variables are currently configured in Windows Process/User scope. No
usable iOS binary, provisioning profile or EAS configuration was found in the
repository or the inspected top-level mobile/Downloads/C:\llm/C:\noie locations.
No existing signing material was read, changed or uploaded.

Windows cannot build iOS locally. SDK48 cannot use current physical-iPhone Expo
Go. A Mac/Xcode plus a free Apple account may provide a local signing route;
SDK48/toolchain/device compatibility and signing are NOT_RUN. No SDK upgrade,
expo-dev-client installation, cloud build or Apple enrollment was performed.
An existing compatible isolated build may be another route if provided and
verified. HTTPS certificates and a separate local auth issuer are not provisioned.
Native redirect handling, Keychain persistence, installation and real device
storage/network behavior remain NOT_RUN; Mock redirect checks do not prove native
URLSession behavior. Do not connect the phone until these gates are resolved.

Official references: [Expo Go compatibility](https://docs.expo.dev/troubleshooting/expo-go-version-mismatch/),
[local iOS builds](https://docs.expo.dev/develop/development-builds/introduction/).

## Free Checks

Use existing locked dependencies, without downloads:

```text
node --test tests/integrationEnvironment.test.cjs tests/auth.test.cjs tests/accountStorage.test.cjs tests/goalProgress.test.cjs
tsc --noEmit
python -m unittest backend.evals.iphone_isolation_tests backend.evals.run_supabase_auth_tests.SupabaseVerifierTests
git diff --check
```

Mobile commands run from `mobile`; Python needs `backend` on `PYTHONPATH` and runs
from repository root with dotenv disabled and no DB target. These are offline
VM/ASGI/local-signature tests, not iPhone or actual-model PASS. No existing A-D
acceptance, Place FAIL, C3 HOLD, PostgreSQL/safety HOLD or Release BLOCKED is lifted.
New paid API calls: 0. Original 576 API / 307 generations / 4,167,376 counted-
reserved tokens / US$4.24811904 upper bound and initial 401 reservation are retained.

2026-12-02 result: mobile isolation/auth/storage/GP24/transition 148 PASS;
separate existing Daily consent 10 PASS and Place review client 14 PASS;
backend isolation/ASGI/local signature 15 PASS; TypeScript and diff checks PASS.
These counts describe separate test executions, not unique native capabilities.
