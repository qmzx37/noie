"""Preserve allowlisted synthetic artifacts, never credentials/profiles/dependencies."""
import ast,hashlib,json,re,shutil,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-core-four-20261202'
assert not D.exists()
D.mkdir(parents=True)
copied=[]
def copy(src,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(src,dest)
    copied.append(dict(path=str(dest.relative_to(D)).replace('\\','/'),sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),bytes=dest.stat().st_size))
for name in ('API_LEDGER.json','LUNA_PRODUCT_RESULTS.json','STATE_RETEST_RESULTS.json','VERIFIED_SOURCE_MANIFEST.json','WEB_MOBILE_SOURCE_MATCH.json'):
    copy(H/name,D/'raw'/name)
for name in ('launch_tests.py','core_model_run.py','prepare_actual.py','prepare.py','state_retest.py','luna_boundary.py','luna_product_run.py','core_trace.py','web_core.py','web_backend.py','package_evidence.py'):
    copy(H/name,D/'runners'/name)
for name in ('final-before','final-focused','final-v2','final-verified','after-1','after-2','after-3','after-4','before','before-2','diagnose','diagnose-2'):
    for rel in ('EVIDENCE.json','stdout.txt','stderr.txt','process.json'):
        if (H/name/rel).is_file():copy(H/name/rel,D/'runs'/name/rel)
for directory in ('chrome-core','chrome-core-2'):
    for file in (H/directory).rglob('*'):
        if file.is_file() and 'profile' not in file.relative_to(H/directory).parts and file.suffix in {'.json','.png','.txt','.log'}:
            copy(file,D/'web'/directory/file.relative_to(H/directory))
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
attempts=ledger['attempts'];new=attempts[92:]
usage_rows=[r for r in attempts if r.get('kind')=='generation' and r.get('usage')]
def usage(rows):
    return {k:sum(r.get('usage',{}).get(k,0) or 0 for r in rows) for k in ('input_tokens','output_tokens','total_tokens')}
budget=dict(cumulative_requests=len(attempts),cumulative_generations=sum(r['kind']=='generation' for r in attempts),
    new_requests=len(new),new_generations=sum(r['kind']=='generation' for r in new),
    counted_reserved_input=sum(r.get('charged_input_tokens',0) for r in attempts),
    conservative_usd_upper=sum(r.get('cost_upper_usd',0) for r in attempts),caps=ledger['caps'],
    reported_generation_usage_cumulative=usage(usage_rows),reported_generation_usage_this_task=usage(new),
    actual_billed_usd='UNKNOWN; no invoice/accounting API queried',
    original_401_reserved_input=attempts[0]['charged_input_tokens'],original_401_reserved_usd=attempts[0]['cost_upper_usd'])
budget.update(remaining_requests=160-budget['cumulative_requests'],remaining_input=2500000-budget['counted_reserved_input'],
    remaining_conservative_usd=3-budget['conservative_usd_upper'],stop_reason='7 API slots cannot fund the observed 11-14 request full /chat; no more paid requests')
(D/'BUDGET.json').write_text(json.dumps(budget,indent=2),encoding='utf8')
manifest={f:hashlib.sha256((R/f).read_bytes()).hexdigest() for f in json.loads((H/'VERIFIED_SOURCE_MANIFEST.json').read_text())}
(D/'PRODUCT_SOURCE_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
checks={}
for name in ('final-before','final-verified'):
    v=json.loads((H/name/'EVIDENCE.json').read_text(encoding='utf8'))
    checks[name]=[dict(id=r['id'],status=r['status']) for r in v['results']]
(D/'FOCUSED_RESULTS.json').write_text(json.dumps(checks,indent=2),encoding='utf8')
ast_files=list((R/'backend').rglob('*.py'))
for file in ast_files:ast.parse(file.read_text(encoding='utf-8-sig'),filename=str(file))
assert all(r['status']=='PASS' for r in checks['final-verified'])
assert subprocess.run(['git','diff','--check'],cwd=R).returncode==0
assert not subprocess.check_output(['git','diff','--name-only','--','mobile'],cwd=R).strip()
assert attempts[:92]==json.loads((R/'docs/evidence/ad-live-resume-20261201/raw/api/API_LEDGER.json').read_text(encoding='utf8'))['attempts']
(D/'CHECKS.json').write_text(json.dumps(dict(ast_files=len(ast_files),AST='PASS',diff_check='PASS',
    TypeScript='PASS; node node_modules/typescript/bin/tsc --noEmit in exact100-file matching isolated mobile copy',
    mobile_changed=False,original_92_attempts_unchanged=True,focused_cases=len(checks['final-verified']),Chrome='2 PASS, captured/controlled Recommendation only'),indent=2),encoding='utf8')
for file in D.rglob('*'):
    if file.is_file() and file.suffix in {'.json','.py','.txt','.log'}:
        value=file.read_text(encoding='utf8')
        assert not re.search(r'(?<![\w])sk-(?:proj-)?[A-Za-z0-9_-]{16,}',value),str(file)
(D/'ARTIFACT_COPY_MANIFEST.json').write_text(json.dumps(copied,indent=2),encoding='utf8')
print(json.dumps(dict(destination=str(D),copied=len(copied),budget=budget)))
