# D-2 Object Deepening Checkpoint

Later approved state/experience/revision work is recorded separately in [D2_OBJECT_STATE_MEMORY.md](D2_OBJECT_STATE_MEMORY.md). The results and unresolved scope below describe this earlier checkpoint and are not retroactively relabelled.

## Product and Scope

Date: 2026-11-27 (Asia/Seoul).

- Product: `37209ecb42006601708e455fd41a2a41bf017456`.
- Parent: approved Place handoff `754db460b75ca5425b6377ca0250374d76b5faf2`.
- Branch: `dev/noie-d2-object-deepening-20261127`.
- Worktree: `C:\Users\qmzx3\noie-worktrees\d2-object-deepening-20261127`.
- Original Object `40405c52de230dfecc6d22803e140b2fcc22cc80` is an ancestor of the parent. Its implementation was inherited, not copied or cherry-picked over Place.
- Original D-1 and D-2 worktrees retain their original HEADs and clean status. C-4 remains clean at `95b46170e9cbcf3973f5f8dbfa0825d9dc6ceee3`.

This is a bounded development checkpoint, **D-2 PARTIAL**, not Object intelligence completion.
D-1 bounded local closure remains approved; Place overall remains PARTIAL.

## Reused Contracts

The existing Thing Service/Tool architecture and Message -> Activity -> Mention -> Link -> Identity source chain remain in place. No new Agent, table, migration, metadata-backed lifecycle fact or fake Activity was introduced.

Existing `ThingIdentityTransition`/item and `ThingTransitionApplication`/item models and migrations 0024/0025 are reused. The generic dormant schema includes other transition types; only `correct_link`, one existing Link and two different `kind=thing` Identities are activated. Merge, split, archive, restore and bulk movement remain unsupported.

`user_id` proves database ownership, not actual possession of a physical object. PLACE and Thing are not unified. PlaceEvent relationships and existing Place approval handling are unchanged.

## Implemented

1. Gateway exact argument/type/mode admission, source-bound prepare/apply plans and fenced Executors.
2. Source/target current revisions, exact Link/Mention, original source Message, correction request Message, snapshot digest and authenticated owner are checked again on approval and execution.
3. Prepare approval stores an immutable plan, not a changed Link. Separate apply approval supersedes one old Link, creates one successor and increments both Identity revisions once. Unrelated aliases/details/experiences are not moved. Original rows, receipts and sources remain.
4. Existing revision replay validates completed and recovered applications, original request hashes and chat approval source. Before-commit rollback and post-domain-commit finalization loss recover without duplicate application.
5. Exact Message/source-span matching excludes a moved Mention's prior usage from the old Thing's current experience projection. Its original experience Action is retained. No experience is silently copied to the target. Experience reports without a reliable structural relationship need a separate revision contract.
6. Reproduced permission defect: a restricted usage source still appeared in Thing detail. `validate_request_source` now also applies existing purpose-based source permission. The same X17 assertion changes from HTTP 200 with usage to HTTP 404; audit rows remain. Effective replay also checks the request binding instead of validating only the original Identity source.
7. Existing generic chat transports Object dialogue references and source IDs. No Object buttons, cards, menus, popup or management screen are added. Daily/Schedule/dream UI is unchanged.
8. A server-owned read reply shows only current typed detail values as user reports, not superseded values or verified physical states. The underlying historical values remain available in the existing typed read response.

## Natural Chat Contract

Supported bounded flow:

`사물 목록을 보여줘` -> `N번 사물을 선택할게` -> `이 사물의 연결을 정정할게` -> `N번 연결을 정정할게` -> `N번 대상으로 옮겨줘` -> plan review -> `이 사물 변경을 승인할게` -> apply review -> separate explicit approval.

Also supported: `사물 변경 요청을 보여줘`, `N번 사물 변경을 확인할게`, `이 사물 변경은 안 할게`, `이 사물 변경을 다시 실행해줘`, `이 정정 계획을 적용할게`, `이 사물에 대해 알려줘`, quoted alias addition and selecting an existing alias as primary name.

The server explains the affected source report, exact source/target labels and one-Link scope. Names are not merged. Approval answers reference the server's sealed prior request and source hash; the model is not an approval authority. Ambiguous agreement, wrong conversation, changed source/revision, expired review or multiple unselected pending requests do not execute. Choosing a listed pending action is read-only; preparing apply is not apply permission.

Lists are bounded (25 Things/Links/targets, 20 requests), review age 15 minutes; underlying existing component replay is bounded at 100 Identities/500 applications. This is not general pronoun resolution, automatic Identity creation from arbitrary dialogue, or unrestricted natural-language understanding.

## Acceptance Evidence

Permanent compact evidence: [D2_OBJECT_DEEPENING_20261127.json](evidence/D2_OBJECT_DEEPENING_20261127.json).

Raw root: `C:\Users\qmzx3\AppData\Local\Temp\noie-d2-object-deepening-20261127-1`.

