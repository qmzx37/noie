# Bound Suggest Restore

Base verification HEAD: `7ad59f0357b07cca7be3d0396294d2983b25ad07`.
Product parent: `002a8f467ac0eea7877c6e8e1a7b35b0f1a79c2b`.
Branch: `dev/noie-c-behavior-bound-proposal-restore-20261124`.

## Product Boundary

Only restored assistant messages with a valid `proposalView` and existing
`dailyBackendSource` are projected. Raw account storage and original server rows
are preserved. ID-less legacy COMP01 remains a known FAIL/HOLD; source-only
messages without the proposal marker are also outside this change.

`GET /recommendations/display` requires authentication and matches active user,
conversation, role=user source Message, and Recommendation source together.
Recommendation.message_id is not unique. Zero/multiple candidates or incomplete
binding return 409 rather than choosing an arbitrary recommendation. Foreign or
mismatched-conversation sources return 404. The unique completed ChatRequest and
assistant link identify a single candidate; existing public-read and sealed
Action/Receipt checks decide `allowed` versus `restricted`. Database/query failures
are not successful restriction verdicts. This is a read-only projection, not a
new execution or approval path.

The client checks response source IDs, authentication generation and timeout. It
shows separate pending, restricted and unavailable notices without the old body.
Allowed content comes from the checked server reply. Reads are deduplicated by
source within the active restored session; normal chat and attributed reports
without proposal markers do not acquire this display restriction.

## Review Finding and Correction

P1, fixed: session ID alone allowed an old A result to authorize the first render
after A -> B -> A, or an A1 response arriving before effect cleanup to authorize
A2. Two actual projection assertions failed before the correction. A render-stable
visit identity now changes with active session/restored source set. Both session
ID and visit identity must match. The effect stamps results with its captured
visit. Cleanup still rejects canceled work, and account generation checks remain.
No additional SQL, LLM call, retry loop or persistence was introduced by this fix.

## Verification

- Existing implementation evidence: six RAM/ASGI contracts and seven client
  contracts. Those are prior evidence, not new review PASS counts.
- New client review: 9 PASS / 2 FAIL before the product fix, then final 11 PASS.
  The seven affected contracts cover COMP01 before reads/after restriction/after
  409, supported short proposals, ordinary chat/reports, lookup failure, source
  deduplication, legacy exclusion and auth generation change. Four added review
  contracts cover A -> B -> A, late pre-cleanup completion, canceled session
  completion, and four messages referencing two sources (exactly two GETs).
- Initial verifier binding error: raw 1 PASS / 10 FAIL is retained separately and
  is not classified as ten product defects. The actual App expression required
  its `projectRestoredSession` binding in the VM sandbox.
- New RAM/ASGI RB01: current owned source 200; same owner with another existing
  conversation 404; another owner 404. Seven relevant table snapshots unchanged;
  no model regeneration. Existing same-server-code multiple-candidate 409 and
  no-write evidence was hash-checked and reused.
- Final TypeScript `tsc --noEmit` and `git diff --check`: PASS.

Reusable entry points, using existing dependencies and fresh output folders:

```powershell
& <python> -I -B backend/evals/behavior_restore_review_tests.py --subject-root <worktree> --output <new-output>
$env:NOIE_RESTORE_FIXTURE = '<original-restore-evidence-root>'
$env:NOIE_C_TEST_OUTPUT = '<new-output-with-results-directory>'
$env:NOIE_CLIENT_RESULT = 'review.json'
node mobile/tests/restoredProposal.test.cjs
```

The client fixture is pinned to SHA256
`cfebea93b215295cc4e2ab99cf0fd936da8ebecbbce0886a34752da3e19c5393`.
It contains actual prior RAM/ASGI responses. Client timing is Mocked; actual TS
message construction, account storage serialization, App restore/effect closure
and component rendering run without sockets. This is not full React mounting,
browser/iPhone navigation, real-model output, PostgreSQL or concurrency evidence.
No C01-C08 integration or unrelated full test suite was rerun.

## Evidence and Remaining Holds

Original implementation evidence:
`C:/Users/qmzx3/AppData/Local/Temp/noie-c-behavior-bound-proposal-restore-20261124-1`.
Precommit review evidence:
`C:/Users/qmzx3/AppData/Local/Temp/noie-c-behavior-bound-proposal-review-20261124-1`.
Each contains separate REPORT/EVIDENCE and raw run data. Original ID-less failure
and binding audit folders were preserved; external review records identify the
final local commit and source hashes.

The approved source-ID plus proposal-marker RAM/ASGI/Mock scope passes review.
ID-less legacy, source-only markerless compatibility, general Suggest fact
verification and Safe Mode adoption are not resolved here. Ordinary 409 still
uses its existing generic error text. Policy changes after a completed read do
not trigger continuous synchronization. Raw cache/other derived uses were not
redesigned.

Behavior/Safe Mode adoption HOLD. Daily HTTP/Web prior PASS; Daily PARTIAL and
Native HOLD; GP24 prior PASS. Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD, Release
BLOCKED. No push, merge or deployment.
