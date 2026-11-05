# Schedule Intelligence v1: Phase 15.1

## Scope and Acceptance

Baseline commit: `9c55393a7b4d5dc3b8d81fa91b732caea416c096`.
Baseline tree: `ca663eea5d3c57a6b4858c7429b05142ffd3a3e6` (401 files).
This phase implements basic, explicitly approved, local schedule CRUD. It is not
acceptance of B-5 as a whole, PostgreSQL concurrency, natural-language quality,
the HTTP `/chat` end-to-end flow, or an external calendar integration.

## Baseline Audit

| Capability | Before | Phase 15.1 |
| --- | --- | --- |
| Create and owned detail/list | IMPLEMENTED | Extended and regression-tested |
| Tool Gateway, confirmation, attempt lease | IMPLEMENTED | Reused, not replaced |
| Owned conversation binding | PARTIAL | Foreign-owner conversation excluded |
| Date/range filtering and explicit timezone | MISSING | IMPLEMENTED |
| Title/start/end/location update | MISSING | IMPLEMENTED, full replacement |
| Soft cancellation and cancelled reads | MISSING | IMPLEMENTED |
| Update/delete tools | MISSING, placeholder only | IMPLEMENTED, confirmation required |
| Input time validity | IMPLEMENTED | Extended to updates and query ranges |
| Conflict detection | MISSING | IMPLEMENTED, half-open intervals |
| Mutation idempotence and revision CAS | MISSING | IMPLEMENTED |
| Simultaneous writes on PostgreSQL | NOT_VERIFIED | NOT_VERIFIED, separate approval |
| Schedule as AI evidence after editing | UNSAFE without revision binding | Excluded conservatively |
| `/chat` create pending plan | IMPLEMENTED | Preserved |
| `/chat` update/cancel | MISSING | PARTIAL: exact current ID/revision only |
| Ambiguous target clarification | PARTIAL | No executable plan; deterministic follow-up NOT_IMPLEMENTED |
| Natural-language today/tomorrow parsing | PARTIAL, model-dependent | Default Asia/Seoul; live meaning NOT_VERIFIED |
| Approval preview | PARTIAL | Desired action arguments + current GET + expected revision; no full diff UI |
| Recurrence and occurrence exceptions | MISSING | MISSING, deferred |
| Schedule H1 recommendation Receipt | NOT_IMPLEMENTED | NOT_IMPLEMENTED; existing action completion reused |
| External calendar | MISSING | Out of scope, separate approval |

## Fixed B-5 Contract

The remaining v1 scope is daily/weekly/monthly recurrence; interval; until/count;
single-occurrence update/cancel; this-and-following update/cancel; entire-series
update/cancel; explicit timezone and ambiguous-time clarification; conflict
review; approval preview; persistent atomicity and recovery. Recurring series
and original occurrences need stable, separate identifiers, and exceptions must
refer to their original occurrence, not mutate unrelated occurrences. No new
series table or recurrence engine is introduced in this phase. That design and
its migration must be reviewed in the next phase against this fixed scope.

## Product Flow

1. `POST /agent/tool-plan` evaluates a typed Gateway action without writing a schedule.
2. `POST /agent/actions/plan` stores a pending action (including desired arguments).
3. Inspect the action; for update/cancel, inspect the current owned schedule too.
4. `POST /agent/actions/{action_id}/confirm` validates the confirmation token and owner.
5. `POST /agent/actions/{action_id}/execute` acquires the existing attempt lease.
6. The registered schedule executor validates owner, source, approval, lease,
   expected revision and conflicts, then commits the domain change and mutation
   ledger together. Common Executor finalizes its action in a separate short
   transaction. A lost finalize is retried without reapplying the mutation.

`delete_schedule` is the existing tool name; it now means soft cancellation,
never physical deletion. No direct CRUD HTTP route bypasses approval.
`update_schedule` requires `schedule_id`, `expected_revision`, `title`, `start_at`,
and the complete desired values of optional `end_at` and `location`. Omitted
optional values become null: this is replacement, not PATCH.
Cancellation requires only `schedule_id` and `expected_revision`.

