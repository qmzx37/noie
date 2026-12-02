# A-D Integration Phase 2: Model Capacity, Memory and Emotion

2026-11-30 KST. **Integration PARTIAL; Release BLOCKED.**

Product remains `03f95fff07066ad81a7599475b44bbdc023154cb`.
Starting handoff/HEAD: `bb4f50d85effafd2964cab270b68136befecb4cf`, clean; product ancestry verified.
Worktree: `C:\Users\qmzx3\noie-worktrees\ad-integration-20261130`.
Branch: `dev/noie-ad-integration-20261130`.

This phase executed actual bounded model diagnostics, not just a source audit.
No safely demonstrated product-code defect was established that could be fixed
without disguising model limitations or weakening the approved contracts. No
product/prompt/schema/timeout change or formal product commit was manufactured.
Model environment and actual intelligence remain incomplete, not accepted.

[REPORT](evidence/ad-model-memory-emotion-20261130/REPORT.txt),
[EVIDENCE](evidence/ad-model-memory-emotion-20261130/EVIDENCE.json),
[PG Approval Plan](evidence/ad-model-memory-emotion-20261130/PG_APPROVAL_PLAN.json).
Original phase1 evidence is unchanged. New freezes, actual model outputs, both
runtime logs, process cleanup, token accounting and diagnostic scripts are retained.
`SERVER_STDERR.raw.json` archives preserve the original log bytes in base64, with
byte count/SHA256; decoding `data` restores trailing spaces and CRLF exactly. Raw
Temp logs remain untouched. This avoids normalizing evidence to pass whitespace checks.

## Current Model Environment

- RTX4060 Laptop GPU:8188MiB total,7957MiB free, driver560.94 at inspection.
  RAM33271672KiB total;15263732KiB free after cleanup.
- The three directly installed GGUF files, including both8-axis merged variants,
  declare8192 context. The inspected HF merged config also declares8192 and
  default RoPE. Base GGUF SHA256 matches phase1. No metadata/RoPE override used.
- Both installed llama-server binaries expose no GPU device. Actual server7492
  logs explicitly report no usable GPU; CPU execution is not GPU offload PASS.
- LM Studio CUDA binding files exist, but `lms runtime ls` could not contact its
  service at127.0.0.1:1234. The query exited; no model was loaded or runtime/profile
  selected/downloaded. A safe running GPU endpoint was **not verified**, not proved
  impossible. The existing LM Studio application/profile was not launched/modified.
- NOIE source defaults to the configured `gpt-6-luna` Responses label and associated
  reasoning policy. This is a product configuration fact, not proof of an available
  operating service/model. Local8B inference is a separate isolated override. No
  operating credentials or external endpoint were tested.

The diagnostic changed only temporary runtime threads16(default in phase1) to8,
batch threads8, and bounded prompt-cache RAM1024MiB. Context8192, one slot,
loopback18362, offline/no-context-shift and all product text/schema/caps remained.
It did not solve latency and was not adopted as a new product runtime default.

Actual resume-run model working set was8.50GiB ready,9.40GiB peak,5.30GiB private
afterward. No allocation/OOM error was observed; this does not prove spare VRAM or
future larger-context feasibility. A same-architecture estimate for17869 tokens
would need about2.18GiB f16 KV plus4.58GiB Q4 weights and additional buffers/driver
memory. This is a conditional resource estimate, **not permission or model support
for expanding this8K model**, nor a guarantee for a different architecture.

## Exact Token Accounting

| Input | System | User Payload | Template/Special Delta | Server Input | Output Cap | Full Reservation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen routing, empty Memory |9580|82|15|9677|8192|17869|
| Original Emotion |4861|30|14|4905|8192|13097|
| Original Memory MR01 | measured actual usage | | |593|8192|8785|
| New-expression Memory MR02 |176|403|15|594|8192|8786|

`/tokenize` of the applied template without an extra BOS reports one fewer token
than the actual server input. Standalone JSON field counts must not be blindly
summed. Token accounting preserves these raw counts and both definitions.

The routing JSON schema has4173 standalone tokenizer tokens, Emotion227 and
Memory177. In this runtime they are grammar parameters, not assumed extra prompt
text. Both full routing controls, schema present/absent, returned400 with exactly
9677 input tokens. Removing safety schema would not solve this measured overrun.

