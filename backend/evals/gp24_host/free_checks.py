"""Focused package binding checks and socket-free ASGI host fixture check only."""
from pathlib import Path
import ast, contextlib, hashlib, importlib.util, json, os, platform, shutil, sys, time, traceback
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
OUTPUT=Path(sys.argv[1]).resolve();LABEL=sys.argv[2]
rows=[];network_attempts=[]
def no_socket(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo'):
        network_attempts.append(event);raise PermissionError('FREE_CHECK_NO_SOCKET')
sys.addaudithook(no_socket)
platform.machine=lambda:'AMD64'
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',OPENAI_API_KEY='')
def check(name,fn):
    try:detail=fn();rows.append(dict(case_id=name,status='PASS',detail=detail))
    except Exception as error:
        rows.append(dict(case_id=name,status='FAIL',error_type=type(error).__name__,message=str(error)[:400],
            frames=[dict(file=Path(f.filename).name,function=f.name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)]));raise
def function(path,name):
    tree=ast.parse(Path(path).read_text('utf8'));items=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name]
    assert len(items)==1;return items[0]
def binding():
    source=HERE/'host_session.py';scope={'ast':ast}
    exec(compile(ast.Module(body=[function(source,'bound_parent')],type_ignores=[]),'binding_only','exec'),scope)
    old=Path(r'C:\Users\qmzx3\AppData\Local\Temp\noie-b-step5-b6-ast-origin-repair-20261118-1\host-ui\ui_session.py')
    helper={'ast':ast};exec(compile(ast.Module(body=[function(old,'bind_parent_deadline')],type_ignores=[]),'old_timeout_role_only','exec'),helper)
    from types import SimpleNamespace
    supervisor=Path(r'C:\Users\qmzx3\AppData\Local\Temp\noie-b-step5-b6-startup-single-resume-20261117-1\startup_diagnostic.py').read_text('utf8')
    fn,facts=scope['bound_parent'](SimpleNamespace(bind_parent_deadline=helper['bind_parent_deadline']),supervisor,19524)
    assert len(facts)==3 and all(x['new_seconds']==600 for x in facts)
    binds=[n for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='bind']
    assert len(binds)==1 and binds[0].args[0].elts[1].value==19524
    for changed in (supervisor.replace('s.bind((\'127.0.0.1\',0))','s.bind((\'0.0.0.0\',0))'),supervisor.replace('time.monotonic()-T0>=90','time.monotonic()-T0>=91')):
        try:scope['bound_parent'](SimpleNamespace(bind_parent_deadline=helper['bind_parent_deadline']),changed,19524)
        except RuntimeError:pass
        else:raise AssertionError('UNEXPECTED_BINDING_ACCEPTED')
    return dict(timeout_roles=3,ceiling=600,fixed_port=19524,changed_roles_rejected=True,processes_started=0)
def fixture_ast():
    fn=function(HERE/'server_fixture.py','bind_ram_network');scope={'ast':ast}
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'fixture_binding_only','exec'),scope)
    original=(HERE.parent/'b_reuse/relationship_regression.py').read_text('utf8')
    tree=scope['bind_ram_network'](original)
    assert any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='_host_loopback' for n in ast.walk(tree))
    text=ast.unparse(tree)
    for marker in ('NO_SUBPROCESS','RAM_ONLY','ENVIRONMENT_FILES_FORBIDDEN'):assert marker in text
    return dict(preserved_RAM_env_subprocess_guards=True)
