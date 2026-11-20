"""B6 private Job supervisor reuse, one GP24 localhost session, no Docker."""
from pathlib import Path
import ast, hashlib, importlib.util, json, os, shutil, socket, subprocess, sys, threading, time
from urllib.request import build_opener, ProxyHandler

PACKAGE=Path(__file__).resolve().parent
C=json.loads((PACKAGE/'CONTRACT.json').read_text('utf8'));ROOT=Path(C['run_directory'])
sys.dont_write_bytecode=True

def save(name,value): (ROOT/'results'/name).write_text(json.dumps(value,indent=2)+'\n','ascii')
def load(path):return json.loads(Path(path).read_text('utf-8-sig'))

def collect_browser_result(directory,run_id,plan,exit_code):
    """Preserve the browser's primary failure separately from result handoff errors."""
    directory=Path(directory); result={}; issue=None; primary=None
    expected={r['case_id']:r['contract'] for r in plan}
    for name in ('BROWSER_RESULT.json','CASES.json'):
        path=directory/name
        if not path.exists():continue
        try:
            value=json.loads(path.read_text('utf-8-sig')); cases=value['cases']
            assert value['run_id']==run_id and isinstance(cases,list)
            assert len({r['case_id'] for r in cases})==len(cases)
            assert all(r['case_id'] in expected and r['contract']==expected[r['case_id']] and
                r['status'] in ('PASS','FAIL','ERROR','NOT_RUN') for r in cases)
            result=value
        except (ValueError,KeyError,TypeError,AssertionError):issue='BROWSER_RESULT_INVALID'
        break
    if not result and issue is None:issue='BROWSER_RESULT_MISSING'
    path=directory/'BROWSER_FAILURE.json'
    if path.exists():
        try:
            value=json.loads(path.read_text('utf-8-sig'))
            assert value['run_id']==run_id and isinstance(value['error_type'],str)
            frames=[dict(file=Path(f['file']).name,function=f['function'],line=f['line']) for f in value.get('frames',[])]
            primary=dict(stage='BROWSER_EXECUTION',code='BROWSER_EXECUTION_FAILED',case_id=value['case_id'],
                error_type=value['error_type'],frames=frames,result_issue=issue)
        except (ValueError,KeyError,TypeError,AssertionError):issue='BROWSER_FAILURE_INVALID'
    if primary:return result,primary
    if issue:return result,dict(stage='BROWSER_RESULT_HANDOFF',code=issue,error_type='ResultEvidenceError')
    bad=next((r for r in result['cases'] if r['status'] in ('FAIL','ERROR')),None)
    if bad:return result,dict(stage='BROWSER_CASE',code='BROWSER_CASE_FAILED',case_id=bad['case_id'],
        error_type=bad.get('error_type','CaseFailure'),error_code=bad.get('error_code'),frames=bad.get('frames',[]))
    if exit_code!=0:return result,dict(stage='BROWSER_PROCESS',code='BROWSER_PROCESS_EXIT',error_type='ChildExitError',exit_code=exit_code)
    return result,None

def bound_parent(adapter,source,port):
    fn,facts=adapter.bind_parent_deadline(source,600)
    calls=[n for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)
        and isinstance(n.func.value,ast.Name) and n.func.value.id=='s' and n.func.attr=='bind']
    if len(calls)!=1 or ast.dump(calls[0].args[0])!=ast.dump(ast.parse("('127.0.0.1',0)",mode='eval').body):
        raise RuntimeError('PRESERVED_JOB_PORT_ROLE_CHANGED')
    if type(port)is not int or not 1024<port<65536:raise RuntimeError('INVALID_FIXED_PORT')
    calls[0].args[0].elts[1].value=port
    return fn,facts

def reference():
    spec=importlib.util.spec_from_file_location('_b6_verified_adapter',C['b6_ui_session'])
    adapter=importlib.util.module_from_spec(spec);spec.loader.exec_module(adapter)
    module=adapter.reference()
    source=Path(adapter.SOURCE).read_text('utf8')
    fn,_=bound_parent(adapter,source,C['port'])
    module.ROOT=ROOT;module.CFG=C.copy();module.T0=time.monotonic();module.__file__=str(Path(__file__))
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'preserved_b6_job_gp24_binding','exec'),module.__dict__)
    return module

