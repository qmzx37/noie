# Schedule Temporal Understanding and Approval Preview

## Scope

Baseline: Phase 15.2 tree `4dc8fa1c4d40ad43b47c0dfbfeb8f19dc312722f`, 414 files,
Migration head 0030. No recurrence engine, DB model or migration is replaced.
The new deterministic API produces candidates, clarification and preview. It is
not a live-model evaluation or complete `/chat` integration. N12 remains HOLD;
operational Release remains BLOCKED.

## APIs and Lifecycle

```text
POST /schedule/interpret
POST /schedule/preview
POST /schedule/preview/prepare
POST /agent/actions/{id}/confirm
POST /agent/actions/{id}/execute
```

Interpret and preview only read. Their HTTP sessions finish with ROLLBACK, and
PostgreSQL sessions request SET TRANSACTION READ ONLY. Pure service functions
reject sessions with pending changes. They do not insert a plan or schedule.
Prepare is a separate explicit submission: it rechecks the preview, then creates
an ordinary pending Action with the preview binding atomically. It does not
confirm or execute. The existing Gateway forces confirmation and the existing
Common Executor retains leases, attempts, fencing and idempotence.

Legacy explicitly typed CRUD/recurrence clients retain their existing approval
contract. They are not silently migrated to the new preview protocol. Only
Actions submitted through prepare have mandatory preview-digest confirmation
and preview revalidation. A digest supplied for an unbound legacy Action is
rejected. New bound Actions cannot be unbound through public plan JSON.

## Temporal Contract

Inputs include user_id, request_id, text, explicit reference_at and optional IANA
timezone_name (default Asia/Seoul). An IANA zone explicitly named in text is
preserved; conflicting zones require clarification. Relative dates and omitted
years never use the host clock or UTC date as a substitute for local reference.
Actual execution separately retains the existing server-side future-time check.

Supported lexical boundaries:

- `11월 10일 오후 3시`, `2026년 12월 1일 오전 9시`.
- `오후 2시부터 4시까지`: an explicit date is still required; a common explicit
  meridiem may carry to the range end only when the interval remains increasing.
- 오늘/내일/모레; 이번 주/다음 주 (Monday-based), 다음 주 월요일.
- 다음 달 첫째 주 exposes a provisional clipped calendar-week range, but asks
  for an exact date because partial-week conventions differ. It never chooses
  an appointment on that convention alone.
- 매일; 매주 월요일; 매주 월·수·금; 2주마다 금요일; 매월 15일.
- `12월 말까지 반복` preserves the real calendar month end and asks for a missing
  frequency. Count and inclusive local until use the existing recurrence DTO.
- 이번만; 다음 주부터; 이후 전부; 앞으로 계속; 시리즈 전체/전부.

Bare 1..12 o'clock requires AM/PM; 0 or 13..23 is explicit 24-hour time. Midnight
wording such as 밤 12시 is not guessed: explicit AM/PM or a numeric offset is
requested. Numeric minute/half-hour and simple numeric durations are supported.
Only an end time, an explicit open-ended `부터`, a decreasing range, or conflicting
end/duration asks for the missing information. Otherwise an omitted end remains
unknown, preserving the existing point-conflict policy rather than inventing a
duration. Multiple old/new dates require explicit disambiguation.

Calendar operations use Python calendar/date arithmetic, ZoneInfo and the
already-pinned dateutil library. Invalid dates/leap days fail closed. A missing
monthly date is skipped when selecting an implicit recurring start using the
existing recurrence generator. A recurrence without an explicit anchor uses the
first eligible future local slot; its declared interval applies from that slot.
An explicit past date is not silently rolled into the next year/day.

Nonexistent or repeated DST local times need an explicit valid offset. Existing
recurrence fold/gap policy is unchanged; a fold=1 recurring anchor can still be
rejected by that stricter contract. A clarification answer can supply an exact
aware single-event timestamp without losing the originally reported range end.

This is a bounded Korean lexer, not general language understanding. Unsupported
expressions such as 다다음/글피/내년 are not partially interpreted as a supported
shorter token; an exact date is requested. Arbitrary locations, all linguistic
paraphrases and every complex temporal composition are not claimed supported.

## Clarification and Target Resolution

Statuses are NEEDS_CLARIFICATION, PREVIEW_READY, BLOCKED, READ_ONLY or MENTION.
Nominal reservation/addition requests may produce preview candidates, not writes.
An ordinary appointment mention produces no write plan. Query intent produces
read-only temporal routing information; actual owned lists remain the existing
GET APIs. No model call is made to manufacture missing facts.

