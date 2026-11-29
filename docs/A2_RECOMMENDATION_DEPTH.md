# Recommendation: Bounded Conditions And Review Handoff

Final update: UI01 is resolved by product
`b5a01b24bb92aa4ebd1e05f673b9a25a12b0d182`. See **Final Local Acceptance**
below. Earlier text and failure evidence are retained as historical observations,
not the current unresolved status.

Date: 2026-11-29 (Asia/Seoul).
Base: `3bd48617daae0519b20d8c37503886811ec96bd3`.
Product: `f5b980df0fbad4a0bdad085d2239a92c77648afe`.
Branch: `dev/noie-a2-recommendation-20261129`.

## Acceptance Scope

The implemented backend scope is ready for bounded local acceptance review, not
unrestricted Recommendation intelligence or whole-app acceptance. Recommendation
overall remains PARTIAL. An independently observed, pre-existing client save-card
classification problem remains open (UI01 below). Do not convert that observation
into a whole-app PASS or silently remove it from Web evidence.

The adopted previous two stages supply purpose/current intent, soft vs hard
constraints, distinct Object/Place/Relationship/activity candidates, source-bound
comparison, temporal Schedule revision and correction/restore controls. Their
original results and failures remain authoritative; they were not rerun wholesale.

## Implemented Boundary

- New activity expressions distinguish reported time, proposed timebox and unknown
  capacity. Body is a user report, not proof of execution capacity or health.
- Missing candidate duration under a verified time constraint asks a server-owned
  time-scope question only when every otherwise valid candidate has that shortage.
  Zero time, forbidden activity and missing source references still withhold.
- An independently valid rest candidate survives an invalid start candidate; a
  missing detail does not force another question when a valid option remains.
- Existing review metadata exposes candidate dependencies, comparison reasons,
  conditions, reported/proposed/unknown premises, seconds units and no execution
  authority. Critic and Arbitrator retain their existing roles and review gates.
- Old sealed material defaults to `comparison-v1`; newly compiled material uses
  `comparison-v2`. No backfill or rewrite of old stored responses was performed.
- The generic time-scope question requires private, source-revalidated pipeline
  proof. Identical model free text alone cannot obtain that publication authority.

No new Agent, API, table, migration, public model authority, UI or global Guard
relaxation was added. Mobile tracked files (95) and existing Assertion files match
the adopted base. `a2_recommendation_depth_tests.py` is the new focused runner.

## Evidence Map

| Contract | Evidence | Result |
| --- | --- | --- |
| Missing key activity information | DP01; before vs after-first, same Assertion | FAIL -> PASS |
| Reviewable premises and conditional final reply | DP02; before/after plus review-units-final | FAIL -> PASS |
| Unknown time without dangling condition | DP03; before vs after-first | FAIL -> PASS |
| Independent valid candidate | DP04; extended/single-review/review-units-final | PASS |
| Corrected source blocks old question/restore | DP05 | PASS |
| Relationship x State x attributed Memory | DP06; same question/candidates/history, high->low actual Body | PASS |
| Adopted compiler legacy sealed replay | DP07; final self-contained Git-source preparation | PASS |
| Zero budget, forged capacity/question, omitted constraint | DP08-11 | PASS |
| Direct existing safety/temporal/Behavior regressions | First runner R08/R14/R15/RC03; second RC10/RC11/TM01/BE01 | 8 PASS |
| Actual Chrome Expo Web response/reload/source invalidation | DPWEB01-03 | 3 PASS, limited Assertions |

The 11 focused cases ran in separate bounded runs, not one 11-case integration
PASS. Reruns of DP02/04/07 are not counted as new capabilities. DP07 fixture
preparation failures (NO_SUBPROCESS and isolated Git ownership configuration) are
preserved separately from the final passing product behavior. The RAM runtime
guard was not relaxed. Git source preparation occurs before that guard.

Web used Chrome 158.0.8127.38, isolated profile, actual RAM/ASGI product paths,
synthetic account/analysis/SDK output and a loopback broker. Sessions JSON and DB
fingerprints were compared. Reload auto-chat and duplicate Recommendation writes
were zero. The fixed question created no Recommendation, Daily or Goal Progress.
Native restart/all-frame transient exposure and real model reasoning are NOT_RUN.
Final metadata-only changes were retested through /chat without repeating Web.

## Open Client Observation: UI01

