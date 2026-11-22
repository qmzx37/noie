# C06: performed report versus future plan

Base: `cdddfd53f63cf2d1d2486c995563b766a231d887` (includes C01-C05 recovery,
Proposal View and local Safe Mode). Safe Mode adoption remains HOLD. No merge of
rejected experiments or other branches is performed.

## Minimal change

* Reuse `BehaviorSpecialist` whole-sentence/whole-clause parsing and its existing
  status forms. Add the grammatical connective `했고` only with a following valid
  clause, plus action/time topic particles. Do not add completion synonyms.
* Keep evidence verbatim: `운동은 했고` is `performed`, while
  `내일은 독서할 예정이야` is `intended`. Normalize time particles only for the
  existing future/past contradiction guard, including counted reports.
* The unchanged adapter consumes all recognized spans but passes only performed
  observations into the existing private owned-report binding. Unknown context,
  conflicting same-target statuses, quotes and other-owner sources still defer.
* In `_owned_report_reply`, unwrap only the existing quotative report ending for
  normal (not counted) candidates. The resulting statement still goes through
  full analysis, current performed-target matching and the decision fingerprint.
  Source parsing never uses this model-candidate normalization.

No DB/DTO/schema/Action policy change, extra query, model call or domain write.
No automatic execution, activity completion, unreported remainder or progress is
created from the user's report or the future plan.

## Focused verification

`backend/evals/behavior_mixed_report_tests.py` uses the existing real RAM/ASGI
harness. The parent output contains `FROZEN_REPORTS.json`: original C06, selected
impact C01 (normal temporal path) and C04 (counted path). Groups: `original`,
`impact`, `safety`. Original expectations are unchanged.

* C06: before FAIL -> after PASS; no reading-completion claim in the final reply.
* C01/C04: 2 focused impact PASS, not new original contracts.
* M01-M06: 6 new tests PASS, including counted/mixed sources, plan-only sources,
  negation/quotes/third parties, wrong targets/counts, source/owner/purpose changes,
  duplicate/replayed requests and ordinary chat.
* Reuse only the existing cost fixture: read n=5 remains 3 SQL; cached delivery
  n=7 remains 13 SQL. No speedup claim or re-opened Receipt cost investigation.

Evidence root:
`C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-mixed-report-20261122-1`.
Preserve before/after results separately; do not sum repeated safety runs.

## Remaining limits

C07/C08 are unresolved and NOT_RUN here. Full held-out50 and old PASS suites are
not rerun. Unsupported mixed wording, same-target performed/future conflicts and
ambiguous contexts conservatively defer. This is not general factual validation.
No real HTTP socket server/browser/PostgreSQL/Docker/iPhone/paid service run.
Behavior HOLD / Safe Mode adoption HOLD; Daily HTTP/Web prior PASS;
Daily PARTIAL / Native HOLD; GP24 prior PASS; Frozen7 NOT_RUN; N12 HOLD;
B-7 iPhone HOLD; Release BLOCKED. No push, merge or deployment.
