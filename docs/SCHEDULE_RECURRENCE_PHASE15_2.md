# Schedule Recurrence and Exceptions v1

## Scope

Phase 15.2 extends the frozen Phase 15.1 tree
`d656df3ed8416e158c823458ec160659e57ae8b7` (405 files). It does not replace single
schedule CRUD, Today Me routines, H1/H2 or the Common Executor. Operational
Release remains BLOCKED and N12 remains HOLD.

## Persisted Contract (Migration 0030)

| Table | Responsibility |
| --- | --- |
| schedule_series | Stable owned root, creation Action/Message, revision, status, last conflict-review horizon |
| schedule_segments | Append-only range definitions, first ordinal and creation revision; cancellation tombstones |
| schedule_exceptions | Unique root + original ordinal, initial grid timestamp, exception revision, override or cancellation |
| schedule_series_mutations | Unique Action, canonical argument hash including tool, exact scope/ordinal, previous exception snapshot and bounded result |

All foreign keys use RESTRICT. Children inherit ownership through their root;
their Action FK must agree with that ownership. Account purge derives child
targets from owned roots and preserves the existing cross-account FK rejection.
The purge order removes children before roots and Actions. Names of PK/FK/check/
unique constraints match model metadata. Migration 0030 does not change 0029
rows. Automatic destructive downgrade is refused, not silently executed.

## Recurrence Meaning

- Frequencies: daily, weekly, monthly; interval 1..52.
- Weekly weekday set: distinct integers 0=Monday through 6=Sunday. The anchor
  must belong to this set. No monthly nth-weekday or arbitrary RRULE input.
- `count`: 1..10000 valid generated slots, including the anchor and subsequently
  cancelled slots. It is not the number of currently visible appointments.
- `until`: inclusive calendar date in the stored IANA timezone.
- Count and until are mutually exclusive. Both null means indefinite storage;
  no occurrence rows are materialized and there is no inferred end date.
- Default timezone is Asia/Seoul. Anchor offset must match the declared zone.
  Anchors use whole-second precision; no silent truncation of microseconds.
- Monthly missing dates are skipped, not clamped to month end. A January 31
  monthly sequence therefore does not invent a February 28/29 occurrence.
- Nonexistent DST local times are skipped and do not consume count. Ambiguous
  times use fold=0, once. Invalid/gap anchors and fold=1-only anchor offsets are
  rejected. Subsequent wall-clock starts stay in the named timezone.
- Duration is elapsed UTC time from the approved start/end; it is not invented
  when end is unknown. Recurring occurrences/overrides are capped at seven days.

