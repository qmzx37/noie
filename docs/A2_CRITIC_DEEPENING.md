# A2 Critic Second Deepening

2026-11-29. Recommendation's confirmed bounded local scope is accepted from
the existing [final matrix](A2_RECOMMENDATION_DEPTH.md); its overall status remains
PARTIAL. No repeated full audit or redundant Recommendation handoff was created.

Base: `988b441a6e83e3f4bd9cefcde2ad9d13b8d2ac71`.
Branch: `dev/noie-a2-critic-20261129`.
Worktree: `C:\Users\qmzx3\noie-worktrees\a2-critic-20261129`.
Product commit and exact blobs: [evidence](evidence/a2-critic/EVIDENCE.json).

## Implemented Boundaries

- Separate candidate assertions and untrusted shared rationale into bounded,
  role-restricted reviews: exact Recommendation/question hash, candidate index,
  reviewed text, issue, evidence reference and typed correction direction.
- Reuse existing specialist constraints; diagnose unsupported completion,
  missing comparison dependencies and exact duplicate alternatives without
  inventing facts, changing user source or rewriting an action.
- Narrow Arbitrator consumer preserves independently valid original candidates
  only for closed, fully bound review conditions. Shared unresolved conflicts
  retain the existing conservative contract. No dynamic replanning loop.
- Separate unknown goal classification from confirmed logical contradiction;
  preserve normal uncertainty instead of over-rejecting it.
- Share the existing short Behavior Suggest grammar. The server-derived ordinary
  presentation profile adds review scrutiny, not permission to publish. An
  unverifiable free-form assertion requires structured/source review; this is
  not proof that every arbitrary sentence is false. Final Guard is unchanged.

Eight backend product/test files changed. No mobile, schema, Migration, approval
UI, domain write authority or model adapter change. Source ownership, revision,
permissions and mandatory final/execution checks remain independent of Critic.

## Evidence

| Scope | Observation |
| --- | --- |
| Same CR01-18 inputs/Assertions | Before 7 PASS / 11 FAIL; final single run 18 PASS |
| Additional CR19-29 | PASS in focused executions; not one 29-case run |
| DIAG01 | Critic missed free-form claim while final Guard blocked; structural follow-up PASS |
| Baseline uncertainty defect | Four failing subcases reproduced on old source, then focused PASS |
| Existing pure tests | Critic 31 PASS, Arbitrator 39 PASS at intermediate source |
| Direct product impact | Joint 3, proof/Recommendation 4, Behavior 3 PASS, separate runs |
| Actual Chrome | CRWEB01-03 same run 3 PASS; final CRWEB02 repeated once, not added |
| Source checks | AST 8 PASS, diff --check PASS; exact committed product blobs recorded |

Some before failures were missing diagnostics despite existing blocking, others
were genuine missed assertions or false rejection. Counts are not a universal
confusion matrix. CR10 newly covers visit-to-preference misuse, not the entire
corrected Place/Object workflow. Existing domain source checks are inherited.

Chrome 158.0.8127.38 / headless / 1365x1000 / loopback RAM-ASGI and synthetic model.
Bad candidate or bad shared rationale no longer removes an independent valid
5-minute option. All-bad candidates remain withheld. Recommendation increments
one/one/zero; server Daily, Goal Progress and local Daily remain zero. Pre-app
DOM monitoring records no monitored guarantee phrase, reload keeps sessions and
DB unchanged, auto-chat zero. No save click. Workers and servers were stopped.

The adopted mobile artifact was reused after 77 App/src canonical-LF matches;
one raw difference is CRLF only. No new TypeScript execution was required.
Later exact-frame changes have focused product and CRWEB02 follow-ups, not a
claimed rerun of every earlier unit suite.

## Cost

Same CR25 fixture: SQL373 -> 373, DML14 -> 14, synthetic generation1 -> 1.
Model input23,574/schema2,806/output494 characters unchanged. Seven provider bridge
calls remain one each. Critic outer call1, local checks1 -> 3; Critic input1,464 ->
1,650/output218 -> 660 characters. Source parsing is request-local once per review.
No extra Critic DB/model calls; no operational speed improvement claimed.
Previous SQL759/391, Object4571 and Place2339 common costs remain unresolved.

## Status And Transfer

Critic **PARTIAL**. Claim-local diagnosis, correction directions and independent
candidate handling are implemented, not overall critical intelligence complete.
General claim atomization, semantic entailment, causality and independent error
discovery remain unproven. Actual-model reasoning NOT_RUN, final integration.
Global source revocation still withholds the old sealed response; no D3 replanner.

Object legacy HOLD / PostgreSQL concurrency HOLD / Safe Mode HOLD / Behavior HOLD /
Release BLOCKED. Existing FAIL/NOT_RUN, Recommendation and other worktrees remain
preserved. No remote push, merge, deployment or production access.

Roadmap: Critic current; full Arbitrator only after approval, then D3, D common,
independent H12, A-D integration, iPhone and operations. No extra A-common phase.

## Preserved Artifacts

- [Report](evidence/a2-critic/REPORT.txt)
- [Structured evidence and original-log hashes](evidence/a2-critic/EVIDENCE.json)
- [Chrome observations](evidence/a2-critic/BROWSER.json)
- [Example restored screen](evidence/a2-critic/CRWEB01-restored.png)
- Raw root: `C:\Users\qmzx3\AppData\Local\Temp\noie-a2-critic-deepening-20261129-1`
