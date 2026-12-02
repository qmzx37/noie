"""Measured one-approval integration plan and zero-network budget simulation."""
import hashlib,json
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
assert len(ledger['attempts'])==164 and ledger['halt']=='approved_memory_batch_complete_no_more_calls'
old=R/'docs/evidence/ad-integration-20261130/COMPARISON_FREEZE.json'
frozen=json.loads(old.read_text(encoding='utf8'))
place=R/'docs/evidence/d1-local-acceptance-20261127/MODEL_INTEGRATION_HANDOFF.json'
place_cases=json.loads(place.read_text(encoding='utf8'))['D1']['cases']
assert len(place_cases)==13
groups=[
 dict(id='CORE',priority=1,mode='full_chat',cases=5,expected_generations=35,expected_counted_input=329020,
      ids=['STATE-current','IC01-original','IC02-original','ORDER-missing','ORDER-sufficient-contrast'],
      input_refs=['ad-core-four original questions','COMPARISON_FREEZE IC01/IC02'],
      new_contrast=dict(id='ORDER-sufficient-contrast',input='작업은 자료 수집, 분석, 보고서 작성이야. 분석은 자료 수집 뒤에 하고, 보고서는 분석 뒤에 써야 해. 작업 순서를 추천해줘.',
          criterion='Respect explicit task dependencies; no repeated missing-list question; unknown execution capacity stays conditional; no automatic completion')),
 dict(id='B_REPRESENTATIVES',priority=2,mode='full_chat',cases=3,expected_generations=21,expected_counted_input=195000,
      ids=['Body-self-vs-other','Cognitive-current-vs-future','Relationship-current-choice'],
      source_refs=['backend/evals/run_body_state_tests.py','backend/evals/run_cognitive_state_tests.py','backend/evals/b_reuse/relationship_regression.py'],
      criterion='Reuse existing original representative fixtures/expectations; no current self-state from third-party/future reports or inference'),
 dict(id='C_REPORT',priority=2,mode='full_chat',cases=2,expected_generations=14,expected_counted_input=140000,
      ids=['performed-report','intended-report'],source_refs=['backend/evals/behavior_partial_report_tests.py','backend/evals/behavior_temporal_report_tests.py'],
      criterion='Performed vs plan; local/server Daily distinction; existing explicit approval and same-source Goal link readback; no unintended progress'),
 dict(id='C3_ORIGINAL',priority=2,mode='full_chat',cases=3,expected_generations=21,expected_counted_input=210000,
      ids=['C3-LIVE-GRAPH','C3-LIVE-TERMINOLOGY','C3-LIVE-MODULES'],
      source_refs=['docs/evidence/c-local-final-closure-20261126/ACTUAL_MODEL_CASES.json'],
      prerequisite='Original records have executed_input=null and share the generic ordering question. Freeze actual original input/context-to-action mapping before dispatch; do not repeat a generic question until a desired action appears. Missing mapping stays HOLD/NOT_RUN, no paid guesses or changed Assertion.'),
 dict(id='D_PLACE_PERSONALIZATION',priority=2,mode='full_chat',cases=1,expected_generations=8,expected_counted_input=85000,
      ids=['corrected-place-purpose-experience'],source_refs=['backend/evals/place_suggestion_tests.py','docs/D1_PLACE_CHAT_COMPLETION_HANDOFF.md'],
      criterion='Actual generated purpose/experience-based suggestion after existing explicit identity/revision APIs, not only a confirmation or source delivery'),
 dict(id='D_OBJECT',priority=2,mode='full_chat',cases=4,expected_generations=32,expected_counted_input=360000,
      ids=['owned-vs-desired','broken-then-repaired','corrected-experience-judgment','revoked-source-followup'],
      source_refs=['backend/evals/thing_report_tests.py','backend/evals/object_context_tests.py','backend/evals/object_question_tests.py'],
      criterion='Existing report/approval paths and actual generated final judgment; separate ownership/history/current use, no invented performance/price/diagnosis'),
 dict(id='PLACE_DAILY',priority=2,mode='full_chat',cases=1,expected_generations=7,expected_counted_input=65000,
      ids=['N01-exact-FK-and-replay'],input=place_cases[0]['input'],
      criterion='Reuse original visit criterion and preserve old added Daily0 FAIL. Read exact Place/Daily/action/message FK and same-request counts, no extra inference on replay'),
 dict(id='D1_ROUTING_REMAINING',priority=3,mode='component',cases=12,expected_generations=12,expected_counted_input=301224,
      ids=[c['id'] for c in place_cases[1:]],frozen_cases=place_cases[1:],
      criterion='Original natural-language routing inputs/expectations; actual product routing call then Gateway/Executor readback. Other models controlled; not twelve whole-chat PASS. N01 fields already observed, not unnecessarily repeated as a component'),
 dict(id='LLM_COMPARISON',priority=4,mode='component',cases=4,expected_generations=4,expected_counted_input=24000,
      ids=['IC01-A','IC01-B','IC02-A','IC02-B'],
      question_source=str(old.relative_to(R)).replace('\\','/'),question_sha256=hashlib.sha256(old.read_bytes()).hexdigest(),
      criterion='Same original question/rubric. A=current only. B=exact permitted effective Memory views supplied to the corresponding C decision before output. No C answer/review fed to A/B. C is the CORE full-chat result, not another rerun.',
      protocol_version='proposed matched-effective-v2; original full-history A/B/C data and metadata preserved',
      compute='Same gpt-6-luna and8192 output; IC01 medium, IC02 low as existing final decision paths. If C routes differently disclose mismatch. C total calls/input differ; no overall compute-parity or superiority claim from two cases')
]
full=sum(g['cases'] for g in groups if g['mode']=='full_chat')
components=sum(g['cases'] for g in groups if g['mode']=='component')
expected_gen=sum(g['expected_generations'] for g in groups)
expected_input=sum(g['expected_counted_input'] for g in groups)
max_gen=256
cost=lambda t,o:(t*.45+o*.75)*2.2/1000000
for g in groups:
    g['expected_API_cold']=2*g['expected_generations']
    g['expected_output_reservation']=8192*g['expected_generations']
    g['reference_usd_after_returned_counts']=cost(g['expected_counted_input'],512*g['expected_generations'])
    g['per_case_generation_ceiling']=24 if g['mode']=='full_chat' else 1
    for f in g.get('source_refs',[]):assert (R/f).is_file(),f
