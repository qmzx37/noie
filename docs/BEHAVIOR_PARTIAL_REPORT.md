# Scoped partial report acknowledgement

Base: `1294c8e5dcb64fd2cf5cb632fc6468870e8ce2ea`. It includes the existing
report recovery, temporal binding, Proposal View and local Safe Mode changes.
Safe Mode adoption remains HOLD; no rejected experiment is merged.

## Minimal contract

* Recognize explicit counted reading (pages) and checked test items using the
  existing whole-clause/quote/ownership/purpose gates. Ambiguous counts defer.
* Preserve quantity and total in `BehaviorObservation.action` and the complete
  original `evidence.summary`; no new DTO, persistent field or schema is added.
* `ScopedReport` is a frozen request-local comparison value, not a new authority.
  Numeral normalization compares target/actual/unit/total; it does not calculate
  progress, infer a remainder's execution status, or turn selection into completion.
* Keep scoped observations out of the whole-activity recommendation context.
  They remain in the existing private owned-report path. Conflicting scopes defer.
* Final acknowledgement requires the current request fingerprint and matching
  source scope. Render the authorized source clause, never arbitrary model prose.
  Suggest storage, Action/Receipt permissions, Daily and Goal logic are unchanged.

## Focused verification

`backend/evals/behavior_partial_report_tests.py` reuses the real RAM/ASGI harness.
The output parent contains pre-execution `FROZEN_REPORTS.json` selected unchanged
from the original corpus: C04/C05 `scenarios`, C01-C03 `regression`.
Groups: `original`, `impact`, `safety`. No full-50 or C06-C08 execution.

* Original C04/C05: 2 FAIL before -> 2 PASS after, original assertions unchanged.
* C01-C03: 3 required impact regressions PASS; no reimplementation.
* Q01-Q05: 5 new focused contracts PASS (equivalent counts, expansion/wrong target,
  plans/negation/quotes/third parties/ambiguous counts, owner/replay/source mutation,
  purpose restrictions). Successful reports cause no recommendation/activity writes.
* Same cost fixture: read n=5, 3 SQL; cached delivery n=7, 13 SQL, before/after.
  C04/C05 full synthetic chat: 90 SQL each, before/after. No speedup is established.

Evidence root:
`C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-partial-report-20261122-1`.
Original and intermediate failures are preserved separately from verified runs.

## Limits and state

Native counters one through ten and digits 1-9999 are supported for these two
bounded constructions; other quantities/targets/time-unit mixtures safely defer.
No general Korean quantity parser or natural-language fact validator is claimed.
The exercise goal/duration example is refusal-tested, not recovered as a duration
report. Multi-clause partial claims and mixed/corrected reports need separate work.

C01-C05 report contracts are now confirmed: 5/8 in the approved RAM/ASGI scope.
C06-C08 retain their prior unresolved results and are NOT_RUN this task.
Behavior HOLD / Safe Mode adoption HOLD; Daily HTTP/Web prior PASS,
Daily PARTIAL / Native HOLD; GP24 prior PASS; Frozen7 NOT_RUN; N12 HOLD;
B-7 iPhone HOLD; Release BLOCKED. No real HTTP, browser, PostgreSQL, Docker,
iPhone, paid model, production access, push, merge or deployment.
