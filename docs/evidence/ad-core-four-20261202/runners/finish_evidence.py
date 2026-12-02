"""Supplement first verified product artifacts without overwriting their history."""
import ast,hashlib,json,re,shutil,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-core-four-20261202'
manifest=json.loads((D/'ARTIFACT_COPY_MANIFEST.json').read_text())
def copy(src,dest):
    assert not dest.exists(),str(dest)
    dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
    manifest.append(dict(path=str(dest.relative_to(D)).replace('\\','/'),sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),bytes=dest.stat().st_size))
for name in ('reading-before','reading-after'):
    for rel in ('EVIDENCE.json','stdout.txt','stderr.txt','process.json'):
        copy(H/name/rel,D/'runs'/name/rel)
for file in (H/'chrome-reading').rglob('*'):
    if file.is_file() and 'profile' not in file.relative_to(H/'chrome-reading').parts and file.suffix in {'.json','.png','.txt','.log'}:
        copy(file,D/'web/chrome-reading'/file.relative_to(H/'chrome-reading'))
for name in ('web_reading.py','verify_commit.py','finish_evidence.py'):
    copy(H/name,D/'runners'/name)
copy(D/'PRODUCT_SOURCE_MANIFEST.json',D/'INITIAL_PRODUCT_SOURCE_MANIFEST.json')
copy(D/'COMMIT_SOURCE_MATCH.json',D/'INITIAL_COMMIT_SOURCE_MATCH.json')
files=json.loads((D/'PRODUCT_SOURCE_MANIFEST.json').read_text())
latest={p:hashlib.sha256((R/p).read_bytes()).hexdigest() for p in files}
(D/'PRODUCT_SOURCE_MANIFEST.json').write_text(json.dumps(latest,indent=2),encoding='utf8')
commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=R,text=True).strip()
assert commit=='55b0ca1a9edb7002991bb6da4e890ce59e9bfe3c'
rows=[]
for name,sha in latest.items():
    tree=subprocess.check_output(['git','rev-parse',f'HEAD:{name}'],cwd=R,text=True).strip()
    local=subprocess.check_output(['git','hash-object',name],cwd=R,text=True).strip();assert tree==local,name
    rows.append(dict(path=name,raw_sha256=sha,committed_blob=tree,normalized_worktree_blob=local,match=True))
(D/'COMMIT_SOURCE_MATCH.json').write_text(json.dumps(dict(product_commit=commit,all_match=True,files=rows),indent=2),encoding='utf8')
checks=json.loads((D/'CHECKS.json').read_text())
after=json.loads((H/'reading-after/EVIDENCE.json').read_text(encoding='utf8'))
before=json.loads((H/'reading-before/EVIDENCE.json').read_text(encoding='utf8'))
assert before['results'][0]['status']=='FAIL'
assert all(r['status']=='PASS' for r in after['results']) and len(after['results'])==6
for file in (R/'backend').rglob('*.py'):ast.parse(file.read_text(encoding='utf-8-sig'),filename=str(file))
assert subprocess.run(['git','diff','--check'],cwd=R).returncode==0
checks.update(initial_verified_product='cbb59fb4f5b9736c26e4b91bed2691b18e96fa6a',final_verified_product=commit,
    supplemental_cases=dict(new_SF17='FAIL -> PASS',direct_impact=5,run_total=6,overlap_not_summed=True),
    Chrome='2 previous captured/controlled PASS +1 new controlled negative PASS; not three intelligence PASS')
(D/'CHECKS.json').write_text(json.dumps(checks,indent=2),encoding='utf8')
assert hashlib.sha256((H/'API_LEDGER.json').read_bytes()).digest()==hashlib.sha256((D/'raw/API_LEDGER.json').read_bytes()).digest()
for row in manifest:assert hashlib.sha256((D/row['path']).read_bytes()).hexdigest()==row['sha256'],row['path']
for file in D.rglob('*'):
    if file.is_file() and file.suffix in {'.json','.txt','.py','.log'}:
        assert not re.search(r'(?<![\w])sk-(?:proj-)?[A-Za-z0-9_-]{16,}',file.read_text(encoding='utf8')),str(file)
(D/'ARTIFACT_COPY_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
print(json.dumps(dict(final=commit,source_files=len(rows),supplemental_pass=6,API_unchanged=True)))
