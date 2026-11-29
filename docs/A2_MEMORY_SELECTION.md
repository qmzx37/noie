# A2 Memory Second Increment, 2026-11-29

## Basis And Local Decision

- Worktree: `C:\Users\qmzx3\noie-worktrees\a2-memory-20261129`, branch `dev/noie-a2-memory-20261129`.
- Started clean at `b5f022b8d5f07d04c29e38cc169bf5e6089d4494`. Previous evidence and original A18/A19 test blob are preserved.
- Alias/Identity fix: `042e4046231b2b41efeaaadbfc8d3943ad67f9bf`.
- Memory dependency/selection fix: `77517ec18af1052a1fc2c73999320b44099affce`.
- Tests: `600783e35adbdf2d1db2bf2906d1ad191202334f`, frozen-question contrast `48ae38765a7236114bca5b642c3e31bfe2171a0f`.
- The verified bounded Memory scope is suitable for local acceptance and handoff to the separately authorized Recommendation stage. **Memory overall remains PARTIAL**. This does not approve that next stage, production enablement, Safe Mode adoption or release.

## Actual Product Changes

1. `agent/lv4/object_context.py`, `recommendation_specialist.py`, `joint_judgment.py`, `lv4_production_service.py`: distinguish canonical display names from the server's unique, owner-validated Identity selection. A short pipeline-local scope preserves the private source through DTO revalidation without adding model-authorized fields. The stored expression contains the exact question/Identity reference; replay checks it against the freshly read SourceBinding. Name-only legacy validation remains, but aliases do not bypass identity/source validation. No Agent, action permission, public request DTO, UI or database schema was added.
2. `memory_dependency_current.py`: batch-check existing Evidence and declared non-SUPERSEDES dependency edges. An explicit correction invalidates overlapping or unprovable generalized interpretations across Memory kinds. Complete disjoint literal clauses remain eligible. A valid explicitly approved replacement is not rejected merely for sharing its predecessor's source. Hash/owner/budget/cycle checks remain; SUPERSEDES is not interpreted as derivation from the incorrect proposition. No inference/backfill of semantic edges.
3. `memory_retriever.py`, `memory_temporal.py`, `memory_use_policy_service.py`, `agent/chat_recommendation_binding.py`: share current dependency checks across candidate reads, selected context, usage grants, temporal readback and sealed response replay. The old whole-message/same-kind invalidation was insufficient for summaries and excessive for independent clauses. Existing audit GET/list data remains preserved; `time-context` and automatic-use eligibility are not the same as row status `active`.
4. `memory_use_policy_service._inherited_source_anchors`: a restriction on a derived summary must not expand upstream into unrelated source clauses. Only verified existing owner-bound edges, content/provenance hashes, policy contributions and exact anchors can establish a narrower scope; uncertainty still holds the source. A summary can remain restricted while independent original facts remain usable.
5. Preference conflict checks now use a complete verified source clause for literal Memories, not every unrelated proposition in the same Message. Unknown summary scope remains conservative. No new phrase list or target-specific exception was added.

## Evidence And Results

Raw root: `C:\Users\qmzx3\AppData\Local\Temp\noie-a2-memory-selective-20261129-1`.
Permanent compact record: [A2_MEMORY_SELECTION_20261129.json](evidence/A2_MEMORY_SELECTION_20261129.json). It retains original failures, intermediate failures, execution scopes, SQL groups and source blob checks.

| Contract | Observed Result |
| --- | --- |
| A18 | Original FAIL -> PASS with unchanged input/assertions; retrieval -> final expression -> Recommendation -> exact replay |
| A19 | Direct canonical-name regression PASS, separate from original A18 history |
| AL01-03 | Primary name change, absent private proof, approved cross-Identity report rebind PASS; stale response 409 and no effective replay mutation |
| G01 | Cross-kind generalized Memory survived correction before fix: FAIL -> PASS; independent clause retained, temporal eligibility false for invalid summary |
| G02 | Inherited restriction blocked an independent clause before fix: FAIL -> PASS; summary blocked, independent Memory usable |
| G03-04 | Other-source independent fact and normal preference evolution PASS; old reports remain active audit history, not erased as errors |
| G05-06 | Corrupt dependency fails closed; summary-only cache blocked even when corrected parent was outside the candidate window |
| G07-09 | Same-source explicit replacement, partial source restriction, release after semantic correction PASS; release cannot revive an incorrect summary |
| G10 | Unrelated clause removed by another preference conflict: FAIL -> PASS with the same assertion |
| DA-DE | 5 PASS in one execution, controlled injected Memory and same supplied alternatives; actual source/review/storage pipeline |
| CF01 | Same restored RAM snapshot and identical current question across four states: PASS. Related Memory also covers the current-conflict E condition, not an extra independent run |
| Direct impact | Original alias/source/privacy/correction recovery checks 11 PASS; original three purpose-use tests 3 PASS; final alias/conflict 3 PASS overlaps prior cases |
| Web | M2WEB01-03 3 PASS, actual Chrome 158.0.8127.38 with RAM ASGI and synthetic auth/models |

