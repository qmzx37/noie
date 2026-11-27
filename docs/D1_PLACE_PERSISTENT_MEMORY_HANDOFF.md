# D-1 Persistent Place Memory: Partial Local Checkpoint

This is the retained Phase4 checkpoint. For the subsequent bounded suggestion
and read-cost work, see [Phase5 handoff](D1_PLACE_PERSONALIZATION_EFFICIENCY_HANDOFF.md).
Original PN01 remains FAIL; the follow-up records new meaning contracts separately.

Product: `c4298ac1194e97c6bc88299e966c8fc109c0a952`.
Parent handoff: `66f4f25065bbe935deaa8b85392fd11d78311c79`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-experience-20261127`.
Branch: `dev/noie-d1-place-experience-20261127`.

## Accepted Scope Is Not Expanded

This checkpoint implements the two relations approved after
PLACE_EVENT_IDENTITY_CONTRACT.md. It does not claim complete Place intelligence.
Original E02 string FAIL, S01 clarification meaning PASS, S08 legacy adapter
contract mismatch, and rejected Activity parser evidence remain unchanged.

## Product Changes

- PlaceEventIdentityLink binds an owned PlaceEvent directly to an owned
  kind=place ObjectIdentity. No fake Activity/Mention is created.
- PlaceReportRevision records correct_report, change_preference and withdraw.
  Original PlaceEvent and Message content remain unchanged.
- Composite owner foreign keys, unique Action effects, unique event/revision
  and successor keys prevent cross-owner links and branching histories.
  A partial unique index enforces one active link per event.
- manage_place_memory uses Gateway, persisted Action, explicit confirmation and
  the fenced Executor. Planning/preview never grants execution permission.
- Original report and request hashes, target revision and before snapshots are
  checked at admission, confirmation and execution. Review expires after 15 minutes.
- create_identity, link, add_alias and set_primary reuse Identity/Alias.
  Relinking moves only the selected event. Equal names never auto-merge.
- Public detail/list, current situation, Lv4 and Recommendation evidence use
  detached effective projections. Revisioned proofs include original and
  correction Message IDs; approved Identity labels remain user-confirmed labels.
- A corrected report does not silently inherit an older link; it must be
  explicitly linked again. Withdrawal cannot revive an older current location.
- Original report-response replay and recommendations depending on changed Place
  sources are rejected without rewriting seals or deleting existing rows.
- An already-committed alias effect can recover finalization after a subsequent
  report withdrawal. Recovery does not revive the withdrawn report.
- /chat may persist a Place review proposal, but never auto-executes it.
  Failed optional Place admission cannot roll back unrelated valid Record actions.

## Results

See [contract evidence](evidence/D1_PLACE_PERSISTENT_MEMORY_ACCEPTANCE.json).

- New contracts: 28 unique; 27 PASS, PN01 FAIL. These are combined latest
  contract results, not a claim of one final 28-case all-PASS run.
- Final 27-case execution: 26 PASS / 1 FAIL.
- Final narrow follow-ups: PR02/PR04/PS04 3 PASS and OR01/OR02 2 PASS.
  Overlapping cases are not counted again.
- Changed-boundary regressions: PV03/PV06/PV11/PV19 4 PASS;
  S01/S02/S09 3 PASS, separately counted.
- SQLite RAM migration: old parent metadata plus actual /chat records preserved
  across upgrade, empty-history downgrade and re-upgrade. Populated-history
  downgrade refused. PostgreSQL DDL compiled offline only.
- All routing/recommendation candidates are synthetic. Actual model NOT_RUN.

PN01 is an actual /chat attempt after explicit identity correction. The model
callback receives only the corrected user-confirmed label, but a concrete free
text venue suggestion is still deferred by the existing Suggest Guard. This is
NOT a concrete personalized recommendation PASS. Guard was not loosened.

## Costs And Limits

The linked detail + list fixture performs 109 SQL statements and zero DML.
The old raw owner lookup performs 1 SQL; these are different workloads and do
not establish a comparative speed result. The 43 mixed Action plan requests
range from 6 to 80 SQL, upper median 23. RAM/Mock timing is not production latency.
No additional LLM calls, external APIs or operating services were introduced.
History validation has a material query cost; production-scale cost is unverified.

Migration 0034 is required before enabling this source against an existing DB.
No operating database was connected or migrated. No backfill runs.
Rollback intentionally refuses nonempty new history tables.
Online PostgreSQL migration and independent-connection concurrency NOT_RUN/HOLD.
Cross-request locking behavior is not proven by single-connection RAM tests.
Mobile code is unchanged; browser, Native restoration and approval UI NOT_RUN.
Arbitrary natural-language correction and pronoun resolution are not claimed.
Source mutation/restriction fails closed, including when it prevents later reuse.

## Remaining Work

1. Priority: a bounded server-owned Place suggestion contract using current
   approved Identity and report proofs through publication/storage/replay.
   PN01 must become a concrete suggestion, not a fallback or confirmation.
2. Disposable PostgreSQL migration and cross-connection recovery/concurrency,
   including high-history query cost. No production DB authorization is implied.
3. Final integration: actual model understanding, mobile/native interaction and
   additional recovery interleavings, including report-revision completion loss.

C local closure remains intact. C actual-model 3 NOT_RUN; D-1 original N01
pre-classification FAIL and model classification 13 NOT_RUN remain distinct.
PostgreSQL concurrency HOLD / Safe Mode adoption HOLD / Behavior HOLD /
Release BLOCKED. D-2 additional development and D-3 remain paused.
No push, merge, deployment or operating Migration performed.
