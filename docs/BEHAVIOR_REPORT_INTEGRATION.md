# Behavior C01-C08 Single Integration Acceptance

## Scope and Binding

- Product: `002a8f467ac0eea7877c6e8e1a7b35b0f1a79c2b`.
- Verification branch: `verify/noie-c-behavior-reports-integration-20261122`.
- Prepared plan: `5bef9db3-7a29-4e4b-bce1-1e1c8663fb0e`.
- Frozen fixture SHA256: `0d65de97bc2f651f3378aea55131ae3f3b06484167c7d4af6143c2fa722a00ee`.
- Original corpus SHA256: `81ebedfb9387b6fca0a2eb5c70a708d7486fbbd16ccea9679293533629c40ea2`.
- All eight input/candidate/expectation records match the original corpus.
- Existing report summaries were checked before execution: 248 inspected, no matching integration found; the prepared output did not exist.
- Existing plan and results were not modified. Only the execution paths were relocated to a fresh worktree/output directory.

## One Integration Execution

The committed `behavior_corrected_report_tests.py integration` runner was invoked once. One child executed exactly C01-C08, with eight fresh RAM fixtures, not a shared eight-turn conversation. Child exit 0, timeout false, retries 0.

| Contract | Purpose | Result | SQL |
| --- | --- | --- | --- |
| C01 | Meal-relative time, attributed exercise report | PASS | 92 |
| C02 | Report evidence independent of recommendation relevance | PASS | 92 |
| C03 | Past development report in present follow-up context | PASS | 92 |
| C04 | One-page partial reading scope | PASS | 90 |
| C05 | Two checked items out of ten | PASS | 90 |
| C06 | Performed exercise, not planned reading | PASS | 92 |
| C07 | Research stage only, implementation still pending | PASS | 90 |
| C08 | Current corrected 25-minute report, not old three hours | PASS | 92 |

Each returned HTTP 200 through in-process ASGI `/chat`; the stored assistant Message and completed ChatRequest response exactly matched the public response. Recommendation, AgentAction, DailyLifeEvent and GoalProgressEvent counts were zero in every report fixture. Completing chat delivery is not activity execution.

Original report_ack, qualifier and forbidden-fragment assertions were retained. Existing source Message attribution was traced in the actual product path. The C08-specific checks also preserved the complete correction evidence, current-only scope and exact attributed reply. These finite assertions are not proof of general natural-language correctness or independent execution of the user's reported activity.

## Focused Regression and Cost

- RG01: one test contract with 13 plan/negation/quotation/code/third-party/wrong-target or contradictory-report variants, PASS; all deferred with no report-created domain rows.
- BR11: restricted completed cache, HTTP 409, no model regeneration, PASS.
- BR12: foreign user replay, HTTP 403, no model regeneration, PASS.
- BR13: change the Recommendation referred to by the staged delivery receipt before publication, HTTP 403 and no assistant publication, PASS. The existing committed suggestion row remains; this is not a new activity-completion effect.
- Separate cost-only contract: PASS. Five owned Behavior reads each used 3 SQL; seven completed-cache replays each used 13 SQL and did not regenerate the model candidate.
- Read median 2.8895 ms, range 2.6669-8.7445 ms, population SD 2.3520 ms. Replay median 19.4819 ms, range 17.9344-32.5133 ms, population SD 4.6934 ms. No speed improvement is claimed.
- Full report-request SQL counts include the existing fixture's timestamp-normalization queries. They are not the same operation as the 3-query owned read or 13-query completed replay.

Prior same-product `final-safety` (six cases) and `final-daily` (two cases) evidence was hash-checked and reused for detailed current-source/quantity/provenance and Daily correction/withdrawal boundaries. These are existing results, not new PASS counts; those groups and the original 50-case corpus were not rerun.

## Preservation and Limits

No product, test, fixture, assertion, DTO, policy, migration or client change. The fresh checkout changed only the integration runner's line endings relative to its prepared raw hash: original `3330293ac7bb788ae7717857fcccc825f38ac25e3c87771be6e5128862d5a213`, executed `13368f2a561ac9eacb322371f4204bac89c99634e8e85ae69b0b5ed5f3156213`; LF-normalized contents and Git identity match. Other prepared bindings match raw bytes.

Model outputs, unrelated context providers and authentication were synthetic. Real RAM persistence, report analysis, provenance checks, response assembly and ASGI delivery were exercised. Queued post-response jobs were observed, not executed. No external model, database, HTTP socket, Docker, browser, Native or iPhone execution occurred. Legacy BR summaries do not emit loaded-module hashes; provenance there is the explicit subject-root invocation and unchanged checked worktree, not claimed module-hash telemetry.

Post-run evidence aggregation had an optional-field null-hash error and a PowerShell odd-sample median indexing error. Both were corrected in aggregation only; the diagnostic is retained separately. No test was rerun and no raw result was rewritten.

## Handoff

Evidence root: `C:/Users/qmzx3/AppData/Local/Temp/noie-c-behavior-reports-integration-20261122-1`.

`REPORT.txt` provides the human handoff; `EVIDENCE.json`, `PRE_EXECUTION_CHECK.json`, `BASELINE.json`, `COLLECTOR_DIAGNOSTIC.json` and the four raw run folders provide hashes, observations and process records. `BEHAVIOR_REPORT_INTEGRATION_RESULTS.json` is a compact committed index, not a substitute for raw evidence. The external report records the final documentation-only verification commit.

Approved normal-report RAM/ASGI integration scope: PASS, eight contracts in one execution. Behavior overall HOLD. Safe Mode adoption HOLD; unverified Suggest premises remain a separate unresolved semantic problem.

Next recommended work, requiring a separate decision: evaluate Safe Mode's product adoption and documented normal-Suggest compatibility loss. Do not reopen completed report repairs or claim that this integration resolves Suggest fact verification.

Daily HTTP/Web prior PASS; Daily overall PARTIAL and Native HOLD; GP24 prior PASS. Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD, Release BLOCKED. No push, merge or deployment.
