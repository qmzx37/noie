# Behavior Final Reply Safety

Base: `dacda001b9c3399ecd546634dcac5a6c8ba13974` (includes source-use
restrictions and formatted-quotation abstention). No branch merge is needed.

## Defect And Scope

The actual RAM-backed `/chat` route accepted a synthetic recommendation containing
an explicit execution-completed claim. Behavior classified the input as intended,
not performed. Only a Suggest Recommendation was stored, but the final candidate
claimed execution. Labeling a sentence as an option did not remove that claim.

`lv4_production_service._claims_execution` now rejects bounded, explicit affirmative
execution/storage/completion assertions before publishing a Suggest reply. The
same check applies to clarification/no-recommendation projection and technical
Lv3 fallback approval. Rejection uses the existing `VALIDATION_REJECTED` decision
and defer message, without creating a recommendation or activity Action.

This is a conservative language guard, not general semantic verification. It does
not establish real-world performance, infer approval, or authorize execution.
Reported subordinate speech, negative forms and questions are distinguished in
focused tests. Other paraphrases/languages and non-Lv4 legacy free-form replies
remain outside the proven completion-claim coverage.

## Reproducible Free Verification

Use the existing prepared Python environment; no installation is required:

```powershell
& '<existing-venv>\Scripts\python.exe' backend/evals/behavior_reply_safety_tests.py --output '<new-evidence-directory>'
```

The runner uses real Behavior/State/Recommendation/Critic/Arbitrator, Suggest
registration/executor, Receipt validation, chat persistence, and FastAPI ASGI.
Only model generation, unrelated context providers, authentication identity and
queued post-response jobs are controlled synthetic boundaries. No server socket,
browser, paid model, non-RAM DB, or production environment is used.

Contracts BR01-BR19 cover self-report/quote separation; unexecuted completion
claims; pending/failed/UNKNOWN results; domain-success/finalize-failure separation;
partial pipeline; duplicate delivery; source restrictions and ownership; changed
Receipt/source; negative/question forms; clarification/fallback; SQL measurements.
UNKNOWN is an injected observed executor outcome, not an uncertain server COMMIT.
Finalize failure preserves one domain Recommendation, rejects chat publication,
and the same failed chat request explicitly retried returns 409 without duplication.

The baseline's 3-query Behavior read remains 3 queries with zero DML. The full
synthetic chat path is separately measured at 282 queries before and after; this
includes fixture timestamp alignment and is not a general production budget.
Original failures and diagnostic harness errors are retained outside Git.

## Boundaries And Handoff

Action/Receipt/approval/ownership guards and transaction policy are unchanged.
Daily revisions, Goal Progress, GP24, Behavior interpretation, recommendation
algorithms and models/migrations are unchanged. Three existing Daily-derived
provenance regressions verify stale correction/withdrawal proofs and chat reuse
remain rejected; they are separate from BR01-BR19.

The detailed Korean REPORT.txt and raw EVIDENCE.json are in the isolated
`noie-c-behavior-reply-safety-20261121-1` evidence directory, not in this commit.
Behavior remains PARTIAL. Real PostgreSQL, localhost HTTP, browser and iPhone
verification were not run. Daily HTTP/Web PASS, Daily overall PARTIAL/Native HOLD,
GP24 prior scoped PASS, Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD, and Release
BLOCKED remain unchanged. No deployment is authorized.
