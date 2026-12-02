"""Local installed constraints, guarded existing RAM runner, no model/network."""
import argparse,json,os,site,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--out',required=True);p.add_argument('cases',nargs='+');a=p.parse_args()
out=Path(a.out);out.mkdir();(out/'results').mkdir()
env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(out))
code="import sys,runpy;sys.path.insert(0,sys.argv.pop(1));sys.path.insert(0,sys.argv.pop(1));sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
cmd=[sys.executable,'-B','-c',code,str(H/'deps'),site.getusersitepackages(),str(Path(a.source)/'backend/evals/core_semantic_tests.py'),'--child',str(out),a.source,*a.cases]
with (out/'stdout.txt').open('x',encoding='utf8') as stdout,(out/'stderr.txt').open('x',encoding='utf8') as stderr:
    ran=subprocess.run(cmd,env=env,stdout=stdout,stderr=stderr,timeout=240)
(out/'process.json').write_text(json.dumps(dict(exit=ran.returncode,timeout=False,mode='controlled model RAM-ASGI only',deps='project locked dateutil2.9.0.post0/six1.17.0 in temp')),encoding='utf8')
print(json.dumps(dict(exit=ran.returncode,out=str(out))))
raise SystemExit(ran.returncode)
