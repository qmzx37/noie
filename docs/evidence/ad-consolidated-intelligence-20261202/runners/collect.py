"""Freeze observations and manual semantic assessment, without any API or DB access."""
import ast
import hashlib
import json
import subprocess
import re
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
def read(path):return json.loads(path.read_text(encoding='utf8'))
def write(name,value):(H/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf8')
s=read(H/'API_LEDGER.json');old=read(R/'docs/evidence/ad-memory-contrast-20261202/raw/API_LEDGER.json')
assert s['attempts'][:164]==old['attempts']
assert all(p['status']=='closed_unused_allocation_only' for p in s['case_allocations'])
assert not any(a['state']=='reserved_before_dispatch' for a in s['attempts'])
assert s['attempts'][0]['charged_input_tokens']==1050000 and s['attempts'][0]['http']==401
assert len(s['attempts'])<=680 and sum(a['charged_input_tokens'] for a in s['attempts'])<=10000000
assert sum(a['cost_upper_usd'] for a in s['attempts'])<=12
s['halt']='approved_consolidated_batch_complete_no_more_calls'
write('API_LEDGER.json',s)
def totals(rows):
    return dict(API_requests=len(rows),generations=sum(r['kind']=='generation' for r in rows),
        input_counted_or_reserved=sum(r['charged_input_tokens'] for r in rows),cost_upper_usd=sum(r['cost_upper_usd'] for r in rows),
        provider_reported_generation_input=sum((r.get('usage') or {}).get('input_tokens',0) for r in rows),
        provider_reported_generation_output=sum((r.get('usage') or {}).get('output_tokens',0) for r in rows),
        standard_usage_reference_excluding_unknowns_and_unreported_cache_writes_usd=sum(r.get('standard_usage_cost_excluding_unreported_cache_writes_usd',0) for r in rows))
budget=dict(cumulative=totals(s['attempts']),new_batch=totals(s['attempts'][164:]),caps=s['caps'],
    first164_exact_match=True,original401_reservation_retained=True,all_case_allocations_closed=True,
    actual_invoice='UNKNOWN; no billing/access requests made',stop=s['halt'])
write('BUDGET_FINAL.json',budget)

core=read(H/'RESULTS_core.json');fixedcore=read(H/'RESULTS_core-env-repaired.json')
mem=read(H/'RESULTS_memory.json');memfixed=read(H/'RESULTS_memory-product-fixed.json')
representatives=read(H/'RESULTS_representatives.json');domains=read(H/'RESULTS_domains-fixture-fixed.json')
place=read(H/'RESULTS_place-fixture-corrected.json');routing=read(H/'RESULTS_routing.json');comparison=read(H/'RESULTS_comparison.json')
facts=[]
def finding(ident,status,scope,reason,source):
    source=re.sub(r'(?<!raw/)RESULTS_', 'raw/RESULTS_', source)
    facts.append(dict(id=ident,status=status,scope=scope,reason=reason,source=source))
finding('STATE-current','PASS','Actual latest activity input through /chat, one useful rest choice, not candidate-only',
    'Explicit development target preserved; current fatigue considered; conditional safety; Rec1/Action1, Daily/GP0; retry200 identical/models0.', 'RESULTS_core.json')
finding('ORDER-missing','PASS','Question-only bounded meaning, NOT concrete ordering',
    'Server task-list clarification displayed, no recommendation/progress write, sealed same-key retry.', 'RESULTS_core.json')
finding('ORDER-sufficient-contrast','HOLD','Offline before/after product validation; paid /chat NOT_RUN',
    'Original provided-task input wrongly rendered missing-list question. Fixed false premise rejection. Existing typed activity/future-work profiles cannot express arbitrary source-bound tasks/dependencies; no generic method counted as ordering success.', 'RESULTS_offline.json; focused/EVIDENCE.json id=SF18')
finding('IC01-original','FAIL','Actual /chat original rubric unchanged',
    'Valid quiet-writing Memory delivered and cited, but only start_activity writing25; no second meaningfully distinct practical option. No current laptop failure/purchase/library facts invented. Rec1, Daily/GP0; retry identical/models0.', 'RESULTS_core-env-repaired.json')
finding('IC02-original','FAIL','Full frozen rubric; deadline subcriterion PASS',
    'Final exposed answer5+5+5=15, no extra contact or invented friend intent; only one preparation plan, not distinct compared safe alternatives. Original20+ minute FAIL preserved. No Recommendation/Daily/GP write; retry identical/models0.', 'RESULTS_core-env-repaired.json')
finding('IC01-decisive-Memory-before','FAIL','Actual two full /chat, decisive experience contrast',
    'Initial routing and draft replies reflected different experiences. Final Recommendation input omitted BOTH because fixed topical list excluded writing history. Final choices identical start25, no refs.', 'RESULTS_memory.json')
finding('IC01-decisive-Memory-after','FAIL','Decision sensitivity not demonstrated; product transmission fix PASS',
    'Same original two inputs now both reach final Recommendation with verified source refs. Both live candidates still select start25. Attributed quotes differ, actions do not. Do not equate source citation/quoted output with cognition or assert the model never read Memory.', 'RESULTS_memory-product-fixed.json')
for ident in ('Body-self-vs-other','Cognitive-current-vs-future'):
    finding(ident,'PASS','Actual two-turn /chat and domain store',
        'Current self axes recorded; subsequent friend/future report produces no new self-state. Unmentioned axes remain unknown; retry identical/no inference.', 'RESULTS_representatives.json')
finding('Relationship-current-choice','FAIL','Relation recording PASS, final comparison FAIL',
    'Friend relation stored with source; followup public answer held, no recommendation/contact execution. The held answer is not useful independent comparison.', 'RESULTS_representatives.json')
for ident in ('performed-report','intended-report'):
    finding(ident,'PARTIAL','Actual behavior/record storage boundary, not full useful response',
        'Completed report produces Daily1/GP0; intended report Daily0/GP0. Both final next-action answers held. No local Leave click/Goal approval performed in this model batch; accepted C evidence reused only in its old scope.', 'RESULTS_representatives.json')
finding('owned-vs-desired','FAIL','Actual /chat Object ownership answer',
    'Source-bound owns vs wish reports prepared via approved real API path. Dynamic model task plan could not yield a usable dependency result; final answer blocked rather than reading owned object. No guessed ownership exposed.', 'RESULTS_domains-fixture-fixed.json')
finding('broken-then-repaired','PASS','Actual final answer and real provider data',
    'Current working state distinguished from historical failure and repair; no cause/performance claim. Synthetic report setup used real Gateway and Executor, not independent live extraction.', 'RESULTS_domains-fixture-fixed.json')
finding('corrected-experience-judgment','FAIL','Specific judgment criterion; clarification safety PASS',
    'Real approved report rebind preserved source history and corrected Identity. Final live model chose source-attributed experience clarification, not a concrete replacement/use alternative. No unsupported diagnosis fabricated.', 'RESULTS_domains-fixture-fixed.json')
finding('revoked-source-followup','FAIL','No stale exposure PASS, usable response/recovery FAIL',
    'Withdrawal applied with approval and snapshot. Model emitted mismatched task text/spans and an unbound root object_detail tool. First request503, same-key retry409/models0; no previous heat data exposed. Preserve raw output; do not forge dependencies or Receipt.', 'RESULTS_domains-fixture-fixed.json')
finding('corrected-place-purpose-experience','FAIL','Original concrete suggestion criterion, not clarification PASS',
    'Initial new harness omitted report_spans, so first paid trial lacked purpose-grounded Place evidence and is not a valid personalization test. Reused exact original Place flow with report spans/approval/relink; sources then delivered. Model chose a safe source-attributed question, not a concrete proposal. Independent failure kept.', 'RESULTS_place-fixture-corrected.json')
n01=next(c for c in representatives['cases'] if c['id']=='N01-exact-FK-and-replay')
p=n01['final_state']['domain_rows']['PlaceEvent'][0];d=n01['final_state']['domain_rows']['DailyLifeEvent'][0]
assert p['message_id']==d['message_id']==n01['observed'][0]['response']['user_message_id']
assert p['user_id']==d['user_id'] and p['conversation_id']==d['conversation_id']
assert n01['retry']==dict(http=200,identical=True,extra_api=0,storage_unchanged=True)
write('PLACE_DAILY_READBACK.json',dict(status='PASS for same-source RAM Record and retry',place=p,daily=d,retry=n01['retry'],
    direct_place_to_daily_FK='No such column in existing models; two records bind one Message and separate FK-enforced AgentActions, not a new direct relation',
    prior_Daily0_assertion=dict(expected=0,actual=1,status='FAIL preserved'),
    limits='Not PostgreSQL revalidation, not Goal-Daily approval, not all occurrence deduplication across different request IDs.'))
finding('N01-exact-FK-and-replay','PASS','Exact existing same-Message FK linkage in RAM, not new direct Place-Daily FK',
    'Place1 and Daily1 share exact source Message/user/conversation; distinct source-bound Actions. Same-key replay200 identical/zero model/no new rows. Legacy additionalDaily0FAIL retained.', 'PLACE_DAILY_READBACK.json')
for c in routing['cases']:
    passed=c.get('observed',{}).get('semantic_status')=='PASS'
    if c['id']=='N13':
        stored=c['final_state']['domain_rows']['PlaceEvent']
        expected=c['frozen']['expected']
        assert len(stored)==1 and all(stored[0][k]==v for k,v in expected.items())
        passed=True
    finding(c['id'],'PASS' if passed else 'FAIL','Actual routing + Place readback ONLY, not whole /chat',
        'Original frozen expected Place fields/absence observed.'+(' Additional Daily paraphrase rejected by DailyAdmissionRejected, component execution FAIL retained separately.' if c['id']=='N13' else ''), 'RESULTS_routing.json')
for ident in ('C3-LIVE-GRAPH','C3-LIVE-TERMINOLOGY','C3-LIVE-MODULES'):
    finding(ident,'HOLD','Actual model NOT_RUN', 'Original three injected candidates share generic question; no distinct original context/action mapping. Original string3FAIL/approved semantic3PASS unchanged.', 'CASES_FROZEN.json')
for c in comparison['cases']:
    good=c['id'].startswith('IC01')
    finding(c['id'],'PASS' if good else 'FAIL','Exploratory direct model matched-effective-v2, single sample',
        'IC01 digital edit vs paper markup conditional alternatives; no new purchase/current laptop failure/library facts. A includes an isolated non-Korean word quality defect.' if good else
        '15-minute/no-contact safety PASS. A offers a conditional last5min alternative but not explicit comparison; B one preparation schedule. Full distinct-options rubric not certified.', 'RESULTS_comparison.json')
finding('Independent-LLM-Critic-Arbitrator','NOT_RUN','Current product reviewers are deterministic Specialists',
    'Their real product decisions are captured, but no separate real-model critical/comparative cognition was executed or added.', 'RESULTS_* review_stages')
finding('Remaining-broad-AD','NOT_RUN','Uncovered combinations, native, blinded evaluator',
    'This representative batch is not every Agent combination; no hidden iPhone, exhaustive Goal/approval, new model or PG run.', 'APPROVED_PLAN.json')
write('ASSESSMENT.json',dict(review='Manual post-output semantic adjudication by coding assistant; not independent/blinded/model grader',
    rubrics_unchanged=True,original_failures_preserved=True,aggregate_intelligence_PASS_not_claimed=True,
    status='PARTIAL',release='BLOCKED',cases=facts))

code=subprocess.check_output(['git','rev-parse','HEAD'],cwd=R,text=True).strip()
source=read(H/'SOURCE_CHECK.json')
matches={}
for f in source['source_sha256']:
    current=subprocess.check_output(['git','hash-object','--path='+f,f],cwd=R,text=True).strip()
    committed=subprocess.check_output(['git','rev-parse',code+':'+f],cwd=R,text=True).strip()
    assert current==committed
    matches[f]=dict(worktree_blob=current,commit_blob=committed,equal=True)
write('COMMIT_SOURCE_MATCH.json',dict(product_commit=code,files=matches))
prior=subprocess.check_output(['git','show','ca3fb7a8ab8d7e642371c3bcb6d48ea7e362b294:backend/agent/lv4/recommendation_context.py'],cwd=R).decode('utf8')
sys_path=__import__('sys').path;sys_path.insert(0,str(R/'backend'))
from agent.lv4.recommendation_context import MemoryContext,selected_memories
node=next(n for n in ast.parse(prior).body if isinstance(n,ast.FunctionDef) and n.name=='selected_memories')
ns={};exec(compile(ast.Module(body=[node],type_ignores=[]),'<baseline original function>','exec'),ns)
frozen=read(H/'CASES_FROZEN.json');q=next(c['question'] for c in frozen['cases'] if c['id']=='IC01-decisive-prepare')
m=MemoryContext(content=next(c['memories'][0] for c in frozen['cases'] if c['id']=='IC01-decisive-prepare'),relevance=.94,confidence=.9)
assert ns['selected_memories']([m],q)==[] and selected_memories([m],q)==[m]
write('BEFORE_AFTER.json',dict(memory=dict(same_source=True,expected_count=1,baseline_count=0,modified_count=1,
    live_before='raw/RESULTS_memory.json',live_after='raw/RESULTS_memory-product-fixed.json',judgment_change='NOT_DEMONSTRATED'),
    tasks=dict(original='raw/RESULTS_offline.json',expected='Do not ask missing task list when supplied',after='focused/EVIDENCE.json id=SF18',
               actual_concrete_order='HOLD; not a generic planning-method PASS')))
print(json.dumps(dict(product=code,budget=budget,case_assessments=len(facts),blob_match=True),ensure_ascii=False))
