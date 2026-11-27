# D-1 Place Mobile Approval: Bounded Local Acceptance

Historical card-UI checkpoint. The user withdrew the Place control/card direction;
the [chat-only handoff](D1_PLACE_NATURAL_CHAT_HANDOFF.md) supersedes that UI direction
while retaining these backend contracts and original verification evidence.

Final product: `7713ea0011d48477e4fdfd88b4e37549e8f83a13`.
Main implementation: `f2a4a8b2e35393f6700480ef61523d4c5563d98d`.
Base: `3f9d42ad16a95b48eb3e186ebf46182495d56ad3`.
Branch: `dev/noie-d1-place-experience-20261127`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-experience-20261127`.

## Decision

The approved bounded Place mobile product scope PASSes local RAM/ASGI and actual
Expo Web verification. This resolves the missing app approval connection recorded
in the [Phase5 handoff](D1_PLACE_PERSONALIZATION_EFFICIENCY_HANDOFF.md).
Place overall remains PARTIAL. Confirmed local scope can be closed; actual model,
online PostgreSQL and iPhone/final integration are not promoted to PASS.

Original E02/PN01 string FAIL, S01/NS01/NS02 meaning PASS, S08 contract mismatch
and rejected parser evidence remain distinct. No old assertion was relabelled.

## Product Flow

```text
ordinary Place report -> existing Record path, no new approval requirement
 -> authenticated source-scoped current Place view in existing chat
 -> candidate query / explicit choice or bounded correction form
 -> /chat place_review, actual user Message, Gateway, pending Action
 -> server before/after/scope review -> explicit approve or reject
 -> existing confirmation digest + current proof check + fenced Executor
 -> persistent effect / Receipt -> fresh current view
