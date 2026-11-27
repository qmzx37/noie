# D-1 Place: Chat-Only Memory Changes

Retained Phase6 checkpoint. The later [Phase7 handoff](D1_PLACE_CHAT_COMPLETION_HANDOFF.md)
adds scoped read efficiency, corrected-report purpose binding and actual Web
correction/withdrawal verification. Original results and limits remain preserved.

Product: `1a0220eadcfb5464dd5a5dafe0320d9933adf22a`.
Base: `5cb9dd7fa837ef1aae50bbacd3ebaeefe920662a`.
Branch: `dev/noie-d1-place-experience-20261127`.
Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-experience-20261127`.

## Decision

The user withdrew the prior Place button/card UI direction. Place interactions now
use the existing chat input and ordinary assistant messages. The historical
[mobile-card checkpoint](D1_PLACE_MOBILE_APPROVAL_HANDOFF.md) and its evidence are
retained; its UI direction is superseded, not its backend memory/approval contracts.
The approved bounded chat-local scope PASSes; Place overall remains PARTIAL.

## Implemented Flow

- Ask for owned Place reports from the exact current server conversation.
- A numbered server question binds each displayed entry to an exact event.
- Search current authorized Identity candidates; equal names remain separate.
- Select an entry by a natural-language reply. The server rechecks the original
  event, Identity, source permissions, revisions and snapshot, and prepares the
  existing Action without executing it.
- The assistant describes the report, before/after and scope in ordinary chat.
- An explicit bounded approval/rejection reply references that completed server
  question. A generic affirmative is not approval. Multiple pending requests block
  unqualified approval; a request must first be selected from the server list.
- Existing User/Action lock order, confirmation digest, Executor fencing, Receipt
  and domain transaction provide the actual effect once.
- Alias, primary-name, report/evaluation correction and withdrawal reuse existing
  operations. Correction takes a standalone self-report and applies existing
  source grammar; it does not treat a quotation or model inference as fact.
- New ordinary reports and genuine preference changes keep the old Record policy.
  An expired Place dialogue reference must not block an unrelated new report.
- A completed request is read-only on lookup/retransmission. Explicit failed-action
  retry reuses the same Action. No automatic confirmation or mutation retry.

## Authority And Storage

`agent/place_dialogue.py` owns bounded command recognition and dialogue.
`Message.metadata` stores its state; the matching completed ChatRequestRecord
response binds its digest, input, response text and parent request. Only a valid
authenticated user/conversation/original can use it. Mobile echoes a server-issued
request ID, never an Identity ID, revision or approval snapshot.

Approval text is a separate actual user Message attached to the specific Action.
The confirmation lock and later effect/current-read validation check that source,
the reviewed question and digest. Editing the approval source or stored state
fails closed. Current proof checks also apply on cached response and restoration.
The final cached-input check rejects changing the conversation under the same
request ID, in addition to changing the parent question.

No model interpretation grants approval. No new Agent, DB table, Migration,
management view, menu, Place button or popup. PlaceMemoryCard and its render/callback
are removed. Daily/Schedule/dream approval UI remains. Existing low-level typed
Place backend/API compatibility is retained, not used as a new app control.

## Verification

[Portable acceptance evidence](evidence/D1_PLACE_NATURAL_CHAT_ACCEPTANCE.json)
contains source and artifact hashes, individual results and limits.

| Scope | Result |
|---|---|
| PC01-PC18 | 18 new unique RAM/ASGI PASS |
| PG01/PG02 | 2 existing directly affected recommendation/clarification PASS |
| PC01/PC11 follow-up | 2 overlapping PASS on final cached-conversation check |
| Client Mock | 6 PASS; only /chat, reference echo, no direct approval API/auto retry |
| PCHAT01 | Actual Web report, candidate, selection, natural approval; link0 ->1 |
| PCHAT02 | Actual Web exact-event relink; one current link, old link preserved |
| PCHAT03 | Corrected-place personalized proposal with exact reported preference and negative experience; refresh preserves sessions/DB, auto chat0 |
| PCHAT04 | Natural rejection, precommit failure and explicit same-Action retry; committed-response loss, refresh and explicit result readback without duplication |
| DUI01/SUI01 | Actual existing Daily/Schedule approval UI, before0 -> after1 separately |
| TypeScript / AST / diff | PASS; final mobile copy matches; existing BOM preserved |
| Actual model / iPhone / independent PG | NOT_RUN / deferred, not inferred from synthetic tests |

Chrome158.0.8127.38 headless, isolated profile, actual Expo SDK48 Web build, loopback
broker and real RAM/ASGI product paths. Synthetic principal/model routing, no real
credentials or operating API/DB. Desktop1365x1000 and mobile390x844 screenshots
inspected. New Place controls0, direct Place mutation API calls from browser0.
Workers, Chrome profiles and owned loopback servers closed after each run.

The final source differs from web-final-3/backend-final-4 only in the additional
cached conversation echo guard and its assertion. PC01/PC11 were rechecked on that
final source. No mobile/live-turn path changed. Old intermediate FAILs remain in
Temp; a bad temporary Daily origin was fixed to permitted loopback without product
changes. The copied initial build and raw failed run are retained.

## Limits And Handoff

This is a server-guided bounded conversational protocol, not arbitrary-language
approval understanding. Quoted labels and explicit numbered replies are supported;
ambiguous/free variants may need the server's exact follow-up. Normal numeric chat
is not a Place choice. Names alone do not merge Identity or establish world facts.
The original unsupported experience wording in web-attempt-3 remains unsupported;
the existing parser was not broadened to make this UI test pass.

Natural report correction/withdrawal passed RAM/ASGI; they were not separately run
as full browser scenarios. Actual model understanding and Native process restart
remain final integration work. Initial commands need the server conversation
reference. Lists are bounded (20 source rows /20 Action rows). These Place dialogue
display snapshots, including completion notices, expire after15 minutes; a fresh
request-list query is then needed. Domain history is not deleted or expired by it.
No broad language guarantee or silent retry.

Proof reads have real cost: this growing-history Web fixture had34 chat requests,
SQL110..2969/request. This is not a SQL3/cache13 comparison, production latency or
performance improvement. Safe read-scoped reuse is a potential follow-up, not
permission to remove source/revision checks.

Prior E02/PN01 string FAIL and S01/NS01/NS02 meaning PASS, S08 mismatch and rejected
parser evidence remain separate. C local closure and A-C/D1/D2 evidence are retained.
PostgreSQL concurrency HOLD / Safe Mode adoption HOLD / Behavior HOLD /
Release BLOCKED. D2 additional development and D3 remain paused. No operating
Migration, push, merge or deployment.