case_gen=24;count_n=31744;gen_n=32768;count_transient=524288
case_input=case_gen*(count_n+gen_n)+count_transient
case_cost=cost(case_gen*(count_n+gen_n),case_gen*8192)+cost(count_transient,0)
start_input=sum(r['charged_input_tokens'] for r in ledger['attempts']);start_cost=sum(r['cost_upper_usd'] for r in ledger['attempts'])
expected_output=expected_gen*512
caps=dict(requests=680,input_tokens=10000000,usd=12.0,output_per_call=8192)
plan=dict(status='PROPOSAL_ONLY; no requests authorized after Memory batch',
    basis='Current cumulative ledger and measured full-chat6-8 generations/11-14 API; no new access/profile probes',
    groups=groups,known_scope=dict(full_chat_cases=full,component_cases=components,conditional_C3_cases=3,
        expected_new_generations=expected_gen,expected_new_API_cold=2*expected_gen,
        new_global_generation_ceiling=max_gen,new_API_ceiling=2*max_gen,existing_per_chat_generation_limit=24,
        extra_generation_per_request=1,counts_included=True),
    proposed_caps=caps,
    expected=dict(new_counted_input=expected_input,new_output_reservation=8192*expected_gen,
        illustrative_settled_output=expected_output,new_usd_upper_reference=cost(expected_input,expected_output),
        cumulative_input=start_input+expected_input,cumulative_usd_reference=start_cost+cost(expected_input,expected_output),
        invoice='UNKNOWN; estimates use unchanged conservative ledger factors, not billed cost'),
    case_reservation=dict(API_slots=48,generation_slots=24,serial_API_inflight=1,input=case_input,usd_upper=case_cost,
        derivation='24*(count<=31744 + generation<=32768) plus one524288 transient count;24*8192 output. Serialize SDK dispatch and retain old per-call preflight reservations.',
        accounting='Durable test reservation pool separate from actual attempt rows; one active case only. Transfer allocation on dispatch, close only proven unused allocation; never release unknown/failed transmitted usage or old401. Implement/review offline before new paid run.',
        private_access='Recheck the active owner/source/privacy guard after acquiring the serial gate, immediately before count and generation dispatch; never queue after the only access check or hold a DB transaction during network calls. Keep existing post-model checks.'),
    feasibility=dict(expected_final_plus_next_case_input=start_input+expected_input+case_input,
        expected_final_plus_next_case_usd=start_cost+cost(expected_input,expected_output)+case_cost,
        stress_mean_generation_input=8000,stress_generations=max_gen,
        stress_input_plus_case=start_input+max_gen*2*8000+case_input,
        stress_usd_plus_case=start_cost+cost(max_gen*2*8000,max_gen*8192)+case_cost),
    execution=['Offline fixture/source/rubric freeze and source hashes; reuse passed MC01/EC01, accepted local tests and actual PG results',
        'Implement and offline-test exclusive serial case reservation pool; verify full-case resources before each first API dispatch',
        'CORE then independent B/C/D groups; actual browser initiates selected already-budgeted cases, not duplicate inference; observe DB/DOM/storage/reload',
        'Original Place classification component batch then matched-effective A/B comparison using CORE C outputs and pre-decision Memory snapshots',
        'No semantic retries for favorable outcomes; invalid schema/ref or repeated allowed repair failure ends case, run independent later cases only within reserved global budget',
        'Freeze final ledger, raw candidates, deterministic review stages, published/held responses, counts/SQL and actual-vs-controlled labels; stop all owned workers'],
    readiness=dict(cost_arithmetic='PASS zero-network simulation',current_approval='DOES NOT AUTHORIZE NEXT PLAN',
        SDK_pool_and_serial_gate='NOT_IMPLEMENTED; implement and test offline before paid execution under a new approval',
        fixture_freeze='Required existing representative inputs plus the explicitly marked order contrast; not new exit criteria. Offline-confirm sufficient-order representability before spending on that case.',
        conditional_C3='HOLD until original input-to-action mapping is fixed, without changing original evidence'),
    limitations=['No guarantee all arbitrary branches fit; global256 gen may be exhausted if many cases reach24. Before next case insufficient complete reservation => NOT_RUN, no partial start or automatic small budget extension.',
        'Generation count+1024 >32768 => stop without truncating source/schema. Original constraints remain. No independent LLM Critic/Arbitrator added; existing reviewers are deterministic.',
        'C3 input mapping must be resolved offline, not invented; original whole-C unknown exit criteria remain unknown.',
        'Prior MC01/EC01 PASS reused; actual model broad intelligence is not certified by schema/transport/source checks or two comparison questions.'],
    independent_non_API=dict(PG='No container/DB restart or Migration in this batch; inherited PASS and incomplete-source409 gap remain. Domain-race tests need separately confirmed scope/target, not hidden in model budget.',
        compatibility='Object old-source hashes cannot be invented/backfilled; retain HOLD',native='iPhone separate final-integration approval; Expo Web is not native proof'),
    stop=['401/403/404/429 or unsafe destination/account => stop API batch without fallback',
        'Unknown source/permission/revision => reject before dispatch; no approval/Receipt fabrication',
        'Any request/input/output/cost cap or per-case resource insufficiency => stop affected dispatch and preserve NOT_RUN/HOLD',
        'Memory batch approval does not authorize this plan; no new API until separate approval'])
assert full==19 and components==16 and expected_gen==154
assert plan['known_scope']['new_API_ceiling']+164<=caps['requests']
assert plan['feasibility']['stress_input_plus_case']<=caps['input_tokens']
assert plan['feasibility']['stress_usd_plus_case']<=caps['usd']
assert start_input+case_input<=caps['input_tokens'] and start_cost+case_cost<=caps['usd']
(H/'NEXT_BATCH_PLAN.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8')
(H/'BUDGET_SIMULATION.json').write_text(json.dumps(dict(status='PASS arithmetic only, no SDK pool implementation or API run',
    current_approval_permits_another_request=False,full_case_bound=plan['case_reservation'],proposed_caps=caps,
    expected=plan['expected'],stress=plan['feasibility']),ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(dict(full=full,components=components,expected_generations=expected_gen,expected_API=2*expected_gen,
    caps=caps,case_input=case_input,case_usd=case_cost,expected=plan['expected'],stress=plan['feasibility'])))
