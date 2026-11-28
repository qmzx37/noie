# D-2 Bounded Local Acceptance and Integration Handoff

Date: 2026-11-28 Asia/Seoul.

Product: `8b73807666e64734213dda4c38af85209e6f0bec`.
Supplemental verification: `6eab0368f4319f5503d824e8c007b2b112181f82` (test only, identical runtime product).
Parent handoff: `186de6dbb3930a1c2cbe0ebff5e5447c4f7a7111`.
Branch: `dev/noie-d2-object-deepening-20261127`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d2-object-deepening-20261127`.

## Local Decision

**The confirmed bounded D-2 local product scope is ready to close.** No reproduced mandatory persistence, ownership, approval, revision, recovery or expression defect remains in the accepted local scope. Overall Object/D-2 remains PARTIAL; this is not acceptance of unrestricted language understanding, actual-model reasoning or production release.

The user's approved replacement criterion permits a server-generated expression that preserves the experience, target and confirmation purpose. The original LP01 test, input, model free question and Assertion remain unchanged and **FAIL**. The new OQ01 uses the same request and original `contains noise` content Assertion with an explicitly different structured model candidate; that Assertion and the additional semantic/safety assertions PASS. No blocked free sentence is parsed, repaired or republished.

## Cause and Implementation

LP01's validated Object evidence already reached the adapter. Its arbitrary `input_question` was not an approved public expression, so the common Suggest projection deferred it. This restriction remains.

`object_question` now permits only a purpose enum and opaque supplied `object_0` reference. Supported purposes are experience follow-up, current condition check, replacement clarification and ownership clarification. The server verifies that the current request asks about that purpose and that the required direct user report is available. The candidate cannot carry public wording, objective product attributes, prices, causes, Identity IDs, revision, approval or mutation arguments.

| File / Function | Change |
|---|---|
| `agent/lv4/object_question.py:ObjectQuestion.render` | Generate bounded, source-attributed questions from existing typed Object evidence and canonical labels; independent current state, past experience, evaluation/reason and purchase intent remain distinct |
| `agent/lv4/recommendation_adapter.py` | Add the structured field only when Object evidence is supplied; reject mixed actions/free questions/other profiles, unsupported fields and incorrect refs |
| `agent/lv4/recommendation_specialist.py` | Accept the typed clarification as NEEDS_INPUT, render its validated source selection and retain no suggested actions |
| `lv4_production_service.py` | Revalidate source selection and reviewed pipeline fingerprint, require the exact server expression in Recommendation and Arbitrator, then project the Object-only question |
| `agent/object_question_binding.py` | Reuse SourceBinding snapshot, owner, Message and response hashes; bind a question receipt to source and assistant in the existing completion transaction |
| `chat_persistence_service.py` | Preserve that receipt and require its marker for cached response reuse; no new API/Action/DB relation |
| `agent/recommendation_service.py` | Revalidate the question for exact replay/source display and reject missing or changed markers |
| `evals/object_question_tests.py` | Scoped actual RAM/ASGI product contracts with synthetic structured Responses; original LP01 test file is untouched |

Two integration defects were reproduced and corrected:

1. The pipeline's input-completeness and final evidence-completeness lists omitted `object`, even when its SourceBinding was verified. The lists now recognize only Object refs with the same verified-link and source-count checks. Unknown/unbound sources remain rejected. The normal Critic `upstream_needs_input` advisory is permitted for this question only; other risks or altered review fingerprints are not ignored.
2. Completion wrote the question marker before a populate-existing grounding read. In an `autoflush=False` session, this could discard the unflushed source marker and cause valid replay to fail. A flush preserves it **inside the same completion transaction** before refresh; it is not an early commit. Normal replay and post-commit response-loss replay now pass, while marker removal is rejected.

The public free-question whitelist and free-text Suggest Guard were not weakened. Existing Place, C-3, Daily, Schedule, dream UI and Object Link prepare/apply approval contracts are unchanged.

## Actual Expression

Original request: `도구 사용 경험과 불편 이유를 고려해 추천해줘.`

Server expression observed in RAM and actual Expo Web:

> 사물 "도구"에 대해 직접 보고하신 "도구는 소음 때문에 불편했어."를 참고했어요. 이 경험만으로 현재 고장 여부나 원인을 확정하지 않아요. 보고한 불편이나 만족 이유가 지금의 사용 목적에서도 이어지는지 확인해볼까요?

After explicit correction, the same expression quotes the user's corrected vibration experience, not the old noise claim. Repaired-device cases mention the report of normal operation while distinguishing past experience. Purchase wishes and the report of non-ownership are not promoted to completed purchase or external ownership proof. A question does not execute a purchase, repair, memory change or approval.

This is a personalized **confirmation**, not a concrete product recommendation. Existing concrete replacement advice remains separately accepted and its directly affected T06 contract passes. No neutral fallback or mere provider delivery is counted as this expression's semantic success.

## Current Execution

Evidence: [D2_OBJECT_QUESTION_20261128.json](evidence/D2_OBJECT_QUESTION_20261128.json).
Raw package: `C:\Users\qmzx3\AppData\Local\Temp\noie-d2-object-question-20261128-1` (`REPORT.txt`, `EVIDENCE.json`, `SOURCE_MANIFEST.json`, `CANDIDATE.diff`).

| Case / Scope | Result |
|---|---|
| Original LP01, unchanged free model output | FAIL preserved, including final-source rerun |
| OQ01 on archived parent 186de6d, same new candidate/input/Assertion | FAIL: old adapter has no approved structured Object question |
| OQ01 on modified product | PASS: target, original content Assertion, experience reason, current confirmation purpose and source display/replay |
| OQ02 | PASS: old breakage and reported working state after repair are distinct |
| OQ03 | PASS: newly referenced device does not inherit the previous device's experience |
| OQ04 | PASS: purchase wish versus reported non-ownership |
| OQ05/OQ06 | PASS: approved correction/withdrawal; old question restricted on replay/restore, original report retained |
| OQ07/OQ08 | PASS: invalid refs, invented fields, wrong purpose, missing refs, foreign user and restricted sources cannot produce the personalized question |
| OQ09 | PASS: completion commits, injected safe exception produces 403, exact retry reuses the same 200 response with no duplicate assistant/domain effects; this RAM injection is not physical network loss |
| OQ10 | PASS: unrelated ordinary chat keeps its unbound history, without Object context or repeated confirmation |
| OQ11/OQ12 | PASS: missing marker and source mutation during generation fail closed |
| OQ13 | PASS: earlier heat complaint prompts a related current-use check without asserting the current fault's cause |
| OQ14 | PASS: a project suggestion request cannot be converted into an unrelated Object experience confirmation |
| OQ15, separate supplemental execution | PASS: actual purchase report for the new target, its own evaluation only, no old-device reason mixing or inferred current ownership |
| LP02/T06 | PASS: directly affected neutral Lv4 clarification and existing concrete Object replacement/correction flow |
| Place S01/S02/S05 | 3 PASS: existing Place expression, replay and receipt boundary |
| Guard BR09/BR15 | 2 PASS: exact replay/nonexecution and existing public projection Guard |
| OQWEB01/OQWEB02 | 2 PASS: actual Chrome display, exact resubmission, refresh and corrected-source restoration |

OQ01-OQ14 plus LP02/T06 are **16 PASS in one final RAM/ASGI execution**; OQ15 is a separate supplemental PASS, not a seventeenth case in that execution. Its test-only commit changes no runtime product source. Early development failures, intermediate partial passes and subset reruns are retained but are not summed into new capability totals. The ordinary-history fixture initially compared dictionaries without the existing `id: null`; that test-only shape mistake was corrected without changing the behavioral expectation. The original LP01 and prior evidence were not edited.

The accepted RAM cases compare domain counts before/after the question: Recommendation, Action, ThingReport/Revision, Daily and Goal Progress do not increase. Existing user/assistant/request persistence and source receipt metadata are expected chat writes, not an assertion of zero database writes. Deliberate fault/source mutations occur only in isolated test fixtures.

## Actual Expo Web

Chrome 158.0.8127.38, headless, fresh isolated profile, synthetic account/auth, loopback broker with actual RAM/ASGI backend and synthetic structured model output. External traffic was rejected. The unchanged mobile source was compared with the earlier offline Expo build (95 comparable tracked files, including App.tsx); that build was reused.

- OQWEB01: natural report -> original LP01 request -> grounded server question. Explicit exact resubmission returns the same response without a new domain row. Same-profile reload preserves the question, session JSON and database fingerprint, with zero automatic `/chat` calls.
- OQWEB02: existing report selection -> correction preview -> natural approval (revision zero before, one after) -> new question -> reload. The corrected reason is shown, the original derived question is absent, storage JSON is unchanged by refresh, automatic `/chat` is zero, and there is no Recommendation/Goal or extra Daily.
- Screenshots and DOM text were inspected; no new Object UI controls were added. The initial Web replay failure is retained separately from corrected PASS.
- Browser contexts, RAM workers and loopback servers were stopped. Native restart and native first-frame visibility remain NOT_RUN. No inference about iPhone is made from Web.

## Cost and Source Integrity

The accepted one-Identity OQ01 request measured 593 SQL / 7 DML; exact replay measured 103 SQL / 1 DML. Those DML operations are existing chat/lease/receipt storage, not automatic domain changes. This is not a production benchmark or a speed-improvement claim. The existing 42/42/42 Object provider fixture and 41/41/41 report-read fixture are inherited unchanged; no repeated SQL audit or common Orchestrator optimization was performed.

Seven runtime files match the product commit; the supplemental test file matches the verification commit. All eight passed AST/import through actual tests, staged diff check, validated raw SHA-256 and normalized Git blob matching. Models, Migration and mobile product sources were not changed; no TypeScript rerun or new Migration test was necessary in this phase. No new Agent, Tool API, table or UI was added.

## Cumulative Bounded Acceptance Matrix

| Existing D-2 Area | Reused Evidence / Current Coverage | Local Status |
|---|---|---|
| Identity and alias; same-name separation | `D2_OBJECT_DEEPENING.md`, prior X01-X18 and Object context handoff | Accepted bounded scope retained |
| Ownership and temporal state | `D2_OBJECT_STATE_MEMORY.md`, T01-T18/T19 and OCTX01/OCTX02; OQ02/OQ04 | PASS in recorded scopes |
| Experience, evaluation and reason | Prior typed-report/OCTX evidence; OQ01/OQ03/OQ13 | PASS in recorded scopes |
| Persistent correction and withdrawal | Existing Cross-Identity approvals and ReportRevision; OQ05/OQ06/OQ11 | PASS in recorded scopes |
| Concrete personalized replacement advice | Prior server-owned Object profile, Recovery and Web; current T06 | PASS in recorded scopes, not all purchasing advice |
| Ordinary chat memory use | `D2_OBJECT_CONTEXT.md`, OCTX/HS01 and prior actual Web | Accepted; unrelated history preserved by OQ10 |
| Model candidate adapter | Prior MA01-MA04; new Object question adapter and OQ07 | Connected, synthetic boundary verification only |
| Button-free natural interaction | Existing Object dialogue plus current actual Web | PASS in recorded scopes; no new control |
| Recovery and source safety | Prior X/T/HS proofs; current OQ05-OQ12, Guard and Place impact | PASS in recorded scopes |

No existing full suite, C01-C08, GP24, migration or model-connection audit was repeated. This matrix reuses previously approved results and does not turn their different executions into a single universal integrated PASS.

## D-3 and Final Integration Transfer

Unresolved shared costs: Object natural-language apply approval **4,571 SQL** and Place recommendation **2,339 SQL**. Neither is marked solved. D-3 receives Agent cooperation/evidence selection, common repeated queries/cost, model input/context size, endpoint compatibility and integrated actual-model reasoning. D-3 product development has not started.

Actual-model freedom/generalization, actual PostgreSQL Migration/independent connection concurrency and iPhone remain final integration. A synthetic typed response is not an actual-model understanding PASS. C actual-model three NOT_RUN and D-1 actual-model thirteen NOT_RUN/N01 infrastructure FAIL remain separate. The existing endpoint/context-limit failure is not reclassified as Place language misclassification.

Old Object histories without source hashes remain compatibility HOLD. Original C string FAIL versus semantic PASS, Place E02/PN01 string FAIL versus semantic PASS, S08 test-contract mismatch and rejected parser counterexamples remain preserved. C and D-1 local closure stay intact.

**Bounded D-2 local closure is possible; overall Object PARTIAL. PostgreSQL concurrency HOLD / Safe Mode overall adoption HOLD / Behavior HOLD / Release BLOCKED.** No operating DB/Migration, model download, paid API, remote push, merge or deployment occurred.
