# D Common: Report Time and Short Read Proof Reuse

2026-11-30, first bounded increment. D-3's accepted local scope remains closed;
this is not D-3 redevelopment or universal Agent intelligence acceptance.

- Base handoff: `a607d871884d734042e818bb8673e608bd2c684b`.
- Inherited D-3 product: `40015e88976d6a6afba31c4d5d35df8b2e38346d`.
- Product: `8227e5891e6e6b0df7317ab1c54c7b071d7db272`.
- Branch: `dev/noie-d-common-20261130`.
- Worktree: `C:\Users\qmzx3\noie-worktrees\d-common-20261130`.
- Original D-3 worktree remains clean at the base handoff. Previous A-D branches,
  original failures and evidence were not edited or merged.

## Seven Existing Responsibilities

| Function | Existing Contract and Implementation | This Increment |
| --- | --- | --- |
| Preference | `A2_MEMORY_SELECTION.md`, `backend/PLACE_V1.md`, source-bound Place/Object reports, `place_context` and `relationship_advice` | Reuse explicit versus inferred, current versus historical, correction/restriction checks; no universal preference store. |
| Value | `A2_ARBITRATOR_DEEPENING.md`, `lv4/arbitration.py` and `arbitrator_specialist.py` | Reuse current intent, verified considerations and unresolved value conflicts; do not assign invented priorities. |
| Constraint | Recommendation comparison/activity policy, Critic and Arbitrator | Reuse hard exclusion versus conditional preference; high confidence grants no source or execution authority. |
| Context | `LV4_SPEC.md`, `context_bridge`, purpose-filtered providers and current-utterance context | Keep minimal relevant evidence, current intent and domain separation; no full memory dump. |
| Evidence | `read_providers`, `chat_recommendation_binding`, source-specific projections, Guard/Receipt | Fix only duplicate history reads inside one short clean projection; fresh later phases remain mandatory. |
| Confidence | `AgentOpinion`, State/Critic/Arbitrator conservative optional confidence | Zero stays zero, unknown stays None. High-confidence missing source is held. No product change needed. |
| Time | `D2_OBJECT_STATE_MEMORY.md`, Message report clock, domain event clocks, schedule/current-utterance deadlines | Fix Object current-state ordering and bounded history selection to use the source report clock, not acceptance time. |

These are responsibilities across existing modules, not seven new Agents or new
storage systems. Role is not added; Habit remains Pattern Engine. Decision/Outcome
do not become new shared functions. Existing MIRROR/SELF direction is unchanged;
their actual reuse remains NOT_RUN.

## Product Changes

1. `thing_report_service.temporal_state` and `current_use_unavailable`: late
   persistence of an earlier source could replace a newer working/ownership
   report. Compare normalized source `reported_at`; preserve immutable receipt
   `recorded_at`, report payloads, Messages and revisions. Event occurrence remains
   unknown unless the existing domain contract established it. Same-clock
   conflicting current claims remain unknown; storage order is not a tiebreaker.
2. `lv4/object_context.read`: select bounded history in report-clock order, retaining
   purpose-related reasons; use existing `place_read_scope.readonly`. No cache
   survives this synchronous read phase or a model/execution boundary.
3. `thing_management_service.validate_thing_history`: reuse exact owner/Identity/
   revision/original Alias/Link/creation-Action proof within that read scope. The
   existing creation bundle and target reader replayed the same history twice.
   Dirty writer sessions remain uncached; ownership, current revision, approvals,
   original hashes, restriction checks and receipt validation are not removed.

No API, schema, Migration, mobile UI, new Agent or cross-request cache was added.
No model prompt/schema or mandatory judgment input was removed for cost reduction.

## Evidence and Results

[Report](evidence/d-common-20261130/REPORT.txt),
[matrix](evidence/d-common-20261130/ACCEPTANCE_MATRIX.json),
[observations](evidence/d-common-20261130/EVIDENCE.json),
[costs](evidence/d-common-20261130/COSTS.json) and
[source match](evidence/d-common-20261130/SOURCE-verified.json).

- Late report DCTIME/DCDISPOSE: original source FAIL -> PASS. Explicit report-clock
  tie DCTIE: FAIL -> PASS. Original input/assertions retained. API stores, detail,
  Lv4 projection and actual domain `/chat` suggestion were checked. No automatic
  Activity/Daily/Goal Progress/Memory/Place delta beyond the approved fixture seed.
- Latest distinct focused IDs across separate runs: 23 PASS and one preserved
  diagnostic FAIL, not a single integrated run or 23 real-model successes.
  Confidence and cache-fence checks are local contract checks; DCSECURITY contains
  four existing nested security checks, not four extra headline passes.
