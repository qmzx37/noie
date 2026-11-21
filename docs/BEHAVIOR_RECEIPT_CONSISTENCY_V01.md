# Behavior, Action And Final Delivery Consistency

Base: `c812f0c9a92ddd9444828b306773daca5a62aea3`. Its quotation and source-use
restriction ancestors are retained. No branch merge, schema, new API or language
pattern was added.

## Actual Boundaries

Behavior interprets owned user reports; it does not execute Actions or consume
Receipts as performance evidence. Existing approved effects are presented through
the Action/card boundary. The Behavior-fed `/chat` path stores a Suggest result,
not the suggested real-world activity. These meanings must stay separate.

## Proven Defect And Minimal Repair

The completed duplicate-chat path checked Daily/source authority but did not call
the existing completed Receipt verifier. A stored Suggest Action changed to failed
still returned the old reply with 200. Seven synthetic contradictions reproduced
against the original product: status, owner, source target, Action identity,
effect ID, candidate payload, and missing Receipt.

`chat_persistence_service._wait_for_existing_request` now requests Receipt checking
through its existing source snapshot helper. The same query loads the assistant
entity and epoch; ownership/content checks remain fail closed. The completed
verifier performs the existing authority check once using that server snapshot.
Contradictions map to the existing 409/new-request contract, without execution,
republication, repair, or rewriting the historical completed response.

`recommendation_service.verify_completed_sealed_chat` additionally requires the
current effect ID and arguments to match the stored binding. An assistant marked
with a Recommendation cannot become an unbound success when its Receipt goes
missing or changes targets. `_bound_chat_pairs` can load both entities in the same
query; its default identifier-only writer contract remains compatible.

The existing managed Recovery caller uses the same strengthened verifier. Its
lease, adoption and retry policy are unchanged. The language guard from the prior
commit and all GP24/Daily execution policies are unchanged.

## Verification And Cost

`backend/evals/behavior_receipt_consistency_tests.py` reuses the prior guarded
memory-ASGI chat fixture and existing GP24 RAM fixture. AR01-AR11 verify current
Receipt replay, seven contradictions, unbound reports, read-only validation and
cost. AE01-AE11 verify explicit approval, failure, partial effects, separate domain
commit/finalize, explicit retry, UNKNOWN observation, historical Receipt, wrong
approval/owner, source redaction and changed confirmation ID. These are selected
existing boundaries, not a full GP24 rerun or new coordinator.

Final focused run: 22 PASS. Prior reply-boundary regression rerun: 19 PASS,
separately counted. Controlled models/auth/providers are not live service evidence.
UNKNOWN is an observation failure after an authorized attempt; finalize failure
is an injected function failure, not uncertain PostgreSQL COMMIT/server failure.

Same-fixture SQL: Behavior read 3 -> 3; first synthetic chat 282 -> 282;
completed duplicate ASGI request 10 -> 15. Five extra reads validate the current
Receipt/associated source. An intermediate implementation used 21 queries;
reusing the source epoch and joined entities removed redundant checks/loads.
The duplicate request includes the original rolled-back unique-claim INSERT;
the Receipt validation itself has zero DML and creates no duplicate effects.
No extra model call, cache-wide invalidation or background job was added.

## Handoff

REPORT.txt/EVIDENCE.json in `noie-c-behavior-receipt-consistency-20261121-1` preserve
before/after failures, individual observations, measured costs and file hashes.
Only product, reusable tests and this handoff are committed. Old evidence and
user work remain untouched.

Behavior remains PARTIAL; these results do not establish arbitrary free-form
natural-language correctness, live PostgreSQL/HTTP/UI/iPhone behavior, or all
managed Recovery races. Daily HTTP/Web and GP24 retain their prior scoped PASS;
Daily overall PARTIAL/Native HOLD, Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD and
Release BLOCKED remain unchanged. No execution authorization or deployment follows.