State version schedule-clarification-v1 carries the same request ID, source text,
reference, timezone, review window and explicit answers. State is client-carried,
not a trusted server session or SourceBinding. Every target, occurrence ID and
revision is rechecked against owned active rows. Changing request identity or
reference under the old state requires a new clarification cycle. Answers can
explicitly correct fields; they are displayed again in the resulting preview.

Exact ID lookup is ownership-filtered before query limits. Title matching does
not pick an arbitrary duplicate. A named-but-absent subject cannot fall back to
an unrelated unique appointment. An unnamed, explicit date may resolve a single
eligible occurrence, but multiple roots or occurrences ask for a choice. Searches
are bounded; options include only owned structured fields, not source messages.

No scope is inferred for an ambiguous series mutation. THIS_OCCURRENCE needs its
stable original ID and exception revision; following changes require the original
cutoff slot. Previously selected fields survive later questions, but a changed
root/exception revision prompts review rather than silently refreshing consent.

## Preview Data

Version: schedule-preview-v1. The result contains operation CREATE/UPDATE/CANCEL,
target IDs and original occurrence ID, scope, timezone, exact before/after anchor,
bounded before/after samples, recurrence and termination rule, approval requirement,
conflict result/coverage, review window and fingerprint/digest.

At most 20 rows from each bounded sample are rendered. Counts distinguish all
displayable slots and active slots inside that window. Infinite total counts are
never computed. The exact change anchor is shown even when only a later part of
the range is sampled. New series previews do not pretend a simulation ID is a
persisted series or H1 Source ID.

Simulation copies plain objects and reuses the actual recurrence expander and
conflict checker. It does not mutate attached ORM entities. Cancellation reports
NO_NEW_INTERVALS, not a fabricated conflict-free future. Create/update conflict
coverage remains the explicitly approved finite window; outside is NOT_VERIFIED.
Conflicts produce BLOCKED/can_prepare=false, not silent override.

## Binding, Approval and Execution

Prepare recomputes the preview under the existing User-first write lock and
compares its digest. It then uses the existing plan persistence with a private
server capability to attach the binding before the same INSERT/commit. There is
no vulnerable unbound pending plan left by a second metadata-save transaction.

Existing Action metadata stores only version, canonical candidate, preview_digest
and arguments_sha256. Source text is not copied into metadata. The digest covers
target/source snapshots, before/after, scope, occurrence identity, conflict window,
user/request identity and canonical arguments. It is a consistency fingerprint,
not an H1 receipt or a cryptographic guarantee against a privileged DB writer.

Confirmation requires the Action's confirmation ID plus the matching preview
digest and revalidates target state, source and conflict result. Rejection remains
possible without agreeing to a stale preview. The domain executors validate the
binding envelope and recompute the preview before the first domain write. Target
revision CAS, current ownership, source and conflict checks are still enforced.
Source edits, owner/context changes, payload changes and new conflicts stop the
operation rather than rewriting consent. Results retain Common Executor semantics:
transport HTTP 200 with action.status=failed is not a successful mutation.

Applied-action replay checks the immutable approved arguments but does not require
the already-applied old revision to exist. It reuses the prior ledger/result, so
lost finalization can recover without duplicate application. All failure paths
retain transactional rollback and attempt fencing. Public JSON cannot set the
internal preview capability or Action metadata.

A structured request without a persisted Message is explicitly not a persistent
Message SourceBinding. When a Message/context is supplied, owner/role/conversation
and exact input hash are checked; prior target origin arguments/source are also
fingerprinted. Structured clarification answers are user inputs, not a claim that
every new field appeared in the first Message. Recurring AI Evidence remains OFF.

## Verification and Limits

S1-S15 use real product functions, SQLite and in-process HTTP APIs. Database table
hashes are equal across interpret/preview. Approved execution, stale revision,
wrong owner, token/digest misuse, payload/source tampering, post-approval conflict,
rollback and lost-finalize retry are tested. Existing selected CRUD/recurrence
regressions use no modified expectations. Main OpenAPI exposes the new routes.

This is not full HTTP `/chat` E2E, live authentication, live LLM meaning quality or
Native PostgreSQL acceptance. No paid calls, Docker, operational DB or deployment.
The existing 0030 head and migration files are unchanged. Separate Native approval
must cover real readonly transactions, JSONB binding persistence, atomic staging,
confirm/execute races, source changes, CAS/rollback and recovery with independent
connections. Old Schedule binaries ignore the new optional metadata; they are
not proven safe for bound-preview actions. Mixed-version execution/rollback stays
a Release gate, not solved by this latest-build validation.

Phase 15.3 closes only for this deterministic API contract. B-5 still needs Native
and integration acceptance, revision-scoped AI evidence and broader approved
chat/model/UI evaluation. Phase 15.4 requires user review; it is not auto-started.