The recommendation-only request
`저장한 공부 목표와 현재 상태, 다가오는 일정을 고려해 공부를 시작할지 미룰지 추천해줘.`
also displays the existing local achievement-save confirmation card. This occurs
with synthetic analysis `save_decision=null` and trace extraction `has_trace=false`:
`memoryLogic.classifyMemorySavePolicy` treats `시작` as an achievement signal.
The adopted previous Web run contains the same card, so this is not a new UI or
Recommendation persistence regression. Current screenshots/DOM preserve it too.

No save button was clicked and server Daily/Goal Progress stayed zero. Actual
analysis-model behavior and click-to-save integrity were not tested. Existing
Daily/Memory save-classification and approval UI were left unchanged. A minimal
separate routing correction should distinguish recommendation-only requests from
actual performance reports, preserving legitimate mixed-report confirmation.
Do not suppress all existing cards merely because an assistant reply is a Suggest.

## Cost And Limits

Same-kind fixture: DP02 creation SQL 759 -> 759, replay 65 (DML 1 existing no-op).
DP03 SQL 497 -> 497. DP01 fallback -> specific question SQL 357 -> 391 due to
publication source revalidation; no performance improvement is claimed.
DP02 synthetic generation remains one call, input 27,119 characters/schema 5,295;
replay generation zero. Provider probes remain one each in the measured sample.
Actual token count, model latency and operational speed were not measured.

Keep prior SQL 815, separate single-suggestion 843/replay114, Memory396, Object
approval4571 and Place recommendation2339 as separate fixtures/unsolved costs.
Do not derive an improvement ratio across those different executions.

Goal is a reported historical declaration, not confirmed active lifecycle. Benefits
and burdens remain bounded action comparisons, not invented prices/probabilities
or guaranteed long-term outcomes. Initial invalid-candidate exclusion is supported;
post-model partial-source revocation/replanning remains a D3 task. Arbitrator/Critic
full intelligence development is not included here.

## Permanent And Raw Records

- [Compact acceptance evidence](evidence/A2_RECOMMENDATION_DEPTH_20261129.json)
- [Detailed report](evidence/a2-recommendation-depth/REPORT.txt)
- [Web screenshots](evidence/a2-recommendation-depth/)
- Original raw root: `C:\Users\qmzx3\AppData\Local\Temp\noie-a2-recommendation-depth-20261129-1`
- Prior accepted reasoning: `C:\Users\qmzx3\AppData\Local\Temp\noie-a2-recommendation-reasoning-20261129-1`

Real model independent reasoning, actual PostgreSQL migration/concurrency and
iPhone remain final-integration items. Object legacy compatibility HOLD,
PostgreSQL concurrency HOLD, Safe Mode adoption HOLD, Behavior HOLD and Release
BLOCKED remain unchanged. Memory bounded local closure and all original FAILs
remain preserved. No production connection, push, merge or deployment occurred.

Roadmap remains Recommendation -> Critic -> Arbitrator -> D3 -> D common -> H12
(independent) -> A-D final integration -> iPhone -> operations. No extra A-common
stage, new end conditions or whole-domain reimplementation is introduced.

## Final Local Acceptance

The agreed bounded Recommendation local acceptance conditions are met; local
development closure is possible. No mandatory defect remains in the verified
scope. Recommendation overall remains PARTIAL. This is not acceptance of real
model independent reasoning, unrestricted language, or operational readiness.

Final product: `b5a01b24bb92aa4ebd1e05f673b9a25a12b0d182`.
It inherits the accepted backend product `f5b980df0fbad4a0bdad085d2239a92c77648afe`
and handoff `3029636c32cb41500aa29d793484ec157455f9b7`. Backend is unchanged.

### UI01 Resolution

The original request and no-achievement-card Assertion are unchanged. The local
keyword policy previously promoted `시작` to an achievement despite the absence
of a server completion decision. Original UI01/AC01 FAIL and original Web images
remain preserved. The same input now passes actual App routing and Chrome Web.

`achievementAdmission.ts` reuses the existing server `SaveDecision` contract:
`completed_achievement`, past tense, self/shared direct relevance, explicit
confirmation policy and storage target, plus exact source text and canonical
conversation/message references. New candidate creation, restored card render
and the existing confirm handler share this admission check. No new server
marker, schema, regex vocabulary, API or UI element was introduced.

