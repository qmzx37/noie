"""Focused existing default transport regression; no models/network/DB/env files."""
import os,sys,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
SUBJECT=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='synthetic-test-only',PYTHON_DOTENV_DISABLED='1',NOIE_MODEL_TRANSPORT='responses')
def guard(event,args):
    if event in ('socket.connect','socket.getaddrinfo','socket.bind','subprocess.Popen','sqlite3.connect'):raise PermissionError('OFFLINE_ONLY')
    if event=='open' and isinstance(args[0],(str,bytes)) and Path(os.fsdecode(args[0])).name.startswith('.env'):raise PermissionError('NO_ENV_FILE')
sys.addaudithook(guard)
sys.path[:0]=[str(SUBJECT/'backend'),str(SUBJECT/'backend/evals')]
import dotenv
dotenv.load_dotenv=lambda *a,**kw:False
import agent.orchestrator
import run_luna_live_release_tests as suite
with (ROOT/'DEFAULT_TRANSPORT_REGRESSION.txt').open('w',encoding='utf8') as out:
    result=unittest.TextTestRunner(stream=out,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(suite))
(ROOT/'DEFAULT_TRANSPORT_REGRESSION.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
    'success':result.wasSuccessful(),'network':'denied','db':'denied'}),encoding='utf8')
print(result.testsRun,len(result.failures),len(result.errors));sys.exit(not result.wasSuccessful())
