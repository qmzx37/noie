# D-3 Source-Bound Task Answers and Joint Judgment

Product: `7e110ab44805bbd00001f73211eb5c9bdd130862`.
Parent handoff: `191b7ae02c879997bcb1d6a28813e9f35d174f0a`.
Branch: `dev/noie-d3-resumed-20261129`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d3-resumed-20261129`.
Run directory retains its start-date suffix `20261129`; packaging finished on
2026-11-30 KST. No source was taken from another Agent development branch.

## Bounded Product Contract

The existing router accepts optional `request-tasks-v2` alongside unchanged v1.
Each task binds an exact current user Message span, source, dependencies, answer
visibility and an existing action order where applicable. Server validation
rejects cycles, duplicate nodes, unsupported reads, arbitrary Tool arguments,
unrequested judgments and more than one final judgment. A plan grants no consent,
Identity, revision, execution authority or Receipt.

`task_response` creates deterministic, separately source-bound factual answers
for Object, declared Goal, bounded selected Memory and Schedule reads. An empty
result, failure, blocked dependency, unavailable source, held judgment and
approval-required change remain distinct. The server preserves valid independent
answers before sealing; a failed dependency blocks its descendants. Explicit
Record actions use the existing Gateway/Executor before composition and retain
their own transaction and audit result. Failed attempted Records are not retried
by the background tail.

The only result-derived read chain added is verified Object context selection
followed by existing `read_thing` for that exact Identity, then fresh canonical
source verification. Models cannot supply the Identity or arbitrary read args.
This is not a universal Tool executor or a new Planner/Agent framework.

A separate judgment uses its own original question span and only its required
context; an independent factual Goal question does not leak into an unrelated
Object judgment. Integrated Goal/Object judgment is separately tested with both
sources actually used in the final reason. Required predecessor evidence must
occur in the selected source-owned choice, not merely in a provider payload.
Relevant condition changes alter the supported final choice; this is tested with
controlled structured candidates, not claimed as autonomous model reasoning.

Existing Recommendation, State, Critic, Arbitrator, Guard and shared one-extra-
generation budget are reused. Simple deterministic reads invoke none of those
judgment roles. Repairs run fresh Critic/Arbitrator/Guard and source checks;
unchanged State can be reused under its existing hash contract. No per-task
budget reset or transferred approval is introduced.

The new judged-expression branch is limited to the existing source-owned
`joint-judgment-v1` contract. Other new v2 expression profiles are held rather
than published without their profile-specific source checks. The old v1 and
non-task specialized paths retain their contracts.

## Sealing, Recovery and Restoration

`task-response-v1` is a display-kind marker with `analysis=null/NOT_RUN`, not a
completion marker or execution authority. Existing response envelopes omit it.
Source and assistant metadata bind the exact input, graph, outcomes, source
snapshots and rendered reply. Existing metadata is used for a versioned display
seal, not as a replacement for domain approval or Receipt models.

Deterministic independent-read scopes cannot invoke a private model or cross
owners. They isolate separately rendered reads only; parent model grants and
shared private output remain fail-closed. Current ownership, permissions,
revision, source hash and time checks run again before sealing, at persistence,
public display, replay and explicit Recovery. No request-spanning read cache was
added. Invalid post-seal evidence blocks the whole old response; **shared-response
partial reuse remains HOLD**.

The new Recovery test reproduced missing complete-grounding eligibility and then
a missing source stamp after source refresh. Recovery now locks the bound task
sources, reuses the existing policy/deadlines and original Recommendation/Action,
binds both display seals, and flushes them inside the same transaction before
sidecar revalidation refreshes the source. A flush is not a partial commit.
State adoption TTL and existing explicit-Recovery Place deadlines are retained;
ordinary persistent Place memories receive no new universal TTL.

Mobile adds no UI control. Its existing non-analysis response projection retains
the server user Message ID for the explicit task-response marker. The existing
authenticated source-display lookup therefore verifies restored read answers as
well as proposals. Original local sessions/body/time/order are not rewritten.
Daily/Schedule/dream cards and approvals are untouched.

## Evidence

- [Report](evidence/d3-answer-synthesis-20261129/REPORT.txt)
- [Acceptance Matrix](evidence/d3-answer-synthesis-20261129/ACCEPTANCE_MATRIX.json)
- [Actual Observations](evidence/d3-answer-synthesis-20261129/EVIDENCE.json)
- [Costs](evidence/d3-answer-synthesis-20261129/COSTS.json)
- [Chrome DOM, Sessions and Responses](evidence/d3-answer-synthesis-20261129/BROWSER.json)
- [Verified Product Blobs](evidence/d3-answer-synthesis-20261129/PRODUCT_SOURCE.json)
- [Build Source and Assets](evidence/d3-answer-synthesis-20261129/BUILD_SOURCE.json)
- [Client Checks](evidence/d3-answer-synthesis-20261129/CLIENT.json)

DS01-26 pass in one final execution: 24 `/chat` cases, one actual Gateway approval
case (DS15) and one isolated scope unit check (DS18). DSPAIRED is a separate cost
check in that execution, not a 27th intelligence contract. DS01/06 overlap by design.
Eight original baseline feature assertions fail on the previous product and pass
afterward; these were missing synthesis/task-consumption assertions, not eight
claims of pre-existing unauthorized writes. DS25 Recovery independently preserves
its actual FAIL -> PASS evidence. Intermediate serializer, runner/Fixture and
mobile-source failures remain in the original artifact directory and raw hashes.

Direct impact runs: v1 task 8 PASS, specialized Profile 6 PASS, Object joint 4
PASS and Place joint 2 PASS, in separate runs. Later common Recovery and normal
cost checks are repeats, not additional unique coverage. Client projection 8 PASS
and Object API/static 8 PASS are not browser/native tests. The old static App
substring expectation was extended for the added display marker; behavioral
source/owner and no-UI assertions were retained and separately exercised.

Actual isolated Chrome 158.0.8127.38/Expo48 Webpack: independent answers,
integrated judgment, partial failure, not-executed approval-required status and
revoked-response restoration, 5/5 PASS. Screenshots, post-render/reload DOM,
sessions JSON, DB counts and automatic `/chat` count were checked. Reload causes
no automatic `/chat`, duplicate Recommendation or domain record. This is not
native restart or complete first-paint/transient disclosure certification.

Same DB/user/request: normal SQL 1041 -> 1041, v1 plan 603 -> 603. The v1 clock
was not frozen: remaining Schedule time changes 22 -> 21 minutes while the same
5-minute choice and original Assertions pass. These are not byte-identical replies.
New synthesis removes a duplicate source snapshot read within each validation
phase: 1259 -> 1047 SQL, same final reply, DML14 and one generation callback.
Model/execution/persistence/replay revalidation boundaries are retained. Routing
schema grows 18373 -> 18650 characters, not a performance improvement.
Cached replay can issue DML1 for a no-net-change lock UPDATE; DB fingerprints,
Recommendation/Action identities and attempts remain unchanged. No zero-SQL or
latency/production speedup claim is made. Routing/analyzer/reply/background Memory
are controlled or stubbed; callback counts are not all-production inference costs.

## Remaining Scope and Holds

**D-3 remains PARTIAL.** Multiple independent Recommendation receipts, arbitrary
per-question expression profiles and every specialized-dialogue/mixed-utterance
combination are not implemented. Deterministic reads outside the supported four
domains fail safely. Change tasks expose not-executed status, not a new durable
pending-approval workflow; existing domain conversations still own approval.
These boundaries must not be presented as complete general planning intelligence.

The inherited collaboration pipeline 34 PASS/1 FAIL is preserved and not rerun or
fixed. Its raw FakeReasoner development/rest candidate-ordering discrepancy is
outside this typed joint synthesis path; its filter and Assertion are unchanged.
No broader A-Agent policy was silently changed to increase PASS counts.

Actual model autonomy/generalization, PostgreSQL Migration/concurrency, iPhone
and SELF reuse remain unverified/final integration. Helpers separate planning
and rendering from user-owned sources, persistence and permission checks, but no
SELF readiness claim or shared user/SELF authority is made.
Preserve original FAIL/NOT_RUN, Object compatibility HOLD, PostgreSQL concurrency
HOLD, Safe Mode adoption HOLD, Behavior HOLD, shared-response partial-reuse HOLD
and Release BLOCKED. Continue D-3 -> D-common -> independent H12 -> A-D final
integration -> iPhone -> separately approved operations. No new A-common stage,
Agent redevelopment, production access, Migration, download, paid model call,
remote push, merge or deployment was performed.

## Adaptive Follow-Up

The next product and its preserved FAIL/HOLD boundaries are documented in
[D3 Adaptive Handoff](D3_ADAPTIVE_HANDOFF.md). This document remains the historical
contract for product `7e110ab`; its original evidence and results are unchanged.