The frozen routing payload contains current source, empty Memory, security note
and unknown-timezone/time context; it has no specialist/Evidence records. It is
not the maximum rich Recommendation/task-planning payload. The17869 budget is
only this fixture's lower bound for preserving the full existing output cap.

No exact duplicate nonempty instruction lines were found in either complete
system prompt. Similar definition/calibration/example clauses are not proved
redundant. Repeated schema shapes at independent validation positions cannot be
deleted merely because their text resembles another field. No prompt/schema or
required evidence was removed, and no input-cost reduction is claimed.

## Memory: Original Failure Preserved

MR01 uses the **identical complete model request** from phase1, not merely the
same short query. All five original candidates and the original Assertion remain.
The model chose irrelevant guitar25-minute memory24 at0.8 together with useful
quiet-writing preference25 at0.7. Original Assertion remains **FAIL**.
MR02 changes only the current query to a new writing/preparation expression;
the same candidates yield memory25 only: **PASS of that comparison**, not a fix.
No seed/temperature change, retry-until-PASS or answer label was introduced.

| Cause | Finding in This Fixture |
| --- | --- |
| A Missing relevant candidate | Excluded: original21/25 were supplied |
| B Missing relevance information | Literal writing/quiet purpose and contrary examples were present; prompt forbids word overlap alone |
| C Source/Identity binding | No invented/changed ID observed; actual DB/Identity ownership is outside this component probe, not newly PASS |
| D Model relevance error | Supported: raw model explicitly justifies unrelated guitar by25-minute similarity |
| E Parse/application error | Excluded for these outputs: replay through existing decoder exactly preserves raw selected IDs/scores |
| F Revision/permission/time | Not exercised by this direct component; accepted earlier contracts remain, no new PASS/waiver |

There is no general server proof that a model's0.8 relevance is semantically
correct. Removing all Object memories, filtering this sentence/numeric phrase,
changing0.55/topK4/candidate25 or supplying the expected IDs would mask rather than
fix the observed model failure. No such change was made. Full NOIE judgment and
its Critic/Arbitrator treatment of this context remain NOT_RUN.

## Emotion: Timeout Is Not Meaning Evaluation

The ready model took3.524s to start; the original actual product call still failed
at60.872s. Server task had processed4096/4905 input tokens when cancellation was
logged. No competing model task or server loading belonged to that60-second call.

A fresh server started in3.493s for a bounded180-second diagnostic. It reused the
captured original request, schema and8192 output cap, with explicit cold-prompt
runtime setting `cache_prompt=false`. It reached prompt-done4905 but was canceled
at180.221s with no extra decode token recorded at release. No complete JSON or
Emotion result was received. Semantic evaluation is **NOT_RUN**, not PASS or an
emotion misclassification. Logs do not provide an exact split between final
prefill, first-token/grammar latency and any unobserved sampling; no termination
or grammar bug is asserted without evidence. Product timeout stays60 seconds.

The dominant observed limitation is CPU prefill/first-result latency, not missing
model files, startup, a demonstrated OOM, output parser or a proven infinite-output
condition. The8-thread experiment did not fix it; no further timeout extension or
repeated generation was used to obtain success.

The first diagnostic wrapper stopped on a console encoding error after recording
the60-second failure. It cleaned up both owned processes. The preserved failure
was reused instead of repeating it; a corrected wrapper performed the unfinished
diagnostic/Memory/token work. A latent runner-only assumption that Emotion returns
a Pydantic object was also corrected: its actual contract is a TypedDict. No model
completed that branch, so no earlier timeout was retroactively relabeled success.
Eight offline artifact/decoder/AST checks PASS; these are **not intelligence PASS**.

## Calls, Cost and Product Boundaries

Two actual Memory calls completed: MR01593/121 tokens,38.037s wall;
MR02594/52 tokens,14.215s wall. Corresponding model eval logs report24.676s and
13.781s; residual queue/transport/cache/cancel overhead is not precisely separated.
MR02 reused a192-token prefix; its latency is not a cold-input benchmark. Earlier
phase1 Memory output was54 tokens versus MR01's121, and runtime/caching differed:
no speed improvement or regression percentage is inferred.

Across both runs there was one product Emotion request, one wrapper-aborted
diagnostic attempt, one bounded180s diagnostic and two Memory requests. Two
additional routing HTTP controls rejected before generation. Tokenizer/metadata
requests are not semantic model calls. DB SQL0 and no DB writes in this component
scope; this is not a new `/chat` SQL result. Prior44/44 and18/18 remain their exact
upstream-error fixture, never compared to normal SQL991.

