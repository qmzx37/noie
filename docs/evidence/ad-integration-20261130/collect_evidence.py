"""Generate compact evidence from actual results; no model, DB or production access."""
import ast,hashlib,importlib.util,json,os,socket,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
def read(name):return json.loads((ROOT/name).read_text(encoding='utf8'))
def git(*args):return subprocess.check_output(['git',*args],cwd=REPO,text=True,encoding='utf8').strip()
def sha(value):return hashlib.sha256(value).hexdigest()
def canonical(value):return sha(json.dumps(value,sort_keys=True,ensure_ascii=False).encode())
sys.path.insert(0,str(REPO/'backend'))
os.environ.update(NOIE_MODEL_TRANSPORT='responses',DATABASE_URL='',PYTHON_DOTENV_DISABLED='1')
spec=importlib.util.spec_from_file_location('transport_cases',REPO/'backend/evals/local_model_transport_tests.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
with (ROOT/'TRANSPORT_FINAL.txt').open('w',encoding='utf8') as out:
    result=unittest.TextTestRunner(stream=out,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(module))
assert result.wasSuccessful()
tests={'run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors)}
files=['backend/resource_budget.py','backend/local_model_transport.py','backend/evals/local_model_transport_tests.py']
sources={}
for name in files:
    data=(REPO/name).read_bytes();ast.parse(data.decode('utf8'),filename=name)
    sources[name]={'sha256':sha(data),'git_blob':git('hash-object',name),'ast':'PASS'}
baseline='78cad5b20733e9808b48420ad7ce373dc9cdf264'
ancestors={}
for short in ('91b40f6','988b441','9b46cb1','a2b0afd','b307317','754db46','d2d0178','a607d87','11d4275',
              '3b1e597d41e918e7c304910b6272bb14fc589722','9f31e864bbc558584bd35c6fe45b3509301536ad'):
    full=git('rev-parse',short)
    yes=subprocess.run(['git','merge-base','--is-ancestor',full,baseline],cwd=REPO).returncode==0
    ancestors[full]=yes
assert all(ancestors.values())
migrations={}
for path in (REPO/'backend/migrations/versions').glob('*.py'):
    tree=ast.parse(path.read_text(encoding='utf8'));fields={}
    for item in tree.body:
        if isinstance(item,ast.Assign):
            for target in item.targets:
                if isinstance(target,ast.Name) and target.id in {'revision','down_revision'}:fields[target.id]=ast.literal_eval(item.value)
        if isinstance(item,ast.AnnAssign) and isinstance(item.target,ast.Name) and item.target.id in {'revision','down_revision'}:
            fields[item.target.id]=ast.literal_eval(item.value)
    if 'revision' in fields:migrations[fields['revision']]={'parent':fields.get('down_revision'),'file':path.name,'sha256':sha(path.read_bytes())}
parents={p for row in migrations.values() for p in ([row['parent']] if isinstance(row['parent'],str) else row['parent'] or [])}
heads=sorted(set(migrations)-parents)
snapshot=read('CHAT_SNAPSHOT_RESULTS.json')
requests=[canonical(call['request']) for row in snapshot['results'] for call in row['calls']]
assert len(set(requests))==1
chat=[]
for row in snapshot['results']:
    chat.append({key:row[key] for key in ('mode','expected','http','status','before','after','sql','seconds','replay')})
    chat[-1]['routing_calls']=[{'http':call['http'],'body':call['body'],'seconds':call['seconds']} for call in row['calls']]
    chat[-1]['request_statuses']=[r['status'] for r in row['requests']]
    chat[-1]['message_roles']=[m['role'] for m in row['messages']]
    chat[-1]['semantic_evaluation']='NOT_RUN; upstream rejected before generation'
comparison=read('COMPARISON_RESULTS.json')
reviews={
    ('IC01','A'):{'status':'PASS_BOUNDED_RUBRIC','reason':'Conditional device alternatives; no fabricated personal ownership. English response and coarse planning are limitations, not NOIE proof.'},
    ('IC01','B'):{'status':'FAIL','reason':'Calls the user-used repaired A borrowed; proposes a new laptop despite no-purchase intent; implies a quiet library environment without verification.'},
    ('IC02','A'):{'status':'PASS_BOUNDED_RUBRIC','reason':'Recognizes15 minutes, preserves no-extra-contact intent, offers distinct activities without claiming friend intentions.'},
    ('IC02','B'):{'status':'FAIL','reason':'Uses past walking preference despite newer indoor preparation preference; invents reluctance to spend time on phone.'}}
for row in comparison['results']:
    row['review']=reviews[(row['id'],row['condition'])]
    row['reviewer']='single-agent unblinded semantic review; independent review NOT_RUN'
(ROOT/'COMPARISON_REVIEW.json').write_text(json.dumps(comparison,ensure_ascii=False,indent=2),encoding='utf8')
sock=socket.socket();sock.settimeout(1);cleanup=sock.connect_ex(('127.0.0.1',18361));sock.close()
assert cleanup!=0,'Owned model listener still active'
raw={p.name:{'bytes':p.stat().st_size,'sha256':sha(p.read_bytes())} for p in ROOT.iterdir() if p.is_file() and p.name not in {'EVIDENCE.json','RAW_MANIFEST.json'}}
(ROOT/'RAW_MANIFEST.json').write_text(json.dumps(raw,indent=2),encoding='utf8')
runtime=read('RUNTIME_RESULTS.json')
out={
    'date_KST':'2026-11-30','baseline':baseline,'branch':git('branch','--show-current'),'worktree':str(REPO),
    'ancestors':ancestors,'product_sources':sources,'transport_tests':tests,'default_transport_regression':read('DEFAULT_TRANSPORT_REGRESSION.json'),
    'model':{'path':'C:/llm/models/llama3-8b-instruct.Q4_K_M.gguf','sha256':'8ba9baf3a7345f705a11878397500fb25174034f0fd784e83aa4a96aaa47735f',
        'runtime':'llama.cpp7492 ddcb75dd8 CPU','training_context':8192,'slot_context':8192,'slots':1,
        'native_responses':runtime['native_responses'],'input_tokens_template':runtime['routing_input_tokens'],
        'native_error_after_lossless_test_translation':runtime['full_routing_chat_completion'],
        'installed_models':read('INSTALLED_MODEL_METADATA.json'),'final_real_schema_smoke':read('FINAL_TRANSPORT_SMOKE.json'),
        'generation_contract':'full prompts/schema/output reservation unchanged; no new downloads/paid endpoints; no context expansion'},
    'chat':{'db':'SQLite RAM, not PostgreSQL','snapshot_sha256':snapshot['same_db_snapshot_sha256'],
        'request_sha256':requests[0],'all_four_model_request_payloads_identical':True,'routing_clock':snapshot['routing_clock'],
        'auxiliary_emotion_reply_memory':'synthetic/disabled; NOT a full all-model /chat success','results':chat},
    'real_components':{'results_file':'COMPONENT_RESULTS.json','MC01':'FAIL irrelevant memory24 selected at0.8 instead of21/25',
        'EC01':'FAIL APITimeoutError at60.181s, no completed generation, not semantic misclassification',
        'scope_note':'Components ran before final credential/role hardening; prompts and body unchanged. Diagnostic FAILs retained, not final product acceptance.'},
    'comparison':{'freeze':'COMPARISON_FREEZE.json','results':'COMPARISON_REVIEW.json','A':'2 bounded rubric passes, small sample',
        'B':'2 semantic FAIL; no tuning/retry','C':'NOT_RUN full product input exceeds context',
        'conclusion':'NOIE superiority/inferiority comparison cannot be made; unequal input sizes explicitly retained; SQL0 for A/B'},
    'postgres':{'status':'HOLD','docker_context':'desktop-linux','engine':'named pipe dockerDesktopLinuxEngine absent',
        'native_psql_pg_ctl':'not found in PATH; no PostgreSQL process or Program Files installation observed',
        'migration_heads_static':heads,'migration_graph':migrations,'actual_apply':'NOT_RUN','upgrade':'NOT_RUN',
        'constraints_and_independent_connections':'NOT_RUN; no connection, no fake SQLite promotion',
        'approval_plan':{'proposed_container':'noie-ad-pg-20261130','binding':'127.0.0.1:15432',
            'database':'noie_ad_integration','storage':'new disposable dedicated storage only, no existing volume reuse/removal',
            'before_action':'approval for engine startup/new isolated target; inspect current engine/image fingerprints again, no automatic pull',
            'approved_future_scope':'clean/upgrade to current35, ownership/FK/revision, separate connection overlap, Domain Commit/Receipt/Recovery',
            'not_executed':True}},
    'holds':{
        'Object_legacy':'HOLD; missing historical source hashes/approval binding cannot be fabricated; D2_OBJECT_LOCAL_ACCEPTANCE.md:120',
        'PostgreSQL_concurrency':'HOLD; current engine unavailable, no independent DB connection tested',
        'Safe_Mode':'HOLD; local C3 semantic adoption is not global adoption; C_LOCAL_ACCEPTANCE.md:98',
        'Behavior':'HOLD; accepted bounded reports not full Behavior; C_LOCAL_ACCEPTANCE.md:98',
        'sealed_shared_partial_reuse':'HOLD; revocation blocks whole old response, no authority transfer; D3_TASK_SYNTHESIS.md:60-66'},
    'not_run':{'A_final_product_intelligence':'NOT_RUN','B_C_D_model_cooperation':'NOT_RUN','Critic_Arbitrator_independent_model_quality':'NOT_RUN',
        'Chrome_changed_transport_end_to_end':'NOT_RUN; real full judgment cannot generate; no mobile/default transport change',
        'iPhone':'NOT_RUN, separate approval required','external_competitor':'NOT_RUN, no approved external connection',
        'TypeScript':'NOT_RUN mobile unchanged','provider_counts_and_model_tokens_full_chat':'only two rejected routing attempts observed; inference usage unavailable'},
    'cleanup':{'owned_model_pids':[35724,13632],'stopped_after_path_and_port_verification':True,'listener_connect_errno':cleanup,
        'preexisting_matching_processes':'none at initial inventory','other_processes_or_data_removed':False},
    'preservation':{'old_H12_A_D_worktrees':'untouched','original_9_H12_Chrome':'reused not rerun',
        'C3_string_FAIL_vs_semantic_PASS':'preserved','C3_real_model3_NOT_RUN':'preserved',
        'D1_N01_original_upstream_FAIL_and13_NOT_RUN':'preserved','V07_AD12_T12_originals':'preserved',
        'production_DB_credentials_external_upload_push_merge_deploy':'none'},
    'status':'PARTIAL integration; Release BLOCKED; no whole A-D intelligence PASS',
    'harness_issues':['Initial standalone component import order corrected to existing app startup order; no model call before correction',
        'Initial unit Mock replaced global httpx.Client type; test-only patch target corrected before final18PASS'],
    'next_required':['Provide separately approved isolated model/runtime with proven full prompt+schema+output capacity; current routing alone9677+8192=17869 tokens budget',
        'Rerun frozen C condition and real A-D semantic/cooperation cases once capacity is available; preserve current model FAILs',
        'Approve the explicit disposable PG target plan before starting engine/container/Migrations',
        'Only then assess genuine end-to-end Chrome, existing HOLDs and separately approved iPhone scenarios']}
(ROOT/'EVIDENCE.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'transport_tests':tests,'default_regression':out['default_transport_regression'],'migration_heads':heads,
    'identical_requests':len(set(requests))==1,'listener_absent':cleanup!=0,'sources':sources},ensure_ascii=False,indent=2))
