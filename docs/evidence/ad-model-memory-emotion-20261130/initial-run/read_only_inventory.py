"""Durable current hardware/Git/PG read-only preflight; no server/container start."""
import json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
def run(args):
    p=subprocess.run(args,cwd=REPO,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=15)
    return {'command':args,'exit':p.returncode,'stdout':p.stdout.strip(),'stderr':p.stderr.strip()}
def ps(command):return run(['powershell','-NoProfile','-Command',command])
out={'git_head':run(['git','rev-parse','HEAD']),'git_status':run(['git','status','--short']),
    'product_ancestor':run(['git','merge-base','--is-ancestor','03f95fff07066ad81a7599475b44bbdc023154cb','HEAD']),
    'product_diff':run(['git','diff','--name-only','bb4f50d85effafd2964cab270b68136befecb4cf','--','backend','mobile']),
    'gpu':run(['nvidia-smi','--query-gpu=name,memory.total,memory.free,driver_version','--format=csv,noheader']),
    'ram':ps('Get-CimInstance Win32_OperatingSystem | Select-Object TotalVisibleMemorySize,FreePhysicalMemory | ConvertTo-Json -Compress'),
    'docker_context':run(['docker','context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}']),
    'docker_engine':run(['docker','version','--format','{{json .Server.Version}}']),
    'native_pg_tools':ps('Get-Command psql,pg_ctl -ErrorAction SilentlyContinue | Select-Object Name,Source | ConvertTo-Json -Compress'),
    'native_pg_program_files':ps("Get-ChildItem -LiteralPath 'C:\\Program Files\\PostgreSQL' -Directory -ErrorAction SilentlyContinue | Select-Object FullName | ConvertTo-Json -Compress"),
    'pg_or_task_processes':ps("Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^postgres' -or $_.ProcessId -in 37000,5608,22620,28508,22968 } | Select-Object ProcessId,Name,ExecutablePath | ConvertTo-Json -Compress"),
    'listeners':ps('Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in 18362,15432 } | Select-Object LocalAddress,LocalPort,OwningProcess | ConvertTo-Json -Compress'),
    'runtime_devices':run(['C:/llm/llama.cpp/llama.cpp/build/bin/Release/llama-server.exe','--list-devices']),
    'scope':'Read-only status. No DB connection, engine start, Migration, schema/container/volume operation.'}
(ROOT/'READ_ONLY_INVENTORY.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({key:{'exit':value.get('exit'),'stdout':value.get('stdout')} for key,value in out.items() if isinstance(value,dict)},ensure_ascii=False))
