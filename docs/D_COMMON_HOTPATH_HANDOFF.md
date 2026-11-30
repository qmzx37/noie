# D Common Second Increment: Hot Paths and Bounded Local Acceptance

2026-11-30. Product: `f835ae06a8d7595a44a29c4189d4eaddcb250e11`.
Base handoff: `fbd6c8c024759314d6fcaa28faa6399d76c2561e`, inheriting accepted
`8227e5891e6e6b0df7317ab1c54c7b071d7db272` unchanged.
Branch `dev/noie-d-common-20261130`; worktree
`C:\Users\qmzx3\noie-worktrees\d-common-20261130`.

## Bounded Decision

The confirmed common local scope is suitable for closure approval: the measured
safe short-read bottlenecks have been improved, directly affected contracts pass,
and no reproduced mandatory product defect remains in that scope. D-common
overall remains **PARTIAL**. This is not actual-model intelligence acceptance,
production performance certification or release approval. No arbitrary percentage
target or new feature was added as an exit condition.

The seven existing shared responsibilities and accepted Agent cooperation results
are reused from [the first increment](D_COMMON_EXECUTION.md), not reimplemented.
No Agent, API, model, Migration, permanent cache or mobile UI was added.

## Measured Fixes

1. `thing_effective_service.replay_effective_history`: complete two-Identity
   history was repeatedly reconstructed while one clean view/state review was
   still being assembled. Reuse the existing short read-scope helper, keyed by
   owner, exact Identity and **require_finalized**. A recovery-compatible proof
   cannot satisfy finalized/public-read verification. Object `validate_state` and
   `review` get their own synchronous read boundaries, not a scope over `turn`,
   confirmation, Executor or writes. Dirty writer sessions remain uncached.
2. `place_experience_service.read_place_sources`: assemble one current authorized
   report set per requested source group. Each requested ID must be present.
   Existing single-source reading delegates to the same authority. Place suggestion
   material checks exact owner/domain/ref uniqueness, Message IDs, current snapshot
   digest, typed preference/visit origin, Identity/purpose and expression. It does
   not accept the distinct legacy current-location snapshot as preference/visit
   evidence. No model string or unchecked candidate becomes a source.
3. `chat_recommendation_binding.validate_recovery_binding`: existing Schedule
   read-scope support also covers one Place source-set validation loop. Previously
   each source reconstructed the same set in separate local scopes. Sealing,
   finalization, permission grants and later publication each retain fresh checks.

These are repeated explicit validation/replay reads in the observed traces, not
a claim that every query is ORM lazy-load N+1. There is no cross-user/session,
model-boundary or post-mutation cache. Original approval, receipt, revision,
permission, rollback and audit history checks remain.

## Exact Cost Comparisons

See [COSTS.json](evidence/d-common-costs-20261130/COSTS.json).

| Same Snapshot and Request | Before SQL | After SQL | DML Before/After |
| --- | ---: | ---: | ---: |
| Object natural apply approval | 1908 | 1342 | 17 /17 |
| Object same-key completion replay | 654 | 304 | 1 /1 |
| Place concrete suggestion | 1203 | 1031 | 15 /15 |
| Place same-key completion replay | 95 | 93 | 1 /1 |
| Normal judgment | 991 | 991 | 15 /15 |
| Answer synthesis | 1007 | 1007 | 14 /14 |
| v1 plan | 603 | 603 | 14 /14 |

Object's new fixed snapshot is produced by the existing X07 actual `/chat`
sequence. Both subjects deserialize the same bytes, owner, conversation, target,
request key, source rows and pending action. Paired approval uses the same logical
clock, not altered stored times or disabled expiry; actual stale/expiry tests are
separate. The two sides retain the same reply, approval binding, source/target
revisions2/2, zero/two effective links, two Aliases, three audit Link rows and one
completed apply attempt. Replay has no net DB change despite its locking DML.

Historic Object4571 is not this before-value: prior accepted improvements were
already included when the latest source measured1908. No duplicate optimization
is attributed to this increment.

The original Place2339 snapshot was tried unchanged and failed before execution
because it lacks the newer `thing_reports` table. The runner error/timeout is
preserved in [FIXTURE_COMPATIBILITY.json](evidence/d-common-costs-20261130/FIXTURE_COMPATIBILITY.json),
not classified as a semantic product FAIL. Recovery uses the existing current
Place `flow` fixture, frozen once as `place-latest`;1203->1031 is only its internal
comparison, **not2339->1031**. Neither the original Fixture nor schema was modified
or migrated. Original snapshots and failures remain intact.

Normal/synthesis use retained exact snapshots. A fresh v1 Schedule snapshot was
created once, then kept identical for both subjects; expired old fixtures were not
edited. All three replies and input/schema sizes match. Model callbacks remain
one each; inputs/schema chars are29860/7255,29850/7255,28651/6839. Object approval
uses deterministic dialogue, zero Recommendation-model/provider calls and one
apply Tool; replay executes none. Place uses one typed controlled reasoner call,
one Suggest Tool and unchanged provider counts; its DTO boundary is1222 input /
450 output characters, not a full LLM prompt or token measurement. Its replay
calls neither models nor Tools. No mandatory input/schema was removed.

