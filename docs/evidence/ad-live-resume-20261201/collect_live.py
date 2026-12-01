"""Allowlisted synthetic evidence preservation; never imports model or DB clients."""
import hashlib,json,os,shutil,subprocess,winreg
from pathlib import Path

R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
H=Path(__file__).resolve().parent
O=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-approved-execution-20261201-1')
D=R/'docs/evidence/ad-live-resume-20261201'
BASE='38423693a68436d4344faaf47af9122a11030b19'
PRODUCT='76afdc5ab1d15e43cdea15cf8b08786b9d787385'
def git(*args):return subprocess.run(['git',*args],cwd=R,capture_output=True,check=True).stdout
def load(p):return json.loads(p.read_text(encoding='utf8'))
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
assert git('rev-parse','HEAD').decode().strip()==BASE
git('diff','--exit-code',PRODUCT,'--','backend','mobile')
git('diff','--exit-code','--','docs/evidence/ad-approved-execution-20261201','docs/evidence/ad-integration-20261130')

with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment') as reg:
    key=winreg.QueryValueEx(reg,'NOIE_INTEGRATION_OPENAI_API_KEY')[0]
    project=winreg.QueryValueEx(reg,'NOIE_INTEGRATION_OPENAI_PROJECT')[0]
process=os.environ.get('NOIE_INTEGRATION_OPENAI_API_KEY','')
process_project=os.environ.get('NOIE_INTEGRATION_OPENAI_PROJECT','')
assert isinstance(key,str) and key.startswith('sk-') and not any(c.isspace() for c in key)
assert isinstance(project,str) and project.startswith('proj_') and not any(c.isspace() for c in project)
credentials=dict(user_key_present=True,user_key_expected_prefix=True,user_key_whitespace=False,
    process_key_present=bool(process),process_key_expected_prefix=process.startswith('sk-'),
    process_key_whitespace=any(c.isspace() for c in process),process_user_key_equal=process==key,
    project_present=bool(project),project_expected_prefix=True,process_user_project_equal=project==process_project,
    current_account_owns_HKCU_environment=True,
    selected_scope='User HKCU exact dedicated variables; no Process or operating fallback',
    project_test_only='user confirmed; administrative project display-name query NOT_RUN')
assert credentials['process_key_whitespace'] and not credentials['process_user_key_equal']
assert credentials['process_user_project_equal']
write(H/'CREDENTIAL_CHECK.json',credentials)

private=load(O/'PG_RUNTIME_PRIVATE.json')
secret_values=[key,project,private['password']]
copies={
    'raw/api/'+n:O/n for n in ('API_LEDGER.json','API_LEDGER.first-401.json','LUNA_RESULTS.json',
        'LUNA_PRODUCT_RESULTS.json','LUNA_PRODUCT_RESULTS.ram-clock-harness-before.json',
        'luna_boundary.py','luna_run.py','luna_product_run.py')}
copies.update({'raw/pg/'+n:H/n for n in ('PG_BOOTSTRAP.json','PG_RESULTS.json',
    'pg_product_tests.py','pg_verify.py','pg_resume.py','pg_loopback_forward.py')})
copies.update({n:H/n for n in ('LIVE_REVIEW.json','CREDENTIAL_CHECK.json','review_live.py','collect_live.py')})
for target,source in copies.items():
    raw=source.read_bytes()
    assert not any(s.encode() in raw for s in secret_values),'secret exclusion failed'
    destination=D/target;destination.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(source,destination)
    assert sha(source)==sha(destination)

ledger=load(O/'API_LEDGER.json')
first=load(O/'API_LEDGER.first-401.json')
assert ledger['attempts'][0]==first['attempts'][0]
prior=load(R/'docs/evidence/ad-approved-execution-20261201/API_LEDGER.json')
assert ledger['attempts'][0]==prior['attempts'][0]
assert ledger['halt']=='approved_input_reservation_limit_reached'
review=load(H/'LIVE_REVIEW.json');pg=load(H/'PG_RESULTS.json')
assert len(pg['cases'])==1 and pg['cases'][0]['status']=='PASS'
assert pg['cases'][0]['id']=='PG-R05-independent-concurrent-explicit-recovery'
docker=subprocess.run(['docker','--context','desktop-linux','inspect','noie-ad-pg-20261130',
    '--format','{{.State.Status}}'],capture_output=True,text=True,check=True).stdout.strip()
assert docker=='exited'
source_files=[]
for name in git('ls-files','--','backend','mobile').decode().splitlines():
    path=R/name
    if path.is_file():source_files.append(dict(path=name,sha256=sha(path)))
source=dict(product=PRODUCT,starting_handoff=BASE,backend_mobile_diff_from_product=[],
    current_backend_mobile_files=source_files,
    tree_objects=git('ls-tree','-r',PRODUCT,'--','backend','mobile').decode().splitlines(),
    old_evidence_and_frozen_inputs_unchanged=True,
    test_source_match='All model/PG runs used unchanged baseline product; initial/final Git check unchanged')
write(D/'SOURCE_MATCH.json',source)
for path in [D/'REPORT.txt',D/'.gitattributes',D/'SOURCE_MATCH.json',R/'docs/AD_MODEL_MEMORY_EMOTION_20261130.md']:
    assert not any(s.encode() in path.read_bytes() for s in secret_values)
manifest=[dict(path=str(p.relative_to(D)).replace('\\','/'),bytes=p.stat().st_size,sha256=sha(p))
    for p in sorted(D.rglob('*')) if p.is_file() and p.name!='EVIDENCE.json']
evidence=dict(starting_head=BASE,product=PRODUCT,new_product_commit=None,scope='actual Luna + actual isolated PG concurrent Recovery; no new Chrome',
    verdict='PARTIAL',credentials=credentials,budget=review['budget'],
    actual_model_semantic_results=review['components'],comparison=review['comparison'],
    actual_pg_case=pg['cases'][0],pg_task_container_final_status=docker,
    original_pg_r03='FAIL retained at ../ad-approved-execution-20261201/PG_RESULTS.aggregate-behavior-recovery-block.json',
    unchanged_product=True,prior_chrome='reused original synthetic2PASS; not actual Luna Chrome',
    commands=['python luna_run.py --resume-corrected-credential',
        'python luna_product_run.py (first RAM fixture409; actual A/B outputs retained)',
        'python luna_product_run.py --skip-ab (aware fixture clock)',
        'python pg_resume.py --product-only --case=PG-R05-independent-concurrent-explicit-recovery',
        'python review_live.py (offline; API halt persisted)',
        'python collect_live.py (offline except read-only Docker status; no API/DB)'],
    protected={'original_first401_unchanged':True,'old_repository_evidence_unchanged':True,
        'no_credentials_or_project_value_in_artifacts':True,'no_operating_connections':True,
        'no_Llama_or_new_download':True,'no_new_product_or_UI_changes':True,
        'no_push_merge_deploy':True,'no_new_migration':True},
    holds=review['preserved'],manifest=manifest,
    manifest_scope='Raw artifact SHA256; excludes this self-index; staged and committed bytes verified separately.')
write(D/'EVIDENCE.json',evidence)
assert not any(s.encode() in (D/'EVIDENCE.json').read_bytes() for s in secret_values)
print(json.dumps(dict(files=len(manifest)+1,source_files=len(source_files),api_requests=review['budget']['requests'],
    pg_case=pg['cases'][0]['status'],product_unchanged=True,secrets_excluded=True,container=docker)))
