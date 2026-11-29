# A2 Arbitrator: Bounded Comparison and Decision Resolution

2026-11-29. Critic's confirmed bounded local scope is accepted and left closed.
Base: `9b46cb10e8e29b032bb2f75bffe77c65300001b5`.
Product: `accf9b59e2635467e550c42a6b9b3179102d8814`.
Branch: `dev/noie-a2-arbitrator-20261129`.
Worktree: `C:\Users\qmzx3\noie-worktrees\a2-arbitrator-20261129`.
Arbitrator overall remains **PARTIAL**, not universally accepted or closed.

## Product Boundary

The existing active Lv4 deterministic Arbitrator already prioritized settled user
intent and consumed State/Recommendation/Critic. It had a narrow claim-local
exception, but could globally veto an independent valid candidate on a State/time
conflict or rewrite durations across all alternatives. Shadow-only outcomes are
not counted here as active product results.

The new consumer owns server-derived `bounded_behavior` candidates. It requires
the exact Recommendation/question fingerprint, complete candidate indices and
texts, shared rationale binding and coherent Critic issues. Missing or stale
reviews hold. Semantic action hashes survive reordering but are neither domain
identities nor approval tokens. Original action text is retained; no candidate is
generated or repaired by the Arbitrator. Hard failures exclude affected choices;
historical concerns preserve conditional choices. Unsupported shared reasons are
not published as facts. There is no utility score, invented winner or claim that
textually distinct choices are necessarily semantically different.

`DecisionResolution` separates single/alternatives/conditional/needs_input/hold/
revise/reconsider, candidate conditions and scoped repairs. Execution and rerun
authority are both `none`. This is a bounded local audit DTO, not a new API, table,
receipt, Planner or automatic rerun loop. Final Suggest publication still uses
existing provenance, Guard, Gateway, Executor, Receipt and source revalidation.
Only fixed non-factual explanations with an exact in-process decision fingerprint
are projected. Hold/revise/reconsider retain the existing deferred response.

Specialized joint, Place, future-work and relationship whole-set profiles retain
their existing source-bound validation and rendering. Their isolated Critic
probes can disagree with the whole-set review; the new generic consumer does not
override those profile contracts. Extending typed candidate resolution there
requires profile-aware review semantics, not ignoring the discrepancy.

Confidence remains a conservative aggregate of actually used opinions, unknown
as `None`, never source validity or success probability. Existing persisted
Recommendation confidence is the candidate's score, not that final aggregate.
The new DTO is excluded from Recommendation model inputs. No shared safety,
ownership, revision, current-intent or execution approval check was removed.

## Evidence and Limits

- [Frozen labels](evidence/a2-arbitrator-20261129/PRE_EXECUTION_FREEZE.json),
  [matrix](evidence/a2-arbitrator-20261129/ACCEPTANCE_MATRIX.json) and
  [necessary raw evidence](evidence/a2-arbitrator-20261129/EVIDENCE.json).
- AR01-14 controlled contracts: before 4 PASS/10 FAIL, after 14 PASS. Some before
  failures represent missing typed decisions, not ten publication defects.
  Additional schema contract PASS and unchanged legacy 39/39 are separate runs.
- Actual `/chat` AP01-07 plus changed-target approval AR15: 8 PASS. AP01 independent
  action preservation, AP02 conditional originals, AP03 stale review and AP06
  missing review were original FAIL -> PASS. AP04 exact sealed replay and AP05
  restricted-source 409/display restriction preserve domain rows. AP07 normal
  publication remains valid. AR15 reuses a real other-action confirmation and
  observes 403, unapproved execute 409, then one correctly approved Schedule.
- Direct regressions: State/Schedule/Goal and relationship 3, Object 3, Place 1,
  Critic 3, Behavior 2 PASS. BR03's interim wrong hold wording and the initial
  profile-consumer incompatibility are preserved, then narrowly fixed. No original
  product assertion was weakened; the new approval fixture's assumed 409 was
  corrected to the existing 403 contract, without changing its zero-execution test.
- Actual Chrome 158.0.8127.38, isolated profile, unchanged accepted Expo Web
  artifact and RAM/ASGI product backend: 4/4 PASS. Normal/conditional publication
  and reload, stale review hold, and restricted-source restore were observed.
  DOM, screenshots, storage JSON and DB agree; no automatic `/chat`, local Daily
  or Goal Progress. Original JSON preserved. No mobile code or approval UI changed.
- [Source hashes](evidence/a2-arbitrator-20261129/SOURCE-final-end.json): 8 files
  AST PASS, accepted mobile 77-file canonical equality, 3 Web assets equal,
  final source snapshots equal and staged diff check PASS. No TypeScript rerun:
  mobile source is unchanged. Browser worker and loopback servers stopped.

AR09 is **PARTIAL**: candidate-local invalid semantic premises retain independent
actions. Reusing part of a response after actual post-model permission revocation
is **HOLD**, not PASS. The model received a shared full input; `used_refs` does not
prove independent generation. The existing whole-input privacy fence remains.
AR12 proves typed current Place/Object projections, not a new combined end-to-end
correction scenario. Direct specialized product regressions are recorded separately.
AR16 combines AP04/AP05 and Web observations, not sixteen independent full-stack
model intelligence successes. Approval/Receipt safety is not execution competence.

## Cost and Integration Handoff

[Costs](evidence/a2-arbitrator-20261129/COSTS.json): normal identical AP07 SQL
631 -> 631, DML 14 -> 14, model boundary 1 -> 1, input 28,382 -> 28,382 characters,
schema 6,837 -> 6,837 characters. AP01/AP02 SQL 284 -> 631 reflects newly permitted
Recommendation storage rather than an optimization/regression on an identical
successful branch. Invalid stale/missing review publication reverses 631 -> 284.
Replay SQL22/model0, restricted resend SQL15/model0; each attempts one duplicate
`chat_requests` INSERT but the full DB fingerprint is unchanged. Do not call them
SQL-write-free. Independent arbitration adds no DB/model lookup. Its serialized
input/output metadata grows (AP01 input 4,691 -> 4,751, output 1,138 -> 3,053 chars).
Common repeated source/ownership reads remain unresolved; no latency claim.

Actual-model independent comparison, value/causal judgment and free-language
generalization remain NOT_RUN. Preserve the frozen AR boundaries, exact inputs,
contrasts and expected meanings for that integration; synthetic and injected
Critic outputs are not model intelligence proof. PostgreSQL Migration, independent
concurrency and iPhone retain their integration states. SELF reuse is only the
pure decision DTO/consumer separation; no SELF implementation or reuse validation.

Remaining development: profile-aware candidate review if the typed decision
contract is extended to specialist whole-set profiles; independent provenance if
partial post-model revocation salvage is required. Neither is silently implemented
as a bypass. Actual limited replanning/Planner execution remains D-3 after approval.
No new acceptance condition or A-common stage is added.

Roadmap: Arbitrator -> D-3 (separate approval) -> D common -> independent H12 ->
A-D final integration -> iPhone -> operations. Object compatibility HOLD /
PostgreSQL concurrency HOLD / Safe Mode adoption HOLD / Behavior HOLD /
Release BLOCKED. Prior C/D-1 local closures and all historical FAIL/NOT_RUN remain.
No production credentials/API/DB, Migration, model download, paid call, push,
merge or deployment. Original Critic worktree and previous evidence are untouched.
