# A2 Memory Local Development, 2026-11-29

## Basis And Decision

- Baseline: `788bfd6ae72b0800afc8658245a34e9e43894ce6`.
- Branch: `dev/noie-a2-memory-20261129`.
- Worktree: `C:\Users\qmzx3\noie-worktrees\a2-memory-20261129`.
- RM04 fix: `d05f322bcb30f0c2bc4c35b1fbca33287b1fe44c`.
- Source-bound recall: `121041ae42c010ef017d56571a19ffb236a7a41c`.
- Correction Recovery tests: `b842820c0ede6d0ad088d93107d25ef9a8fbc109` (no additional product changes).
- Result: bounded improvements verified; **Memory overall PARTIAL**, not local completion of all requested intelligence.
- D3 original worktree remains clean at the baseline. No full old branch merge, production connection, model audit, migration, push or deployment.
- Existing LV3 retrieval, LV4 source/review, Memory privacy/use-policy and Place/Object source contracts remain authoritative. No new Agent, schema, API or UI.

## RM04

The original `/chat` plus explicit Memory correction assertion was reproduced unchanged: `ModuleNotFoundError: agent.preference_confirmation_service`.
Historical `bb5aab2` provided a real denial predicate for `confirm_current_turn_preference` actions. Later snapshots retained its caller but omitted the service. Its separate old confirmation UI and DTOs are not current dependencies.
`memory_ownership.original_turn_preference_held` preserves that exact owner/message/action query for every action status. `require_automatic_memory_scope` now calls it while retaining both pending-correction source holds.
No fake service, no-op or exception bypass was added. Original RM04 is FAIL -> PASS; its test file has the same Git blob as baseline.

## Retrieval Boundary

`memory_source_context.read_associations` reads only the authenticated processing request and existing, same-purpose, current Object/Place projections. Memory content, the full literal source and actual Evidence Message ID must all agree. Ambiguous targets are excluded; name equality never creates a relation.
The relation is a transient recall hint, not ownership, external fact, Identity merge, current state or independent evidence. Arbitrary paraphrases and fragments of compound reports are deliberately not assigned to a target without a source-span contract.
The bounded database window may prioritize these memories. Final model relevance selection remains separate. Candidate limit 25, threshold .55, Top-K 4 and existing scan/input budgets are unchanged. Hint payload receives final privacy/byte-budget checks. Private relation fingerprints are not API fields and are re-read before and after selection.
The existing `NOIE_MEMORY_CORE_ENABLED` flag and its default are unchanged. These recall changes apply only in that enabled core path. This is not approval to enable it in production.
The existing narrow current-goal/available-time-only predicate may skip Memory retrieval in that path. This is not a generic casual-chat classifier.

## Executed Evidence

Raw root: `C:\Users\qmzx3\AppData\Local\Temp\noie-a2-memory-deepening-20261129-1`.
Permanent compact evidence: [A2_MEMORY_20261129.json](evidence/A2_MEMORY_20261129.json), including raw artifact hashes, errors, response excerpts and source Git blobs.

| Execution | Result | Scope |
| --- | --- | --- |
| before-rm04 / after-rm04 | 1 FAIL -> 1 PASS | Original input/assertions unchanged |
| baseline-recall | A01/A25/A100/A04 FAIL | A01 report was already offered; A25/A100 omitted it. New hint-aware synthetic selector is not a real-model benchmark |
| final-source-regression | 18 PASS | Real retrieval and `/chat`; scope holds, source mismatch, ambiguity, privacy, correction, permissions and race denial |
| place-source / place-source-fixed | MP01 FAIL -> PASS | New helper used `message_ids` instead of existing `PlaceOrigin.source_ids`; fixed only in Memory helper |
| safe-wrapper-check | 2 PASS | Overlaps earlier cases; exception handling and narrow skip, not two new unique contracts |
| complete-path-diagnostic | A18 FAIL / A19 PASS | Alias-only vs canonical-name full retrieval/Lv4/Recommendation pipeline; not interchangeable |
| correction-recovery | A20/A21 2 PASS | Actual API rollback before commit and same successor recovered after committed-response exception; no duplicate/domain write |
| web-memory-03 | MWEB01-03 3 PASS | Actual Chrome 158.0.8127.38, synthetic auth/models, disposable RAM ASGI |

These are separate executions, not a single integrated PASS or a sum of unique independent successes. Synthetic selection and structured output are **not real-model intelligence PASS**.

