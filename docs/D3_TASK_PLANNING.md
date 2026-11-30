# D-3 Bounded Compound Task Planning

Base: `5aac0bdb09eb7ebea20930856c4bf21ea7f8aa57`.
Product: `0734400e5ea47a00254cd270011ab2b39631451e`.
Branch: `dev/noie-d3-resumed-20261129`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d3-resumed-20261129`.

## Product Scope

The existing router can optionally return request-tasks-v1 for an explicit
compound request. Each task binds an exact current-message character span,
existing source domain, kind and dependencies. Record/change tasks refer to an
existing routing action by order; the plan cannot invent an executable Tool,
Identity, approval, Receipt or source authority. Simple requests use null.

This is an in-process dependency contract around existing routing, Gateway,
Executor, providers and the Lv4 loop. There is no new Planner Agent, durable job
framework, schema/migration, management screen or UI control.

The server validates spans, unique tasks/action bindings, dependency references,
domain purpose and acyclicity. Current-message recommendation intent must support
the judgment task. Execution rights still come only from existing domain policy.
Read projections retain original source/revision/permission/owner verification.

When a judgment requires an explicit automatic Record, the existing guarded
Gateway/Executor executes that Record first. Only a completed outcome releases
the dependent read and judgment. Original deterministic action IDs, source
validation and independent domain transactions are unchanged. An attempted
prerequisite is not automatically rerun by the background tail, even if it failed.
Failure does not erase a separately committed valid domain result.

Providers execute in the validated source dependency order, once per source.
The plan cannot omit existing mandatory context or turn a required Schedule/Goal
failure into an apparently successful judgment. A failed optional Body read does
not block an independently supported Schedule judgment. Blocked prerequisites,
missing required results, clarification and approval waits prevent generation.
Change nodes never imply user approval or auto-execute a pending mutation.

## Reconsideration

The existing Arbitrator-bound ordinary and specialized reconsideration consumer
is reused, not duplicated. Its task-plan fingerprint additionally binds owner,
original message/input, graph and current task outcomes. A changed graph/outcome
blocks the second transmission. Existing candidate/claim/review/source snapshot
binding and the shared request limit of one extra generation remain in force.
Valid independent alternatives avoid another call. Repeated error/candidate,
invalid authority, review refusal and source changes remain fail-closed.
Unchanged State may be reused under the existing exact StateContext hash contract;
fresh Recommendation/Critic/Arbitrator/Guard and source checks are still required.

Pre-seal shared-source revocation is blocked, not repaired by copying a partial
private response. Post-seal revocation blocks replay/display without rewriting the
old response or Receipt. A new request can use independent valid evidence.
**Safe shared-response partial reuse remains HOLD.**

## Verification

[Report](evidence/d3-dynamic-plan-20261129/REPORT.txt),
[matrix](evidence/d3-dynamic-plan-20261129/ACCEPTANCE_MATRIX.json),
[observations](evidence/d3-dynamic-plan-20261129/EVIDENCE.json),
[costs](evidence/d3-dynamic-plan-20261129/COSTS.json),
[source](evidence/d3-dynamic-plan-20261129/PRODUCT_SOURCE.json).

- TP01-08: baseline feature assertions 8 FAIL -> 8 PASS. The pre-existing
  judgment itself could succeed; failure includes missing task consumption,
  dependency/outcome tracking and required-call suppression, not eight identical
  old unsafe-write defects. TP04 baseline also has a controlled Executor refusal.
- TP01-10 final focused run 10 PASS; separate TP11-12 recovery/clarification
  2 PASS; TP13 actual routing adapter plus /chat 1 PASS; TP14-15 span/repeated-source
  rejection 2 PASS. These are separate runs, not one integrated 15-case run.
- GR01-10 actual /chat 10 PASS; GR11 fresh independent request 1 PASS separately.
  Baseline GR01-02 fail the new task-binding assertions, not the old loop itself.
- Direct specialized impact 8 PASS (includes the shared-budget unit primitive);
  existing independent domain-failure isolation DC09 1 PASS.
- Actual isolated Chrome/Expo 3/3 PASS: read -> judgment, report -> stored Record
  -> read -> judgment, and required-provider failure -> hold. Screenshots, DOM,
  sessions JSON and DB were checked, including reload automatic chat 0 and new
  Daily/Goal Progress 0. The report case creates exactly one intended Body event,
  not an unrequested Daily or Goal result. Existing older response may be hidden
  after a new state invalidates its source; the latest valid response restores.

All generation is controlled synthetic output. TP13 uses the actual routing
Structured Output adapter; the other task tests inject a typed routing result.
Neither proves autonomous model decomposition or real-model reasoning.
Earlier incorrect nested-patch harness runs are retained as diagnostics; only
the corrected baseline is used for before/after claims. Original Assertions are
not relaxed to get PASS. No existing PR01-10/full A-D suite was repeated.

The inherited collaboration suite's 34 PASS/1 FAIL and baseline match remain
preserved. test_action_limits uses a raw FakeReasoner development/rest pair;
contextual_candidate_order excludes rest as other_goal. That candidate-selection
discrepancy is not a new graph ordering/authority failure, is not declared a bad
Assertion and is not counted as PASS. Its filter/test are unchanged. Resolving
that broader raw-candidate selection policy remains separate HOLD; this task does
not claim every independent alternative in every legacy representation is supported.

## Cost

Identical serialized normal DB/user/request: SQL 1041 -> 1041, DML 15 -> 15,
Recommendation callbacks 1 -> 1, input 29,860 and schema 7,255 characters unchanged.
Identical planned-read snapshot: SQL 603 -> 603, DML 14 -> 14, callback 1 -> 1,
input 28,651/schema 6,839/reply 103 characters unchanged. Measured provider calls
are once each for the same seven sources; their order changes to put Schedule first.
The TP observer's one Body row-count SELECT per callback is included in TP SQL.

Separate generated samples: report prerequisite 668 SQL, failed prerequisite 90
SQL/0 generation calls, general repair 754 SQL/2 calls, repeated invalid repair
407 SQL/2 calls. These are different operations/fixtures, not speedup comparisons.
General repair input 26,158/28,758 and output 1,034/1,044 characters are controlled
model payload measurements. Static routing schema grows 17,020 -> 18,373 characters.
Initial routing/analyzer/general reply inference is synthetic, not a measured real
model cost. No token, latency, production speedup or overall SQL improvement claim.
Common high costs remain D-common work, not solved by this graph contract.

## Remaining Scope

**D-3 remains PARTIAL.** This preserves the existing one-final-judgment output
contract. Multiple independent final judgments/answers, arbitrary per-subquestion
response composition, repeated same-source queries and result-derived Tool
arguments are not implemented. Same-source duplicate reads, post-judgment reads
and read-derived automatic Records are rejected instead of falsely completed.
Standalone multi-question factual-answer composition and a durable approval-wait
workflow need a separate compatible product contract; existing domain approval
flows continue to own changes. No new persistent metadata is used as a substitute.

Actual model autonomy, PostgreSQL migrations/concurrency, native iPhone and
actor-specific SELF reuse are NOT_RUN/final integration. The graph/validation
helper has no DB/UI capability, but this is not SELF-ready certification.
Preserve A-C/D evidence, all original FAIL/NOT_RUN, Object compatibility HOLD,
PostgreSQL concurrency HOLD, Safe Mode adoption HOLD, Behavior HOLD and Release
BLOCKED. Keep D-3 -> D common -> independent H12 -> A-D integration -> iPhone ->
approved operations. No full Agent redevelopment or A-common stage was added.
No production access, migration, download, paid model call, push, merge or deploy.

Follow-up: [source-bound task answers and joint synthesis](D3_TASK_SYNTHESIS.md)
records the separately verified v2 extension. The original v1 results and limits
above remain preserved as the evidence for their named product commit.
