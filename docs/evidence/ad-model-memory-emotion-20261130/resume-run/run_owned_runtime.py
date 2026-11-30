"""One offline, loopback CPU diagnostic; owns and cleans up only its child processes."""
import json,os,socket,subprocess,sys,time
from pathlib import Path
sys.stdout.reconfigure(encoding='utf8',errors='backslashreplace')
ROOT=Path(__file__).resolve().parent
plan=json.loads((ROOT/'FREEZE.json').read_text(encoding='utf8'))['runtime']
env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
env.update(PYTHONIOENCODING='utf-8',PYTHON_DOTENV_DISABLED='1',DATABASE_URL='',PYTHONDONTWRITEBYTECODE='1')
probe=socket.socket();probe.bind((plan['host'],plan['port']));probe.close()
exe='C:/llm/llama.cpp/build/bin/Release/llama-server.exe'
args=[exe,'-m',plan['model'],'--host',plan['host'],'--port',str(plan['port']),'-c','8192','-np','1',
    '-t','8','-tb','8','-ngl','0','--cache-ram','1024','--offline','--no-context-shift']
record={'argv':args,'model_context':8192,'worker_timeout':440,'started_processes':[]}
server=None;worker=None;started=time.perf_counter()
try:
    with (ROOT/'SERVER_STDOUT.txt').open('xb') as out,(ROOT/'SERVER_STDERR.txt').open('xb') as err:
        server=subprocess.Popen(args,env=env,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
        record['started_processes'].append(server.pid)
        import httpx
        with httpx.Client(trust_env=False,timeout=1) as http:
            while time.perf_counter()-started<120:
                if server.poll() is not None:raise RuntimeError('owned_model_server_exited')
                try:
                    r=http.get('http://127.0.0.1:18362/health')
                    if r.status_code==200:break
                except httpx.HTTPError:pass
                time.sleep(1)
            else:raise TimeoutError('model_startup_120s')
        record['startup_seconds']=time.perf_counter()-started
        command=f'Get-Process -Id {server.pid} | Select-Object Id,WorkingSet64,PeakWorkingSet64,PrivateMemorySize64,CPU | ConvertTo-Json -Compress'
        sampled=subprocess.run(['powershell','-NoProfile','-Command',command],capture_output=True,text=True,env=env)
        record['memory_sample_ready']=sampled.stdout.strip()
        print('Model ready',server.pid,round(record['startup_seconds'],3),flush=True)
        with (ROOT/'WORKER_STDOUT.txt').open('xb') as stdout,(ROOT/'WORKER_STDERR.txt').open('xb') as stderr:
            worker=subprocess.Popen([sys.executable,'-I','-B',str(ROOT/'worker.py')],env=env,stdout=stdout,stderr=stderr,
                creationflags=subprocess.CREATE_NO_WINDOW)
            record['started_processes'].append(worker.pid)
            cursor=0;deadline=time.perf_counter()+440
            while worker.poll() is None:
                if time.perf_counter()>deadline:raise TimeoutError('worker_440s')
                time.sleep(5)
                data=(ROOT/'WORKER_STDOUT.txt').read_bytes()
                if len(data)>cursor:print(data[cursor:].decode('utf8',errors='replace'),end='',flush=True);cursor=len(data)
            record['worker_exit']=worker.returncode
            sampled=subprocess.run(['powershell','-NoProfile','-Command',command],capture_output=True,text=True,env=env)
            record['memory_sample_after']=sampled.stdout.strip()
            if worker.returncode:raise RuntimeError('worker_failed; see preserved stderr')
except Exception as error:
    record['error']=repr(error)
    raise
finally:
    for name,process in (('worker',worker),('server',server)):
        if process is not None:
            if process.poll() is None:process.terminate()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)
            record[name+'_exited']=process.poll() is not None
    sock=socket.socket();sock.settimeout(1)
    record['listener_errno_after_cleanup']=sock.connect_ex(('127.0.0.1',18362));sock.close()
    record['elapsed_seconds']=time.perf_counter()-started
    (ROOT/'RUNTIME_PROCESS.json').write_text(json.dumps(record,indent=2),encoding='utf8')
    print('Owned runtime cleanup',json.dumps(record),flush=True)
