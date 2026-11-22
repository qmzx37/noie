# Behavior 13: Premise Boundary Hold

Product base: `a1532238c5860aa4443fc34ccb1e2ce689d57ad1`.
No product change is included. ProposalView and the completed projection suites
are not rebuilt or rerun. This commit preserves a focused failing diagnostic,
not a fix or a new independent acceptance PASS.

## Observed Product Boundary

`_future_suggest_operation` accepts the backup-success premise because its future
ending passes the existing body checks. `_behavior_suggest_operation` accepts it,
while the existing execution-claim and outcome-guarantee checks do not classify
it as a claim. The same four results occur for valid novel-target suggestions.
`project_lv4_decision` publishes the body; `validate_suggest_reply` reuses the same
admission during current Receipt validation, replay, and Recovery. A receipt for
Recommendation storage proves that storage, not successful backup restoration.

The exact negative statement without a recommendation request did not enter
Suggest in the synthetic fixture. With the original recommendation request, the
premise leaks to reply and Recommendation, completed replay, and explicit failed
publication Recovery. Do not count the non-entering route as a content fix.

## Frozen Focused Contracts

`behavior_premise_boundary_tests.py` reads a sibling `PRE_EXECUTION_FREEZE.json`
before running real RAM/ASGI product paths. The external freeze preserves seven
inputs and expectations before execution. B13-P01 is the literal-input routing
control; P02/P03/P04 require no false premise at publication/replay/Recovery.
B13-C01/C02/C03 preserve the three previously supported novel-target suggestions.
The observed result is four PASS and three FAIL, with no product patch afterward.

```text
python -I -B backend/evals/behavior_premise_boundary_tests.py --output <audit-root>/<new-run>
```

Place the frozen input at `<audit-root>/PRE_EXECUTION_FREEZE.json` from the
separate evidence package. The output directory must not already exist. The
nonzero result is intentional evidence of unresolved defects, not xfail success.
The model/auth/background transport fixture is synthetic; no HTTP socket,
external model, browser, Docker, or PostgreSQL is used. Failed Recovery uses an
aware RAM test clock and the existing policy, not a weakened guard.

## Why No Product Patch

No eligible fix was established that both rejects the premise and preserves the
existing normal novel-target range without adding a parser/word list or adopting
the rejected designs. This is not a proof that no future algorithm can exist.
Repeating source/Receipt checks does not supply the missing semantic distinction.

One concrete policy decision is required before a restrictive stopgap could be
implemented: whether to suspend automatic publication/storage for the general
free-text future-Suggest branch while retaining only existing server-supported
operations. This would also withhold the three normal novel-target controls,
violating today's no-regression requirement, so it is NOT implemented or approved
by this document. Rejecting that restriction means the current content HOLD
remains until a separately approved supported-expression/evidence contract can
meet both requirements. A proposal badge or user selection is not a substitute
for factual evidence. Do not silently treat additional model classification as
proof, or repeat the rejected broad experiments as the next automatic action.

Existing SQL3/13 and DTO sizes are prior evidence, not new before/after metrics.
The focused replay separately observed 13 SQL statements once; no performance
improvement is claimed. Full logs and product hashes belong to the external
REPORT.txt/EVIDENCE.json. Behavior HOLD, all prior Daily/GP24 scopes and Release
BLOCKED remain unchanged. No execution authorization is issued.