def child(ref):
    until=time.monotonic()+10
    while not (ROOT/'results/job-ready').exists():
        if time.monotonic()>until:raise RuntimeError('OWNED_JOB_GATE_MISSING')
        time.sleep(.02)
    with (ROOT/'results/child.started').open('x') as f:f.write(C['run_id'])
    for name in ('run_local.py','ui_runner.py','server_fixture.py','browser_cases.py','contracts.py'):
        shutil.copy2(PACKAGE/'runtime'/name,ROOT/name)
    shutil.copy2(PACKAGE/'CONTRACT.json',ROOT/'CONTRACT.json')
    tree=ast.parse((ROOT/'run_local.py').read_text('utf8'))
    policy=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='local_only')
    scope={'network':dict(allowed_loopback=0,blocked_external=0,ram_sqlite_connections=0,blocked_file_db=0)}
    exec(compile(ast.Module(body=[policy],type_ignores=[]),'existing_controller_loopback','exec'),scope)
    sys.addaudithook(scope['local_only'])
    os.environ.pop('DEBUG',None)
    server=runner=None;server_exit=browser_exit=None;owned=False;graceful=False;port_free=False;failure=None
    result={};threads=[]
    def drain(stream,label):
        with (ROOT/'logs'/label).open('a',encoding='utf8') as f:
            total=0
            for line in iter(stream.readline,b''):
                total+=len(line);f.write(ref.clean(line.decode('utf8','replace')).rstrip()+'\n');f.flush()
            save(label+'.json',dict(actual_bytes=total,raw_saved=False))
    try:
        env=os.environ.copy();env.update(NOIE_B6_RUN_LABEL='local',DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',OPENAI_API_KEY='')
        server=subprocess.Popen([C['backend_python'],'-I','-u','-B',str(ROOT/'run_local.py'),str(ROOT/'server_fixture.py')],
            env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        save('SERVER_LAUNCH.json',dict(pid=server.pid,run_id=C['run_id'],host='127.0.0.1',port=C['port']))
        for pipe,label in ((server.stdout,'server-stdout-safe.log'),(server.stderr,'server-stderr-safe.log')):
            t=threading.Thread(target=drain,args=(pipe,label),daemon=True);t.start();threads.append(t)
        opener=build_opener(ProxyHandler({}));end=time.monotonic()+30
        while True:
            if server.poll() is not None:raise RuntimeError('SERVER_STARTUP_EXIT')
            ready=ROOT/'results/SERVER_READY.json'
            if ready.exists():
                identity=load(ready)
                records=[json.loads(line) for line in (ROOT/'logs/processes.jsonl').read_text('utf8').splitlines()]
                seen=[r for r in records if r.get('event')=='PROCESS_SEEN' and r.get('pid')==identity['pid']]
                if identity['run_id']==C['run_id'] and identity['port']==C['port'] and seen:
                    try:
                        with opener.open(C['origin']+'/web/',timeout=2) as response:
                            owned=response.status==200 and response.headers.get('X-NOIE-Run')==C['run_id']
                        if owned:break
                    except OSError:pass
            if time.monotonic()>end:raise TimeoutError('SERVER_READINESS_TIMEOUT')
            time.sleep(.1)
        checked=subprocess.run([C['node'],str(PACKAGE/'origin_check.cjs'),str(Path(C['web_root'])/'static/js/bundle.js'),C['origin']],
            capture_output=True,timeout=10)
        binding=json.loads(checked.stdout);save('ORIGIN_BINDING.json',binding)
        if checked.returncode!=0 or binding['status']!='PASS':raise RuntimeError('PRE_BROWSER_ORIGIN_MISMATCH')
        runner=subprocess.Popen([C['browser_python'],'-I','-u','-B',str(ROOT/'ui_runner.py'),str(ROOT/'browser_cases.py')],
            env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        stdout,stderr=runner.communicate(timeout=450);browser_exit=runner.returncode
        for name,data in (('browser-stdout-safe.log',stdout),('browser-stderr-safe.log',stderr)):
            (ROOT/'logs'/name).write_text('\n'.join(ref.clean(line) for line in data.decode('utf8','replace').splitlines())+'\n','utf8')
        result,failure=collect_browser_result(ROOT/'results',C['run_id'],load(PACKAGE/'PLAN.json')['cases'],browser_exit)
    except Exception as error:failure=dict(stage='HTTP_WEB_CHILD',error_type=type(error).__name__,code=str(error) if str(error).isupper() else 'REDACTED')
    finally:
        (ROOT/'shutdown.request').write_text(C['run_id'],'ascii')
        if server is not None:
            try:server.wait(timeout=10);server_exit=server.returncode;graceful=server_exit==0
            except subprocess.TimeoutExpired:pass
        for t in threads:t.join(timeout=2)
        try:
            with socket.socket() as probe:probe.bind(('127.0.0.1',C['port']))
            port_free=True
        except OSError:pass
        lifecycle=ROOT/'logs/lifecycle.jsonl'
        events=[json.loads(line) for line in lifecycle.read_text('ascii').splitlines()] if lifecycle.exists() else []
        closed=any(r.get('stage')=='BROWSER_CLOSE' and r.get('status')=='OK' for r in events)
        stopped=any(r.get('stage')=='PLAYWRIGHT_STOP' and r.get('status')=='OK' for r in events)
        profile_file=ROOT/'results/BROWSER_CLEANUP.json'
        profiles=load(profile_file).get('owned_profile_names',[]) if profile_file.exists() else []
        profile_remaining=[name for name in profiles if (ROOT/'tmp'/name).exists()]
        profiles_clean=profile_file.exists() and bool(profiles) and not profile_remaining
        cases=result.get('cases',[])
        plan=load(PACKAGE/'PLAN.json')['cases']
        cases += [dict(case_id=r['case_id'],contract=r['contract'],status='NOT_RUN') for r in plan if not any(x['case_id']==r['case_id'] for x in cases)]
        counts={s:sum(r['status']==s for r in cases) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
        net=load(ROOT/'results/SERVER_FINAL.json') if (ROOT/'results/SERVER_FINAL.json').exists() else {}
        safe=net.get('network',{}).get('blocked_external')==0 and all(net.get('safety',{}).get(k)==0 for k in
            ('network_attempts','subprocess_attempts','non_ram_database_attempts','environment_file_attempts','paid_calls'))
        passed=counts['PASS']==len(plan) and browser_exit==0 and owned and graceful and port_free and closed and stopped and profiles_clean and safe and failure is None
        final=dict(status='PASS_INITIALIZATION_ONLY' if passed else 'HOLD',GP24='PASS' if passed else 'HOLD',UI='PASS' if passed else 'HOLD',
            run_id=C['run_id'],cases=cases,counts=counts,server_launch_attempted=server is not None,actual_HTTP_execution=owned,
            browser_launch_attempted=runner is not None,actual_browser_execution=any(r.get('stage')=='PAGE_CREATE' and r.get('status')=='OK' for r in events),
            browser_exit=browser_exit,server_exit=server_exit,browser_closed=closed,playwright_stopped=stopped,
            owned_profiles_removed=profiles_clean,remaining_owned_profile_names=profile_remaining,
            server_graceful_cleanup=graceful,port_released=port_free,owned_server_readiness=owned,failure=failure,
            automatic_retries=0,Native='NOT_RUN')
        save('CHILD_RESULT.json',final)
    return 0 if passed else 1

def main():
    used=load(PACKAGE/'execution.used.json')
    sha=hashlib.sha256((PACKAGE/'PACKAGE_MANIFEST.json').read_bytes()).hexdigest()
    auth_sha=hashlib.sha256((PACKAGE/'EXECUTION_AUTH.json').read_bytes()).hexdigest()
    if used['run_id']!=C['run_id'] or used['manifest_sha256']!=sha or used['authorization_sha256']!=auth_sha:
        raise RuntimeError('ONE_SHOT_BINDING_MISSING')
    ref=reference()
    if sys.argv[1:]==['--child']:return child(ref)
    if sys.argv[1:]!=['--supervisor']:raise RuntimeError('INVALID_HOST_ROLE')
    with (ROOT/'results/supervisor.started').open('x') as f:f.write(C['run_id'])
    identity_spec=importlib.util.spec_from_file_location('_b6_own_identity',C['b6_identity'])
    identity=importlib.util.module_from_spec(identity_spec);identity_spec.loader.exec_module(identity)
    save('SUPERVISOR_IDENTITY.json',identity.supervisor_identity(C))
    return ref.parent()

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as error:
        print(json.dumps(dict(status='HOLD_HOST_CONTROL',error_type=type(error).__name__)),flush=True)
        raise SystemExit(1)
