"""Sanitized local-only process; existing dependency assets, no installs."""
import json
import os
from pathlib import Path
import site
import subprocess
import sys

H=Path(__file__).resolve().parent
out=H/(sys.argv[1] if len(sys.argv)>1 else 'first')
out.mkdir();(out/'results').mkdir()
env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(out))
code="import sys,runpy;sys.path[:0]=[sys.argv.pop(1),sys.argv.pop(1)];sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
cmd=[sys.executable,'-B','-c',code,'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps',
    site.getusersitepackages(),str(H/'legacy_cases.py'),'--child',str(out),
    'C:/Users/qmzx3/noie-worktrees/ad-integration-20261130',*(sys.argv[2:] or ['OL01','OL02','OL03'])]
with (out/'stdout.txt').open('x',encoding='utf8') as stdout,(out/'stderr.txt').open('x',encoding='utf8') as stderr:
    r=subprocess.run(cmd,env=env,stdout=stdout,stderr=stderr,timeout=150)
(out/'PROCESS.json').write_text(json.dumps(dict(exit=r.returncode,scope='RAM/ASGI; no PostgreSQL/actual model',new_paid_api_calls=0)),encoding='utf8')
print(json.dumps(dict(exit=r.returncode,out=str(out))))
raise SystemExit(r.returncode)
