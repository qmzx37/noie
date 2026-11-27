# D-1 Place Personalization And Read Efficiency: Partial Checkpoint

This is the retained Phase5 checkpoint. The later
[mobile approval handoff](D1_PLACE_MOBILE_APPROVAL_HANDOFF.md) resolves its local
app-connection HOLD; overall Place/model/Native/PG limits remain separate.

Product: `1df6eb67962c6d07ee3049136ddbb6c8d1f734e4`.
Base handoff: `2daf9c1b73272a756065f336ab9aa1f5511f032b`.
Prior product: `c4298ac1194e97c6bc88299e966c8fc109c0a952`.
Branch: `dev/noie-d1-place-experience-20261127`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-experience-20261127`.

## Decision

Bounded backend suggestion, storage/recovery and read-cost contracts PASS within
synthetic RAM/ASGI tests. Place overall remains PARTIAL. The app's Place selection
and approval connection remains HOLD; no mobile implementation or Web PASS is claimed.
Actual model and online PostgreSQL Migration0034 NOT_RUN. Independent concurrency HOLD.
Safe Mode adoption HOLD / Behavior HOLD / Release BLOCKED.

This supplements, and does not rewrite,
[D-1 persistent memory handoff](D1_PLACE_PERSISTENT_MEMORY_HANDOFF.md).
Original PN01 free-text/string FAIL remains FAIL. New NS01/NS02 meaning PASS is separate.
E02 string FAIL, S01 question meaning PASS, S08 previous contract mismatch and rejected
Activity-parser counterexamples remain unchanged.

## Cause And Bounded Expression Contract

PN01 supplied a freely generated concrete venue sentence. Valid Place evidence and
corrected Identity reached Recommendation, but that did not prove every fact in the
free text. The existing generic Suggest Guard therefore deferred it.

The new optional `place_suggestion` carries only version, reading/study/rest purpose,
one preference reference and up to two experience references. It has no public text,
venue name, Identity ID, effect, self-verified flag or external-information field.
Extra fields fail validation. The existing single Recommendation call is reused;
NS03 tests the schema and Fake SDK response, not actual model intelligence.

Server flow:

```text
/chat -> current authorized Place projections -> structured reference selection
 -> ownership / original hash / effective revision / approved Identity verification
 -> exact server-owned candidate -> existing Critic / Arbitrator checks
 -> fresh source check -> suggest_recommendation Action / Receipt
 -> preinsert and precommit source checks -> assistant receipt binding
 -> current-source display / sealed replay / explicit Recovery verification