| Scope | Result | Evidence |
|---|---|---|
| Baseline X01: actual Gateway correction entry | FAIL, HTTP 422 | `before/EVIDENCE.json`, unchanged assertion |
| X01-X17, one final RAM/ASGI execution | 17 PASS | `accepted-contracts/EVIDENCE.json` |
| X18 current typed detail in chat, separate execution | 1 PASS | `current-detail/EVIDENCE.json` |
| X17 restricted source before fix | FAIL, HTTP 200 with usage | `usage-restriction-before/EVIDENCE.json` |
| Object directly affected previous cases | D02/D03/D04/D05/D06/D08/D09/D11/D12 PASS | `regression-01`, affected permission paths repeated in `permission-after` |
| Existing common Daily/GP24 scenarios | R02 PASS, 4 nested scenarios | `regression-01`; not 5 unique tests |
| Existing Object security checks | R01 PASS, 25 nested checks | `common-security-regression`; not 26 unique tests |
| Place direct common-routing check | PC01/PC05 PASS | `place-direct-regression`; not full Place revalidation |
| Client | 6 executable transport Mock PASS + 2 static App/UI checks PASS | `client-final`; not browser/native |
| TypeScript / AST / diff check | PASS | commands and manifest in evidence |

Do not sum overlapping reruns into a global unique PASS count. X18 is not part of the single X01-X17 run. D07's older synthetic no-action routing is not evidence that the real model correctly classifies physical ownership or plans; no such claim is made.

X07 exercises actual `/chat`, two natural approvals, persistent change and exact cached replay. Current completion restores through `/recommendations/display`; the old review returns **HTTP 200, `state=restricted`, `reply=null`**, not HTTP 409. The first added test incorrectly expected 409; its FAIL remains in `final-dialogue`, and `restore-contract-01` records the corrected expectation based on the existing public endpoint contract. The product was not changed to fit this test. X04 initially failed during invalid Fixture FK setup; it was repaired using an existing isolated user, without relaxing the owner rejection assertion. Both debug results are preserved.

Each new contract checks final domain counts against explicit Fixture seeding: one or two deliberately approved Daily/Activity rows, zero additional automatic Daily/Activity, zero Recommendation and zero Goal Progress. Chat/request/Action/plan/receipt writes are intentional and not described as zero total SQL writes.

## Cost and Limitations

Same D02 two-Thing Fixture: each detail read 149 -> 150 SQL, DML 0. The extra query projects exact moved usage references. Those measurements precede the subsequent purpose-permission fix, but that Fixture has no legacy operation source on which the added permission query runs. No speed improvement is claimed.

Final X07 with two Things: list 1,015 SQL; plan approval 2,272; apply approval 4,571; cached completion replay 2,723. Apply request ~3,675 ms in this RAM sample. Validation repeatedly replays both Identity histories through read, preview, confirmation, Executor and completed-response checks. Cache replay attempted one common SQL DML statement but net fingerprint and domain records were unchanged. These are not the general Behavior 3/13 SQL Fixture, nor production throughput measurements. Query amplification and safe request-local proof reuse remain an explicit D-3 handoff, **not a resolved performance result**. Existing Place recommendation SQL 2,339 and approval cost remain pending as previously recorded.

No new model calls in this deterministic chat path. Setup/replay uses guarded synthetic callbacks, not real model intelligence evidence. New D-2 browser/native execution, actual model, PostgreSQL migration execution and independent concurrency are NOT_RUN/HOLD, not inferred from SQLite metadata creation or earlier branches.

All 22 committed product/test files match the validated raw SHA256 manifest and normalized Git blobs. No changes to models/migrations or `mobile/src/styles/appStyles.ts`.

## Remaining Development and Minimum Design Decision

Supported now: explicit identity/alias selection, one-Link correction, safe current/history projection of existing typed fields, narrowly source-bound performed usage and its moved-reference exclusion, ownership/source/revision checks, duplicate/recovery handling and bounded natural approval.

**HOLD / not implemented as physical facts:** wanted/planned/purchased/owned/disposed lifecycle, possession subject (self/other), failure/repair chronology, dissatisfaction reasons and purpose-specific preferences, independent experience correction/withdrawal, automatic contextual pronoun resolution, Object Memory/Recommendation/Lv4 provider and concrete personalized replacement advice. Existing model/feature detail values cannot substitute for these contracts. Reading a current report is not a personalized purchase recommendation.

Minimum next decision: approve a typed, immutable **Object report/revision contract** before implementing these semantics. It must explicitly bind owner, Identity and (where relevant) Mention/Link, original and correction Message+hash, subject, report kind/modality, observed time, exact evidence spans, prior revision and approval/receipt. A new genuine preference/state report must be distinguished from a correction or withdrawal. No table or metadata implementation of this proposal was introduced here. Once approved, that report projection and purpose-filtered provider can precede a constrained server-owned recommendation contract. This is a future D-2 unit, not an invented condition for the already completed cross-Link unit.

## Preserved States

C local closure remains; C original string 3 FAIL / approved meaning 3 PASS / real model 3 NOT_RUN remain distinct. D-1 L01 original FAIL/later PASS, N01 pre-classification infrastructure FAIL and 13 actual-model NOT_RUN, E02/PN01 string FAIL versus semantic PASS, S08 test contract mismatch and rejected parser counterexamples remain inherited and unmodified.

PostgreSQL concurrency HOLD / Safe Mode full adoption HOLD / Behavior HOLD / Release BLOCKED. D-3 development has not begun. No production credentials, model downloads, paid API, operating DB migration, remote push, merge or deploy.
