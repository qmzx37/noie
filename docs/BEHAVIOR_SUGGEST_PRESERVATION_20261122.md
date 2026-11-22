# Behavior Suggest Preservation

Base: `009b026629f1a49da033046bf0c725012ddb29c6`.
Branch: `dev/noie-c-behavior-suggest-preservation-20261122`.

## Product Boundary

Only `backend/lv4_production_service.py` changes product behavior.
The former short activity-name grammar rejected legitimate detailed future
proposals. `_behavior_suggest_operation` retains that grammar and delegates
unmatched prose to a bounded sentence-level future-proposal grammar.
Targets are not restricted to activity names or the request's sample sentences.
Every clause must satisfy the proposal boundary; mixed completed assertions,
past assertions, and tested unsupported state premises remain deferred.

`_proposal_claim_text` treats explicit object-marked inline code as an argument
for claim checking only. The original displayed/stored proposal is preserved.
Code is not executed or interpreted as performed-activity evidence.
Free model rationale is still replaced by the existing neutral projection.
The same helper is used by existing fallback, publication, replay, and Recovery
validation. No domain effect, authorization, Receipt, or Migration is changed.

`_run_pipeline` binds already-read performed reports to the current owned
message and reviewed decision fingerprint. `_owned_report_reply` reuses the
existing BehaviorSpecialist, requires full candidate coverage and the same
reported target, and returns only an attributed acknowledgement. It does not
execute an Action or independently certify a real-world activity. It does not
add persistent authority metadata. Missing or mismatched authority fails closed.

## Evidence

External artifacts (not committed):
`C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-suggest-preservation-20261122-1`.
See `REPORT.txt`, `EVIDENCE.json`, and the original indexed test outputs there.

- Pre-change actual RAM/ASGI: F01/F04 failed; exact former S09 input F11 failed.
- Final new contracts F01-F16: 16 PASS.
- Original completion and Recovery acceptance C01/G01-G11: 12 PASS.
- Suggest authority S01-S11: 11 PASS.
- Reply safety BR contracts: 19 PASS.
- Selected current Receipt/effect contracts: 13 PASS.
- Selected latest-revision/withdrawal contracts: 2 PASS.
- Cost suite: 7 PASS, including RC01 measurement; separate overlapping suites,
  not a sum of unique contracts or a single end-to-end execution.

Old S09 asserted the intentionally conservative over-deferral. It is explicitly
superseded by preserving the proposal with Suggest-only storage and zero
Daily/Goal Progress effects. Original C01 and other safety expectations remain.
Intermediate state-premise, copular-premise, and inline-code false-positive
failures are preserved, not removed from the evidence history.

SQL in the same RC01 fixture stays 3 (Behavior), 280 (full synthetic chat), and
13 (completed replay). Replay invokes no model. Timing improvement is NOT
established; the report includes sample sizes, ranges, and dispersion.

## Acceptance And Limits

Tested normal proposals and original completion safety: PASS in RAM/Mock/ASGI.
BA-C04 improves but remains PARTIAL outside the bounded supported grammar.
Other languages, arbitrary paraphrases, factual presuppositions, and quoted
forms are not exhaustively certified. This is not a general semantic verifier.
An attributed report is not independent proof of actual activity completion.
No real model, socket server, browser, PostgreSQL, Native, or iPhone was run.
Behavior overall remains PARTIAL; no new latency SLO or release criterion is set.

Next priority: a held-out boundary corpus through existing projection paths,
then assess an existing-call structured proposal interface only if evidence
requires it. Do not grow a completion-synonym blacklist or reopen Receipt SQL
optimization. Actual display verification requires separate execution approval.

Daily HTTP/Web and GP24 prior PASS are retained. Daily overall PARTIAL,
Native HOLD, Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD, Release BLOCKED.
No deployment before A/B/C/D completion.