```

Only positive explicit nonpast preference is a suggestion basis. Visit alone is not
preference. Selected reports must concern the same approved Identity and explicit
purpose. Equal names cannot substitute for IDs. Current contrary preference and
conflicting supplied evaluations block the candidate. Supplied experiences for the
selected Identity cannot be silently omitted. Unused supplied facts are server review
dependencies, not falsely marked model-used evidence.

Primary text names a quoted **user-designated** place as a future candidate. Rationale
quotes actual reported preference/experience, not objective venue properties. Server
text explicitly disclaims verified current opening, crowding, distance or suitability,
and says no reservation/execution occurred. Nothing grants Action execution, Daily,
Goal Progress or external booking authority. Recommendation Action/Receipt proves only
the existing recommendation-save effect.

Representative NS02 observation:

> 직접 보고하신 선호 "나는 독서할 때 Atlas를 좋아해."와 경험 "나는 독서할 때 Atlas에서 사람이 많아 불편한 경험을 겪었어."를 참고한 후보예요. 보고하신 경험의 평가도 함께 고려해 주세요. 현재 조건을 확인한 뒤 선택해 주세요. 현재 영업·혼잡도·거리·적합성을 확인한 뜻은 아니며 예약이나 실행은 하지 않았어요.
> - 선택 후보: "Atlas 별관"(사용자 지정 장소)에서 독서해 보는 것을 제안해요.

This is a concrete conditional revisit candidate with an attributed negative reason,
not a guarantee that this venue now suits the purpose or a demonstration of optimal
ranking. Actual experience was first connected to the wrong place, then explicitly
relinked through real APIs. The response uses only the corrected Identity.

## File Responsibilities

- `agent/place_suggestion.py`: strict candidate, private proof material, server text,
  current-source rederivation, exact saved Receipt/evidence equality.
- `agent/lv4/recommendation_adapter.py` and `recommendation_specialist.py`: optional
  bounded envelope/schema; existing call count and non-Place paths preserved.
- `lv4_production_service.py`: verified reference selection, review dependencies,
  private final-check closure and exact-text publication validation. Generic Guard
  remains unchanged; no arbitrary free-text bypass is introduced.
- `agent/suggest_recommendation_executor.py`: owned PlaceEvent/Identity locks,
  fresh verification before insert and after the failure-injection commit boundary.
- `agent/chat_recommendation_binding.py` and `chat_persistence_service.py`: flush
  pending proof/assistant data inside the existing transaction before clean verifier
  reads; no early commit, automatic retry or new persistence schema. Place question
  binding gets the same needed flush.
- `agent/place_memory_service.py`: saved material checked on reuse; Identity alias
  history queries exclude link operations that were previously checked then discarded.
  Link histories remain fully validated by the event projection.
- `agent/place_read_scope.py`, `place_experience_service.py`, `place_identity_read.py`,
  `place_event_router.py`, `lv4/read_providers.py`: bulk Link/Revision reads and
  clean synchronous boundary-local memoization. No cross-request or model-call cache.
- `evals/place_suggestion_tests.py`: 24 new contracts, real API setup/approval,
  synthetic routing/Recommendation generation, FK-enabled disposable SQLite RAM.
- No mobile, model, Migration0034 or existing Fixture/Assertion file changed.

## Acceptance Evidence

See [portable acceptance extracts](evidence/D1_PLACE_PERSONALIZATION_EFFICIENCY.json).
It records source hashes, source-run hashes, per-contract results and limits.
Raw executions remain in the referenced Temp directories.

| Scope | Result | Meaning |
|---|---|---|
| New contracts NS/NB/NC/NX/NR/QC/SQ | 24 unique PASS | One full 24-case run; later scoped follow-ups not added again |
| NS01 | PASS | Corrected Identity, concrete purpose + reported preference, save once, exact replay, allowed source display |
| NS02 | PASS | Visit/preference -> wrong link -> explicit correction -> quoted reason in concrete response |
| NB01-NB06 | PASS | Unrelated purpose, current denial, withdrawal, equal-name different IDs, conflicting preference, restriction |
| NC01-NC04 | PASS | Withdrawal, during-model source mutation, post-save original edit and Identity relink reject stale reuse |
| NX01-NX03 | PASS | Extra facts/effects/IDs, malicious Fake SDK output, foreign-owner proof rejected |
| NR01 | PASS | Precommit503 leaves no Recommendation; ordinary repeat409 does not silently rerun |
| NR02 | PASS | Saved Recommendation + assistant failure403; explicit Recovery200 reuses same Recommendation/Action, one assistant |
| NR03 | PASS | Final-commit response loss -> identical sealed200, no duplicate or model rerun |
| NR04 | PASS | Source change before insert503, no Recommendation |
| QC01-QC03 | PASS | Scoped costs, new-scope freshness and same-DTO uncached control |
| SQ01 | PASS | Existing linked server-owned clarification remains question/replay, no Recommendation |
| Prior persistence PF04/PC02/PS04/OR02 | 4 PASS | PC02 includes short-suggestion preservation and stale-cache rejection |
| Original PN01 | FAIL preserved | Freely generated original candidate still deferred; original string not replaced |
| Prior Place question S01/S02/S09 | 3 PASS | Direct question/binding regressions |
| Prior Guard BR04/05/06/07/08/10/11/12/13/14 | 10 PASS | Runner received PV01 as group, not case; default Guard group actually ran |
| App approval / Web / iPhone | NOT_RUN/HOLD | Backend approval APIs do not establish app availability |
| Real model / online PostgreSQL | NOT_RUN | Common model integration deferred; no verified isolated PG instance |

The Guard10 run was a runner-selection mistake, preserved accurately rather than
called a new short-proposal test. Intermediate Fixture errors and actual development
failures are retained. No original PN01, E02, S08 or compatibility Assertion was edited.

### Storage And Restoration

Initial allowed concrete response stores one Recommendation and its existing Action/
Receipt. Exact same-request replay adds neither Recommendation nor Action. The relevant
tests verify no new Daily/Goal effect from the suggestion; API seed operations that
explicitly prepare Identity/report state do write legitimate records and are not
misreported as zero-write work overall.

After withdrawal, old replay returns409, detail404, and source display200 with
`state=restricted, reply=null`. The saved row is retained. A fresh request can use
still-valid preference without the withdrawn quote. Original-source edits and relinks
likewise reject stale responses. Explicit Recovery reuses a persisted result rather
than rerunning the model. RAM tests do not prove independent PostgreSQL interleavings.

## Read Cost

Workload: one owned detail GET plus list GET, after identical explicit API setup.
Each row below is one sample; setup is excluded. All reads have DML0 and unchanged
whole-DB fingerprint.

| Records | Same Identity: old -> final SQL | Distinct Identity: current uncached control -> final SQL |
|---|---|---|
| 1 | 109 -> 47 | 109 -> 47 |
| 3 | 301 -> 75 | 215 -> 87 |
| 5 | 581 -> 103 | 321 -> 127 |

Old same-Identity baseline was measured before scope optimization. Distinct-Identity
control disables the new read scope on the current source; it is not a historical
full-code baseline. Its DTO is exactly equal to scoped output.

Repeated Identity validation, original/request/approval reads and per-event history
head/history queries caused repeated work. Batch histories and memoized verified
values remove repeated reads only within a clean synchronous read transaction.
Every history row, original hash, revision, owner and purpose restriction is still
validated. Dirty writer sessions bypass memoization. Transaction replacement/failure
is rejected. Mandatory pre/post model, insert, finalization and replay verification
start distinct scopes; no provider value is reused across these boundaries.

No additional LLM call or service is introduced. Public DTO fields are unchanged;
the response body/rationale is longer. Proof material remains private Action/Receipt
metadata, not a public evidence dump. No production latency improvement is claimed.
The old generic SQL3/cache13 workload was not rerun or claimed as a new PASS. Full
new personalized /chat cost is not inferred from these GET measurements.

## Product Availability And Remaining Work

Existing mobile `dailyConsentApi.ts:6-13,52-75` requires Daily confirmation fields
and prepares `record_daily_trace`. `scheduleChat.ts:15,35` uses schedule-chat-v1.
`ChatFeature.tsx:928-929` renders Daily source/summary. There is no Place candidate/
review DTO/adapter in these flows. Reusing those contracts as Place approval would
misbind the domain and target. Backend pending Place Actions therefore do not yet
make selection/link/revision available to an end user in the app. No new management
screen or misleading approval card was added.

Online PG Migration0034 remains NOT_RUN/HOLD. Read-only checks found no known
`postgres/initdb/pg_ctl` command or known standard installation directory. This is
not an exhaustive claim that no PostgreSQL exists anywhere. No verified isolated
endpoint/owner manifest was available; previous SQLite/offline-DDL evidence is
preserved, not promoted to online migration PASS.

Priority next work:
1. Minimal server-issued Place review DTO plus adapter in existing chat approval,
   binding original/request/event/Identity/snapshot and account/session; verify
   explicit selection/confirm/execute and restore without adding a management screen.
2. Disposable PostgreSQL online0034 and cross-connection contracts when a verified
   isolated instance is available. Current concurrency HOLD remains unchanged.
3. Final integration: actual model understanding, mobile/native, complex purpose
   negation/implicit context and broader ranking/alternative selection.

The current purpose check uses existing place_question plus an explicit matching
reading/study/rest word. It is not arbitrary-language purpose understanding. The
authorized provider remains bounded to relevant25 reports; exhaustive lifelong
memory and unseen conflicts are not claimed. No venue hours, objective quietness,
distance, current operations or GPS facts are supplied.

C local closure, C model3 NOT_RUN, D1 original N01 pre-classification FAIL and
classification13 NOT_RUN remain distinct. A-C/D1/D2 originals/evidence are preserved.
D2 extra development and D3 remain paused. No operating connection/Migration,
push, merge or deployment.