The Web test reused an 81-file hash-matched mobile build. Correction through the actual existing API hid the old response on reload; the new response was preserved. Recommendation-use restriction hid the new response. Raw local sessions were unchanged; reload generated zero automatic `/chat` requests; domain writes on readback were zero. Browser/controller did not implement a new natural-language correction UI. Screenshot/DOM inspection is not a first-paint transient-exposure proof.
The first browser launch was blocked by missing installed Playwright initializers; an isolated copy of existing cached bytecode restored the runner without download or original-runtime changes. The intermediate MWEB02 assertion incorrectly forbade even an independent draft alternative; that log remains preserved. Original RM04 checks first-choice order, not deletion of all draft options.

## Representative Meaning Matrix

| Boundary | Evidence And Limit |
| --- | --- |
| M01 experience affects judgment | Existing RM01/RM02 contrast reused; A19 confirms current real retrieval -> selection -> four-stage pipeline -> stored recommendation -> sealed replay |
| M02 unrelated memories | A14/A16; same-source recall never forces selection; RM03 reused, not rerun |
| M03 current intent over preference | Existing RM05 reused; A04 narrow current-only query skips retrieval/selector |
| M04 experience and reason | A19 final reply includes original reported heat discomfort; Object and Memory share a source and are not independent proofs |
| M05 same-name targets | A02/A09; ambiguity and identical text with another Message do not create relation. A18 consumer limitation remains |
| M06 declared past Goal | Existing LG01/LG05/LG08 source/revision results reused; lifecycle remains unknown, not inferred complete/abandoned |
| M07 correction | Original RM04, A07, MWEB01/02; old preference loses priority and old cached response is restricted |
| M08 withdrawal | A08/MWEB03 verify purpose-use restriction, not content withdrawal. Independent generalized content-withdrawal flow NOT_RUN; existing bounded interpretation-retraction code unchanged |
| M09 conflicting reports | A13 excludes contradictory parsed preference axes rather than choosing the newest as truth; not universal conflict detection |
| M10 specialist relations | MP01, Object source recall and existing source-bound Relationship evidence; no new domain identity relation |
| M11 unnecessary retrieval | PARTIAL: A04 skips bounded current-only retrieval. A14 unrelated casual chat still calls the existing selector once and selects none |
| M12 isolation/use authority | A11/A12 and A10 source race; restricted/foreign evidence excluded; changed source produces existing 403 fail-closed |

Reused evidence: D3 `bound-memory-final`, `long-term-regression`, `final-source-checks` under `noie-d3-composite-judgment-20261128-1`. Their earlier failures remain intact and are not relabelled new PASS.

## Cost And Residual Work

Same fixed Object fixture, 1/26/101 Memory rows: baseline 212/212/212 SQL, changed 389/389/389 SQL. Selector calls stay 1/1/1. Selection JSON payload bytes change from 315/5405/5413 to 424/5503/5509. Full system prompt, schema, reply generation and later pipeline input are separate costs, not included in those byte counts.
Added expert source validation is repeated at the initial, pre-model and post-model boundaries. This is a correctness cost, not a measured speed improvement. No per-Memory database loop was added; this fixture's query count is flat, while rows/bytes still grow up to existing budgets. No claim about production latency or all database growth curves. Mandatory fresh checks were not removed and no cross-request cache was added.

Remaining work, without inventing new exit criteria:

1. A18: valid alias `노트북` retrieves Memory, but Recommendation's existing canonical-label filter (`prepare_evidence`, then joint render) omits `object_0` when primary label is `업무기기`. The synthetic joint candidate then references an unavailable target and is safely rejected. A19 canonical-name success does not repair or replace A18. Carry to the approved subsequent Recommendation stage, not D3 reassessment work now.
2. Existing generalized Memory content-withdrawal/restore coverage is not established by purpose restriction. The bounded interpretation-retraction contract remains; do not invent a new withdrawal API or silently delete domain records.
3. Actual selector semantic generalization, free paraphrase/subject-span relations and broader casual intent gating are not proven. New persistent relationship/span design requires separate approval if existing contracts are insufficient; do not use metadata as an authority shortcut.

Correction removed the old draft-preference rule; this does not prove that every meaning in the replacement preference now drives a new recommendation. General evidence selection/interpretation intelligence still needs its subsequent approved stage and final real-model validation.

## Preserved Status

C local closure and D1/D2 checkpoints remain. Object legacy compatibility HOLD, PostgreSQL concurrency HOLD, Safe Mode adoption HOLD, Behavior HOLD, Release BLOCKED. Real model, actual PostgreSQL Migration and iPhone remain in final integration. Prior E02/PN01/string failures and semantic PASS distinctions are not changed.
Next stages remain A2 Recommendation, Critic, Arbitrator, D3 resumption, D common work, H12 common transition work, final A-D integration and iPhone; none was started here.

## Subsequent Increment

The approved second increment resolves A18 and the recorded-source generalization gaps within its tested scope. See [A2_MEMORY_SELECTION.md](A2_MEMORY_SELECTION.md). The original results and limitations above are historical records and have not been relabelled.
