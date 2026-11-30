D-common evidence tools, 2026-11-30

Product tests: backend/evals/d_common_tests.py in product8227e589.
Its default guarded parent runs the portable focused cases, not the paired
snapshots/preparation or original T12 diagnostic. --output must be a new folder.
It sanitizes credentials, disables dotenv, and uses RAM/ASGI only.

Pairing: snapshots/*.sqlite.gz decompress to *.sqlite in an isolated temporary
parent alongside the matching *.json. SHA256 must equal metadata.sha256.
Run the product test with --output <that-parent>/<new-run> DCNORMAL DCSYNTHESIS
DCTASK. These use the exact snapshots and request bodies, not database seeds
fabricated by a new implementation. task-normal contains a real upcoming Schedule:
it expires. Do not alter that snapshot to force a later PASS. For a new live v1
comparison, DCFREEZE creates a fresh task snapshot once; use it unchanged on both
subjects and preserve live clock differences. Do not reinterpret expired as a
product regression or disable deadline checks.

Browser: run_web.py reuses the exact accepted local host code bundled as
reused_host.py; its source path alone is portable, unlike the original execution
wrapper's external Temp reference. web_backend.py points at the D-common subject.
Required local offline runtime (Playwright) and web-build-final assets are not
committed. Their accepted existing copy was used; mobile runtime77 source hashes
are in BUILD_SOURCE.json. Do not download dependencies or connect production.
Copy those existing verified assets/runtime next to these tools in a disposable
folder, not into a product tree. Use the installed Chrome, synthetic auth .invalid,
loopback hosts and RejectProxy. No app account, live backend or actual LLM is used.

Recorded Chrome case scope is post-render/reload DOM/screenshots, exact sessions
JSON, DB states and request counts. It does not prove full first paint, transient
absence, iPhone storage bytes, native restart or real-model reasoning. No need to
repeat old whole Web suites. Existing immutable raw observations remain indexed
by RAW_FILES.json. First DCFENCES harness failure and original T12 diagnostic FAIL
are retained rather than hidden by successful later scoped checks.