- DCTEMPORAL calls unchanged original T12. Its unclocked SQLite sources can share
  one second: after this fix conflicting reports produce unknown, not the original
  expected working state. Preserve that FAIL. DCTEMPORALCLOCK runs the original
  assertions with separately observed, pre-binding source clocks and passes;
  DCTIE explicitly checks ambiguity. Do not change original assertions or fabricate
  more precise source time. The first DCFENCES probe did not open a transaction;
  the corrected test opens a real SQL transaction and verifies the unchanged fence.
- Source mutation after model return, restriction/snapshot change before retry,
  foreign owner, receipt corruption, stale execution, correction, rollback/
  finalization recovery, exact replay, response loss, Guard and authority transfer
  checks pass in their recorded scopes. Valid independent alternatives survive.
- Chrome158.0.8127.38 headless/Expo48: 2 changed flows PASS. The repaired-state
  suggestion displays and restores; changed original request hides the old reply
  via existing display409. DOM/screenshots, exact sessions JSON and DB fingerprints
  checked; refresh auto `/chat` zero, duplicate/domain writes zero. This is not a
  native restart or full transient/first-paint observation. Hosts/workers stopped.
- Mobile runtime77 hashes match the accepted build. Offline TypeScript, Python
  AST, diff check and checked-source/committed-blob match pass.

Evidence stages remain separate: provider retrieval is not verified use; validated
SourceBinding is not model use; MODEL_REPORTED_USED is not independent causal
proof. Controlled final replies explicitly retain experience and repair state,
demonstrating product expression behavior, not autonomous model understanding.

## Costs and Remaining Work

| Same Snapshot / Request | Before SQL | After SQL | DML |
| --- | ---: | ---: | ---: |
| Normal | 1041 | 991 | 15 -> 15 |
| Answer synthesis | 1047 | 1007 | 14 -> 14 |
| v1 plan | 603 | 603 | 14 -> 14 |

Normal/synthesis replies are identical. v1's live clock leaves 24 then 23 minutes;
both retain the same five-minute choice and original assertions. Clock/TTL was
not frozen or weakened. Each path has one Recommendation-model callback before
and after; provider counts are unchanged. Input/schema character sizes remain
29860/7255, 29850/7255 and 28651/6839 respectively. These are characters, not
measured tokens. There is no additional generation, model schema reduction,
latency, production cost or operational speed claim.

Measured duplicate history calls fell from22 to12 in the normal sample, and22
to14 in synthesis: respectively 50 and40 SELECTs removed. Fresh evidence checks
across distinct required phases remain; their cost is not called redundant by
count alone. Whole-case profiling also includes fixture/fingerprint SELECTs;
only nested `/chat` counters are used in the table.

One-Identity 1/5/10-report equivalent read fixtures: SQL42/42/42 ->37/37/37;
context characters235/395/395. These scale samples are not exact paired snapshots
or a general performance guarantee. Paired `/chat` SQLite snapshots are preserved
compressed with original SHA256, not production data.

This increment's tested chronology and short-read changes are complete. D-common
overall remains PARTIAL: normal991/synthesis1007/v1plan603 are still expensive;
historic Object approval4571 and Place suggestion2339 were not remeasured or
resolved. Wider common stage/provider/source-validation costs require scoped
follow-up, not unsafe cross-phase caching. Existing Agent cooperation evidence
is reused; no new whole-Agent intelligence or arbitrary Tool-chain acceptance.

## Integration and Protection

Actual-model semantic/joint judgment, endpoint/input capacity, actual PostgreSQL
Migration/independent concurrency and iPhone remain final-integration NOT_RUN/HOLD.
Original legacy34/1, V07, AD12 versus AD12S, Place E02/PN01 string failures and
semantic passes, S08 mismatch and previous rejected candidates remain preserved.
Object history compatibility, PostgreSQL concurrency, Safe Mode adoption, Behavior
and shared-response partial reuse HOLD; Release BLOCKED.

Roadmap remains D-common -> separately authorized independent H12 -> A-D final
integration -> iPhone -> separately approved operations. H12 was not started.
No new A-common phase, production access, migration, paid API, model download,
push, merge or deployment. Previous bounded A-C/Place/Object/D-3 local closures
are not reopened or promoted to whole-product PASS.

## Second Increment

The separately approved hot-path follow-up is recorded in
[D_COMMON_HOTPATH_HANDOFF.md](D_COMMON_HOTPATH_HANDOFF.md). It remeasures current
Object/Place fixtures, fixes measured short-read repetition, resolves the T12
contract interpretation without changing its original Assertion, and assesses
bounded local closure. The first increment's observations and failures above are
historical evidence and are not overwritten by later costs or acceptance.
