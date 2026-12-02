"""Compare verified source bytes and Git-normalized blobs; no product edits."""
import hashlib,json,subprocess
from pathlib import Path
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-core-four-20261202'
commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=R,text=True).strip()
assert commit=='cbb59fb4f5b9736c26e4b91bed2691b18e96fa6a'
files=json.loads((D/'PRODUCT_SOURCE_MANIFEST.json').read_text(encoding='utf8'))
rows=[]
for name,sha in files.items():
    assert hashlib.sha256((R/name).read_bytes()).hexdigest()==sha,name
    tree=subprocess.check_output(['git','rev-parse',f'HEAD:{name}'],cwd=R,text=True).strip()
    local=subprocess.check_output(['git','hash-object',name],cwd=R,text=True).strip()
    assert tree==local,name
    rows.append(dict(path=name,raw_sha256=sha,committed_blob=tree,normalized_worktree_blob=local,match=True))
for ancestor in ('76afdc5ab1d15e43cdea15cf8b08786b9d787385','ecc98b9862877f20b7210fedf144f657c06cf998'):
    assert subprocess.run(['git','merge-base','--is-ancestor',ancestor,'HEAD'],cwd=R).returncode==0
changed=subprocess.check_output(['git','diff','--name-only','ecc98b9862877f20b7210fedf144f657c06cf998','HEAD'],cwd=R,text=True).splitlines()
assert set(changed)==set(files),changed
(D/'COMMIT_SOURCE_MATCH.json').write_text(json.dumps(dict(product_commit=commit,all_match=True,ancestors_verified=True,files=rows),indent=2),encoding='utf8')
print(json.dumps(dict(product_commit=commit,files=len(rows),all_match=True)))
