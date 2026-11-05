# Schedule Chat Integration: Phase 15.4

## Scope

This is a deterministic HTTP `/chat` adapter, not a new model or recurrence
engine. It reuses Temporal Resolver -> Interpretation -> Preview -> Gateway ->
Confirmation -> registered Schedule executor. No migration is added; head
remains `20261102_0030`.

Schedule chat turns do not call a model, personal Context Provider, memory
retrieval, or background Schedule planning. Unsupported temporal phrases ask
for clarification rather than invoking an uncontrolled generation fallback.
The old unbound background Schedule plan path is intentionally retired;
non-Schedule Record tools keep their existing background behavior. Explicit
legacy Schedule APIs remain available under their existing approval contract.
The entry gate is conservative: a temporal word plus an appointment noun alone
does not replace an ordinary emotional conversation with a Schedule reply.
Explicit supported commands and clock-bearing Schedule mentions enter the
adapter; unsupported language understanding is not claimed.

## Connection Matrix

| Boundary | Status |
| --- | --- |
| Actual FastAPI `/chat`, H2 user/request/Assistant persistence | IMPLEMENTED |
| CREATE, READ, UPDATE, CANCEL and recurrence scopes | IMPLEMENTED for existing deterministic grammar |
| Saved origin, explicit reference time, clarification answers | IMPLEMENTED |
| Side-effect-free preview, bound pending Action | IMPLEMENTED |
| Explicit approval, latest revision and conflict revalidation | IMPLEMENTED |
| Registered Tool Gateway and executor | IMPLEMENTED, reused |
| Stored State / Relationship personalization | NOT_SUPPORTED |
| State PRODUCT_USED x Relationship mixed H1 | NOT_SUPPORTED |
| Schedule H1 SourceBinding and sealed recommendation Receipt | NOT_SUPPORTED |
| Edited single / recurring occurrence AI Evidence adoption | NOT_SUPPORTED |
| Schedule failed-only sealed-recommendation Recovery | NOT_SUPPORTED |
| Live model, native PostgreSQL, browser/frontend | NOT_RUN |

`SourceBinding.domain` has no Schedule profile. A current operational Schedule
row, or a presentation hash, is not an H1 SourceBinding. Direct owned-data READ
is allowed without calling it AI Evidence. Existing recommendation source
eligibility still excludes edited/cancelled Schedule rows; no old creation
Evidence is attached to updated or recurrent data. No MODEL_REPORTED_USED or
PRODUCT_USED attribution is manufactured. Unsupported personal profiles return
NOT_SUPPORTED without querying private State/Relationship tables.

## `/chat` Contract

All turns use an authenticated owner and a new `request_id`. Continuations use
the original `flow_id` (original request ID) and `origin_message_id`. The server
rechecks the original owned user Message, conversation, input hash, source-use
policy and completed original request before each continuation. Without an
explicit reference time, the persisted original user Message timestamp is the
reference; subsequent turns cannot replace it. The resolver uses the explicit
IANA timezone, defaulting to Asia/Seoul, not the UTC calendar date.

1. ROUTE: submit the natural-language request. Optional `schedule` fields:
   `reference_at`, `timezone_name`, `review_from`, `review_to`. A plain Schedule
   request can omit `schedule` entirely. A mention does not create a plan.
2. CLARIFICATION: send `schedule.phase=ROUTE`, origin identifiers,
   `schedule.state` from the result, and typed `schedule.answers`.
   Exact standalone AM/PM answers are also supported. The existing resolver
   determines required target/time/scope fields; this is not general multi-turn
   language understanding.
3. SUBMIT: send the returned candidate and preview digest with origin IDs.
   This stores only an approval-bound pending Action, not a Schedule change.
4. APPROVE: send the returned `action_id`, `confirmation_id`, `preview_digest`
   under `schedule.approval`, with phase APPROVE and the origin IDs. Generic
   conversational assent never executes. Explicit rejection text is rejected.

Example continuation envelope (values must come from the real preview):

