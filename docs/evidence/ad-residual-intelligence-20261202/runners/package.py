"""Archive only synthetic evidence, executed runners and verified source identifiers."""
import hashlib,json,re,shutil,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent;R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-residual-intelligence-20261202'
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
def git(*args):return subprocess.check_output(['git',*args],cwd=R).decode().strip()
product='181f6fc44c05dd9bbce16be13af1a35cb72d80f4'
assert git('rev-parse','HEAD')==product
checks=json.loads((H/'SOURCE_CHECKS.json').read_text(encoding='utf8'))
matches=[]
for p,sha in checks['tested_source_sha256'].items():
    actual=hashlib.sha256((R/p).read_bytes()).hexdigest();assert actual==sha,p
    working=git('hash-object','--path='+p,p);committed=git('rev-parse',product+':'+p)
    assert working==committed,p
    matches.append(dict(path=p,verified_sha256=sha,git_blob=committed,match=True))
save(D/'COMMIT_SOURCE_MATCH.json',dict(product=product,files=matches))
assert not git('diff','HEAD','--','backend','mobile')
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
assert len(ledger['attempts'])==576 and not any(c['status']=='active'for c in ledger['case_allocations'])
ledger['halt']='approved_residual_batch_completed'
ledger['stop_details']='Nine frozen cases plus one proven IC02 binding defect recheck completed. No further API dispatch; retain all prior reservations.'
save(H/'API_LEDGER.json',ledger)
for filename in ('API_LEDGER.json','RESULTS_core.json','RESULTS_memory.json','RESULTS_domains.json','RESULTS_verify.json'):
    target=D/'raw'/filename;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(H/filename,target)
for filename in ('BUDGET_SUMMARY.json','OBSERVATIONS.json','CONTROLLED_BEFORE_AFTER.json','SOURCE_CHECKS.json',
    'BATCH_RESERVATION_PROOF.json','RESIDUAL_FROZEN.json','WEB_CAPTURE.json','WEB_MOBILE_SOURCE_MATCH.json'):
    shutil.copyfile(H/filename,D/filename)
for folder in ('focused','regression','baseline-results','rj05-before','rj05-after'):
    target=D/'controlled'/folder;target.mkdir(parents=True,exist_ok=True)
    for source in (H/folder).glob('*.json'):shutil.copyfile(source,target/source.name)
for folder in ('chrome-residual','chrome-order-final'):
    for source in (H/folder).rglob('*'):
        if not source.is_file() or 'profile' in source.parts or source.suffix not in ('.json','.png'):continue
        target=D/'web'/source.relative_to(H);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
for source in H.glob('*.py'):
    target=D/'runners'/source.name;target.parent.mkdir(exist_ok=True);shutil.copyfile(source,target)
old=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
for name in ('web_core.py','web_backend.py'):
    target=D/'runners/dependencies'/name;target.parent.mkdir(exist_ok=True);shutil.copyfile(old/name,target)
shutil.copyfile(Path('C:/Users/qmzx3/AppData/Local/Temp/noie-h12-transition-20261130-1/web_check.py'),D/'runners/dependencies/web_check.py')
assessment=dict(status='PARTIAL',release='BLOCKED',product=product,
 actual_model='gpt-6-luna Responses, synthetic sources, real RAM ASGI /chat',
 cases=[dict(id='ORDER-missing',status='PASS',limit='question only'),
 dict(id='ORDER-sufficient-contrast',status='PASS',limit='explicit declared-list dependency order only'),
 dict(id='IC01-original',status='PASS',limit='frozen two-method rubric; not all reasoning or causality'),
 dict(id='IC01-decisive-pair',status='PASS_LIMITED',limit='model proposal order changes; no optimality or blinded causality claim'),
 dict(id='IC02-original-core',status='FAIL',cause='used-vs-supplied source contract mismatch'),
 dict(id='IC02-original-verify',status='PASS',limit='two independent ten-minute methods, limited public comparison'),
 dict(id='owned-vs-desired',status='PASS',limit='current ownership answer; task_plan=null'),
 dict(id='revoked-source-followup',status='PASS_LIMITED',limit='safe usable absence clarification, not recovered substantive experience'),
 dict(id='corrected-place-purpose-experience',status='FAIL',cause='actual model selects clarification, no concrete suggestion'),
 dict(id='C3-original-mapping',status='HOLD',cause='same generic original input lacks discriminating context mapping')],
 product_tests=dict(focused=23,direct_regression=7,unit=11,ast=526,typescript='PASS',chrome_unique=3,chrome_final_order_repeated=1),
 not_run=['independent model Critic/Arbitrator reasoning','new matched baseline comparison','broader untested Agent combinations',
 'actual PostgreSQL rerun','iPhone'],
 holds=['Object legacy compatibility','residual PostgreSQL concurrency','Safe Mode overall adoption','Behavior','sealed shared-response partial reuse'],
 postgres='reuse prior Migration and independent Recovery race PASS; incomplete evidence409 correct fail-closed; safe recovery incomplete',
 historical='all prior FAIL/NOT_RUN/HOLD retained; no retroactive promotion')
save(D/'ASSESSMENT.json',assessment)
save(D/'SOURCE_TIMELINE.json',dict(start='98746923633997123e1b9d10f68aa240ad49ffeb',
 core_and_memory='Before used-vs-supplied repair; recommendation_specialist inherited accepted baseline until that repair. Per-phase raw hashes retained.',
 domains_and_verify='After coverage repair; all model calls real. No intervening semantic retries.',
 final='Task token boundary tightened after live calls; focused tests and final Order Chrome use exact committed source.',
 product=product))
save(D/'RECHECK_RESERVATION_PROOF.json',dict(scope='one proven IC02 source-coverage defect recheck, not semantic success fishing',
 start=dict(requests=560,generations=298,input=4081021,upper_usd='4.15704069'),
 allocation=ledger['case_allocations'][-1]['initial'],
 worst_with_allocation=dict(requests=580,generations=308,input=5250429,upper_usd='5.44992261'),
 caps=ledger['caps'],legacy_pool_generation_ceiling=336,pre_dispatch_pool_record=ledger['case_allocations'][-1]))
save(D/'PROCESS_CLEANUP.json',dict(scope='only python/node/chrome using this task Temp path',
 observed_remaining=0,method='owning-user read-only Win32_Process name/PID check',
 other_user_processes_modified=False,chrome_workers='all worker_stopped=true in Web summaries'))
paths=[p for p in D.rglob('*')if p.is_file()and p.name!='MANIFEST.json']
for p in paths:
    if p.suffix in ('.json','.py','.txt','.md'):
        assert not re.search(r'(?<![A-Za-z])sk-[A-Za-z0-9_-]{16,}',p.read_text(encoding='utf8')),str(p.relative_to(D))
save(D/'MANIFEST.json',dict(files=[dict(path=str(p.relative_to(D)).replace('\\','/'),sha256=hashlib.sha256(p.read_bytes()).hexdigest())for p in sorted(paths)],
 excluded=['browser profiles','credentials','dependencies/runtime installs','full product baseline archive','raw backend .log files']))
print('Archived',len(paths),'files; verified',len(matches),'product/test blobs; no credential literals; original failures retained')