```

- A new PlaceMemoryCard sits inside existing chat, alongside but separate from
  Daily/Schedule approval. No independent screen, tab, package or Migration.
- Link/relink, explicitly named new Identity, alias add, primary rename, report/
  evaluation correction, explicit previous-preference correction and withdrawal
  use existing Place memory operations. Equal names are never merged.
- The server selects current report/link revisions and validates exact owned
  original/request Messages, target Identity revision, aliases and snapshots.
  Mobile copies server IDs/digests; it invents no Identity or approval authority.
- Preview and preparation do not execute. UI-created Actions require the server
  review digest at confirm. Existing legacy confirmation policy is retained.
- Before approval the UI shows the source record, old/selected place, correction
  statement and scope. Alias add explicitly leaves primary name unchanged.
  Primary rename affects the selected Identity's linked display names, not
  experience text. Report correction requires explicit Identity reselection.
  Withdrawal preserves original Message/event/history and excludes that Place
  report from subsequent Place judgment.
- Terminal receipts are labelled historical, not a claim about current location.
  Read records are labelled query snapshots. Unknown venue/world facts are absent.

## Boundaries And Compatibility

- `agent/place_review.py`: strict chat input/result, source-scoped DTO, current
  report projection, pending review and Gateway preparation. No model in this turn.
- `place_event_router.py`: one bounded read route, GET /place-events/chat-review;
  authenticated user/conversation/user Message filtering. Existing candidate API reused.
- `action_router.py` / `action_schemas.py`: fresh authenticated Place review on
  owned Action GET; unavailable/expired approval text hidden, raw Place arguments
  redacted. New null review field omitted for other domains.
- `action_service.py`: internal UI-required digest marker and exact digest check;
  same ownership/confirmation/Executor/Receipt contracts, no preview-as-authority.
- `main.py` / `schemas.py`: optional typed Place turn, same-key structured-input
  digest binding, explicit NOT_RUN analysis and constant non-recommendation review
  notice. Schedule and Place turns cannot mix. Legacy fields remain omitted when absent.
- `placeReviewApi.ts`: existing auth generation, safe configured origin,
  GET/confirm/GET/execute/current sequence; known completed result is read-only.
  No automatic mutation retry. Account/session changes reject late results.
- `PlaceMemoryCard.tsx`: bounded inline selector/forms; per-operation lock and
  epoch guard, explicit manual retry, no private review authority in local storage.
- `App.tsx`, `ChatFeature.tsx`, `noieApi.ts`, `types.ts`: server source IDs and
  availability hint persist; receiving a valid prepare response is required before
  reporting preparation sent. Empty/stale choices cannot silently report success.
- `evals/place_review_tests.py` and `mobile/tests/placeReviewChecks.cjs`: focused
  contracts. Existing suggestion test helper gains optional test-only body/model
  seams; old assertions remain. No Place backend full suite or old Web7 rerun.
- `place-suggestion-v1`, generic Suggest Guard, its Executor, Migration0034 and
  protected `mobile/src/styles/appStyles.ts` are unchanged from the adopted base.

## Reproduced Problems And Fixes

The new review notice originally lacked an explicit server non-recommendation
decision. After execute-response loss, restoration returned409 and hid the review
card. Actual web-attempt-7 preserves that failure. Persisting the server constant
notice as ordinary lv3/NONE under the existing sealed-response contract fixes it;
it does not declare arbitrary Suggest text safe. RV06 and final PWEB04 verify restore.

Rejected/expired cards initially had no current report to start a new review.
They now expose only a freshly authorized current record, not old approval fields.
Unavailable original/purpose proofs still redact all review text. Missing principal
cannot read the new Place text, even through the legacy Auth-OFF Action lookup.

Early integration cycle/UUID serialization issues and all runner/Fixture failures
remain in Temp logs. The final alias-only fix distinguishes alias addition from
primary rename without changing domain execution. Its new scope assertion corrects
this round's explanatory assertion against observed existing alias semantics;
original PN01/E02/S08 fixtures are untouched.

## Acceptance Matrix

[Portable evidence](evidence/D1_PLACE_MOBILE_APPROVAL_ACCEPTANCE.json) contains
individual IDs, source/run hashes, exact commits and limits.

| Scope | Result | Observed contract |
|---|---|---|
| RV01-RV14 | 14 unique PASS | Preparation/approval, link/relink, alias/primary, correction/withdrawal, expiry, owner/source/purpose, duplicate/retry, restore |
| RG01/RG02 | 2 old positive PASS | Structured corrected Place suggestion and server clarification, directly affected /chat boundaries |
| Client Mock | 14 PASS | Source binding, digest/order, expiry, account generation, loss/no auto retry, context/Unicode/wire spans |
| PWEB01 | PASS | Report -> candidate choice -> review; relation delta0 before approval,1 after; two synchronous clicks cause one execute POST |
| PWEB02 | PASS | Exact selected corrected Identity, one active event relation, old relation retained superseded |
| PWEB03 | PASS | Preference and negative visit reason in concrete corrected-place proposal; Recommendation1, Daily/Progress0; exact sessions and DB retained on refresh |
| PWEB04 | PASS | Reject/expired/precommit failure cause no relation effect; explicit retry once, committed-response loss restored without auto chat/execute |
| PFORM01 | PASS | Alias, primary rename, experience correction and withdrawal through actual forms; old recommendation hidden on subsequent restore;390px layout |
| PALIAS01 | PASS | Final wording: alias delta1 but old primary retained; explicit primary selection then new label, original experiences retained |
| DUI01 | PASS | Actual existing sensitive Daily card: preapproval0, explicit approval1 |
| SUI01 | PASS | Actual existing Schedule preview/submit/approve: preapproval0, explicit approval1 |
| Existing Daily backend/client | 1 / 10 PASS | Focused sensitive confirmation API and existing transport regressions |
| TypeScript / AST / diff | PASS | Final full mobile noEmit;9 Python files; working/staged checks |
| Actual model / Native / onlinePG | NOT_RUN | Not inferred from synthetic model/browser/RAM evidence |

PWEB01-04 and PFORM01 passed together on final v4; PALIAS01 is the later string-scope
only check. Daily/Schedule passed separately on the same final mobile copy.
The full16 backend run and narrow scope3 / alias-RV03 follow-ups are overlapping
coverage, not20 unique PASSes. Raw earlier failures are retained, not overwritten.
No combined all-domain total is claimed.

Chrome158.0.8127.38, headless, isolated fresh profile, Expo SDK48 Web build;
1365x1000 desktop and390x844 layout. A loopback broker forwards actual requests to
the worktree's real ASGI routes and FK-enabled SQLite RAM. Synthetic account,
analysis/routing/Recommendation callbacks, no real model or operating credentials.
Chrome's own background CONNECTs were rejected by a local deny proxy (final core34);
unapproved app requests0, page errors0. All owned browser/worker/loopback servers
closed. These are not iPhone process restart or full Native first-frame results.

## Meaning And Costs

The concrete response retains the user's exact reported preference and discomfort
reason, then proposes the corrected user-designated venue for reading. It still
disclaims current opening/crowding/distance/suitability and reservation/execution.
Recommendation storage remains only its existing save effect; no automatic visit,
Daily, Schedule or Goal Progress results from that proposal.

Source-bound restoration fetches current state; pending cards never auto-confirm or
execute. Known completed Actions are read-only. Source edits, permission restrictions
and superseded facts hide old approval details. Local review DTOs are not persisted
as future authority; stored original messages/source IDs/order remain.

New UI reads are not free: final core includes47 context GETs, each16..273 SQL in
that specific growing-history fixture, all DML0. Counts include explicit refresh and
multiple restored cards. This is not an old-detail/list comparison or production
latency claim. Phase5 SQL optimization and generic SQL3/cache13 were not rerun.
The read API bounds source events10/actions12; request-bound reuse/batching is a
possible later optimization, not grounds to remove proof checks.

## Remaining Work And Closure

No reproduced mandatory defect remains in this approved bounded local UI scope.
Closure of the confirmed local product scope is supportable, not a declaration of
all Place intelligence or release readiness.

- Final integration: actual model understanding/endpoint-context compatibility,
  online PostgreSQL0034 and independent-connection behavior, iPhone after A-D.
- D3: aggregate Agent collaboration remains separate. Place-side current evidence/
  Identity/approval paths are available; no D3 or additional D2 implementation here.
- Bounded limitation: existing grammar/kind/quote limits still apply; ambiguous
  targets fail closed. No arbitrary-language or objective venue fact guarantee.
- Known Action/source restoration and execute-response loss are verified. Losing a
  prepare response before client learns user_message_id/Action ID is not a tested
  durable automatic recovery path; the app does not auto-execute an unseen review.
- Account-switch late transport is Mock-tested and epoch-fenced in code; actual
  cross-account browser race and Native process loss are not separately executed.
- Background Record admission can finish after /chat body. Availability hint is not
  proof; empty records can be refreshed read-only.
- Read view snapshots are not live GPS facts. Previously held ID-less legacy cases
  and original false-premise free-text cases are not claimed fixed.

C local closure and earlier A-C/D1/D2 evidence remain preserved. C real-model3
NOT_RUN; D1 original N01 pre-classification FAIL and real-model13 NOT_RUN remain.
PostgreSQL concurrency HOLD / Safe Mode adoption HOLD / Behavior HOLD /
Release BLOCKED. D2 additional work and D3 paused. No operating connection,
Migration, push, merge or deployment.
