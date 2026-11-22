# Behavior Report Recovery: Partial

Base: `662afe9e59cec549ba86a008db95fe682458b8fc` (Safe Mode adoption remains HOLD).
Original frozen report contracts: HO-C01 through HO-C08 from the 50-case corpus.
No full50 or completed Safe Mode suite rerun is required for this change.

## Change

The owned read already recognized C02's study report, but recommendation-topic
filtering discarded it before final acknowledgement. `BehaviorRead` keeps the
existing list interface for recommendation context and carries a separate tuple
of owned performed-report observations. The normal list serialization excludes
that tuple. The same source/ownership/purpose check and one database read are used.
The private tuple supplies the existing fingerprint/target-bound report renderer;
it does not enter the model context or grant Action/activity completion authority.

Conflicting statuses or unparsed source statements withhold the report tuple.
Existing parser separators are reused. A single full-match follow-up question
grammar prevents an unparsed retraction from being accepted merely because the
same clause asks for a recommendation. This adds no completion-expression rule
or vocabulary list. Unrecognized follow-up wording remains deferred. Supported
report grammar is not broadened here; this is not general language verification.

## Actual Result

C02: FAIL -> PASS, attributed study acknowledgement, no Recommendation/Action/
Daily/GoalProgress write. Other seven original contracts remain FAIL. Their input
grammar, partial scope, mixed tense or correction/quantity representation is not
supported by the current parser/renderer. Do not relabel those failures.

An intermediate separation-only version acknowledged a report followed by a
retraction; that failure is retained outside Git. Final focused regressions cover
plans, negation, quotes/code, third parties, partial-to-full overclaim, conflicting
and withdrawn reports, current owner/source rechecks, normal chat/short Suggest,
known false premise, and the legacy adapter list/error boundary.

```text
python -I -B backend/evals/behavior_report_recovery_tests.py --output <audit-root>/<new-run> reports
python -I -B backend/evals/behavior_report_recovery_tests.py --output <audit-root>/<new-run> regression
python -I -B backend/evals/behavior_report_recovery_tests.py --output <audit-root>/<new-run> cost
```

The sibling audit-root `FROZEN_REPORTS.json` contains the exact eight original
records and expectations. Each output directory must be new. Reports intentionally
return nonzero while seven original failures remain; that is not test success.
Only RAM SQLite, memory ASGI and the existing synthetic model/auth fixtures run.
SQL remains read3/replay13 in the same fixtures; no speedup is claimed.

Safe Mode implementation and proposal DTO/client, Daily/Goal/GP24, parser grammar,
Action/Receipt/approval policy, schema/migrations and production are unchanged.
The report recovery verdict is PARTIAL; Behavior overall and Safe Mode product
adoption HOLD, Daily PARTIAL/Native HOLD, prior Daily HTTP/Web and GP24 PASS,
Frozen7 NOT_RUN/N12 HOLD/B-7 iPhone HOLD/Release BLOCKED remain unchanged.
