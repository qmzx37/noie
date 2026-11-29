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

## Second Deepening: Conditional Comparison

Base `d8f901b69690840bcef770c94edfcd76ee17f6a8`; product
`6a5f6c0f4ebf89bd8c382e9a0d0793722e2d19b3`. Same branch/worktree.
The previous acceptance and raw failures remain unchanged. See the new
[report](evidence/a2-arbitrator-values-20261129/REPORT.txt) and
[evidence](evidence/a2-arbitrator-values-20261129/EVIDENCE.json).

Critic now retains only reviewed argument/premise references actually supplied
for that exact candidate/rationale; it does not change its verdict or certify
natural-language entailment. Arbitrator preserves accepted conditional/hypothetic
premises in `DecisionConsideration`. Exact candidate ID, original check and source
references survive ordering. A bounded comparison error such as unknown eligibility
being declared failure is not evidence that its independent atomic action failed.
Only the explicit comparison issue family is repairable, after the existing atomic
grammar check. Hard time violations, missing sources, wrong subject, unsupported
completion and other errors remain blocking. No action or sealed reply is rewritten.

The final fixed explanation states that comparison/premises remain unconfirmed
and does not invent a winner. Its existing in-process decision fingerprint and
whole-source guards remain mandatory. No DB, model call, approval, Planner, API or
UI was added. The decision DTO confers neither execution nor rerun authority.

Independent controlled labels V01-12: baseline 6 PASS/6 FAIL. Final V01-13 in one
run: 12 PASS/1 FAIL; VPROOF is a separate additional contract PASS. Five reproduced
failures improved. V07's original FAIL is explicitly preserved: the frozen
expectation demanded rejecting development from fatigue alone without a common
purpose. Existing same-goal selection does not justify ranking unrelated goals or
declaring inability. V13's explicit common-purpose contrast passed before and
after. V07 is not silently weakened or made a new mandatory acceptance condition.
Universal cross-goal value judgment remains unverified, not a new score/weight rule.

Actual RAM/ASGI Q01-09: 9 PASS; two independent source Messages supporting one
conditional comparison Q10: separate 1 PASS. Whole-input revocation during model
processing (phase A) blocks publication with 403 even with per-candidate sources.
Phase B sealed replay returns 409/display restricted and does not mutate the old
receipt. Phase C new explicit request with independently valid fixture sources
succeeds. The fixture explicitly creates/selects those new sources; this does not
prove independent real-model generation or automatic Memory retrieval intelligence.

Direct regressions 18 PASS, legacy Arbitrator 39 PASS, actual Chrome 4 PASS are
separate scopes. Browser verifies conditional alternatives, reload, restricted
restore (zero watched-text DOM exposures) and a fresh source-backed request.
Storage JSON preserved, no automatic `/chat`/Daily/Goal Progress. Unchanged accepted
mobile77/Web3 hashes and six source ASTs match. Workers and loopback hosts stopped.
Initial runner keyword/routing/all-missing-fixture errors and all original raw FAIL
results are retained rather than counted as product fixes.

Old SQL631/one model remains prior evidence. New identical comparison Fixture is
SQL634 -> 634, one model -> one model, model input26,164/schema4,387 unchanged.
Internal review/decision serialization grows with retained references. No additional
DB/model lookup, no latency improvement claim. Common SQL costs stay unresolved.

Pure judgment on a synthetic alternative statement was exercised without shared
private data or authority; SELF itself and its reuse readiness remain unimplemented.
Arbitrator overall PARTIAL. Partial sealed response salvage HOLD, actual-model
independent value/conflict judgment NOT_RUN, specialized whole-set profile work
and D-3 rerun integration remain pending their existing scope/approval. Preserve
D common and independent H12; do not add an A-common phase. Object compatibility /
PostgreSQL concurrency / Safe Mode / Behavior HOLD, Release BLOCKED unchanged.

## Third Deepening: Bounded Local Acceptance

Base `a6a1abf76edf8735f2f3fd818b2c1c39ad1c5375`; product
`858f5f4b94e95f1ca4ab5de439d89263d083baf6`. Same branch/worktree.
See [final report](evidence/a2-arbitrator-final-20261129/REPORT.txt),
[acceptance](evidence/a2-arbitrator-final-20261129/FINAL_ACCEPTANCE.json),
[integration handoff](evidence/a2-arbitrator-final-20261129/INTEGRATION_HANDOFF.json).

The original V07 input/assertion/FAIL and expectation HOLD remain unchanged.
Fatigue is not inability, prohibition or a fabricated goal. The separately approved
semantic criterion F03 retains valid options conditionally and passes; it is not a
retroactive V07 PASS. Objective capability is not certified by a scalar State or
a synthetic model output. Real independent reasoning stays NOT_RUN.

Two reproduced gaps were fixed: (1) Arbitrator and Critic independently froze an
earlier rest decision after the existing ingress policy had accepted a later
reconsideration request; both now reuse that policy without new phrase exceptions;
(2) repair requests omitted the original asserted premise keys. `claim_checks`
now binds the exact candidate/shared claim/index, including missing references,
as unverified advisory data. Duplicate exact actions may occupy multiple indices;
their hash is not an execution identity. Forged targets/text/review bindings fail.
Execution and rerun authority remain `none` and all existing Source/Guard/Receipt/
Gateway/Executor/approval policies remain. No Planner or automatic rerun added.

F01-09: baseline5 PASS/4 FAIL -> same-run9 PASS. FPROOF PASS; narrow Critic rest
regression2 PASS. Actual `/chat` Z01-06: same-run6 PASS, including exact sealed
replay, held missing-premise repair and preserved final rest decisions. Source
restriction still returns409/display restricted; a new request with independently
valid fixture sources succeeds. Prior during-model revocation403 and prior
changed-target approval403/409 proofs are reused with unchanged safety source
hashes, not counted as newly executed tests. Shared-generation partial reuse HOLD.

Direct regressions: Arbitrator3, legacy39, joint/relationship2, Object1, Place1,
Behavior2 PASS are separate scopes. Chrome 2/2 PASS verifies the changed
reconsideration response/repair hold, DOM, storage and DB through reload with no
automatic `/chat`, local Daily or Goal Progress. No mobile source/UI change;
accepted mobile77/Web3 assets match. Final six-file source snapshots match.

New normal Fixture SQL631 -> 631, DML14 -> 14, model1 -> 1, input28,390/schema6,837
unchanged. Prior634 Fixture preserved separately. Reopened requests now legitimately
store a Recommendation instead of being suppressed (SQL284 -> 631). Internal repair
metadata grows; no DB/model call or latency improvement claim. Existing common
costs, endpoint/context limits remain unresolved integration work.

Confirmed bounded local contracts are satisfied; local closure is possible pending
user acceptance. No mandatory defect was left in that confirmed scope. Overall
Arbitrator remains PARTIAL, not universal value intelligence. Specialized whole-set
profile expansion, independently scoped fresh generation after invalidation and
actual bounded rerun execution are distinct D-3 cooperation work after approval.
Transferring them does not implement them. SELF is only pure-contract reuse on
synthetic statements; actor-specific access/purpose/ingress/render adapters and
real reuse verification are still needed. No private memory sharing or authority.

Preserve D-3 -> D common -> independent H12 -> A-D final integration -> iPhone ->
operations. No A-common stage. Object compatibility / PostgreSQL concurrency /
Safe Mode / Behavior HOLD, Release BLOCKED unchanged. No production connection,
Migration, paid call, download, push, merge or deployment. Prior worktrees and all
original FAIL/NOT_RUN remain preserved; D-3 has not started.