```json
{
  "text": "Approve the displayed operation",
  "request_id": "<new UUID>",
  "schedule": {
    "phase": "APPROVE",
    "flow_id": "<original request UUID>",
    "origin_message_id": "<original user Message UUID>",
    "approval": {
      "action_id": "<returned Action UUID>",
      "confirmation_id": "<returned confirmation UUID>",
      "preview_digest": "<returned 64-character SHA256>"
    }
  }
}
```

The example is a protocol shape, not executable UUID values. Approval authorizes
only the displayed exact payload. Prepare/confirmation/execution still run the
existing source, owner, scope, revision and finite-window conflict checks.

Schedule responses contain `schedule` and `analysis_status=NOT_RUN`, with
`analysis=null`. They do not invent Emotion/State scores. Ordinary chat JSON
omits the new fields and remains byte-equivalent at canonical JSON level to
the frozen prior ChatResponse schema, preserving old H1 response digests.
Clients must handle the Schedule union, structured preview, pending approval
and nullable analysis. Existing browser rendering is not verified here.

## Direct Reads and Caches

READ uses current owned Schedule and expanded occurrence services with their
existing bounded windows. At most 20 rows are returned; truncation is explicit.
Rows retain revision/original occurrence identifiers and a presentation hash.
`read_window.observed_at` denotes the flow reference, not an H1 capture time.
These rows are not sent to a model or adopted as recommendation Evidence.

The H2 cache is historical output, not a fresh read. Reusing a completed
request ID returns its original response. A new request ID is needed for a new
read. A full Schedule-turn fingerprint prevents different structured approval
metadata from reusing the same request ID and text. Existing completed-response
cache policy is not redesigned or claimed to retroactively revalidate access.

## Transactions and Recovery Limit

The scoped ContextVar guard applies only inside Schedule chat processing and
checks the current H2 Request fence at existing write/commit boundaries, with
User -> Request -> Action lock order. Other domains see no new fence. The
existing Action attempt fence, preview digest and Schedule revision checks are
retained. Stale chat epochs cannot commit a Schedule domain write.

Schedule domain/ledger commit, Common Executor Action finalization and final
Assistant/request completion remain separate transactions. A failed domain
write rolls back its Schedule and mutation ledger. If an approved Schedule
commit succeeds and Assistant storage subsequently fails, the approved change
is retained, the chat request becomes failed, and no Assistant is stored.
This is NOT cross-domain atomic rollback. A new chat request with the same
bound completed Action retrieves the existing result without applying the
operation twice. A lost Action finalization uses the existing mutation ledger
idempotency path. It is not automatic Schedule H1 Recovery.

Do not enable automatic Schedule failed-only handoff under the sealed
recommendation Recovery engine without a separately approved Schedule H1
profile and the necessary native atomicity verification.

## Verification and Next Gate

`backend/evals/run_schedule_chat_tests.py` exercises the real FastAPI ASGI,
SQLite persistence, H2 leases and registered executors. AuthPrincipal is
synthetic; live token verification is NOT_RUN. Models/private providers in
Schedule turns are tripwires, not successful mock replacements. The ordinary
chat regression uses synthetic model outputs, clearly separated.

The legacy schema serialization check runs the unmodified frozen Phase 15.3
ChatResponse in a separate process. Keep that frozen candidate alongside the
test workspace for this historical compatibility assertion.

Native approval is still needed for independent connection Request/Action
locks, concurrent confirmation/execution, CAS/fencing, process interruption and
commit failures. No SQLite result is a PostgreSQL concurrency PASS.

B-5 remaining work is the originally scoped final integration: safe Schedule
AI Evidence profiles if required, verified State/Relationship personalization
without mixed-profile bypass, real-model evaluation under separate approval,
native persistence checks, frontend approval handling and full `/chat` E2E.
This phase does not redefine the complete B-5 exit criteria. N12 remains HOLD;
operational Release remains BLOCKED. No next phase starts automatically.
