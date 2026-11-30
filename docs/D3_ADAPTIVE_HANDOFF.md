# D-3 Adaptive Purpose Separation

Product: `9c0e141cdd4b889c799028c6b25761e6d35bba83`.
Parent: `f24f6e4a778f65cf533553426b2b3913a51cb9cd`.
Branch: `dev/noie-d3-resumed-20261129`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d3-resumed-20261129`.
Date: 2026-11-30 KST.

## Product Changes

The existing Lv4 and A-Agent contracts select work by current purpose, source
relations, dependencies and uncertainty, not utterance length or confidence alone.
Casual responses and deterministic reads do not call Recommendation, Critic or
Arbitrator. A supported judgment retains State, Recommendation, Critic, Arbitrator
and Guard; the existing providers select only relevant source domains. No new
depth levels, Agent, framework, Tool registry, schema or execution permission was
introduced. Adaptive behavior is observed with controlled routing/model outputs;
autonomous model depth selection is not established.

`TaskRuntime` now separates v2 judgment purposes instead of rejecting the entire
graph. Readiness, result updates and evidence queries are scoped to the active
purpose. Dependencies precede dependents, otherwise exact original Message order
is used. This is not an inferred ranking of importance. v1 retains one judgment.

The existing single Recommendation/Action/Receipt/Recovery persistence contract
is unchanged. At most one completed, source-validated `joint-judgment-v1` result
is saved. Further independent purposes explicitly remain unfinished, with a
request to send that question separately; they are neither combined into an
unrelated choice nor reported complete. A failed/held first purpose permits a
later valid independent result. Required evidence is checked before reserving
that slot and again at seal: an unusable first result cannot unnecessarily block
the next independent judgment. Source revocation after shared private generation
still fails closed; post-seal shared-response partial reuse remains HOLD.

The inspected official Lv4 contract requires primary/alternative Suggest choices
for one purpose, not a new multi-Receipt store. The existing one-source binding
and deterministic Recommendation action key cannot safely represent arbitrary
independent completed Recommendations. No wholesale persistence redesign was
authorized or attempted; this limit is explicit rather than claimed complete.

An explicit unresolved Object follow-up may bind `result_from` to one required
prior Object context read. Existing Object resolution/source verification is
reused. Only the two exact user spans form the derived query. No guessed name,
Identity ID, Tool argument, source permission or approval is supplied by a model.
Existing context -> exact `read_thing` lookup remains the bounded read Tool chain.
Empty evidence now prompts for the specific missing source; failed lookup is not
described as proof that no memory exists. Cycles, unsupported tools/args and
changed approvals retain the existing rejection contract.

One `model_budget_scope` encloses the entire composition. This also holds when
HTTP budget middleware is disabled: two initial independent judgments may share
only one additional generation, not one extra generation per pipeline. The
reconsidered result still undergoes the existing reviewers and source checks.

New rendering is versioned `task-expression-v2` within the existing display
material. Old default v1 material omits the added field when serialized and keeps
the old exact reply/seal. An actual old-product RAM snapshot was replayed on this
product without model calls or net DB changes. Original old evidence is not a
manually stripped modern fixture. No mobile file, UI control or approval UI was
changed.

## Executed Evidence

- [Report](evidence/d3-adaptive-20261130/REPORT.txt)
- [Acceptance Matrix](evidence/d3-adaptive-20261130/ACCEPTANCE_MATRIX.json)
- [Actual Inputs, Outputs and Traces](evidence/d3-adaptive-20261130/EVIDENCE.json)
- [Costs](evidence/d3-adaptive-20261130/COSTS.json)
- [Chrome DOM, Storage and DB](evidence/d3-adaptive-20261130/BROWSER.json)
- [Source Blobs](evidence/d3-adaptive-20261130/PRODUCT_SOURCE.json)
- [Build Match](evidence/d3-adaptive-20261130/BUILD_SOURCE.json)
- [Integration Tasks](evidence/d3-adaptive-20261130/INTEGRATION_HANDOFF.json)

Final single focused execution: **21 PASS / 3 FAIL**, 24 named cases. AD14 is an
actual Gateway approval boundary, not a `/chat` test. The other cases use the real
RAM/ASGI `/chat` product path with controlled routing/model adapters. The case
counts overlap existing scenarios and are not a total unique intelligence score.
Changed feature assertions, budget isolation and required-result slot protection
have preserved before/after FAIL -> PASS evidence. Recovery and final-response
loss reuse the same stored Recommendation/Action and original seal; replay calls
no new model and preserves the DB fingerprint. A no-net-change lock UPDATE can
still occur, so this is not a zero-SQL/DML claim.

Direct impact: specialized Profile 3 PASS (including cost/budget checks),
synthesis 13 PASS (including one cost check), v1 task 4 PASS, in separate runs.
Original sufficient A/Place/Object/Profile collaboration evidence is reused;
no entire Agent suite or legacy pipeline was rerun. Relevant repaired Object
state changes the supported choice; unrelated friend memory does not enter the
judgment. These are candidate/source contract tests, not autonomous inference.

Actual isolated Chrome 158.0.8127.38, headless Expo48 Webpack: 4/4 then 2/2 PASS,
with one overlapping case, hence **five distinct flows**, not six or one combined
5/5 run. Purposes, partial failure, bound follow-up, missing evidence and required
evidence rejection were checked in response/restoration screenshots, DOM, exact
sessions JSON and DB counts. Reload automatic `/chat` = 0, Recommendation delta
is 1 only for the valid judged result, Daily/Goal Progress delta = 0. Fresh test
profiles and synthetic auth/API used the local RAM/ASGI broker. External Chrome
background attempts were rejected; both workers/hosts were stopped. This is
post-render/reload evidence, not all-first-paint or native-restart certification.

Python AST (four files), offline TypeScript noEmit and diff checks PASS. The
unchanged mobile matches all 77 accepted runtime-file hashes and the reused
offline test build assets. Committed product/test blobs match the tested source.

Same DB snapshot and behavior: normal SQL **1041 -> 1041**, synthesis **1047 ->
1047**, one generation callback each. Previous synthesis 1259 -> 1047 and v1 cost
603 are preserved from accepted evidence, not new improvements. AD12C's extra
generation defect improves four callbacks to three with reservations true/false
instead of true/true. Consistently serialized routing input grows 23168 -> 23458
characters; schema remains 17840 characters. These are characters, not tokens;
the earlier schema-length convention differs. Provider/Tool/role counts and
model payload/output sizes are recorded per request. No production speed or
latency claim is made; controlled callbacks are not all production model calls.

## Failures and Local Acceptance

**D-3 remains PARTIAL; local closure is not confirmed.** Do not silently exclude
the following current-only integration gap to obtain an all-PASS declaration.

- AD12 original FAIL: “지금 10분 있어” is not parsed as an explicit upper bound by
  the accepted A contract. A conditional 60-minute proposal is retained, not an
  executed action. The test's zero-Recommendation expectation is stronger than
  that contract. Preserve the original Assertion/result; expectation review HOLD.
- AD12B original FAIL: the explicit maximum variant activates current-only. That
  purpose is held before generation, producing two callbacks instead of the
  expected three. This is conservative refusal, not an extra-generation bypass.
- ADCUR product gap: `지금은 10분밖에 없어. 개발을 시작할지 쉴지 추천해줘.` with a
  v2 judgment and existing safe 5-minute candidate returns 200/held, model calls0,
  Recommendation0. `_try_lv4_with_memory_policy` treats inferred Goal/Schedule
  providers deliberately skipped by current-only as unavailable. Even after
  correcting that preflight, composition only adopts joint expression material.
  A narrow follow-up must preserve the existing current-only Guard and bind the
  exact source/task plus time-sensitive adoption, replay and Recovery. Simply
  publishing unrestricted model text or weakening a required source check is
  not an acceptable fix. That follow-up is not implemented in this commit.

Arbitrary per-question profiles, arbitrary multi-Receipt Recommendations,
universal Tool chains and all specialized-dialogue/mixed-request combinations
remain unsupported; no new completion requirement or support claim was invented.
Real model decomposition/depth/autonomy/generalization and SELF reuse are
NOT_RUN. User-specific sources, permissions, approval and persistence remain
separate from planning/rendering helpers; no user/SELF authority is shared.

After the remaining D-3 gap, D-common still requires separate approval and retains
Object approval SQL4571, Place recommendation SQL2339, shared repeated source
validation, endpoint compatibility and context/input-size issues. Independent
H12 remains its own subsequent development stage. PostgreSQL Migration and
independent concurrency, iPhone and actual model integration are not replaced by
RAM, controlled callbacks or Web results.

Keep legacy pipeline34 PASS/1 FAIL, V07 original FAIL/expectation HOLD, all earlier
FAIL/NOT_RUN evidence, Object compatibility HOLD, PostgreSQL concurrency HOLD,
Safe Mode adoption HOLD, Behavior HOLD, shared-response partial reuse HOLD and
Release BLOCKED. A-C and Place/Object local checkpoints are preserved. No
production access, Migration, model download, paid API, push, merge or deployment.

## Current-Utterance Follow-Up

[Current-Utterance Judgment](D3_CURRENT_UTTERANCE.md) records the subsequent
implementation and bounded local-closure recommendation. This earlier product's
FAIL/HOLD evidence remains unchanged; no original result is retroactively PASS.
