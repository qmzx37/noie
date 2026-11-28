# D-2 Object Context and Model Candidate Handoff

Follow-up: [bounded local acceptance and Object-owned clarification](D2_OBJECT_LOCAL_ACCEPTANCE.md). Original LP01 free-question FAIL and the results below remain unchanged.

Date: 2026-11-27, Asia/Seoul.

Product: `d3c2504e4de3ee75a2b9c20326ab9f3ed3447644`.
Parent handoff: `eee7aa9b04cf314ec4b5ec1475b66228c3b62819`.
Branch: `dev/noie-d2-object-deepening-20261127`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d2-object-deepening-20261127`.

## Decision

The bounded general-chat Object provider, source-checked model report adapter and affected restoration paths are implemented and verified. Overall D-2 remains PARTIAL. The previously disconnected generic provider/adapter boundary is no longer wholly unimplemented.

An additional free-form Lv4 Object clarification experiment, LP01, is **FAIL/HOLD**: Object evidence reaches the real pipeline and synthetic Responses adapter, but the existing public Suggest projection rejects its arbitrary question. The Guard is intentionally unchanged. LP02 proves the same delivery with an already allowed neutral question; this is delivery/contract PASS, **not personalized recommendation success**. Ordinary chat reason use is separately demonstrated by OCTX04 and actual Web; existing concrete Object replacement advice remains covered by T06/T14. No broad free-form Object Suggest acceptance or real-model intelligence is claimed.

The verified bounded provider/adapter unit can be accepted locally. Overall Object closure should not be inferred from it; if free-form Lv4 Object questions are required, a separately approved server-owned expression contract is needed. This is a product-expression decision, not a reason to relax the common Guard or start D-3.

## Product Boundaries

- `agent/lv4/object_context.py`: one explicitly named, authenticated owner's active `kind=thing` Identity; bounded alias lookup, requested facets, current state and at most three self/direct historical facts. Summary is at most 500 characters; whole facts are omitted rather than truncated into different propositions. Model input contains no internal IDs or approval snapshots.
- Current ownership/use/condition are separate from purchase wishes, purchase events, repair, disposal and historical evaluations. Earlier breakage is not asserted as current after a working report. A purchase/use report is not legal ownership verification. Exact quotes, reported time, subjective reasons and purposes retain their source interpretation.
- Existing `ThingReport`/`ThingReportRevision` projection validates root and revision chains, original Message hashes, source permission, Receipt/Action and Identity ownership. Withdrawn, changed-source and denied memories are not delivered. The new module does not copy them into legacy Memory rows.
- `ContextProviders`, bridge/context schemas and the existing collaboration pipeline now carry an Object slot independently of Place/State/Schedule/Memory. `prepare_evidence` assigns opaque `object_0`; exact source links are re-read before/after the adapter, and the existing sealed Recommendation recovery binding can revalidate that source.
- General `/chat` passes the selected typed projection to its existing reply generator. Completion captures a private grounding receipt in the original request Message metadata, atomically with the final response. This is response provenance, not a new semantic store or metadata substitute for `ThingReport`.
- Completed replay and source-display restore revalidate this grounding. A changed report/revision, withdrawn memory, denied source or changed Message invalidates the prior response without rewriting the original seal, deleting a Recommendation, or changing stored mobile messages.

## Model Candidate Contract

`thing_candidate_adapter.ObjectCandidate` adds nullable `object_candidate` to the existing **general** Orchestrator output. Dedicated Recommendation and Relationship output schemas retain their old fields and cannot propose Object mutations.

The candidate has operation, exact target span and typed report facts only. There is no model-issued Identity ID, revision, report ID, permission, approval, free public wording or external product specification. The server resolves a unique current alias or verifies the existing explicit selection, derives current arguments and checks the full payload against the bounded source parser. Questions/hypotheticals, invented ownership, wrong target and contradictory facts cannot authorize a write.

For an existing named Thing with a supported report, the source-only Orchestrator is called before opening the dialogue transaction. This adds **up to one model call** to that previously deterministic report path when a model is configured. No Object memory is supplied to that routing call. An unavailable model retains the existing deterministic source-verified route; malformed structured output fails closed instead of silently becoming offline fallback. General chat reuses its existing routing call; there is no new Agent or extra general-chat model call.

Normal Record still uses the existing Gateway/Executor without new approval. A correct candidate needs the server's already selected report, current digest/revision, explicit correction intent and subsequent Execute approval. Withdrawal remains available through the existing exact pending-report dialogue; schema support does not grant an omitted target or approval. Link correction's prepare/apply two approvals are unchanged.

Synthetic JSON was replayed through the actual Orchestrator schema/parser, then through `/chat`, Gateway, Action, Executor and storage. This is **not actual-model natural-language understanding**.

## Late History Defect

Actual mobile `toChatHistory` sends old ordinary chat as role/content without canonical Message IDs. Those strings can include a corrected Object report and an old assistant answer even when the new provider is correct. HS01 reproduced this bypass: final answer used a fallback after the synthetic generator detected the stale history, rather than satisfying the corrected-reason Assertion.

For a named Object-memory question only, model history is now omitted rather than guessing which unbound sentence belongs to which report. The current request and validated Object projection are used. Ambiguous homonyms and unsupported demonstrative object references ask for an explicit existing chat selection without a model choosing the target. Unrelated chat retains its history; original stored history is untouched. This deliberately loses unbound conversational details in that narrow Object-memory turn. General pronoun or arbitrary multi-object discourse resolution is not implemented.

## Evidence and Results

Permanent evidence: [D2_OBJECT_CONTEXT_20261127.json](evidence/D2_OBJECT_CONTEXT_20261127.json).
Raw package: `C:\Users\qmzx3\AppData\Local\Temp\noie-d2-object-context-20261127-1`.
Actual Web package: `C:\Users\qmzx3\AppData\Local\Temp\noie-d2-object-context-web-20261127-1`.

| Scope | Actual Result |
|---|---|
| OCTX01, baseline eee7aa9 with same case input/Assertion | FAIL: no Object evidence reached ordinary generation |
| OCTX01-OCTX08, final focused run | 8 PASS: ownership/wish, chronology, homonyms, final reason use, correction/withdraw/restore, relevance, isolation/permission, bridge coexistence |
| OCTX09, separate supplemental run | PASS: real Place Record API/Executor plus real Place/Object providers and exact Evidence sources; read writes 0 |
| MA01-MA04 | 4 PASS: accepted typed report/replay, real Orchestrator parser with synthetic JSON, correction candidate awaiting approval, forged Identity field rejected without report/Action |
| SA01 | PASS: original source changes during generation; no invalid assistant saved; 403 |
| HS01, before/after same stale-history input/Assertion | FAIL -> PASS; affected subset 12 PASS after fix |
| CP01 and EV01 | PASS: read cost/bounded input and existing sealed-source snapshot revalidation |
| LP01 | FAIL retained: arbitrary Object-based free clarification rejected by existing public expression policy |
| LP02 | PASS: actual Lv4/Responses adapter delivery and allowed neutral response only |
| T06/T14/T19/R02, direct impact | PASS in final 20-case execution; R02 contains four existing Daily/GP24 checks, not four additional new product capabilities |
| X01/X17, separate correct runner | 2 PASS: existing cross-Identity/source-permission boundaries |
| OCTXWEB01/OCTXWEB02, final history-safe source | 2 PASS in actual Chrome Expo Web |

The final 20-case RAM execution includes 16 new IDs plus four direct impact IDs. OCTX09 and HS01 are separately verified. Reruns and overlapping provider checks are not added to a global capability PASS total.

Early test-only import/model-constructor mistakes, requesting X cases from the wrong runner, the intermediate ambiguity DTO validation failure, initial Web preparation/private-callback failures, original OCTX01/HS01 failures and LP01 are all retained in the indexed evidence. No original failure or old acceptance Assertion was overwritten. The collector's initial BOM/encoding/write-permission errors are evidence-packaging failures, not product test results.

## Actual Web

Chrome 158.0.8127.38, headless, fresh isolated profile, synthetic auth, loopback-only broker and actual RAM/ASGI product backend. External browser traffic was rejected. No actual model, service account or production endpoint was used.

The mobile product source was unchanged. Ninety-five comparable tracked mobile files matched the prior verified build copy, including App.tsx; the existing offline Expo build was reused. Final screenshots were visually inspected.

- OCTXWEB01: report -> ordinary question -> source-specific reason in the final body -> same-profile reload. Additional Object/Action/Recommendation/Daily/Goal writes 0 for the question, automatic `/chat` 0, storage/fingerprint unchanged on reload.
- OCTXWEB02: report selection -> correction preview -> natural approval (revision 0 before, 1 after) -> ordinary question with the new reason -> reload. Corrected answer remains; old derived answer is absent. Original session JSON remains unchanged, automatic `/chat` 0, Recommendation/Goal 0 and Daily only the explicit Identity fixture seed.
- No new Place/Object buttons, cards, menus, popups or screens. Existing unrelated UI is unchanged. Native app restart and first-frame native observations are NOT_RUN.
- Browser, broker/static/proxy threads and RAM worker were stopped after each run.

## Cost and Source Checks

Same CP01 fixture, 1/5/10 reports: initial provider **76/76/76 SQL**; request-local Identity-proof output reuse **42/42/42 SQL**, equal bounded projection (332/550/550 UTF-8 bytes for the Object DTO). All read statements were SELECT. The prior underlying report-read fixture remains **41/41/41** in T11. The new provider adds one alias selection query to that fixture, not zero-cost context.

No cross-request cache, removed source check, skipped execution revision or stale approval reuse was introduced. General completion/replay performs fresh proof reads; full chat cost is higher than a single provider read. These tiny, single-Identity fixtures do not prove arbitrary history or multi-Identity scaling, end-to-end speed gains or production latency improvements.

Compact UTF-8 JSON schema bytes: general Orchestrator 12,160 -> 15,156 (+2,996); dedicated Recommendation 1,375 -> 1,375 and Relationship 1,775 -> 1,775. The source-only report model call's prompt and selected Object DTO also increase input size; no real tokenizer/context-limit measurement was performed. Existing model budgets remain enforced. Cross-Link SQL 4,571 and Place recommendation SQL 2,339 remain unresolved D-3 common costs; D-3 work was not started.

Nineteen backend/product-test files: AST/import through actual tests, staged diff check and validated raw/Git blob match PASS. No mobile product/model/Migration change this phase; TypeScript was not rerun because mobile source did not change. Migration 0035 evidence is reused, not relabelled as PostgreSQL execution.

## Acceptance and Remaining Scope

| Existing bounded area | Status |
|---|---|
| Identity/alias and cross-Link correction | Previous evidence retained; X01/X17 direct impact PASS |
| Independent facets, state/history, content revision/withdrawal | Previous typed-report evidence retained; affected tests PASS |
| Concrete server-owned replacement advice and Recovery | Previous evidence retained; T06/T14/T19 PASS |
| Ordinary named-Object memory use and current reason in final chat | Implemented; OCTX/RAM and actual Web PASS with synthetic generation |
| General Lv4 provider and model candidate adapter | Connected and source-verified in bounded scope |
| Broad model-dependent semantic reasoning/free Object clarification | Not accepted; LP01 FAIL/HOLD and actual model NOT_RUN |

There is no identified failing persistence/ownership/revision/approval contract left in this bounded implementation. The next product decision is whether to add a separately validated server-owned Object clarification profile; this must not be treated as permission to publish arbitrary model text. Broader grammar, implicit actors/targets, multi-object stories and automatic creation of a new Identity remain outside the verified scope.

Actual model, actual PostgreSQL Migration/independent concurrency and iPhone remain final integration. Old Object history without original hashes remains compatibility HOLD. C local closure, D-1 local closure/overall Place PARTIAL and C/D-1 actual-model/string-failure distinctions remain unchanged. PostgreSQL concurrency HOLD / Safe Mode overall adoption HOLD / Behavior HOLD / Release BLOCKED. No operating DB/Migration, downloads, paid API, D-3 development, push, merge or deployment.