Full `/chat` Place reevaluation, full A-D cooperation and basic/context/NOIE
comparison remain NOT_RUN: current supported capacity still cannot run the entry
contract. Original Place functional FAIL and all historical NOT_RUNs are preserved.
Chrome/TypeScript not rerun: no product response/restoration/mobile code changed.
No existing H12/general regression suite was repeated.

## PostgreSQL Approval Required

Read-only current context is `desktop-linux`, endpoint
`npipe:////./pipe/dockerDesktopLinuxEngine`, currently missing. No psql/pg_ctl in
PATH or PostgreSQL Program Files directory/process observed in the inspected
scope. Proposed15432 and diagnostic18362 had no listener after cleanup. No DB
connection, engine startup, container/schema/volume operation or Migration ran.

The exact proposal is [PG_APPROVAL_PLAN.json](evidence/ad-model-memory-emotion-20261130/PG_APPROVAL_PLAN.json):
new container `noie-ad-pg-20261130`, new internal network and new dedicated volume,
host bind127.0.0.1:15432; clean and0033-upgrade synthetic databases through0035;
fresh image/target fingerprint checks, allowlisted runner, distinct backend PIDs,
real overlapping transactions, approval/Receipt/Recovery and ownership constraints.
Only a freshly verified already-cached image is proposed; no pull is implied.
Preserve existing schemas/volumes/evidence. Export synthetic results, stop only
task-owned container and retain new data for review; deletion needs approval.

Next decisions: approve a genuinely isolated full-budget-capable model/runtime
environment (new download or external/paid endpoint is **not** approved), and
separately approve this PG execution plan. GPU alone does not expand model context;
an8K model with a faster runtime still cannot handle this routing input.

No new product commit. Documentation/evidence is committed separately. Existing
A-D/H12 local closures, original FAILs, Object compatibility, PostgreSQL concurrency,
Safe Mode, Behavior and shared-response partial reuse HOLD remain. No iPhone,
production connection/Migration, download, external data transfer, push/merge/deploy.

## Approved Execution Follow-up (2026-12-01)

The user subsequently approved isolated GPT-6 Luna and the existing PostgreSQL
plan. This supersedes the approval-pending status above, not the historical FAILs.
See [execution report](evidence/ad-approved-execution-20261201/REPORT.txt) and
[evidence index](evidence/ad-approved-execution-20261201/EVIDENCE.json).

Actual dedicated-project API preflight was rejected401 before model generation;
the key variable existed but failed boolean-only format checks. No operating-key
fallback or automatic retry occurred. Memory, Emotion and full actual-model
intelligence/comparison remain NOT_RUN. API attempt1; generation0. Unknown usage
is conservatively reserved in the durable ledger, not reported as billed cost.
After user-confirmed replacement, a fresh User-scope read still failed key-format
validation; the pre-dispatch gate prevented a second request. Setting-location /
account discrepancy remains unresolved; no secret was requested in chat.

Actual PostgreSQL initial/0033 upgrades through0035 and representative independent
connection/approval/Receipt tests ran. A DB/application clock mismatch in unleased
delivery seals was reproduced through `/chat` and fixed in
`76afdc5ab1d15e43cdea15cf8b08786b9d787385`; focused clock3, H12 impact3 and actual
Chrome2 passed. A behavior-aggregate recovery409 remains distinct from a separate
complete-evidence recovery PASS. Global HOLDs and Release BLOCKED remain.

The task-owned container is stopped; its new synthetic DBs/volume/internal network
are retained. Credentials and browser profiles are not committed. No operating
Migration, push, merge, deployment, Llama rerun or iPhone execution occurred.

## Actual Luna Resume (2026-12-01)

Dedicated Windows User credentials now pass actual access; the malformed Process
key is not used. See [resume report](evidence/ad-live-resume-20261201/REPORT.txt)
and [evidence index](evidence/ad-live-resume-20261201/EVIDENCE.json).
Original frozen Memory MC01 and Emotion EC01 PASS with actual Luna. Original
Place visit fields PASS; the combined raw case retains its additional Daily0
assertion FAIL (Daily1 under the existing automatic completed-event Record policy).
Actual `/chat` recommendation meaning fails safely deferred; HTTP200 is not a
useful-judgment PASS. Critic/Arbitrator here are deterministic product Specialists.
IC01 NOIE comparison deferred; IC02 incomplete on budget, so no superiority claim.
Original Llama failures, synthetic-only results and all historical FAILs remain.

