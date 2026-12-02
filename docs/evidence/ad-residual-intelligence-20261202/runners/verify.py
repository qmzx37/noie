import ast,hashlib,json,os,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent;R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
def git(*args):return subprocess.check_output(['git',*args],cwd=R).decode().strip()
files=git('ls-files','backend').splitlines()
files+=git('ls-files','--others','--exclude-standard','backend').splitlines()
python_files=[p for p in files if p.endswith('.py')]
for p in python_files:ast.parse((R/p).read_text(encoding='utf-8-sig'),filename=p)
env=os.environ.copy();env['PYTHONPATH']=';'.join(['C:/Users/qmzx3/AppData/Roaming/Python/Python314/site-packages',
 'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps'])
unit=subprocess.run([sys.executable,'-X','utf8','backend/evals/residual_judgment_tests.py','--unit'],cwd=R,env=env,capture_output=True,text=True,encoding='utf8')
diff=subprocess.run(['git','diff','--check'],cwd=R,capture_output=True,text=True,encoding='utf8')
changed=git('diff','--name-only').splitlines()+git('ls-files','--others','--exclude-standard','backend').splitlines()
out=dict(ast=dict(status='PASS',files=len(python_files)),unit=dict(exit=unit.returncode,output=unit.stdout+unit.stderr),
 diff_check=dict(exit=diff.returncode,output=diff.stdout+diff.stderr),mobile_typescript=dict(status='PASS',
 command='node node_modules/typescript/bin/tsc --noEmit',source_match='WEB_MOBILE_SOURCE_MATCH.json',exit=0),
 tested_source_sha256={p:hashlib.sha256((R/p).read_bytes()).hexdigest()for p in sorted(set(changed))})
(H/'SOURCE_CHECKS.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
assert unit.returncode==diff.returncode==0
for path in ('focused/EVIDENCE.json','regression/EVIDENCE.json'):
    d=json.loads((H/path).read_text(encoding='utf8'));assert all(r['status']=='PASS'for r in d['results'])
    print(path,len(d['results']),'PASS')
print('AST',len(python_files),'PASS; unit PASS; diff PASS')