Timing samples include tracing and are diagnostic only; no latency, token or
operational cost improvement is claimed. Remaining1342/1031/991/1007/603 SQL is
still high. The trace retains source permission, receipt and component reads
across different mandatory approval/execution/publication boundaries. It does
not prove that every remaining query is unavoidable. Further merging needs a
specific safe read boundary and evidence; stale broad caching is not a substitute.
Actual PostgreSQL plans/index/lock/concurrency costs remain integration work.

## Safety and Product Evidence

[Matrix](evidence/d-common-costs-20261130/ACCEPTANCE_MATRIX.json),
[necessary observations](evidence/d-common-costs-20261130/EVIDENCE.json),
[Chrome](evidence/d-common-costs-20261130/BROWSER.json),
[source match](evidence/d-common-costs-20261130/SOURCE-verified.json).

- Object12 focused existing safety cases PASS. Strengthened HOFINALIZE separately
  proves unfinalized recovery history cannot satisfy a finalized view within the
  same scope; both public Identity reads404 until safe retry. Original audit rows
  survive and retry does not duplicate the application. HOAPPLY is the paired
  existing natural apply contract, not a new independent intelligence success.
- Place16 focused cases PASS: permission, withdrawal, same-name Identity,
  conflicting evaluation, source/Identity change, after-model mutation,
  before-storage mutation, rollback, assistant-storage recovery, response loss,
  forged owner, fresh scope and existing confirmation expression.
- Shared10 focused cases PASS, including three paired cost paths, limited
  reconsideration, response-loss replay, scope fences, source change after model,
  ordered clocks, same-clock ambiguity and explicit report correction.
- Counts are separate overlapping runs, not one full integrated suite. No old
  whole Place/Object/A-D acceptance or real-model audit was repeated.
- Actual Chrome158.0.8127.38/Expo48 two changed flows PASS: natural Object plan and
  apply approvals, exact one-Link application, refresh preserving completed reply
  and hiding stale approval; Place corrected-Identity experience suggestion,
  refresh, then exact source-change blocking. DOM/screenshots, exact stored
  sessions JSON and DB fingerprints agree. Automatic refresh `/chat` zero;
  duplicate/domain changes zero. Controller ASGI replay is distinguished from
  sending again through UI. Source invalidation is a test-controller fault, not
  a newly implemented user withdrawal API. All local hosts/workers stopped.
- Mobile unchanged;77 runtime hashes match reused accepted Expo assets. Offline
  TypeScript, AST, staged diff and checked-source/committed-blob match PASS.

Evidence retrieval, verification, supply, MODEL_REPORTED_USED and demonstrated
expression contribution remain separate. Controlled outputs do not establish a
real model's independent reasoning, general language understanding or cooperative
intelligence. First-paint transient absence and native restart are NOT_RUN here.

## T12: Official Time Contract

[T12_CONTRACT.json](evidence/d-common-costs-20261130/T12_CONTRACT.json) retains
the unchanged original input/assertion/error and observed source times. Both
Message clocks were `2026-11-30T09:55:02+00:00`; receipt times were
`09:55:02.858227` and `09:55:03.016951` UTC. Storage order alone does not establish
source-report order. Random IDs or elapsed acceptance cannot supply the missing
precision. Existing `D2_OBJECT_STATE_MEMORY.md:35` explicitly requires unknown for
equal-time conflicting current reports. Consequently the original working
Assertion remains **FAIL**, not retroactively converted to PASS.

Separate ordered-source-clock and ambiguity cases PASS; explicit target/revision
correction PASS. Normal state change preserves valid past experience and does not
silently correct another report. No official cross-report sequence relation exists
in this fixture to override the tie; no Time code or original Assertion was changed.

## Handoff and Protection

Confirmed bounded local closure is supportable, while D-common overall PARTIAL
and actual-model/PostgreSQL/iPhone limitations stay unchanged. There is no new
mandatory functional gap in the tested scope. Residual common cost measurements
and PostgreSQL execution behavior are retained, not marked solved or pushed into
H12 as unrelated mandatory features.

H12 remains a separately authorized independent online/offline transition and
recovery stage, not started here. Then A-D final integration, iPhone and separately
approved operations. Actual models/endpoints/context capacity, actual PostgreSQL
Migration/independent concurrency and SELF/MIRROR reuse remain integration
NOT_RUN/HOLD. Object history compatibility, PostgreSQL concurrency, Safe Mode
adoption, Behavior and shared-response partial reuse HOLD; Release BLOCKED.
Original V07/AD12/T12 and other FAILs/semantic distinctions remain preserved.
No production access, migration, download, paid API, push, merge or deployment.