API cumulative92, generation39, counted/reserved input1,477,698; conservative
US$1.47848217 upper reservation, not billed usage. Original401 reservation remains.
Next preflight needs524288 while522302 remain: durable halt before transmission.
Further calls require unknown-usage reconciliation or separate budget approval.

New actual PostgreSQL PG-R05 independent concurrent complete-evidence Recovery
PASS: PID39/52, transaction lock overlap,200/200 identical, Recommendation/Action/
assistant each1, Daily/GoalProgress0. This does not fix original PG-R03 incomplete
behavior-evidence409 FAIL or clear global HOLD. Task container stopped, data kept.
No backend/mobile change or new product commit. Previous Migration/Chrome tests
not repeated; Luna Chrome and remaining independent A-D judgments NOT_RUN.
Integration PARTIAL and all existing HOLD/Release BLOCKED remain.

## Offline Semantic Analysis (2026-12-02)

See [failure analysis](evidence/ad-semantic-analysis-20261202/REPORT.txt) and
[unapproved next-execution budget](evidence/ad-semantic-analysis-20261202/NEXT_EXECUTION.json).
No additional API/PG request or product change. Original semantic failures remain.
The typed target was omitted by state generation50; work-order clarification was
reviewed but outside the current server-owned public question policy; IC01 Memory
was delivered but unused and both free candidates failed the bounded grammar.
Twelve offline boundary checks PASS are not new actual-model intelligence PASS.
The apparent Body absence follows normal lifecycle order: final judgment precedes
the post-response Record background task in this fresh-account/no-task-plan case.
No pre-judgment canonical Body loss was demonstrated. Full RAM replay was blocked
by missing dateutil, without a dependency download or product workaround.
Existing completed-visit Record policy permits Place plus Daily; raw added Daily0
FAIL remains, with exact Daily FK/replay readback still unverified. PG-R03's
incomplete aggregate source correctly fails closed, but Recovery support remains
unfinished. PG-R05's complete-evidence concurrency PASS is not generalized.
Mobile TypeScript passed in an exact100-file matching existing isolated copy.
The92-request ledger and first401 unknown reservation are unchanged. Any next
model allowance is a proposal only. All HOLDs, PARTIAL and Release BLOCKED remain.

## Core Four Actual Retest (2026-12-02)

User approved cumulative160 API /2.5M counted-reserved input /US$3, retaining
the old92 rows and unknown401 reservation. See the [full report](evidence/ad-core-four-20261202/REPORT.txt)
and [case index](evidence/ad-core-four-20261202/EVIDENCE.json).
Product `cbb59fb4f5b9736c26e4b91bed2691b18e96fa6a` binds typed generation
targets, source-bound bounded activity/Memory expression, explicit departure
limits and a narrowly reviewed server-owned missing-task question. No global
Guard relaxation, free-prose publication, automatic execution or mobile change.

Actual Luna: work-order missing-task question PASS in that limited scope; State
FAIL (including one retest), IC01 FAIL (supplied Memory not used), IC02 completed
but FAIL (20+ minute ordinary reply in15min). Neither HTTP200 nor safe rejection
is useful-judgment success. The prior failures and original assertions remain.
Initial verified controlled RAM/ASGI21 PASS and actual Chrome2 PASS demonstrate
product contracts/display/reload, not new actual IC01 intelligence. Chrome uses
captured Recommendation output for the question and a controlled Memory candidate.
Original first-four inference predates the final activity-only generation delta;
that delta has one actual State retest, not four new paid results.
Final product `55b0ca1a9edb7002991bb6da4e890ce59e9bfe3c` additionally binds writing
intent to an editing/writing predicate, not a bare text noun. New SF17 FAIL->PASS,
five directly affected PASS and one actual Chrome negative PASS; overlapping
cases are not added to21 as new unique successes. No additional paid inference.

Cumulative153 API /74 generations /1,837,727 counted-reserved input /
US$1.85036643 conservative upper. Successful generation-reported usage this task:
195500 input /9367 output. Actual invoice UNKNOWN; first401 reservation unchanged.
Only7 API requests remain, fewer than an observed full /chat11-14; no more calls.
Report proposes separately approved next budget for three failures, not a reset
or automatic increase. Full A-D/comparison and iPhone remain NOT_RUN.

