Hot-path evidence, 2026-11-30

backend/evals/d_common_hotpath_tests.py requires explicit case IDs. Guarded parent
sanitizes credentials/dotenv and enforces RAM/ASGI. No actual model is used.
HPFREEZE creates a new current Place fixture once. HPPLACE compares that frozen
fixture. Do not replace the original failed old Place snapshot or fabricate a
historical2339 reduction: the current fixture is explicitly different.
HOAPPLY reuses existing D3 DC91 paired approval; HOFINALIZE strengthens the existing
X08 finalization loss with public-read and require_finalized flag checks.

Snapshots are compressed SQLite evidence bytes, never a non-RAM connection.
Decompress *.sqlite.gz and put matching *.json in the isolated parent of a new
--output directory. Compare SHA256 with metadata. All before/after runs use the
same body/key/source bytes. Object tests fix the captured logical approval clock
only; actual expiry tests remain separate and unchanged. v1 Schedule expires;
create a fresh DCFREEZE once for a future live comparison instead of editing the
old snapshot/TTL. Normal/synthesis snapshots use the existing d_common_tests.py.

Chrome wrappers reuse bundled reused_host.py; only its source path was made
relative for retention. Needed existing offline Playwright runtime and accepted
web-build-final assets are not committed. Mobile77 runtime hashes match the prior
accepted build; no frontend modification occurred. Run only in a disposable
folder with those verified local assets, installed Chrome, synthetic .invalid
authentication, loopback broker and RejectProxy. Do not download/connect production.
web_backend.py intentionally targets the D-common worktree. This evidence proves
post-render/reload DOM and DB/storage behavior, not first-paint or iPhone restart.
Object manual replay is controller ASGI, not a second UI send. Place source change
is a test controller fault injection, not a new product withdrawal API.

Complete original traces remain at RAW_FILES.json paths/hashes. Permanent compact
evidence includes necessary failures, actual responses, costs, snapshots and
screenshots. No old entire Web suite or actual-model connection audit was rerun.
