"""Preserve synthetic boundary evidence and terminal budget; no SDK import/network."""
import ast,hashlib,json,re,shutil,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-intelligence-boundary-20261202'
assert not D.exists()
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
prior=json.loads((R/'docs/evidence/ad-core-four-20261202/raw/API_LEDGER.json').read_text(encoding='utf8'))
assert len(ledger['attempts'])==160 and ledger['attempts'][:153]==prior['attempts']
assert ledger['caps']==prior['caps'] and ledger['attempts'][0]==prior['attempts'][0]
ledger['halt']='approved_cumulative_request_limit_reached'
ledger['stop_details']='160/160 reserved and dispatched; no SDK probe or new request for billing/diagnostics'
(H/'API_LEDGER.json').write_text(json.dumps(ledger,ensure_ascii=False,indent=2),encoding='utf8')
D.mkdir(parents=True)
manifest=[]
def copy(file,dest):
    dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,dest)
    manifest.append(dict(path=dest.relative_to(D).as_posix(),sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),bytes=dest.stat().st_size))
for name in ('API_LEDGER.json','AB_PLAN.json','AB_RESULTS.json','C_REQUEST.json','C_RESULTS.json','INPUT_COMPARISON.json','IC02_A_REQUEST.json','IC02_A_RESULTS.json','IC02_CONTROL_PLAN.json','WEB_MOBILE_SOURCE_MATCH.json'):
    copy(H/name,D/'raw'/name)
for name in ('prepare.py','luna_boundary.py','run_ab.py','prepare_c.py','run_c.py','ic02_control.py','run_tests.py','web_backend.py','web_state.py','preserve.py'):
    copy(H/name,D/'runners'/name)
for name in ('before-valid','before-final','after','after-valid','after-final','direct-impact'):
    for rel in ('EVIDENCE.json','stdout.txt','stderr.txt','process.json'):
        if (H/name/rel).is_file():copy(H/name/rel,D/'runs'/name/rel)
for file in (H/'chrome-state').rglob('*'):
    if file.is_file() and 'profile' not in file.relative_to(H/'chrome-state').parts and file.suffix in {'.json','.png','.log','.txt'}:
        copy(file,D/'web'/file.relative_to(H/'chrome-state'))
attempts=ledger['attempts'];new=attempts[153:]
budget=dict(requests=len(attempts),generations=sum(x['kind']=='generation' for x in attempts),
    input_counted_reserved=sum(x['charged_input_tokens'] for x in attempts),upper_usd=sum(x['cost_upper_usd'] for x in attempts),
    new_requests=len(new),new_generations=sum(x['kind']=='generation' for x in new),
    reported_generation_usage_this_task={k:sum(x.get('usage',{}).get(k,0) or 0 for x in new) for k in ('input_tokens','output_tokens','total_tokens')},
    caps=ledger['caps'],remaining_requests=0,original_153_rows_exact=True,original_401_reservation_unchanged=True,
    billed_usd='UNKNOWN; no billing endpoint accessed',halt=ledger['halt'])
(D/'BUDGET.json').write_text(json.dumps(budget,indent=2),encoding='utf8')
checks={}
for name in ('before-final','after-final','direct-impact'):
    value=json.loads((H/name/'EVIDENCE.json').read_text(encoding='utf8'))
    checks[name]=[dict(id=x['id'],status=x['status']) for x in value['results']]
assert [x['id'] for x in checks['before-final'] if x['status']=='FAIL']==['NB01']
assert all(x['status']=='PASS' for name in ('after-final','direct-impact') for x in checks[name])
files=list((R/'backend').rglob('*.py'))
for file in files:ast.parse(file.read_text(encoding='utf-8-sig'),filename=str(file))
assert subprocess.run(['git','diff','--check'],cwd=R).returncode==0
assert not subprocess.check_output(['git','diff','--name-only','--','mobile'],cwd=R).strip()
(D/'CHECKS.json').write_text(json.dumps(dict(results=checks,AST=len(files),AST_status='PASS',TypeScript='PASS exact100-file isolated copy',
    Chrome='1 PASS actual Chrome / actual RAM-ASGI / captured C replay, NOT fresh complete model /chat',mobile_changed=False,diff_check='PASS'),indent=2),encoding='utf8')
paths=['backend/agent/lv4/recommendation_adapter.py','backend/evals/intelligence_boundary_tests.py']
(D/'VERIFIED_SOURCE_MANIFEST.json').write_text(json.dumps({p:hashlib.sha256((R/p).read_bytes()).hexdigest() for p in paths},indent=2),encoding='utf8')
for file in D.rglob('*'):
    if file.is_file() and file.suffix in {'.py','.json','.log','.txt'}:
        assert not re.search(r'(?<![\w])sk-(?:proj-)?[A-Za-z0-9_-]{16,}',file.read_text(encoding='utf8')),file
(D/'ARTIFACT_COPY_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
print(json.dumps(dict(destination=str(D),artifacts=len(manifest),budget=budget)))
