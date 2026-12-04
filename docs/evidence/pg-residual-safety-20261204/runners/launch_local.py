"""Run only new ordered-fault cases using already-installed, local dependencies."""
import json
import os
from pathlib import Path
import site
import subprocess
import sys

H = Path(__file__).resolve().parent
out = H/(sys.argv[1] if len(sys.argv)>1 else 'local-first')
out.mkdir()
(out/'results').mkdir()
env = {k: os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1',
    PYTHONDONTWRITEBYTECODE='1', NOIE_C_TEST_OUTPUT=str(out))
code = "import sys,runpy;sys.path[:0]=[sys.argv.pop(1),sys.argv.pop(1)];sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
deps = 'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps'
cmd = [sys.executable,'-B','-c',code,deps,site.getusersitepackages(),str(H/'local_residual.py'),
    '--child',str(out),'C:/Users/qmzx3/noie-worktrees/ad-integration-20261130',*(sys.argv[2:] or ['LF01','LF02','LF03','OH01'])]
with (out/'stdout.txt').open('x',encoding='utf8') as stdout, (out/'stderr.txt').open('x',encoding='utf8') as stderr:
    ran = subprocess.run(cmd, env=env, stdout=stdout, stderr=stderr, timeout=150)
(out/'PROCESS.json').write_text(json.dumps(dict(exit=ran.returncode, scope='RAM/ASGI ordered faults; actual PG NOT_RUN',
    paid_api_calls=0, dependencies='Existing local python-dateutil2.9.0.post0/six1.17.0 reused; no install')),encoding='utf8')
print(json.dumps(dict(exit=ran.returncode,output=str(out))))
raise SystemExit(ran.returncode)
