"""Run only new boundaries and direct impacts, no network or operating data."""
import argparse,io,json,os,site,subprocess,sys,zipfile
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
p=argparse.ArgumentParser();p.add_argument('--before',action='store_true');p.add_argument('--entry',default='intelligence_boundary_tests.py');p.add_argument('--out',required=True);p.add_argument('cases',nargs='+');a=p.parse_args()
source=R
if a.before:
    source=H/'baseline'
    if not source.exists():
        raw=subprocess.check_output(['git','archive','--format=zip','66557346bfee591747348feafa522d9daf2df1cd','backend'],cwd=R)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            assert all((source/n).resolve().is_relative_to(source.resolve()) for n in archive.namelist())
            archive.extractall(source)
    import shutil
    shutil.copy2(R/'backend/evals/intelligence_boundary_tests.py',source/'backend/evals/intelligence_boundary_tests.py')
out=H/a.out;out.mkdir();(out/'results').mkdir()
env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(out),NOIE_BOUNDARY_CAPTURE_DIR=str(H),NOIE_REFERENCE_REPO=str(R))
code="import sys,runpy;sys.path.insert(0,sys.argv.pop(1));sys.path.insert(0,sys.argv.pop(1));sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
cmd=[sys.executable,'-B','-c',code,'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps',site.getusersitepackages(),str(source/'backend/evals'/a.entry),'--child',str(out),str(source),*a.cases]
with (out/'stdout.txt').open('w',encoding='utf8') as stdout,(out/'stderr.txt').open('w',encoding='utf8') as stderr:
    value=subprocess.run(cmd,env=env,stdout=stdout,stderr=stderr,timeout=240)
(out/'process.json').write_text(json.dumps(dict(exit=value.returncode,source=str(source),mode='network-guarded RAM-ASGI / no live model')),encoding='utf8')
print(json.dumps(dict(exit=value.returncode,out=str(out))))
raise SystemExit(value.returncode)
