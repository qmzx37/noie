# Suggest Public Role Projection

Base: `72fc7ccde64a8f419eb15a27a3a7b964261a02be`.

`ProposalView` is a server-owned, non-persistent DTO. Its only values are
`content_role=proposal`, `activity_evidence=not_established_by_this_proposal`, and
`execution_authority=none`. It does not certify the body, prove an activity did
not happen, or grant an execution capability.

The chat assembly adds this view after the existing Suggest guards and before
response validation, delivery sealing and request completion. Recommendation
reads compute the same conservative role. Recommendation/Action metadata and
Receipts retain their existing storage contracts. Public Recommendation metadata
omits the internal `chat_delivery` envelope; no stored evidence is deleted.

The existing app maps the view only while displaying the server's unchanged
reply. ChatBubble validates the exact public shape and renders a read-only notice.
It adds no approval, selection, execution or domain-write callback. Actual tool
effects and user messages retain their existing presentation. Missing legacy
views are not inferred. Cached legacy chat envelopes omit the new field rather
than changing an already sealed response/hash. New replay and explicit Recovery
reuse the sealed view without generation; incomplete Recovery remains rejected.

## Offline Verification

Use an existing Python environment and existing mobile dependencies; no install,
socket, browser, Docker, external database or model call is required.

```text
python -I -B backend/evals/proposal_view_tests.py --output <new-directory> focused
python -I -B backend/evals/proposal_view_tests.py --output <new-directory> regression
python -I -B backend/evals/proposal_view_tests.py --output <new-directory> receipt
python -I -B backend/evals/proposal_view_tests.py --output <new-directory> cost
python -I -B backend/evals/proposal_view_tests.py --output <new-directory> safety
```

The `safety` group intentionally exits nonzero for the existing unsupported
backup-success premise (NL01). Keep that failure, separate from projection PASS.
Do not replace it with an expected-failure decorator or relax its assertion.
The direct false-completion guard (NL02) and current Action/Receipt checks remain.
The prior normal-report 0/8 issue is not fixed or reclassified here.

Client: create a fresh output directory with a `results` subdirectory, set
`NOIE_C_TEST_OUTPUT` and `NOIE_TEST_PYTHON` to the existing Python executable,
then run `node tests/proposalView.test.cjs` from `mobile`, followed by
`node node_modules/typescript/bin/tsc --noEmit`. The client test transports actual
noieApi calls through stdio into RAM ASGI and renders the actual ChatScreen with
host mocks. It does not mount the whole App or verify browser/iPhone layout.

SQL comparisons use the same fixtures: Behavior read 3, completed replay 13;
new publication also includes existing transaction/guard work. Latency is not a
speedup claim. Detailed output and intermediate failures remain outside Git in
the separate REPORT.txt/EVIDENCE.json directory.

Projection-only acceptance does not resolve natural-language premise leakage.
Behavior remains HOLD. Daily HTTP/Web and GP24 prior PASS scopes are unchanged;
Daily overall PARTIAL / Native HOLD, Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD,
Release BLOCKED. No deployment or execution authorization is issued here.