The existing routine quantity/target contract and non-achievement
Daily/Schedule/dream/sensitive approval paths are retained. A valid completion
report may still have its existing card even when its assistant response also
contains a Suggest. Absent or contradictory metadata withholds an achievement
card, not the source message, stored card data or an existing saved record.
The marker is interpreted user-report evidence, not independent verification of
physical execution, a Goal Progress update or external execution authority.

### Final Verification

- Actual App initializer/renderer/handler Mock: AC01-16, one final run, 16 PASS.
  Original AC01-11 Assertions retained. Stored invalid card renders null on the
  first invocation; direct confirm-handler invocation initiates zero writes.
- Existing Daily consent client contracts: 10 PASS, separate focused regression.
- TypeScript full noEmit, Node syntax and git diff --check: PASS.
- Actual Chrome Expo Web: five unique case IDs cumulatively PASS in focused
  executions, not one five-case integrated run. Duplicate ACWEB04 is not added.
- ACWEB01 original request and restore: wrong achievement card absent.
- ACWEB02 plan/conditional/wish: no completion card, including reload.
- ACWEB03 committed response discarded by test transport wrapper, then one
  identical-body retransmission: same sealed 200 response, Recommendation +1,
  server Daily/Goal Progress zero, no wrong card. Product auto-retry is not claimed.
- ACWEB04 valid completion card displayed and restored, no automatic domain write.
- ACWEB05 explicit existing save click: local record one with original source,
  server Daily/Goal Progress zero. No server-save or goal-approval bypass.

The pre-app DOM observer recorded zero wrong-card text exposures in negative
cases. The same observer in a separate temporary context captured add/remove and
text-change/revert within one JS execution (three observations, final text absent).
Existing two isolated profiles were subsequently read without app JS/API calls:
local records zero/one respectively, sessions bytes unchanged from snapshots.

Runner-only failures are preserved: expected normal-card label differed from the
existing completed-action label; a TouchableOpacity lacked the assumed button
role; an initial malformed live-packet test targeted an earlier normalizer rather
than the intended stored-card boundary. The original defect Assertion was not
weakened and the product UI was not changed to satisfy selectors.

### Acceptance Matrix

| Agreed Local Contract | Final Evidence |
| --- | --- |
| Purpose and current user intent | Adopted stages 1-3, unchanged backend |
| Relevant expert evidence | Adopted State/Schedule/Goal, corrected Object/Place and DP06 |
| Distinct candidates | Adopted separate bounded action profiles; synthetic generation only |
| Comparison | Adopted tradeoffs, source dependencies and DP02 premises |
| Temporal constraints | Adopted Schedule revision/expiry and historical Goal limits |
| Conditional feasibility | DP02/03 reported vs proposed time, unknown capacity |
| Missing information and uncertainty | DP01/04/08/10/11 authority and independent option controls |
| Corrected memory contribution | Adopted correction, source invalidation and display/replay denial |
| Critic/Arbitrator handoff | Existing metadata/stamp/review contracts; no full intelligence development |
| User response and display | UI01/AC01 FAIL -> PASS, ACWEB01/02/04/05, actual restored renderer |
| Storage, recovery and replay | ACWEB03 plus accepted unchanged Recovery contracts |

### Cost And Integration Transfer

Same original Web fixture: SQL 759 -> 759, DML 15 -> 15. Pure local admission adds
no database or model calls. Preserve the existing missing-information 357 -> 391
result; that route was not rerun. No speed improvement is claimed. SQL759/391 and
separate815/843/Memory396/Object4571/Place2339 remain common-efficiency handoffs.

Real model reasoning/diversity/generalization, PostgreSQL migration/concurrency
and iPhone remain final-integration items. Object legacy compatibility HOLD,
PostgreSQL concurrency HOLD, Safe Mode adoption HOLD, Behavior HOLD and Release
BLOCKED are unchanged. Original FAIL and NOT_RUN results remain preserved.

Next development is Critic only after separate approval, then Arbitrator, D3,
D common, independent H12, A-D integration, iPhone and operations. No new A-common
stage or other full-domain development is added. No push, merge or deployment.

- [Final acceptance evidence](evidence/A2_RECOMMENDATION_FINAL_20261129.json)
- [Final report](evidence/a2-recommendation-final/REPORT.txt)
- [Final screen and DOM evidence](evidence/a2-recommendation-final/)
- Raw root: `C:\Users\qmzx3\AppData\Local\Temp\noie-a2-recommendation-final-acceptance-20261129-1`
