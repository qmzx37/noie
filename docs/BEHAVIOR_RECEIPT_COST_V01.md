# Receipt Replay Query Cost

Base: `53172a34bbd41c91cce883b22673421d274f8b67`. All prior quotation,
source-use, execution-claim and current-Receipt guards remain unchanged.

## Measured Cause

The same RAM/ASGI fixture executes 15 statements per completed Suggest replay.
Statements 1-4 belong to the request-claim session/transaction and end in the
existing unique-claim rollback. Statements 5-15 belong to a fresh replay-read
session/transaction; no identity or authority is reused across the rollback.

The five Receipt additions are bound Action/Recommendation material, publication
eligibility, server clock, current source, and current active owner. Their checks
are required, but two pairs can be evaluated in single statements:

- `_bound_chat_pairs(_material=True)` now selects the unchanged publication
  predicate alongside the current joined entities. The completed verifier still
  rejects false/NULL eligibility and validates effect ID, arguments and seals.
- `_validate_sealed_delivery` now joins the current Message to the active owned
  Conversation/User in its existing fresh source read. Source role, author,
  content hash and aware timestamps are still verified. `populate_existing` is
  retained; no preloaded ORM object or global cache becomes authority.

These are statement-local read snapshots, not a new all-request atomic snapshot,
isolation level, lock or permission policy. No database isolation setting changed.
The server-clock query and fresh source/material reads remain required.

## Evidence And Limits

Same-fixture replay: 15 -> 13 SQL; Behavior read 3 -> 3; first synthetic chat
282 -> 280 because the shared sealed-delivery read also runs during publication.
The first seven-sample replay comparison was 17.9606 -> 18.1258 ms median: SQL
round trips decreased, but lower response latency was NOT established. Keep all
later samples separately rather than selecting a faster run.

`backend/evals/behavior_receipt_cost_tests.py` records parameter-free SQL, source
callers, session/transaction labels and rollback boundaries. Stack tracing is not
included in latency samples. RC01-RC07 cover cost, stale ORM rejection, current
user/conversation/owner/source rejection, predicate equivalence and offline
PostgreSQL compilation. Compilation is not PostgreSQL execution.

Selected existing regressions are counted separately: AR01-AR10, twelve reply
contracts, and two Daily-derived current/withdrawn-proof contracts. No entire
GP24/Daily/B suite is rerun, and prior 22/19 PASS counts are not added as new ones.
RAM sequential-session tests are not independent PostgreSQL concurrency proof.

## Handoff

The detailed Korean REPORT.txt and EVIDENCE.json are in the isolated
`noie-c-behavior-receipt-cost-20261121-1` directory. Product changes are limited
to two Receipt-read functions; no regex, schema, API, approval framework,
background task, model call or cache layer was added.

Close this cost investigation: keep the three remaining checks. Next, map the
existing Behavior independent acceptance contracts and any mandatory verification
gaps, including the previously identified managed Recovery boundary. Do not
invent new features or general-language acceptance requirements. Any further
implementation or real execution needs its own approval.

Behavior remains PARTIAL. Daily HTTP/Web and GP24 retain prior scoped PASS;
Daily overall PARTIAL/Native HOLD, Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD and
Release BLOCKED remain unchanged. No Docker/PG/server/browser/iPhone/production
execution or deployment was performed or authorized by this change.