The proven core recurrence engine is
[python-dateutil rrule](https://dateutil.readthedocs.io/en/stable/rrule.html), pinned
to python-dateutil 2.9.0.post0 and six 1.17.0. DST existence/fold and ordinal
accounting are explicit product policy around that engine, not inferred from
database timestamps. Report time and event time are not equated.

## Stable Identity and Scope

Occurrence identity is UUIDv5(root ID, `schedule-occurrence-v1:{ordinal}`). It is
an original logical slot identifier, not the current start timestamp. Moving an
occurrence or changing the recurrence rule does not change the slot identifier.
The exception's original grid timestamp is captured on its first override and
is not rewritten on later edits. Original specs and mutation history remain.

| Scope | Contract |
| --- | --- |
| THIS_OCCURRENCE | Exact root, ordinal, occurrence ID, root revision and exception revision; replace only title/start/end/location, or cancel |
| THIS_AND_FOLLOWING | Append a definition beginning at the selected original ordinal; earlier ordinals keep their prior definitions |
| ENTIRE_SERIES | Append a definition from ordinal 1, or cancel the root; old definitions remain as history |

Each range definition receives the root's new revision. At each ordinal the
newest applicable active definition wins. These segment IDs/revisions and first
ordinals form persisted lineage without copying a root into unrelated series.
For a following change, replacement count describes slots beginning at the
selected ordinal, not the original whole-series count. Its new anchor must
remain after the preceding occurrence.

Explicit per-occurrence overrides remain pinned to their absolute approved
timestamps when a range rule changes. They are not moved to new weekdays or
deleted. A range shrink that would discard a live override is rejected and
rolled back. Existing per-occurrence/range cancellations are durable tombstones:
later changes cannot silently revive them. Entire-series cancellation is also
irreversible here; restoration is not part of this version's contract.

An update never chooses a scope by default. Missing scope, wrong occurrence ID,
stale root revision or stale exception revision fails closed. No change can be
applied by merely mentioning an appointment.

## Bounded Expansion and Conflicts

Reads require an explicit aware `[from_at,to_at)` interval of at most 366 days.
The maximum is 512 returned occurrences, 50 roots per owner, 64 historical range
segments per root, 1000 exceptions per root and 20000 generator steps per query.
Exceeding a cap raises a controlled error, never a silently incomplete success.
Indefinite series have no lifetime end; distant queries may hit the step budget.
Callers must handle that error instead of interpreting it as no appointments.

Moves into a query from outside its original grid window are included. Responses
sort by current UTC start and retain stable slot IDs. Cancelled entries are hidden
unless `include_cancelled=true`; detail reads retain the full bounded history.

Create and update require an explicit `conflict_check_until`. The approved check
window begins at the submitted anchor/replacement start and is at most 366 days.
It must contain an active occurrence. Conflicts with singles, other series and
other visible slots of this series are checked using half-open intervals; missing
end is a point. Single-schedule writes also check recurring occurrences.

This is **bounded conflict coverage**, not proof of an indefinite conflict-free
future. Action results expose `conflict_scope=BOUNDED_WINDOW`, the horizon and
`all_future_conflicts_verified=false`. No outside-window guarantee is claimed.
Future operations/queries must review their own horizon. The model must not
invent this approval horizon on the user's behalf.

## API, Tool and Chat Integration

Existing `POST /agent/tool-plan`, `/agent/actions/plan`, confirmation and execute
APIs now accept these schedule Tools:

- create_schedule_series: full SeriesSpec and conflict-review horizon.
- update_schedule_series: explicit SeriesTarget, replacement, horizon.
- cancel_schedule_series: explicit SeriesTarget only.

All remain Execute + explicit confirmation. They are not auto-executed by chat.
Server DTOs, Gateway/plan union and Orchestrator output Schema include the same
types. Nested DTO refs are inlined; all output-object fields are required,
nullable where appropriate, with additionalProperties=false. Scope/replacement
consistency is also checked by the server, not entrusted to Schema alone.

Read routes:

```text
GET /users/{user_id}/schedule-occurrences?from_at=...&to_at=...&series_id=...
GET /schedule-series/{series_id}?user_id=...
```

Single-schedule routes retain their prior response shape and semantics; they
do not pretend a series root is a single occurrence. Chat range mutations also
require the exact current root ID, revision and explicit scope token, plus the
returned occurrence ID when required. Complex natural-language clarification
and a full approval diff UI remain incomplete. API scope meaning is nevertheless
explicit and safe for future AI integration. No live model evaluation occurred.

## Atomicity and Evidence

Writes reuse User-first locking, Action approval and the current attempt lease.
Root revision CAS, exception revision CAS, append-only segment, exception and
mutation ledger commit together. Replay of the same Action/hash reuses its
historical result without reapplying it. A lost Common Executor finalization
can retry an already committed domain mutation. Conflicting payloads under the
same Action ID are rejected. Changed root state is not inferred from the prior
result, and cancelled slots are never restored by retry.

No occurrence is copied to the single `schedules` table. Existing AI Schedule
Providers/SourceBinding therefore do not present generated or changed slots as
old creation evidence. Revision-scoped recurring AI Evidence is intentionally
not implemented. Existing Memory/State/Relationship/H1/H2 policies remain intact;
no new Receipt or source profile is claimed.

## Verification and Separate Gates

Focused suite: `backend/evals/run_schedule_recurrence_tests.py` (17 tests).
Existing suite: `backend/evals/run_schedule_crud_tests.py` (23 tests). Its isolated
fixture includes the new tables and expects the new single migration head;
the CRUD expectations are unchanged. Tests use real dateutil, SQLite, product
services, confirmation API, Common Executor and actual Alembic 0029-to-0030
upgrade/second-upgrade no-op. Only routing in the chat component test is mocked.

The SQLite update/cancel race uses independent connections and a synchronized
barrier, then verifies one winner/revision/ledger change. SQLite is not evidence
of PostgreSQL row-lock waiting or PostgreSQL commit/fencing behavior. Synthetic
account purge verifies child deletion without deleting another account.

Separate approval is required for a fresh isolated PostgreSQL 18.6 environment:
0001-0030 upgrade and old-row preservation; constraint/JSONB round trips; actual
User-first locks for single-vs-series creation and concurrent scoped changes;
stale root/exception revisions and leases; controlled commit failure; retry after
lost finalize; cancellation/exception persistence; final duplicate/orphan audit.
No Docker/Native PostgreSQL/operational SQL or paid model calls are authorized or
performed in this phase. Existing six milestones and frozen 15.1 files remain
unchanged. No stage/commit/push/deployment or automatic next phase.

Phase 15.2 can close only for these bounded recurrence/exception semantics.
B-5 still needs its Native gate, full time clarification/approval preview,
revision-scoped AI evidence and integration evaluation. N12 HOLD and operational
Release BLOCKED are unchanged.
