# Initial Product: Limited Policy Acceptance

Decision date: 2026-12-04 KST. Authority: the user's explicit approval in this
session. Product: `959bd7776cadc0627505ed4b958fbce2567b49bd`.
Evidence baseline: `4d79fea6ccb68357dfd845d11cf6c827c48cc3e7`.
This is a documentation-only decision, not a product repair or new runtime PASS.

## Accepted Scope

| Area | Initial-product decision | Technical evidence and remaining limitation |
| --- | --- | --- |
| Safe Mode | POLICY_ACCEPTED_LIMITED: accept present safety and expression restrictions. | Existing source-bound expression profiles and deny invariant are retained. Static source equality is not new runtime validation. Unsupported legitimate expressions remain unsupported; original FAILs remain. Restrictions are not declared permanent; improved coverage remains follow-up work. |
| Behavior | POLICY_ACCEPTED_LIMITED: incomplete historical evidence remains Recovery 409. | The original case had incomplete evidence, complete grounding and a policy present. Complete-material Recovery/report acknowledgement remains supported in its verified scope. Missing historical dependencies and Receipts are not reconstructed; incomplete-history recovery is not implemented or newly PASS. |
| Object | POLICY_ACCEPTED_LIMITED: unverifiable legacy chains are audit-only, excluded from current reasoning. | OL01/02 reject read/reuse/change against the tested missing request hash; OL03 preserves an independent valid chain. Original rows/audit remain. No inferred hash, backfill or certification of actual legacy user data. Legacy compatibility/re-attestation remains unsupported. |

The initial adoption-decision gates for these three exact restrictions are resolved
by policy acceptance. Their historical HOLD records are not rewritten. This does
not discharge broader unsupported-capability HOLDs, turn any FAIL into PASS, or
authorize release. In particular, Behavior recovery with missing historical proof,
Object legacy compatibility and sealed shared-response partial reuse are not
declared technically complete.

Evidence reused, not rerun: [contract review](evidence/residual-hold-contracts-20261204/CONTRACT_REVIEW.json),
[scope and original failures](evidence/residual-hold-contracts-20261204/REPORT.txt),
[checks](evidence/residual-hold-contracts-20261204/CHECKS.json).
OL first run was 2 PASS/1 fixture FAIL; OL03 alone subsequently PASS. These are
three unique final local contracts, not a new single-run 3 PASS result.

## Residual Release Disposition

Integration remains **PARTIAL / Release BLOCKED**. These approvals do not resolve:

- Concrete Place personalization: `corrected-place-purpose-experience` remains
  FAIL. Actual call 559 chose a typed question with `place_suggestion=null` despite
  receiving the corrected Identity and relevant experience. No concrete suggestion
  was then suppressed by Guard; no new product defect is established here.
- C-3 original live evaluation: HOLD/NOT_RUN. B13-C01/02/03 were found, but all use
  the same generic question with different injected candidates. Discriminating
  original context/action expectations are missing. Original literal 3 FAIL and
  approved controlled semantic 3 PASS stay separate.
- Existing useful-judgment acceptance debt remains: `Relationship-current-choice`
  and Object `corrected-experience-judgment` FAIL (safe clarification is not the
  required concrete comparison/alternative). No additional user acceptance of
  these functional losses is inferred from the three policy decisions above.
- Independent actual-model critical/comparative reasoning and new matched
  baseline comparison remain NOT_RUN. Product Critic/Arbitrator are bounded,
  OpenAI-free reviewers by [LV4_SPEC](LV4_SPEC.md); no new LLM Agent is required or
  authorized. These are unproven intelligence claims, not a proved adapter bug.
  Existing exploratory IC01 A/B PASS and IC02 A/B full-rubric FAIL are retained;
  later NOIE fixes do not establish contemporaneous comparative superiority.

Previously verified native PostgreSQL residual concurrency 13 PASS, focused
regression 5 PASS and scoped iPhone authentication/offline evidence are reused.
They supersede older NOT_RUN entries only for their exact executed scopes, not
all PostgreSQL/native/production acceptance. No new operating readiness or
deployment approval is inferred. [PG evidence](evidence/pg-native-residual-20261204/REPORT.txt),
[actual evaluation disposition](evidence/ad-residual-disposition-20261202/REPORT.txt),
[actual case assessments](evidence/ad-consolidated-intelligence-20261202/ASSESSMENT.json).

## Minimum Further Evaluation and Cost Basis

**Proposal only; paid execution is NOT authorized.** No old budget balance is
allocated. Estimates below reuse preserved measurements/reservation arithmetic,
not a newly queried vendor price or invoice. Do not retry until a lucky PASS.

| Target | Minimum next scope / prerequisite | Historical estimate / proposed reservation |
| --- | --- | --- |
| Place | One exact existing failed case, only after an approved change or explicit evaluation decision; freeze original input and assertions. | Observed sample: 12 API / 7 generations, upper USD 0.08461629. Existing conservative complete-case proposal: max 20 API including counts / 10 generations, 1,169,408 counted/reserved input, 81,920 output reserved, increment USD 1.29288192. Not guaranteed to pass. |
| C-3 | First recover discriminating original context, or separately approve new labeled criteria/inputs; originals remain HOLD. No paid requests before that decision. | Preparation now USD 0. Historical three-case planning estimate: 42 API / 21 generations, input 210,000, output reserve 172,032, USD 0.22564080 after known counts. Not a dispatch ceiling. If three separate 10-generation pools fit frozen inputs, conservative maximum would be 60 API / 30 generations / USD 3.87864576; recalculate after context freeze. |
| Independent model reasoning | Define evaluation-only claims/expected judgments first; no production Agent changes. Optional minimum exploratory boundary probe: one existing frozen Critic error-discovery case plus one Arbitrator comparison case, not a complete intelligence certification or new release condition. | Two generations plus two count requests = 4 API. One complete two-generation pool reserves input 653,312 and output 16,384: USD 0.67381248. This is a conservative proposal, not observed usage or a full comparative benchmark estimate. Additional contrasts require separate scope/budget. |

Reservation formula, from the preserved [pool](evidence/ad-residual-intelligence-20261202/runners/reservation_pool.py):
for a complete pool of G generations, input reserve = G * (31744 + 32768) + 524288;
output reserve = G * 8192; upper USD = (input * 0.99 + output * 1.65) / 1,000,000.
API includes token counts, not just generation. Reusing this arithmetic does not
grant permission to dispatch or lower source/ownership/revision/safety checks.
The Place [original estimate](evidence/ad-residual-disposition-20261202/EVIDENCE.json)
and historical [plan](evidence/ad-consolidated-intelligence-20261202/APPROVED_PLAN.json)
remain source records. No single executable total is claimed while C-3 context
and independent-evaluation scope are unresolved.

## Change and Cost Record

No backend/mobile changes; no model, DB, device or runtime test repeated. Only
documentation integrity/source checks apply; runtime/TypeScript reruns are NOT_RUN
and unnecessary for this docs-only change. New API 0; new cost USD 0; no credential
lookup, operating access, push, merge or deployment.
Ledger unchanged: 576 API / 307 generations / 4,167,376 counted-reserved input /
conservative upper USD 4.24811904; original 401 reservation retained. Preserved
response-usage price calculation USD 0.08792306 is **not an invoice**.
See [ledger summary](evidence/ad-residual-intelligence-20261202/BUDGET_SUMMARY.json)
and [structured decision](evidence/residual-hold-contracts-20261204/INITIAL_ACCEPTANCE.json).
