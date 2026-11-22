# C07: preserve the reported stage limit

Base: `f04aa9a89114eba8a4ca0ed13075fdeab1a36725`. Existing C01-C06,
Proposal View and local Safe Mode remain; Safe Mode adoption stays HOLD.
No rejected experiment or other branch is merged.

## Contract

C07 is a qualitative stage limit, not a counted report:
`자료 조사까지만 했고 구현은 아직이야. 다음엔 뭘할까?`
Only the explicitly limited stage is performed evidence. `아직` does not establish
that implementation never started, is ongoing, or is completed. Preserve that
constraint in the same source quote without inventing a separate observation.

Only `backend/agent/behavior_specialist.py` changes in product code:
* Extend the existing scoped-report matcher with bounded research/implementation
  stages and explicit `만/까지만`. A connective requires its supported pending tail.
* Reuse existing performed forms, separators, time, privacy and whole-clause gates.
* Reuse request-local `ScopedReport`; absent count/unit are None, never invented.
  No new public field, persistent structure, status, Agent, API or model call.
* The unchanged adapter and final response projection already match the scope,
  check owner/source/current fingerprint, exclude whole-activity recommendation
  evidence and render the authorized source. Do not publish the model's free text.

## Focused evidence

`backend/evals/behavior_stage_report_tests.py` reuses the actual RAM/ASGI harness.
Its output parent must contain `FROZEN_REPORTS.json`, selected unchanged from the
original corpus: C07 `scenarios`, C04/C06 `regression`. Groups: original, impact,
safety. No C08/full50/old complete PASS-suite execution.

Original C07: 1 FAIL before -> 1 PASS after, original assertions unchanged.
C04/C06 selected impact: 2 PASS. New S01-S06: 6 PASS, separately counted.
Checks cover limited stage scope, planned/negative context, wrong target/count,
quotes/third parties/withdrawal, source mutation, policy changes, replay/owner,
ordinary chat and no new short-Suggest permission. Domain writes remain zero.
Same cost fixture: read n=5 at 3 SQL; cached response n=7 at 13 SQL, before/after.
C07 complete synthetic chat: 90 -> 90 SQL. No speedup is claimed.

Evidence root:
`C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-stage-report-20261122-1`.
Preserve original failures and logs separately from after-results.

## Limits

Support is deliberately bounded, not a general phase/quantity/factual parser.
Ambiguous counts, unrecognized phases, conflicting same-stage tails and unsupported
context defer. No automatic activity completion, implementation status or progress.
The accumulated original report matrix is 7/8 (prior six plus C07, not one run).
C08 remains unresolved/NOT_RUN. Behavior HOLD / Safe Mode adoption HOLD;
Daily HTTP/Web prior PASS; Daily PARTIAL / Native HOLD; GP24 prior PASS;
Frozen7 NOT_RUN / N12 HOLD / B-7 iPhone HOLD / Release BLOCKED.
No real HTTP/browser/PostgreSQL/Docker/iPhone/paid service, push, merge or deployment.
