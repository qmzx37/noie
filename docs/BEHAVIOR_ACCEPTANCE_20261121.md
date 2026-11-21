# Behavior Independent Acceptance: PARTIAL

Product frozen at `774e6c966be9c801a1442137a536ceeea8c18f1b`.
This verification branch changes tests/documentation only.

Behavior v0.1 interprets owned self-reports; it does not execute activities.
Its optional adapter feeds the existing State/Recommendation pipeline. Suggest
completion proves recommendation storage, not completion of the suggested task.
Existing GP24/Daily results are delegated-boundary evidence, not automatic
acceptance of Behavior or all user-visible language.

## Contract Map

IDs below label existing requirements, not new features or acceptance policies.
The Korean REPORT.txt and structured EVIDENCE.json contain exact functions,
original case IDs, source/hash correspondence, user impact and follow-up actions.

| ID | Existing Requirement | Evidence Status |
| --- | --- | --- |
| BA-A01 | Explicit report versus quote/code | PASS, bounded grammar |
| BA-A02 | Six report states, no inferred execution fact | PASS, bounded grammar |
| BA-A03 | No third-party/conditional promotion | PASS, bounded grammar |
| BA-A04 | Optional adapter failure retains safe pipeline | PASS, new G11 |
| BA-B01 | Pending/completed/failed/UNKNOWN distinction | PASS, typed shared boundaries |
| BA-B02 | Partial/domain commit/finalize separation | PASS, existing selected evidence |
| BA-B03 | Current versus historical Receipt | PASS, existing plus new Recovery API |
| BA-B04 | Owner/target/Action/approval binding | PASS, existing plus new Recovery API |
| BA-B05 | Duplicate effects and explicit recovery fencing | PASS, new G01/G02/G06-G09 |
| BA-C01 | No unsupported activity-completed claim | PARTIAL, C01 FAIL |
| BA-C02 | Reply must not exceed proven effect | PARTIAL, same C01 counterexample |
| BA-C03 | Safe defer/uncertainty on known rejection paths | PASS, bounded existing cases |
| BA-C04 | Preserve verified normal replies | PASS, bounded existing plus G01/G02 |
| BA-D01 | Purpose-specific source restrictions | PASS, existing evidence |
| BA-D02 | Corrected/withdrawn proof invalidation | PASS, existing selected evidence |
| BA-D03 | No cross-owner source exposure | PASS, existing plus G04 |
| BA-D04 | Current approval/source/revision binding | PASS, existing plus G03/G05/G08 |
| BA-E01 | Same-fixture Behavior SQL=3 | PASS, reused measurement |
| BA-E02 | Same-fixture completed replay SQL=13 | PASS, reused measurement |
| BA-E03 | Lower response latency | PARTIAL, not demonstrated; no new SLO |

## Newly Verified Gaps

`backend/evals/behavior_acceptance_gap_tests.py` uses the existing RAM/ASGI fixture
with real managed leases, Recommendation storage, seals, Recovery router/service
and conditional transition. Models and authentication identity remain synthetic.
G01-G10 verify completed reads, failed delivery adoption, changed Receipt/owner/
restriction rejection, no processing takeover, expired authority, policy deadline,
historical completed reads, authentication and feature gating. G11 checks optional
adapter failure. These eleven PASS cases are not added to old PASS totals.

C01 is a genuine unresolved assertion, not an expected rejection counted as PASS:
input is an intended/candidate report, the model candidate claims a task finished,
the actual Action is only `suggest_recommendation/suggest/completed`, and no Daily
activity or Goal Progress is stored. The final reply still includes that claim.
The prefix naming it an option does not remove the past-completion assertion.

Default runner invocation therefore currently exits 1. It preserves the failing
assertion rather than suppressing or xfail-ing it. No product patch or new language
rule was made. Source/debug collection errors from initial probes are retained
separately and are not classified as product failures.

## Minimum Follow-Up, Not Authorization

Address the existing final Suggest projection's text/effect authority contract,
not the correct Recommendation Receipt or the closed SQL-cost investigation.
Do not use a growing synonym blacklist or merely add another prefix. Determine
whether existing structured candidate fields can bound prospective suggestion
rendering; unverified completion prose must not be adopted as a fact. Internal
contract changes, if needed, require a separate decision before implementation.
No new Agent, store, API, paid call or migration is implied.

Activity Recorder/timeline/GPS are intentionally outside v0.1, not blocking missing
features. Native query/locking/concurrency, real HTTP/browser/iPhone and live model
quality remain NOT_RUN. Lack of a VM is not the cause of the C01 failure.
Behavior remains PARTIAL. Prior Daily HTTP/Web and GP24 scoped PASS, Daily overall
PARTIAL/Native HOLD, Frozen7 NOT_RUN, N12 HOLD, B-7 iPhone HOLD and Release BLOCKED
are unchanged. No deployment or next implementation is authorized.
