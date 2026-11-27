# D-2 Typed Object State, Experience and Revision

Follow-up: [general Object context and model candidate handoff](D2_OBJECT_CONTEXT.md). The original results below remain unchanged.

Date: 2026-11-27 Asia/Seoul.

Latest product: `8a48342d73330131f20a6a8d221731b58b676c94`.
Typed report/personalization feature: `d3340efe86843b384e5cebbe81381aea5ee17af2`.
Parent handoff: `e09e20cf95aba985fdf5d738859acb86748ec3a7`.
Branch: `dev/noie-d2-object-deepening-20261127`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d2-object-deepening-20261127`.

**Decision: bounded typed report/revision/server-owned advice scope PASS; overall D-2 PARTIAL.**
The previous X01-X18 results and original failures remain unchanged. The original D-1 and D-2 worktrees remain clean at 754db460 and 40405c52 respectively. No C/Place product was reverted or merged from another branch.

## New Data Contract

`ThingReport` and `ThingReportRevision` separate persistent Identity from a person's reports about it. Existing Activity/Mention/Link are not fabricated, rewritten or deleted to accommodate a purchase or evaluation report.

`ReportPayload` is a strict, frozen, versioned-by-code typed domain payload in its own relation, not arbitrary Action metadata. Up to eight bounded facts independently encode:

| Facet | Values |
|---|---|
| Ownership report | owns / not_owns |
| Purchase intention | wish / plan, always future |
| Purchase event | bought |
| Usage | using / not_using |
| Condition | broken / working |
| Repair event | repaired |
| Disposition event | sold / disposed |
| Evaluation | positive / negative |

Each fact retains self/other subject, direct/hearsay basis, past/current/future/unspecified scope, exact original evidence span, and optional exact reason/purpose spans. Direct means a direct user report, **not independent physical or legal verification**. Buying does not imply current ownership; using does not imply legal title. Unknown information remains absent/null.

Source Message time is exposed as `reported_at`; immutable server acceptance time is `recorded_at`. Both are normalized to UTC; original Message time/content and payload are bound in the source digest. Receipt binds accepted record time. Exact occurrence dates are not invented from unparsed date language. Only explicit current self reports compete in the state projection. Later repair makes an earlier current broken state unknown unless working is explicitly reported; disposition similarly invalidates stale positive ownership without inferring a new legal state. Equal-time conflicting current reports remain unknown. Past experiences are retained.

Migration `20261127_0035`, parent `20261127_0034`, adds only `thing_reports` and `thing_report_revisions`. Composite owner/Identity/kind and owner/Action FKs, source uniqueness, per-report revision uniqueness, immutable predecessor chain and withdrawal-payload checks protect persistence. Same Message/Identity cannot produce two reports under different producers. A genuine new Message remains a new report even if the wording repeats. No backfill or old-source hash repair is performed.

SQLite online application, original Message preservation, empty rollback, reapplication, populated rollback refusal and cross-owner FK refusal are executed in a disposable RAM fixture. Alembic has one head, 0035. **Actual PostgreSQL migration and independent-connection concurrency are NOT_RUN/HOLD**; metadata creation/DDL or SQLite are not substitutes. No operating DB was accessed.

## Meaning and Source Verification

`thing_report_parser` separates bounded predicate families, subject, modality, tense, clause boundaries and exact reason/purpose spans. It is shared by routing and candidate verification. It does not special-case a test sentence, object name or fake ID.

- Questions, hypothetical/nonfinite propositions, quoted unbound claims and unsupported grammar do not become actual events.
- Typed model candidates must equal the server's source interpretation; a wish cannot be submitted as a completed purchase, nor can a reason be invented by changing spans.
- Every fact must explicitly contain the verified target alias in its own clause. Unbound omitted targets and unknown actor prefixes are held rather than guessed.
- Known third-party/hearsay reports retain their subject and basis, and do not become the user's ownership or personalization facts. An unknown actor such as a company is not silently classified as self.
- Existing alias/Identity and current revision are checked. New ambiguous homonyms require explicit selection; existing reports remain bound to their original Identity when a new same-name Thing appears later.
- Source owner, active conversation, original Message hash/time, current revision and purpose-specific permission are revalidated at admission, execution and later read/use.

This is a bounded grammar (2,000 characters, eight clauses/facts), not general Korean comprehension. Unsupported tense, complex attribution, omitted targets, modifiers, novel predicates and ambiguous corrections can be held. Actual-model understanding is NOT_RUN, not inferred from synthetic typed candidates or deterministic routing.

## Persistent Correction and Withdrawal

Normal supported new reports use `record_thing_report` Record mode with no unnecessary approval. `revise_thing_report` Execute mode requires explicit approval, exact report/Identity, current revision and digest, correction Message, snapshot and existing Receipt/Recovery contracts.

- `correct`: replace only this report's typed content using exact spans of the correction Message.
- `rebind`: change only this report's Identity after an explicit choice; original quote and audit root remain unchanged. This does not merge Identities or move unrelated experiences.
- `withdraw`: make the current projection unavailable while retaining original Message, report and revision history. Current withdrawn views have no old fact text.
- Genuine state change: append a new report, not a correction of the old event. Repair does not erase breakage.

Each revision has a single successor/version, and the current projection replays the approved source chain. Pending/expired/stale/changed-source requests do not mutate domain history. A committed revision whose Action finalization was lost is reused on explicit recovery. Old personalized completion responses are revalidated and restricted after relevant correction/withdrawal or source-policy change, without rewriting their seals or deleting the Recommendation.

The existing cross-Identity **Link prepare approval plus separate apply approval** is unchanged. Report content revision is a separate one-report Execute approval, not a preview granting authority.

## Natural Chat and Personalized Advice

No mobile product files, new buttons/cards/menus/popups/screens, or Daily/Schedule/dream UI were changed. Existing Object references and source IDs in chat are reused.

Supported path: select a Thing -> supported natural report -> `사물 기억을 보여줘` -> ordinal report selection -> correction/withdrawal or target selection -> exact natural approval -> read/use of current memory. Duplicate/ambiguous approval and multiple unselected pending actions retain the previous fail-closed contract. Retry remains manual. Unrelated general chat without an identified Thing stays on its existing route.

New-dialogue defect found by actual Web: the first request lacks a client conversation ID although the server has already created an authenticated conversation. Object handling incorrectly returned 503. It now accepts that server-owned canonical context, and exact retry also works without inventing a client ID. Specified mismatching IDs and foreign contexts remain rejected.

`object-replacement-v1` builds advice from the selected Identity and current, source-authorized typed reports. Quotes/reasons remain attributed user reports; current state changes the comparison action. Normal working, broken, non-owned and later-disposed cases are not conflated. Conflicting evaluations or insufficient evidence produce no forced personalized recommendation. Report/Identity snapshot and purpose permission are rechecked before/after existing Recommendation storage, recovery, read and restore.

The internal source is `object`, with `PRODUCT_USED` evidence, external response `rule_based`. It is not labelled a model/Lv4 reasoning success. Generic free-string Suggest Guard is unchanged; this profile is server-generated and must be re-derived from current source material. Model arbitrary sentences cannot enter it through the public DTO. Recommendation records only a proposal, never an actual purchase, repair, visit, Daily or Goal Progress.

T17 joins purchase/negative experience -> explicit wrong-Identity report correction -> repair and current working report -> actual `/chat` replacement advice. The final response includes the corrected target, the reported reason and current normal operation, and proposes comparison rather than invented specifications/prices/fault causes. T06 separately proves content correction, personalized response, replay and withdrawal-based restoration restriction. No neutral fallback or confirmation question is counted as personalized success.

## Execution Evidence

Raw package: `C:\Users\qmzx3\AppData\Local\Temp\noie-d2-object-state-memory-20261127-1` (`REPORT.txt`, `EVIDENCE.json`, `SOURCE_MANIFEST.json`, `CANDIDATE.diff`). Permanent compact evidence: [D2_OBJECT_STATE_MEMORY_20261127.json](evidence/D2_OBJECT_STATE_MEMORY_20261127.json).

- T01-T18: 18 PASS in the accepted contract execution; later affected subsets rechecked after admission, actor and time hardening. Do not add reruns into a unique PASS total. T04 is parser scope; T10 is migration scope, not 18 full browser journeys.
- T19: separate 1 PASS for natural Record finalization-loss recovery; same input/assertion FAIL on isolated d3340ef before the follow-up. T06/T09/T14 direct impact PASS. A committed-but-unfinalized Record now returns a specific manual recovery request without exposing partial facts; explicit retry reuses the original report/Action and exact cached replay adds no record. It does not add approval to normal reports.
- Real product API coverage includes `/chat`, Gateway, Action confirm/execute, storage, current read, source display and sealed replay. Tests use controlled accounts/RAM/synthetic routing, not an actual model.
- Direct impact: X01/X07/X13/X17 and D03/D05/D09 PASS; R02 contains four common Daily/GP24 scenarios PASS. Existing unrelated X and Place suites were not rerun wholesale.
- Each new case verifies no Activity/Daily beyond the explicitly approved Identity fixture seeding and zero automatic Goal Progress. Recommendation-producing cases declare exactly one; no other case may silently create one.
- OWEB01: actual Chrome 158.0.8127.38 headless Expo Web PASS. Natural report -> correction preview -> natural approval -> personalized proposal -> same-profile reload preserves response/storage and makes zero automatic `/chat` calls. Screenshot visually checked. This is not an iPhone restart test.
- That Web result covers the feature's normal path. The later Record-failure-only recovery branch was verified in RAM/ASGI, **not separately in Web**; normal Web inputs do not enter the changed failure/retry branch, and mobile sources are unchanged.
- Sandbox Chrome GPU/profile startup FAIL retained as environment failure; the first Host attempt exposed the real first-conversation 503. Both failures are retained separately from the corrected Host PASS.
- TypeScript, Python AST/import via product tests, `git diff --check`, Alembic single head and committed source/hash match: PASS. New product/test files: 26; no mobile product source change.

Original failures are retained, not turned into PASS: early hypothetical purchase acceptance; revision executor missing a local DB parameter; new chat normalization losing punctuation span binding; duplicate producer; first-conversation rejection; and early test-only ordering assumptions. The old chronological test assumed UUID order among same-second rows; history is now checked as a set, while current state has its own immutable acceptance time. Original recorded failure remains indexed.

## Cost

Same read with identical resulting reports: 1/5/10 records cost 46/66/91 SQL under redundant per-source lookup reference versus **41/41/41** with bulk Action/Message/alias lookup and short-read reuse. Reference means the same current read forced to repeat material lookups, not a historic production benchmark. All those measurements are SELECT-only and compare equal data. Natural selection/revision parent proof checks and many distinct Identities are not proven to have constant cost.

Actual one-Thing Web request SQL: list 538, report 1,303, correction preview 1,544, approval 3,292, proposal 1,246. These include existing common source/revision/receipt checks and intentional chat/Action/Report writes. They are different requests from the prior cross-Link 4,571 sample; no percentage speed gain is claimed. Prior 149->150 detail counts are not an improvement. Cross-Link 4,571 and Place recommendation 2,339/common approval costs remain unresolved D-3 tasks. No stale request-shared cache or removed execution-time validation was used.

## Remaining Scope and Protected States

Implemented: independent report facets, bounded actor/modality/temporal checking, current/history projection, persistent content correction/rebinding/withdrawal, natural approval, guarded concrete comparison advice, storage/replay/recovery and representative Web use.

Still partial: general natural language, unknown actors/targets, arbitrary new-Identity creation from a report without the existing Activity/Mention path, automatic pronoun resolution, broader purpose-specific reasoning and long/ambiguous multi-object stories. Budgets remain bounded (100 roots/500 revisions and stricter existing source-permission limits). A denied source can conservatively make the whole Thing read unavailable rather than silently returning incomplete evidence.

The new report store is not copied into legacy Memory rows. Its direct Recommendation/Evidence connection is implemented, but a **general Object provider in the Lv4 collaboration bridge and model candidate adapter remains unconnected/HOLD**. The deterministic replacement profile must not be called complete Memory/Lv4 intelligence or broad purchasing advice. The next D-2 unit is a typed, purpose-filtered Object collaboration provider/candidate adapter, without starting D-3 overall work.

Old Object histories missing original hashes remain HOLD, no backfill. D-1 local closure/overall Place PARTIAL, C real-model 3 NOT_RUN, D-1 N01 infrastructure FAIL/13 NOT_RUN and prior string FAIL/semantic PASS distinctions remain. Actual model, actual PostgreSQL migration/concurrency and iPhone remain final-integration work. PostgreSQL concurrency HOLD / Safe Mode HOLD / Behavior HOLD / Release BLOCKED. No D-3 development, production DB/Migration, model download, paid API, push, merge or deployment.