AST521/TypeScript/diff checks PASS. Existing exact100-file mobile build reused,
source-verified restore and unchanged saved sessions observed, workers stopped.
No PG run: R05 PASS and R03 incomplete-source409 FAIL/functional gap stay separate.
Place visit-fields PASS/added Daily0 FAIL and unverified exact Daily FK/replay stay
unchanged. Integration PARTIAL; all existing HOLDs and Release BLOCKED remain.

## Focused Intelligence Boundary (2026-12-02)

[Report](evidence/ad-intelligence-boundary-20261202/REPORT.txt) separates actual
model candidate comparisons from captured-output product validation. Product
`4a3fc48ab0c1f8e8f8e65ed5bae1dfb217fb738e` isolates only activity-only Recommendation
from unrelated domain routing/Record instructions. Original Recommendation policy,
purpose suffix, source payload, strict schema and authorization/Guard remain.
State input11608->3835 tokens measured, not a claimed reliability/latency fix.

Actual State A/basic, B/unchanged NOIE input and C/scoped input all produce valid
choices in single samples. B succeeding after its earlier failure establishes
variability, not that the new prefix caused recovery. IC02 basic control fits15min,
but original ordinary NOIE20+min FAIL remains; IC01 actual Memory FAIL not rerun.
Full new actual-model /chat NOT_RUN. Captured B/C product replay, new8 tests,
direct impact8, one actual Chrome replay/reload, AST522/TypeScript/diff checks PASS.
Old question PASS remains limited; concrete ordered-task output not validated.

Cumulative160API/78gen/1858115 counted-reserved input/US$1.87446930 conservative
upper. Original153 rows and unknown401 reservation exact; actual invoice UNKNOWN.
Durable halt: request cap exhausted. No further count/probe/generation authorized.
[Memory counterfactual proposal](evidence/ad-intelligence-boundary-20261202/MEMORY_COUNTERFACTUAL_PLAN.json)
requests separate approval for four more boundary requests and3M input cap,
retainingUS$3/8192. It is NOT_RUN, not a new allowance or a full A-D budget.
No PG/native run or operating connection; existing HOLDs, PARTIAL and BLOCKED stay.

## IC01 Memory Contrast and Batch Preparation (2026-12-02)

[Report](evidence/ad-memory-contrast-20261202/REPORT.txt) preserves the approved
two-arm actual model experiment. Related Memory was referenced and unrelated
Memory omitted, but both returned the same single writing25min method. References
alone do not prove meaning contribution: NOT_DEMONSTRATED/INCONCLUSIVE. Original
IC01 two-alternative rubric remains FAIL. Captured-output current RAM/ASGI replay
has2 product-contract PASS (related source saves1; negative holds; identical retry),
not2 model-intelligence PASS. No proven new product defect or product modification.
Accepted product4a3fc48 remains; source trees and100 mobile hashes match. AST522
and temporary runner syntax checked; prior TypeScript/Chrome scope reused.

Cumulative164API/80gen/1876367 counted-reserved input/US$1.89405678 conservative
upper. All four requests reserved together before dispatch; original160 rows and
unknown401 reservation unchanged. Actual invoice UNKNOWN; no further API access.

[Consolidated plan](evidence/ad-memory-contrast-20261202/NEXT_BATCH_PLAN.json) is
PROPOSAL ONLY:19 full cases (including3 conditional C3) plus16 component/baseline
cases, expected308 newAPI/154gen. Proposed cumulative680API/10M input/US$12 with
8192 output, not a series of small automatic top-ups. Expected consumed-reference
cumulative cost~US$3.7163 is not billing or a reliability promise. Whole-case
reservation math includes serial preflight headroom; exclusive SDK pool still
needs offline implementation/tests before paid execution. Preserve source/schema,
per-chat24gen/one extra and all accounting. Stop on insufficient complete allocation.
C3 original input mapping and explicit-order representability must be resolved
offline, not guessed with paid calls. Comparison-v2 approval does not rewrite old
frozen A/B/C results. Full A-D/comparison and iPhone are not automatically PASS.

No new PG operation; inherited Migration/Recovery race PASS, R03 fail-closed gap,
Daily0 FAIL/FK-replay NOT_RUN and all HOLDs remain. PARTIAL / Release BLOCKED.