Schedule reads retain authenticated-principal checks:

- `GET /schedules/{id}?user_id=...&include_cancelled=true`
- `GET /users/{id}/schedules?date_from=2030-01-01&timezone_name=Asia/Seoul`
- Alternatively `from_at`/`to_at` require explicit UTC offsets.

`date_to` and `to_at` are exclusive. A lone `date_from` selects one local day.
Mixing date and timestamp ranges is rejected. Default reads hide cancellation.
No duration is invented when end time is absent: conflicts compare its start
instant only. Cancelled rows never block new schedules. Existing own intervals
may block an update; there is no silent conflict override.

## Errors, Approval and Uncertainty

Malformed arguments/ranges return HTTP 422. Foreign/missing resources use the
same not-found behavior. Action state/duplicate-payload conflicts return 409;
invalid approval uses the existing 403 contract. A domain execution rejection
uses the Common Executor response with `action.status=failed` and a sanitized
exception type, potentially HTTP 200. Clients must inspect action status rather
than treat transport success as a successful schedule mutation.

Unconfirmed plans and low-confidence plans do not execute. An ordinary mention
is never itself approval. Chat background processing can only persist pending
schedule plans, not execute them. Update/cancel targets must be present in the
current message with an explicit revision. Missing or invented targets are
discarded, not inferred from Memory. Automatic follow-up and a richer before/
after preview remain incomplete; no full natural-language CRUD acceptance is
claimed. Direct structured clients can supply the precise target after asking
the user for clarification.

## Provenance and Compatibility

The original create Action arguments and Message are not rewritten on editing.
Each applied update/cancel has its own Action-bound `schedule_mutations` record
with canonical argument hash, expected/resulting revision and bounded result.
This ledger is not an H1 Receipt and makes no new SourceBinding claim.

Existing AI schedule evidence only proves the original create Action. Therefore
cancelled rows and revision > 1 are excluded by `schedule_source_predicate` until
a separately reviewed revision-scoped source contract exists. Direct owned reads
still show the latest state. Memory/State/Relationship evidence policies are not
relaxed, and their H1/Receipt/recovery modules are unchanged.

Migration `20261102_0029` adds schedule status/revision/location/cancelled_at and
the mutation ledger. Old rows remain active revision 1. Purge order includes the
ledger before schedules/actions. Automated downgrade deliberately stops instead
of destroying mutation history. A compatible build and migration are required
together; old readers ignore cancellation/revision and are not approved for
mixed-version operation. No operational migration, rollback or deployment is
authorized. N12 remains HOLD and operational Release remains BLOCKED.

## Verification and Remaining Gate

`python -B backend/evals/run_schedule_crud_tests.py` uses synthetic SQLite and
real services/HTTP routers. The test fixture adapts PostgreSQL JSONB/defaults and
SQLite datetime reads; these adapters are not production schema changes.
Orchestrator routing alone is mocked. No model answers prove domain behavior.
An independent-connection SQLite update/cancel race verifies one revision/ledger
winner, not PostgreSQL row locking. Legacy `run_validation()` is reused without
running its PostgreSQL or live-model commands.

Native PostgreSQL 18.6 needs separate approval for one fresh isolated environment:
0001-0029 migration and old-row preservation; User-first/Schedule-only row-lock
scope; synchronized independent create/create and update/cancel races; conflict
recheck; stale lease/epoch; commit interruption and rollback; lost-finalize retry;
mutation/action/source consistency; read-only final orphan/duplicate audit.
Do not repeat unrelated State/Relationship suites. Live model parsing and full
HTTP `/chat` need their own explicitly scoped later evaluation.

## Preservation

Work only in an independent Temp clone on `development/schedule-phase15-1`.
Do not stage, commit, push, merge, deploy or modify the milestone archive or
`C:\noie`. The delivery manifest, complete patch, source archive and restore
check live beside the clone. Temp storage is not a permanent backup; copy the
whole work root to an approved permanent location and verify the delivery
SHA-256 values before removing any temporary material.
