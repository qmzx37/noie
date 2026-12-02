"""Mechanical preservation/copy; no API/model/DB operations."""
import json,shutil,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent;R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
B=H/'baseline'
for name in subprocess.run(['git','ls-files','--','backend'],cwd=R,capture_output=True,text=True,check=True).stdout.splitlines():
    path=B/name;path.parent.mkdir(parents=True,exist_ok=True)
    raw=subprocess.run(['git','show','HEAD:'+name.replace('\\','/')],cwd=R,capture_output=True,check=True).stdout
    path.write_bytes(raw)
for name in ('backend/evals/core_semantic_tests.py','backend/agent/activity_question.py'):
    path=B/name;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(R/name,path)
old=R/'docs/evidence/ad-live-resume-20261201/raw/api'
for name in ('API_LEDGER.json','luna_boundary.py','luna_product_run.py'):
    dest=H/name
    if not dest.exists():shutil.copyfile(old/name,dest)
print('Preserved baseline; copied old durable ledger and runners without reset.')
