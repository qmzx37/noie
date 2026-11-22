# Owned temporal report binding

Base: `3d2adbc0a61843d4d6a5b0eb475986144543ec4d`. This isolated branch includes
Safe Mode and Proposal View; Safe Mode adoption and Behavior acceptance remain HOLD.
Rejected experiments are not merged.

## Contract and implementation

HO-C01 (`아침 식사 후 운동했어. 남은 시간엔 뭘할까?`) and HO-C03
(`점심 전에 개발했어. 지금은 뭘할까?`) previously lost the owned report twice:
the specialist did not parse meal-relative time, and the adapter rejected the
remaining temporal follow-up question. C02's separate owned-report binding is reused.

* `BehaviorSpecialist.analyze`: extend only the bounded temporal prefix with
  meal anchors and before/after; preserve the entire evidence quote. Future-day
  prefixes cannot assert performed/ongoing/nonperformed past/present states.
  No new completion verbs or action vocabulary is added.
* `_report_observations`: retain whole-remainder validation; allow only bounded
  remaining-time/current-time follow-up questions, not arbitrary statements.
* Existing owned Message, purpose checks, report fingerprint, candidate target
  matching, neutral deferral and final ChatRequest persistence are unchanged.

`observed_at` is the message observation time, not the activity occurrence time.
Neither meal time nor yesterday is resolved to an invented timestamp. The reply
acknowledges the user's report, not a system execution or independently proven fact.
No Recommendation, Action, Daily or Goal Progress write is authorized by this path.

## Focused evidence

`backend/evals/behavior_temporal_report_tests.py` reuses the real RAM/ASGI chat
harness. Its parent output directory contains `FROZEN_REPORTS.json`, selected
unchanged from the original held-out corpus: `scenarios` C01/C03; `regression` C02.
Run groups are `original`, `c02`, `safety`. Original report_ack assertions are kept.
The parent harness rejects network, external DB, environment files and paid calls.

* Original C01/C03: before 2 FAIL; after 2 PASS.
* Required C02 impact regression only: 1 PASS; its implementation is not repeated.
* New focused regressions T01-T06: 6 PASS, covering relative-time variants,
  plan/negation/quote/third party/contradiction/target mismatch, fixed observation
  clocks around KST midnight (including UTC and another offset), future-day
  contradictions, replay/owner/source restrictions, Safe Mode and plain chat.
* Existing cost fixture only: read n=5 at 3 SQL, replay n=7 at 13 SQL, before/after.
  Full synthetic chat C01/C03: 92 SQL each, before/after. No speedup is established.

Outputs are separately preserved at
`C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-temporal-report-20261122-1`.
REPORT.txt is the decision report; EVIDENCE.json indexes immutable run summaries,
failures, source hashes, preservation checks and performance samples.
No full-50 or C04-C08 execution; no real HTTP socket server, browser, PostgreSQL,
Docker, iPhone, external model or production access.

## Remaining scope

C01/C03 recovery only is PASS in the approved isolated scope. C04-C08 retain their
prior unresolved results, not newly executed results. Partial scope, quantities,
mixed reporting/planning and correction/withdrawal semantics need separate work.
Arbitrary temporal language, actual occurrence-date resolution and contradictory
multi-anchor interpretation are not generally supported or proven by this patch.

Behavior HOLD; Safe Mode adoption HOLD; Daily PARTIAL / Native HOLD; Daily HTTP/Web
prior PASS; GP24 prior PASS; Frozen7 NOT_RUN; N12 HOLD; B-7 iPhone HOLD;
Release BLOCKED. No push, merge or deployment is authorized.