These executions overlap and are **not a unique-success sum or one full Memory integration run**. Existing RM04, previous 18/1/2/3 results and C/D evidence are reused, not counted again as new PASS.

DA-D use the original neutral question: no Memory -> greeting first; exact related draft preference -> draft first; unrelated same-topic Memory -> greeting; explicitly corrected preference -> old draft priority removed. DE separately adds explicit current contact intent and keeps greeting. This does not prove every meaning in the replacement preference is understood.
CF01 freezes that explicit current-contact question and the original database snapshot. None / related draft preference / unrelated preference / corrected preference all keep greeting. Related Memory does not override current intent. This is appropriate sameness, not a new claim of four personalized outcomes. The first CF01 synthetic envelope incorrectly used null rationale without joint evidence; that fixture failure remains recorded and was fixed to the existing nullable contract.
Actual model comprehension/selection is **NOT_RUN**. Injected selected Memory, synthetic selector JSON and synthetic structured Recommendation output are explicitly distinguished. A18 exercises actual retrieval, while the counterfactual preference tests isolate the reviewed product's response to context changes.

## Actual Web Observations

- M2WEB01: entered the alias request in the real app; original heat-discomfort quote and conditional purchase/replacement expression displayed. Reload kept the valid response, raw sessions JSON and request count.
- M2WEB02: existing API approval changed the primary name. Reload hid the old response; a new user request returned the correct new display name without moving the experience. This approval was controller-driven, not a new natural-language management UI test.
- M2WEB03: a generic response had used a multi-source summary. Actual Memory correction then caused restore to hide that response; original local JSON and database rows remained. No automatic `/chat`, duplicate Recommendation, Daily or Goal Progress creation on reload.
- Source-matched mobile build: all 81 previous runtime files match. No mobile product changes, buttons, cards, menus or popups added. Screenshots/DOM and database fingerprints were checked. This is Expo Web reload, not iPhone restart or first-paint transient-exposure certification.
- [Alias response](evidence/a2-memory-selection-web/M2WEB01-alias-reply.png), [new primary name](evidence/a2-memory-selection-web/M2WEB02-renamed-reply.png), [invalid summary response hidden](evidence/a2-memory-selection-web/M2WEB03-invalid-summary-hidden.png).

## Cost And Rejected Optimization

Same recall Fixture with 1/26/101 Memory rows: previous 389/389/389 SQL; intermediate new validation 409/409/409; final **396/396/396**. The net cost is +7, not an overall performance improvement. The earlier pre-source-recall baseline was 212, not a latency target proven here.
The final fixed trace groups are: source association/Identity read 162 (three fresh stages), candidate fetch 27, usage grant validation 8, source grant validation 18, assistant insert 1, remaining common path 180. See raw statement traces for attribution; these are stack labels, not isolated provider latency measurements.
Existing clean-read memoization gave **409 vs 409** on the exact restored snapshot. MC02 remains FAIL/REJECT outside product code; no such optimization was adopted. The changed-source/dependency fast path was safely combined into one bounded SQL query and the superseded same-kind query removed. That reduced the intermediate cost by 13 without eliminating pre/post-model checks.
Candidate cap 25, threshold .55, Top-K 4, scan/input budgets and Memory Core flag/default remain unchanged. Recall selector calls stay one; JSON payload 424/5503/5509 bytes in the same Fixture. A19 full creation is 1244 -> 1276 SQL, replay 142 -> 144, and replay's one idempotent DML statement has no effective DB mutation. No production speedup claim. Large/10K evaluation and real-model token counts were not rerun/measured.
Object 4571 and Place 2339 SQL remain separate unresolved D/common execution work.

## Remaining Boundaries And Handoff

- The existing contracts support explicit Memory correction and purpose-use restriction. They do not constitute a universal natural-language content-withdrawal or deletion API. Audit rows and original Message/Evidence are intentionally preserved.
- Shared source IDs and existing declared dependency edges can be validated. A purely semantic summary-of-summary relation with no recorded evidence/parent reference cannot be reconstructed safely. Minimum future design: verify parent Memory IDs/content versions/purpose at an existing writer and record existing `MemoryUseDependency` edges plus source references for new data only. No new table or speculative backfill is justified here.
- Exact complete-clause independence is supported; arbitrary paraphrase attribution, omitted targets, unknown event times and all free-language intelligence are not certified. Real-model validation remains in final integration.
- No reproduced mandatory defect remains in the verified bounded paths. Recommendation handoff is possible under those boundaries; general Recommendation/Critic/Arbitrator intelligence development still requires its own stage.
- The fixed roadmap remains Memory -> Recommendation -> Critic -> Arbitrator -> D3 resumption -> D common -> H12 online/offline common development -> final A-D integration -> iPhone -> operational transition. No next stage started here.
- Object legacy compatibility HOLD / PostgreSQL concurrency HOLD / Safe Mode adoption HOLD / Behavior HOLD / Release BLOCKED. Real model, actual PostgreSQL Migration and iPhone remain NOT_RUN/final integration. No operating credentials, production DB, migration, push, merge or deployment.
