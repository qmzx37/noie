"""Preserve Memory contrast and one-batch proposal; no model/DB imports."""
import ast,hashlib,json,re,shutil,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-memory-contrast-20261202'
assert not D.exists()
old=json.loads((R/'docs/evidence/ad-intelligence-boundary-20261202/raw/API_LEDGER.json').read_text(encoding='utf8'))
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
assert ledger['attempts'][:160]==old['attempts'] and len(ledger['attempts'])==164
ledger['stop_details']='Approved two-arm Memory batch completed164/164; no further API or billing requests.'
(H/'API_LEDGER.json').write_text(json.dumps(ledger,ensure_ascii=False,indent=2),encoding='utf8')
D.mkdir(parents=True)
manifest=[]
def copy(file,dest):
    dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,dest)
    manifest.append(dict(path=dest.relative_to(D).as_posix(),sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),bytes=dest.stat().st_size))
for name in ('API_LEDGER.json','PRE_DISPATCH_RESERVATIONS.json','BATCH_PLAN.json','CAPTURED_REQUESTS.json','MEMORY_RESULTS.json'):
    copy(H/name,D/'raw'/name)
for name in ('NEXT_BATCH_PLAN.json','BUDGET_SIMULATION.json'):copy(H/name,D/name)
for file in H.glob('*.py'):
    ast.parse(file.read_text(encoding='utf8'));copy(file,D/'runners'/file.name)
for name in ('capture','capture-valid','replay'):
    for file in (H/name).rglob('*'):
        if file.is_file() and file.suffix in {'.json','.txt','.log'}:copy(file,D/'runs'/name/file.relative_to(H/name))
result=json.loads((H/'MEMORY_RESULTS.json').read_text(encoding='utf8'))
outputs={k:json.loads(result['outputs'][k]['output']) for k in ('R','I')}
def without_refs(value):
    value=json.loads(json.dumps(value));value.pop('used_evidence_refs')
    for choice in value['joint']['choices']:choice.pop('context_refs')
    return value
assert without_refs(outputs['R'])==without_refs(outputs['I'])
assert len(outputs['R']['joint']['choices'])==len(outputs['I']['joint']['choices'])==1
assert outputs['R']['used_evidence_refs']==['current','memory_0'] and outputs['I']['used_evidence_refs']==['current']
review=dict(scope='non-blinded review of two actual model structured outputs; hidden reasoning not available',
    R=dict(reference_selection='memory_0 included',operation='start_activity',category='writing',minutes=25,choices=1),
    I=dict(reference_selection='irrelevant memory_0 omitted',operation='start_activity',category='writing',minutes=25,choices=1),
    equal_except_refs=True,model_expressed_reason='none; reasoning_checks empty; public explanation is server-rendered, not independent model rationale',
    meaning_contribution='NOT_DEMONSTRATED / INCONCLUSIVE; same method is also compatible with a non-decisive preference, not proof the model failed to read it',
    original_IC01_rubric='FAIL: two distinct practical alternatives absent; original assertion and original failures preserved',
    source_permission='MemoryCreate/provenance/use_selected via current RAM fixture; I deliberately supplied as negative boundary, not retrieval success',
    product_replay='2 PASS source/publication/idempotency assertions, not two actual-model intelligence PASS',
    product_change='NONE; no newly proved input/runtime defect, no forced alternatives/claims or Guard relaxation')
(D/'SEMANTIC_REVIEW.json').write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding='utf8')
attempts=ledger['attempts'];new=attempts[160:]
budget=dict(requests=164,generations=sum(x['kind']=='generation' for x in attempts),
    input_counted_reserved=sum(x['charged_input_tokens'] for x in attempts),upper_usd=sum(x['cost_upper_usd'] for x in attempts),
    new_requests=4,new_generations=2,reported_new_generation_usage={k:sum(x.get('usage',{}).get(k,0) or 0 for x in new) for k in ('input_tokens','output_tokens','total_tokens')},
    original_160_rows_exact=True,original401_retained=True,original401_input=attempts[0]['charged_input_tokens'],original401_usd=attempts[0]['cost_upper_usd'],
    caps=ledger['caps'],billed_cost='UNKNOWN; no billing query',halt=ledger['halt'],requests_remaining=0)
(D/'BUDGET.json').write_text(json.dumps(budget,indent=2),encoding='utf8')
assert not subprocess.check_output(['git','diff','--name-only','--','backend','mobile'],cwd=R).strip()
trees={}
for name in ('backend','mobile'):
    head=subprocess.check_output(['git','rev-parse','HEAD:'+name],cwd=R,text=True).strip()
    product=subprocess.check_output(['git','rev-parse','4a3fc48:'+name],cwd=R,text=True).strip();assert head==product
    trees[name]=dict(head_tree=head,accepted_product_tree=product,match=True)
for file in (R/'backend').rglob('*.py'):ast.parse(file.read_text(encoding='utf-8-sig'))
mobile_manifest=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-approved-execution-20261201-1/web-current/MOBILE_SOURCE_MANIFEST.json')
mobile=json.loads(mobile_manifest.read_text(encoding='utf8'))
assert len(mobile['files'])==100
assert all(hashlib.sha256((R/f['path']).read_bytes()).hexdigest()==f['sha256'] for f in mobile['files'])
proof=dict(product_unchanged=True,product_commit='4a3fc48ab0c1f8e8f8e65ed5bae1dfb217fb738e',trees=trees,
    AST='PASS522 current backend files; new temporary runners parsed',TypeScript='prior PASS reused after100 mobile hashes match, NOT_RUN anew',
    Chrome='NOT_RUN this task; no display/restore/product change; prior scoped evidence reused',
    current_approval_has_no_remaining_requests=True,no_new_product_commit_needed=True)
(D/'SOURCE_PRESERVATION.json').write_text(json.dumps(proof,indent=2),encoding='utf8')
for file in D.rglob('*'):
    if file.is_file() and file.suffix in {'.json','.py','.txt','.log'}:
        assert not re.search(r'(?<![\w])sk-(?:proj-)?[A-Za-z0-9_-]{16,}',file.read_text(encoding='utf8')),file
(D/'ARTIFACT_COPY_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
print(json.dumps(dict(destination=str(D),artifacts=len(manifest),budget=budget,review=review['meaning_contribution'])))
