# D-3 Specialized Profile Reconsideration

Base product: `9efb7ccb2f2e0f8c75a0fb433c21965fe871974d`.
Base handoff: `ae8c14ec9c4f0fc9055b204d035667a3df6812b6`.
Product: `1d972404c0495fabcc5cb9d1a269ac3c808c0ecd`.
Test-only follow-up: `7586b777bc9e3ba947d58cbc747da5937e1d7e60`.
Branch: `dev/noie-d3-resumed-20261129`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d3-resumed-20261129`.

## Existing Contracts

This extends the existing bounded loop, not the profile schema or Agent roster.
Existing typed contracts are joint-judgment-v1, place-suggestion-v1,
place_question, object_question, future-work-v1 and relationship-semantic-v1.
The latter two retain normal valid-result controls; no repairable compiler error
has been invented for them. A valid server-owned Relationship draft must not be
regenerated merely because an unused private model rationale is unsupported.

The reproduced gap was that a supported whole-set compiler failure became a safe
question before the ordinary action-based consumer could identify a repair.
The new server-private ProfileAttempt binds the original typed whole candidate,
compiler error/index, input, actual completed review and source snapshot.
Only explicitly allowlisted existing semantic compiler errors can request one
new generation. Arbitrary review errors, malformed schema, unknown refs,
ambiguous Identity, permissions and revision failures do not grant repair.

An independently sufficient original result takes precedence over regeneration.
Explicit missing-user-input questions and unsupported profiles remain holds.
Repair does not reinterpret failed free text as approved structured input.

## Responsibility And Safety

- The existing consumer and request model budget are reused. A shared request
  counter permits at most one additional generation, including nested scopes.
- A retry must retain the same profile and replace its whole typed candidate.
  It cannot inherit a prior seal, execution approval, permission or Receipt.
- Fresh source checks before and after generation remain mandatory. A changed
  source snapshot blocks the second transmission rather than silently rebinding.
- The unchanged State opinion is reused only for an identical StateContext hash.
  Recommendation, Critic and Arbitrator run again; Guard/publication checks still
  apply. No unrelated domain mutation is executed as part of repair.
- Repeated invalid candidates, generation failure and validation refusal stop
  without a third call. The existing completion/replay/Recovery code is unchanged.
- Multiple top-level profile envelopes remain invalid. Mixed Place/Object
  candidates within the existing joint profile are supported, not a new planner.

## Results

See [report](evidence/d3-profile-reconsideration-20261129/REPORT.txt),
[matrix](evidence/d3-profile-reconsideration-20261129/PROFILE_MATRIX.json),
[original observations](evidence/d3-profile-reconsideration-20261129/EVIDENCE.json),
[costs](evidence/d3-profile-reconsideration-20261129/COSTS.json) and
[source match](evidence/d3-profile-reconsideration-20261129/PRODUCT_SOURCE.json).

PR01-PR10: baseline 3 PASS/7 FAIL -> final single run 10 PASS. PR09 demonstrates
independent-result protection by avoiding repair; forcing a failing repair when
an independently sufficient result exists is not an applicable execution path.
PR07 rejects forged authority; profile-switch and unchanged Receipt implementation
checks supplement this. It is not a new cross-profile execution authorization test.

Additional active /chat checks cover Place suggestion/question, Object question,
mixed-domain joint repair, veto after a valid second candidate, snapshot changes,
repeat/model failure, completed-response loss and sealed replay. The nested-budget
primitive is unit coverage, not independent DB-connection concurrency evidence.
The exact profile and applicability of each observation are recorded in the matrix.

Ordinary reconsideration direct impact: 10 PASS. Existing collaboration unit
suite: 34 PASS/1 FAIL, identical on the starting baseline. test_action_limits
expects two actions but existing contextual category filtering returns one for
the development/rest alternatives. The original test and filtering implementation
are unchanged; this pre-existing discrepancy remains separate, not a new PASS.

Chrome Expo Web: normal, repaired and safely held flows 3/3 PASS using actual
RAM/ASGI, synthetic auth and controlled model outputs. DOM, screenshots, raw
sessions JSON and DB fingerprints were compared. Reload auto-chat 0; new
Daily/Goal Progress 0. One pre-existing Daily fixture row is not a new write.
The accepted mobile sources (97 files) and Web assets (3 files) are unchanged.
Browser workers and loopback servers were stopped. No native or first-paint-wide
transient-exposure certification is claimed.

## Costs And Limits

Exact serialized DB/user/request snapshot: normal SQL 1041 -> 1041, DML 15 -> 15,
Recommendation adapter callbacks 1 -> 1, input 29,860 characters and schema
7,255 characters unchanged. These are character counts, not model tokens.
Other generated fixtures: normal 1078 SQL/1 callback; successful repair 1427 SQL/
2 callbacks; State 1, Critic 2, Arbitrator 2. Sealed replay sample: 135 SQL,
0 generation callbacks and unchanged DB fingerprint. Different fixtures are not
a controlled performance comparison. No latency or production speedup is claimed.

**D-3 remains PARTIAL.** Actual model reasoning, PostgreSQL and iPhone are
NOT_RUN/final integration items. Safe fresh-source replanning after invalidation,
safe shared-response partial reuse and general compound planning remain outside
this bounded implementation. Common Object 4571/Place 2339 and other high costs
remain unresolved D-common work. No broad Agent rerun/optimization was added.

Preserve all original failures, including diagnostic runner expectations. Early
review probes used an invalid second candidate or expected different HTTP status;
final probes use a valid candidate and the existing 403/200 refusal contracts.
The original PR01-PR10 assertions were not relaxed. A Relationship probe expecting
two calls failed because the existing result was valid; separate PRRELVALID checks
one call and absence of the unsupported rationale in reply and stored rationale.

Keep D-3 -> D common -> independent H12 -> A-D integration -> iPhone -> approved
operations. Object compatibility HOLD, PostgreSQL concurrency HOLD, Safe Mode
adoption HOLD, Behavior HOLD, shared-response partial reuse HOLD and Release
BLOCKED remain. No production access, migration, model download, paid call, push,
merge or deployment occurred.

## Compound Task Follow-Up

The subsequent request-local dependency and general reconsideration binding is
recorded separately in [D3_TASK_PLANNING.md](D3_TASK_PLANNING.md).
Product `0734400e5ea47a00254cd270011ab2b39631451e` does not turn this historical
specialized-profile PASS into general planning completion. D-3 remains PARTIAL.
