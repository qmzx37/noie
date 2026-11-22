# Suggest Safe Mode

Base product: `a1532238c5860aa4443fc34ccb1e2ce689d57ad1`.
Parent diagnostic: `36cd18a41fe44dff025d8976422e51d9759a2654`.

The approved policy temporarily restricts automatic publication and storage of
general free-text Suggest, even when a legitimate novel-target proposal is lost.
This is not natural-language fact verification and not an adoption of the rejected
Future Plan parser or expression experiments.

## Scope

- `_future_suggest_operation` denies general free text. Existing narrow supported
  operations and independently bound relationship paths retain their contracts.
- A shared pure argument guard covers reply validation and public recommendation
  reads. Final chat assembly converts an unadmitted candidate to the existing
  neutral deferred response; staging rechecks before any candidate persistence.
- Legacy origins and technical fallback cannot bypass candidate eligibility.
- Current cache/Recovery checks reject previously sealed unsupported candidates
  without rewriting their hashes, Receipt, response, or original stored rows.
- Recommendation and Suggest Action detail/list reads omit unsupported historical
  bodies. Action execution/confirmation state transitions are not rewritten.
- Ordinary chat without Suggest, attributed verified user reports, supported short
  suggestions, and supported technical fallback remain available in focused tests.

No API/DTO/schema/migration/agent/LLM call or automatic domain effect is added.
No environment flag silently re-enables unsupported text. Re-enabling it requires
a separately approved supported-expression/evidence contract and regression proof.

## Verification and Honest Losses

`backend/evals/behavior_safe_mode_tests.py` uses existing RAM/ASGI fixtures. A sibling
audit-root `INPUTS.json` freezes the baseline source hash and compatibility inputs.
Use a new output directory per invocation:

```text
python -I -B backend/evals/behavior_safe_mode_tests.py --output <audit-root>/<new-run> focused
python -I -B backend/evals/behavior_safe_mode_tests.py --output <audit-root>/<new-run> compatibility
python -I -B backend/evals/behavior_safe_mode_tests.py --output <audit-root>/<new-run> cost
```

Historical fixtures are generated in fresh RAM with the actual pre-policy function
read from the verified baseline, then tested under the current policy. This is
not a mocked return-True guard or a modification to actual historical evidence.
Recovery uses an aware test clock, not PostgreSQL clock evidence.

The compatibility group intentionally retains its original preserve-content
assertions: five supported novel-target/multi-step proposals become five raw FAILs
under this approved policy. Do not relabel these as proposal-quality PASS.
The original frozen 50-case corpus/runner are unchanged and run by reference.
Post-policy fixture seeds may be rejected before the target boundary; preserve
their raw ERROR and review them as HOLD, not as proven safety success.
The prior complex report 0/8 defect is not repaired by this mode.

SQL comparisons retain the same supported fixtures: read3 and replay13. There is
no speedup claim. General free-text generation is still called once to obtain the
candidate; withholding it is a safety restriction, not a new recommendation engine.

Safety-mode acceptance is restricted to approved isolated checks. Behavior remains
HOLD. Daily HTTP/Web and GP24 prior PASS scopes, Daily PARTIAL/Native HOLD,
Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD and Release BLOCKED remain unchanged.
No deployment, merge, or execution authorization is issued by this document.