def asgi_fixture():
    work=OUTPUT/('free-server-'+LABEL);work.mkdir();(work/'results').mkdir();(work/'logs').mkdir();(work/'web').mkdir()
    (work/'web/static').mkdir()
    shutil.copy2(HERE/'server_fixture.py',work/'server_fixture.py');shutil.copy2(HERE/'contracts.py',work/'contracts.py')
    cfg=dict(product_root=str(Path(sys.argv[3]).resolve()) if len(sys.argv)>3 else str(HERE.parents[2]),run_id='FREE_ASGI_ONLY',port=19524,web_root=str(work/'web'),
        b6_run_local=r'C:\Users\qmzx3\AppData\Local\Temp\noie-b-step5-b6-ast-origin-repair-20261118-1\host-ui\template\run_local.py')
    (work/'CONTRACT.json').write_text(json.dumps(cfg),'ascii')
    spec=importlib.util.spec_from_file_location('_gp24_free_server',work/'server_fixture.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    sys.path.insert(0,str(work))
    import uvicorn
    observations={}
    class Server:
        def __init__(self,config):self.config=config;self.should_exit=False;self.started=False
        def run(self):
            from card_api_tests import MemoryLoop
            from fastapi.testclient import TestClient
            with TestClient(self.config.app,backend_options={'loop_factory':MemoryLoop}) as client:
                assert client.options('/auth/v1/token').status_code==200
                credentials=client.post('/auth/v1/token',json={'email':'owner@example.invalid','password':'synthetic-gp24-only'}).json()
                headers={'Authorization':'Bearer '+credentials['access_token']}
                def control(sequence,operation='seed',**fields):
                    from contracts import control_filename
                    path=work/control_filename('CONTROL',sequence)
                    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(dict(run_id=cfg['run_id'],case_id='W06',sequence=sequence,operation=operation,**fields)),'ascii');temp.replace(path)
                    until=time.monotonic()+5
                    while time.monotonic()<until:
                        failure=work/'results/CONTROL_FAILURE.json'
                        if failure.exists():raise AssertionError(failure.read_text('ascii'))
                        ack=work/'results'/control_filename('CONTROL_ACK',sequence)
                        if ack.exists():
                            value=json.loads(ack.read_text('ascii'))
                            if value['sequence']==sequence:return value
                        time.sleep(.01)
                    raise TimeoutError('FREE_ACK_TIMEOUT')
                ack=control(1);assert ack['snapshot']['FK_on_every_checkout']
                assert client.get('/agent/goal-progress/targets').status_code==401
                assert client.get('/agent/goal-progress/targets',headers=headers).status_code==200
                assert client.post('/chat',headers=headers,json={'text':'not approved'}).status_code==403
                from uuid import uuid4
                draft=dict(request_id=str(uuid4()),goal_id=ack['goal_id'],daily_id=ack['daily_id'],effects=[dict(kind='apply',daily_life_event_id=ack['daily_id'],performed_on='2026-11-01',quantity_after='20.001',unit='page',user_reported_performed=True)])
                p=client.post('/agent/goal-progress/preview',headers=headers,json=draft);assert p.status_code==200,p.text
                ready=client.post('/agent/goal-progress/cards',headers=headers,json=p.json()['review']);assert ready.status_code==200,ready.text
                control(2,'fault',fault='progress_domain')
                cmd=dict(card_digest=p.json()['review']['card_digest'],confirmation_digest=ready.json()['confirmation_digest'])
                response=client.post('/agent/goal-progress/cards/'+draft['request_id']+'/confirm-execute',headers=headers,json=cmd)
                assert response.status_code==200,response.text
                assert response.json()['state']=='LINKED_NOT_APPLIED',response.json()['state']
                response=client.post('/agent/goal-progress/cards/'+draft['request_id']+'/retry',headers=headers,json={'card_digest':cmd['card_digest']})
                assert response.status_code==200 and response.json()['current']['reported_total']=='20.001'
                observations.update(real_coordinator=True,ASGI_only=True,partial_then_retry=True,HTTP_server_started=False,credentials_saved=False)
                self.should_exit=True
    with patch.object(uvicorn,'Server',Server),contextlib.redirect_stdout(__import__('io').StringIO()):module.main()
    assert not (work/'results/SERVER_READY.json').exists()
    assert not network_attempts
    return observations

try:
    check('F01_preserved_job_binding_fail_closed',binding)
    check('F02_fixture_only_network_binding',fixture_ast)
    check('F03_actual_host_fixture_ASGI_partial_retry',asgi_fixture)
finally:
    counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL')}
    with (OUTPUT/'results'/('free-'+LABEL+'.json')).open('x') as f:json.dump(dict(cases=rows,counts=counts,network_attempts=network_attempts,
        actual_HTTP_servers=0,actual_browsers=0,Native='NOT_RUN'),f,indent=2)
    print(json.dumps(dict(counts=counts,network_attempts=network_attempts)))
