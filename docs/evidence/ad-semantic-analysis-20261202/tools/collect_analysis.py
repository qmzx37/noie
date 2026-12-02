"""Preserve new offline evidence only; API ledger and historical evidence immutable."""
import ast,hashlib,json,re,shutil,subprocess
from pathlib import Path
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
H=Path(__file__).resolve().parent
D=R/'docs/evidence/ad-semantic-analysis-20261202'
E=R/'docs/evidence/ad-live-resume-20261201'
BASE='b4968df52fe725c762cae6deebeaf9f07031d10a'
PRODUCT='76afdc5ab1d15e43cdea15cf8b08786b9d787385'
def git(*args):return subprocess.run(['git',*args],cwd=R,capture_output=True,check=True).stdout
def load(p):return json.loads(p.read_text(encoding='utf8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2,default=str),encoding='utf8')
def re_secret(text):return re.search(r'\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}|\bproj_[A-Za-z0-9]{16,}|postgresql(?:\+\w+)?://[^\s:]+:[^\s@]+@',text) is not None
assert git('rev-parse','HEAD').decode().strip()==BASE
git('merge-base','--is-ancestor',PRODUCT,BASE)
git('diff','--exit-code',PRODUCT,'--','backend','mobile')
git('diff','--exit-code',BASE,'--','docs/evidence/ad-live-resume-20261201','docs/evidence/ad-approved-execution-20261201')
original=load(E/'raw/api/API_LEDGER.json');offline=load(H/'OFFLINE_RESULTS.json')
assert len(original['attempts'])==92 and len([x for x in original['attempts'] if x['kind']=='generation'])==39
assert all(x['status']=='PASS' for x in offline['checks'])
assert sha(E/'raw/api/API_LEDGER.json')==offline['source_snapshot']['ledger_before']==offline['source_snapshot']['ledger_after']
assert not offline['source_snapshot']['network_attempts']

future=dict(status='PROPOSAL_ONLY_NOT_APPROVED',model='gpt-6-luna',no_execution_authority=True,
    current_caps=original['caps'],current=dict(api_requests=92,generations=39,input_counted_reserved=1477698,cost_upper_usd=1.47848217),
    remaining=dict(api_slots=4,input=522302,cost_upper_usd=.52151783,next_count_fixed_reservation=524288,
        extra_tokens_for_one_count_only=1986,first401_unknown_reservation_retained=True),
    accounting='Generation and token-count requests both count; no thirteen-profile recount. No unknown reservation settlement without returned usage/billing evidence.',
    measured=offline['measured_cost_groups'],
    options=[dict(id='minimal-state-tranche',scope=['original state recommendation only'],generation_cap=8,api_cap=16,
        cumulative_caps=dict(requests=108,input_tokens=2125000,usd=2.25,output_per_call=8192),
        increase_over_old_caps=dict(requests=12,input_tokens=125000,usd=.25)),
        dict(id='preferred-core-four',scope=['original state recommendation','original work-order','IC01 C','incomplete IC02 C'],
            estimated_generations=[30,32],estimated_api_requests=[60,64],generation_cap=34,api_cap=68,
            cumulative_caps=dict(requests=160,input_tokens=2500000,usd=3.0,output_per_call=8192),
            increase_over_old_caps=dict(requests=64,input_tokens=500000,usd=1),
            estimated_generation_input=[180000,220000],estimated_count_plus_generation_input=[360000,440000],
            estimated_additional_usage_usd=[.03,.10],
            estimate_basis='2026-12-01 preserved price snapshot and measured roles only; no current billing/price query; not an invoice or guaranteed minimum cost')],
    priority=[dict(order=0,scope='restore existing dateutil/runtime before full product execution; Record timing resolved by source/control-flow/captured order, not a demonstrated provider loss',paid_api=0),
        dict(order=1,scope='state and work-order',generations_estimate=[14,16],api_estimate=[28,32]),
        dict(order=2,scope='IC01 and IC02 C',generations_estimate=[16,18],api_estimate=[32,36]),
        dict(order=3,scope='Place/Daily exact FK and retransmission with captured outputs',paid_api=0,
            optional_fresh_model_generation_estimate=5,optional_fresh_model_api_estimate=10),
        dict(order=4,scope='remaining already-approved Place/Object personalization and compound Orchestrator',
            per_single_place_or_object_generation_cap_estimate=10,per_single_place_or_object_api_estimate=20,
            compound_generation_cap_estimate=12,compound_api_estimate=24,
            grant='not included in core4; concrete fixture/cap must be approved separately',
            critic_arbitrator='deterministic product review is not independent LLM intelligence; no new adapter/Agent authority granted'),
        dict(order=5,scope='paired A/B/C',reuse_original_AB=True,C_in_core_four=True,
            optional_new_AB_generations=4,optional_new_AB_API=8,
            pairing_limit='same alias across runs is not proof of identical backend snapshot; report if exact model-version equality cannot be confirmed')],
    preconditions=['established complete test runtime before full product execution; no claim of a repaired product','same original inputs and Assertions',
        'one bounded observation, not sampling until PASS','test-only project/synthetic data only','no operating credential fallback',
        'keep request max24generations and reconsideration max1; at most1stored recommendation'],
    stop_conditions=['any API/input/cost or pending reservation cap','401/403/404/429 without blind retry',
        'source snapshot/revision/use permission change','isolation failure','max generation/reconsideration reached'],
    PostgreSQL='independent approval stream; no DB startup/rerun this task; R03 needs source-complete behavior contract, never fabricated evidence flag')
write(D/'NEXT_EXECUTION.json',future)

ledger=original['attempts'];gen={x['index']:x for x in ledger if x['kind']=='generation'}
traces=[]
for ident,indices,pipeline_index,turn in [('STATE',[40,42,50],0,1),('WORK_ORDER',[54,56,64],1,2),('IC01',[68,70,72,80,82],2,3)]:
    product=load(E/'raw/api/LUNA_PRODUCT_RESULTS.json')
    traces.append(dict(id=ident,meaning_status='FAIL retained',original_case=product['cases'][turn],
        final_response=product['turns'][turn]['response'],after_counts=product['turns'][turn]['after']['counts'],
        pipeline=product['pipeline'][pipeline_index],calls=[dict(original_index=i,
            full_request_reference='../ad-live-resume-20261201/raw/api/API_LEDGER.json',
            full_request_sha256=gen[i]['request_sha256'],model=gen[i]['request']['model'],
            user_payload=gen[i]['request']['input'][-1],
            actual_original_output=gen[i]['output_text'],usage=gen[i]['usage'],seconds=gen[i]['seconds']) for i in indices]))
write(D/'FAILURE_TRACE.json',traces)
holds=[dict(id='Object legacy compatibility',status='HOLD',reason='missing trusted original hashes cannot be guessed/backfilled; not investigated again'),
    dict(id='PostgreSQL global concurrency',status='HOLD',reason='R05 complete-evidence Recovery PASS; domain-specific races/fencing/aggregate coverage not globally complete'),
    dict(id='Safe Mode adoption',status='HOLD',reason='useful original actual recommendations still FAIL; publication policy not weakened'),
    dict(id='Behavior',status='HOLD',reason='aggregate source completeness/Recovery gap remains; no manufactured complete flag'),
    dict(id='shared response partial reuse',status='HOLD',reason='full response cannot reuse invalid aggregate dependency by guessing independent subset'),
    dict(id='Release',status='BLOCKED',reason='integration PARTIAL; actual pending A-D/PostgreSQL/native scopes not completed')]
write(D/'HOLD_MATRIX.json',holds)
write(D/'ASGI_NOT_RUN.json',dict(status='NOT_RUN',attempted=True,
    command='python replay_product.py --skip-ab',exit_code=1,
    failure='ModuleNotFoundError: dateutil at main -> Schedule import',
    before_any_model_callback=True,actual_API=0,actual_PostgreSQL=0,
    dependency_search='installed314 and existing local pip cache inspected; no reusable dateutil found in inspected scope',
    new_download=False,stubbed_dependency=False,
    pending='full RAM runtime requires dateutil; Record timing separately resolved through actual main.py lifecycle and captured model order, not live bridge instrumentation'))
for name in ('OFFLINE_RESULTS.json','OFFLINE_RESULTS.initial-harness.json','OFFLINE_RESULTS.before-record-order.json',
        'OFFLINE_RESULTS.record-order-bom-harness.json','TYPESCRIPT.json','analyze.py','verify_mobile.py',
        'offline_boundary.py','offline_trace.py','prepare_replay.py','replay_product.py','collect_analysis.py'):
    target=D/('tools/'+name if name.endswith('.py') else name)
    target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(H/name,target)
    assert sha(target)==sha(H/name)

product_files=[]
syntax=[]
for name in git('ls-files','--','backend','mobile').decode().splitlines():
    p=R/name
    product_files.append(dict(path=name,sha256=sha(p)))
    if p.suffix=='.py':ast.parse(p.read_text(encoding='utf-8-sig'));syntax.append(name)
for p in D.rglob('*.py'):ast.parse(p.read_text(encoding='utf8'))
old_refs=[E/'REPORT.txt',E/'raw/api/API_LEDGER.json',E/'raw/api/LUNA_PRODUCT_RESULTS.json',
    R/'docs/evidence/ad-integration-20261130/COMPONENT_FREEZE.json',
    R/'docs/evidence/ad-integration-20261130/COMPARISON_FREEZE.json',
    R/'docs/evidence/ad-approved-execution-20261201/PG_RESULTS.aggregate-behavior-recovery-block.json',E/'raw/pg/PG_RESULTS.json']
write(D/'SOURCE_MATCH.json',dict(starting_head=BASE,product=PRODUCT,backend_mobile_diff=[],product_files=product_files,
    AST_checked_files=len(syntax),old_refs=[dict(path=str(p.relative_to(R)).replace('\\','/'),sha256=sha(p)) for p in old_refs],
    ledger_unchanged=True,all_prior_evidence_unchanged=True))
all_files=[p for p in D.rglob('*') if p.is_file() and p.name!='EVIDENCE.json']
for p in all_files:
    text=p.read_text(encoding='utf8')
    assert not re_secret(text),'secret-like literal detected'
manifest=[dict(path=str(p.relative_to(D)).replace('\\','/'),sha256=sha(p),bytes=p.stat().st_size) for p in sorted(all_files)]
write(D/'EVIDENCE.json',dict(starting_head=BASE,product=PRODUCT,new_product_commit=None,overall='PARTIAL',
    real_model_new_calls=0,actual_DB_new_connections=0,original_failures_changed=False,
    offline_final=[dict(id=x['id'],status=x['status']) for x in offline['checks']],
    offline_scope='12 expected-boundary checks, NOT new intelligence PASS or full ASGI PASS',
    full_ASGI='NOT_RUN: missing dateutil; no download/stub',
    TypeScript='PASS, exact100tracked-file matching existing isolated copy',
    AST_product_files=len(syntax),new_Chrome='NOT_RUN; product/display/restore unchanged',
    budget_ledger_unchanged=True,proposed_budget_approved=False,holds=holds,manifest=manifest,
    secret_handling='No credentials/registry/private DB file read; only previously secret-excluded synthetic evidence and source. Secret-like literal pattern scan passed.',
    manifest_scope='Excludes self-index. Verify staged/committed raw artifact bytes separately.'))
print(json.dumps(dict(artifacts=len(manifest)+1,product_files=len(product_files),AST_product_files=len(syntax),
    offline_checks=len(offline['checks']),product_unchanged=True,new_API=0,new_DB=0)))
