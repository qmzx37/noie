# C08: select the current corrected report

Base: `b30ebab1e4512a0c439be4bf3ede81e4d8e266bc`. No other branch or rejected
experiment is merged; Safe Mode adoption and Behavior acceptance remain HOLD.

## Contract

The original C08 is an explicit correction inside one current Message, not a
Daily revision request. Preserve the full old/current pair as provenance, but
acknowledge only `실제로는 25분 공부했어`. The old three-hour report is never a
current performed observation. Do not convert units, update past records or infer
an externally verified completion.

Only `backend/agent/behavior_specialist.py` changes in product code:
* Reuse the identical action/status vocabulary and bounded numeric parser.
* Match an affirmative, explicit old-report/correction/current-report pair for
  the same action. Missing/ambiguous/unitless/nonfactual current content defers.
* Reuse `ScopedReport`: key = current action/quantity/unit; `summary` is the
  authorized current excerpt. `BehaviorObservation.evidence.summary` retains the
  complete correction pair and current Message ID for ownership/content guards.
* Existing adapter/final projection reject old or mismatched candidates and
  unknown remaining text, and render only the current excerpt. No persistence,
  API/DTO, Daily/Goal, Action/Receipt or client change.

## Focused verification

`backend/evals/behavior_corrected_report_tests.py` reuses the actual RAM/ASGI
harness. Parent output contains pre-execution `FROZEN_REPORTS.json` selected
unchanged from the corpus. Groups: original, impact, safety, daily, integration.

* C08: before 1 FAIL -> after 1 PASS, original assertions unchanged.
* Selected impact C04/C05/C07: 3 PASS. New R01-R06: 6 PASS.
* Existing Daily correction/withdrawal cache guards: 2 separate regression PASS,
  using their unchanged, explicitly approved synthetic fixture effects.
* SQL read n=5 remains 3; cached response n=7 remains 13; complete C08 chat 92->92.
  No added DB/LLM call or speedup claim.

Initial extra tests had over-specific deferral wording and two fixture errors;
retain their logs. Final tests check the existing exact clarification/chat routes,
immutable-model copies and current-source denial without changing original C08.

## Eight-case integration preparation

Only the explicit IDs C01-C08 are prepared, not every row in corpus group C.
`integration` selects the unchanged original eight contracts; it is NOT_RUN here.
INTEGRATION_PLAN.json in the evidence root binds the product/runner/freeze and
contains the statically checked RAM-only command. It is not a Host authorization.
The existing harness creates a fresh output directory, refuses overwrite, runs
one bounded child without retry and forbids sockets/non-RAM DB/paid calls.

Evidence root:
`C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-corrected-report-20261122-1`.
The original report matrix is accumulated 8/8, never a claimed single-run PASS.
General Suggest factual premises remain unresolved. Other correction wording,
cross-Message editing and Daily persistent revisions are outside this feature.
Behavior HOLD / Safe Mode adoption HOLD / Daily PARTIAL·Native HOLD /
Daily HTTP/Web prior PASS / GP24 prior PASS / Frozen7 NOT_RUN / N12 HOLD /
B-7 iPhone HOLD / Release BLOCKED. No real HTTP/browser/Native/iPhone/paid service,
push, merge or deployment.
