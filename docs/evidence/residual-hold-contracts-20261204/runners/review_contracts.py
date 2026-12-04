"""Source/evidence reuse only; NOT a new runtime acceptance or model evaluation."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
H=Path(__file__).resolve().parent
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT).decode('utf8')
def sha(value):return hashlib.sha256(value).hexdigest()
def function(text,name):
    return next(n for n in ast.parse(text).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name)
def compare(path,name,baseline):
    now=(ROOT/path).read_text(encoding='utf8')
    old=git('show',baseline+':'+path)
    return dict(path=path,function=name,approved_reference=baseline,
        normalized_AST_equal=ast.dump(function(now,name),include_attributes=False)==ast.dump(function(old,name),include_attributes=False),
        current_source_sha256=sha((ROOT/path).read_bytes()),scope='STATIC invariant/source reuse, not runtime/adoption PASS')
checks=[compare('backend/lv4_production_service.py','_future_suggest_operation','662afe9e59cec549ba86a008db95fe682458b8fc'),
    compare('backend/chat_recovery_service.py','bound_policy_deadline','76afdc5ab1d15e43cdea15cf8b08786b9d787385')]
raw_path='docs/evidence/ad-approved-execution-20261201/PG_RESULTS.aggregate-behavior-recovery-block.json'
raw=json.loads((ROOT/raw_path).read_text(encoding='utf-8-sig'))
diagnostics=[]
def visit(v,path='$'):
    if isinstance(v,dict):
        if 'evidence_complete' in v and 'grounding_complete' in v:
            diagnostics.append(dict(path=path,evidence_complete=v['evidence_complete'],grounding_complete=v['grounding_complete'],
                recovery_policy=v.get('policy',v.get('recovery_policy'))))
        for k,x in v.items():visit(x,path+'.'+k)
    elif isinstance(v,list):
        for i,x in enumerate(v):visit(x,path+'['+str(i)+']')
visit(raw)
result=dict(product='959bd7776cadc0627505ed4b958fbce2567b49bd',source_head=git('rev-parse','HEAD').strip(),new_paid_api_calls=0,new_postgresql_runs=0,
    static_source_checks=checks,original_behavior_recovery_evidence=dict(path=raw_path,sha256=sha((ROOT/raw_path).read_bytes()),
        diagnostics=diagnostics,status='original409 reused, not rerun'),
    contracts=dict(safe_mode='general free prose denied; supported bounded profiles do not authorize arbitrary prose or full adoption',
        behavior='complete immutable evidence+grounding+policy required; missing historical aggregate dependencies cannot be fabricated',
        object_legacy='missing thing_request_source_binding on older change history denies trust; no current-content backfill'),
    decisions=dict(safe_mode=dict(status='HOLD pending explicit adoption decision',recommended='accept bounded restrictive mode and its documented unsupported-expression losses',
        alternative='require separately approved source-bound expression coverage; no free-text re-enable'),
        behavior=dict(status='HOLD for incomplete aggregate Recovery support',recommended='keep409 and exclude unavailable historical proofs from automatic Recovery; retain valid complete-material Recovery',
        alternative='approve minimal full dependency snapshot contract for future results; old incomplete seals remain unrecoverable without genuine evidence'),
        object_legacy=dict(status='HOLD for unverified historical-data compatibility',recommended='exclude unverified legacy chains from current inference/mutation while retaining audit and independent valid objects',
        alternative='separately design owner-scoped quarantine/re-attestation as NEW evidence, never retroactive hashes or old Receipt reuse')),
    evidence_reused=['docs/BEHAVIOR_SUGGEST_SAFE_MODE.md','docs/C_LOCAL_ACCEPTANCE.md','docs/D2_OBJECT_LOCAL_ACCEPTANCE.md',
        'docs/evidence/pg-residual-safety-20261204/REPORT.txt','docs/evidence/pg-native-residual-20261204/REPORT.txt'],
    release='BLOCKED',integration='PARTIAL')
(H/'CONTRACT_REVIEW.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(dict(static_checks=[dict(function=c['function'],unchanged=c['normalized_AST_equal']) for c in checks],
    reused_diagnostics=diagnostics,new_runtime_acceptance=False),ensure_ascii=True))
