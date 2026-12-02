"""Typecheck an existing isolated mobile copy only after exact tracked-source match."""
import hashlib,json,subprocess,time
from pathlib import Path
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
H=Path(__file__).resolve().parent
C=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-approved-execution-20261201-1/web-current/product')
names=subprocess.run(['git','ls-files','--','mobile'],cwd=R,capture_output=True,text=True,check=True).stdout.splitlines()
differences=[];same=[]
for name in names:
    src,dst=R/name,C/name
    if not dst.is_file() or src.read_bytes()!=dst.read_bytes():differences.append(name)
    else:same.append(dict(path=name,sha256=hashlib.sha256(src.read_bytes()).hexdigest()))
result=dict(checked_files=len(names),source_matches=same,differences=differences,new_dependency_install=False)
if differences:result.update(status='NOT_RUN',reason='existing copy not exact current source')
else:
    started=time.perf_counter()
    ran=subprocess.run(['node',str(C/'mobile/node_modules/typescript/bin/tsc'),'--noEmit','--project',str(C/'mobile/tsconfig.json')],
        cwd=C/'mobile',capture_output=True,text=True)
    result.update(status='PASS' if ran.returncode==0 else 'FAIL',exit_code=ran.returncode,stdout=ran.stdout,stderr=ran.stderr,
        seconds=time.perf_counter()-started,scope='unchanged tracked current mobile through verified existing isolated copy')
(H/'TYPESCRIPT.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in result.items() if k!='source_matches'},ensure_ascii=True))
