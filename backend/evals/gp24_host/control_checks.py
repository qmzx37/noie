"""Windows mailbox contention and socket-free actual Fixture regression."""
from pathlib import Path
import ast,contextlib,ctypes,hashlib,importlib.util,io,json,os,platform,shutil,sys,time,traceback
from ctypes import wintypes
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;OUT=Path(sys.argv[1]);LABEL=sys.argv[2];rows=[];attempts=[]
def deny(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo','subprocess.Popen'):
        attempts.append(event);raise PermissionError('CONTROL_CHECK_OFFLINE_ONLY')
sys.addaudithook(deny);sys.dont_write_bytecode=True;platform.machine=lambda:'AMD64'
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',OPENAI_API_KEY='')
def check(name,fn):
    try:detail=fn();rows.append(dict(case_id=name,status='PASS',detail=detail))
    except Exception as error:
        rows.append(dict(case_id=name,status='FAIL',error_type=type(error).__name__,errno=getattr(error,'errno',None),winerror=getattr(error,'winerror',None),
            frames=[dict(file=Path(f.filename).name,function=f.name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)]));raise
def function(path,name):
    return next(n for n in ast.parse(path.read_text('utf8')).body if isinstance(n,ast.FunctionDef) and n.name==name)
@contextlib.contextmanager
def reading_without_delete_share(path):
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    api.CreateFileW.restype=wintypes.HANDLE;api.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=api.CreateFileW(str(path),0x80000000,3,None,3,0x80,None)
    if handle==wintypes.HANDLE(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:yield
    finally:assert api.CloseHandle(handle)
def naming():
    tree=ast.parse((HERE/'contracts.py').read_text('utf8'))
    fn=next((n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='control_filename'),None)
    if fn is None:return lambda kind,seq:kind+'.json'
    scope={};exec(compile(ast.Module(body=[fn],type_ignores=[]),'mailbox_name_only','exec'),scope);return scope['control_filename']
name=naming()
def browser_controller(root,cfg):
    scope={'ROOT':root,'C':cfg,'sequence':0,'json':json,'time':time,'control_filename':name}
    exec(compile(ast.Module(body=[function(HERE/'browser_cases.py','control')],type_ignores=[]),'actual_browser_control','exec'),scope)
    return scope['control']
def contention():
    root=OUT/('lock-'+LABEL);(root/'results').mkdir(parents=True)
    scope={'ROOT':root,'json':json}
    exec(compile(ast.Module(body=[function(HERE/'server_fixture.py','write')],type_ignores=[]),'actual_fixture_writer','exec'),scope)
    for kind in ('CONTROL_ACK','CONTROL'):
        old=root/'results'/name(kind,1);old.write_text(json.dumps(dict(sequence=1)),'ascii');before=old.read_bytes()
        with reading_without_delete_share(old):scope['write'](name(kind,2),dict(sequence=2))
        assert old.read_bytes()==before
        assert json.loads((root/'results'/name(kind,2)).read_text('ascii'))['sequence']==2
    return dict(actual_Windows_reader_lock=True,old_message_unchanged=True,new_message_published=True,retries=0)
def invalid_names():
    for kind,seq in (('OTHER',1),('CONTROL',0),('CONTROL',True),('CONTROL_ACK','2')):
        try:name(kind,seq)
        except RuntimeError:pass
        else:raise AssertionError('INVALID_MAILBOX_ACCEPTED')
    return dict(invalid_variants=4)
def actual_fixture():
    root=OUT/('asgi-'+LABEL);root.mkdir();(root/'results').mkdir();(root/'logs').mkdir();(root/'web/static').mkdir(parents=True)
    for n in ('server_fixture.py','contracts.py'):shutil.copy2(HERE/n,root/n)
    cfg=dict(product_root=str(HERE.parents[2]),run_id='CONTROL_ASGI_ONLY',port=19524,web_root=str(root/'web'),
        b6_run_local=r'C:\Users\qmzx3\AppData\Local\Temp\noie-b-step5-b6-ast-origin-repair-20261118-1\host-ui\template\run_local.py')
    (root/'CONTRACT.json').write_text(json.dumps(cfg),'ascii')
    spec=importlib.util.spec_from_file_location('_control_actual_fixture',root/'server_fixture.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);sys.path.insert(0,str(root))
    import uvicorn
    observations={}
    class Server:
        def __init__(self,config):self.config=config;self.started=False;self.should_exit=False
        def run(self):
            from fastapi.testclient import TestClient
            from card_api_tests import MemoryLoop
            with TestClient(self.config.app,backend_options={'loop_factory':MemoryLoop}) as client:
                actual_control=browser_controller(root,cfg)
                def control(seq,case,operation='seed',**fields):
                    ack=actual_control(case,operation,**fields);assert ack['sequence']==seq;return ack
                creds=client.post('/auth/v1/token',json={'email':'owner@example.invalid','password':'synthetic-only'}).json()
                headers={'Authorization':'Bearer '+creds['access_token']}
                from uuid import uuid4
                def apply(ack):
                    draft=dict(request_id=str(uuid4()),goal_id=ack['goal_id'],daily_id=ack['daily_id'],effects=[dict(kind='apply',daily_life_event_id=ack['daily_id'],performed_on='2026-11-01',quantity_after='20.001',unit='page',user_reported_performed=True)])
                    preview=client.post('/agent/goal-progress/preview',headers=headers,json=draft);assert preview.status_code==200
                    card=client.post('/agent/goal-progress/cards',headers=headers,json=preview.json()['review']);assert card.status_code==200
                    command=dict(card_digest=preview.json()['review']['card_digest'],confirmation_digest=card.json()['confirmation_digest'])
                    result=client.post('/agent/goal-progress/cards/'+draft['request_id']+'/confirm-execute',headers=headers,json=command)
                    assert result.status_code==200 and result.json()['current']['reported_total']=='20.001'
                    return draft
                prior=apply(control(1,'W10'))
                with reading_without_delete_share(root/'results'/name('CONTROL_ACK',1)):control(2,'W10','source_change')
                changed=client.get('/agent/goal-progress/cards/'+prior['request_id'],headers=headers)
                assert changed.status_code==200 and changed.json()['current']['quantity_progress']['percent'] is None
                with reading_without_delete_share(root/'results'/name('CONTROL_ACK',2)):ack=control(3,'W11')
                draft=apply(ack)
                with reading_without_delete_share(root/'results'/name('CONTROL_ACK',3)):control(4,'W11','restrict')
                hidden=client.get('/agent/goal-progress/cards/'+draft['request_id'],headers=headers)
                assert hidden.status_code==200 and hidden.json()['review_redacted'] is True
                assert hidden.json()['current']['status']=='evaluation_blocked'
                control(5,'W12',existing=True)
                assert not (root/'results/CONTROL_FAILURE.json').exists()
                observations.update(actual_fixture=True,actual_browser_control=True,real_coordinator=True,source_change_readback=True,restricted_readback=True,next_seed=True,HTTP_servers=0)
                self.should_exit=True
    with patch.object(uvicorn,'Server',Server),contextlib.redirect_stdout(io.StringIO()):module.main()
    assert not (root/'results/SERVER_READY.json').exists()
    return observations
def wrong_ack():
    root=OUT/('bad-ack-'+LABEL);(root/'results').mkdir(parents=True)
    (root/'results'/name('CONTROL_ACK',1)).write_text(json.dumps(dict(run_id='OTHER',case_id='W11',sequence=1)),'ascii')
    try:browser_controller(root,dict(run_id='EXPECTED'))('W11')
    except RuntimeError as error:assert str(error)=='CONTROL_ACK_BINDING_MISMATCH'
    else:raise AssertionError('FOREIGN_ACK_ACCEPTED')
    return dict(wrong_run_rejected=True)
def failure_observation():
    from types import SimpleNamespace
    root=OUT/('failure-'+LABEL);(root/'results').mkdir(parents=True)
    target=root/'results/CONTROL_ACK.json';target.write_text('{}','ascii')
    scope={'ROOT':root,'json':json};caught=None
    exec(compile(ast.Module(body=[function(HERE/'server_fixture.py','write')],type_ignores=[]),'actual_fixture_writer','exec'),scope)
    with reading_without_delete_share(target):
        try:scope['write']('CONTROL_ACK.json',dict(sequence=2))
        except PermissionError as error:caught=error
    assert caught is not None
    reports=[];server=SimpleNamespace(should_exit=False)
    env={'CFG':dict(run_id='FAILURE_FREE_ONLY'),'state':dict(case='W11',command=2),'Path':Path,'traceback':traceback,
        'write':lambda name,value:reports.append((name,value)),'server':server}
    tree=ast.parse((HERE/'server_fixture.py').read_text('utf8'))
    done=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='done')
    exec(compile(ast.Module(body=[done],type_ignores=[]),'actual_control_failure_callback','exec'),env)
    env['done'](SimpleNamespace(cancelled=lambda:False,exception=lambda:caught))
    name,value=reports[0]
    assert name=='CONTROL_FAILURE.json' and value['error_type']=='PermissionError' and value['winerror']==caught.winerror
    assert value['sequence']==2 and value['frames'] and server.should_exit
    assert 'message' not in value
    return dict(primary_errno_preserved=True,frames_preserved=True,task_shutdown_signaled=True,raw_message_saved=False)
try:
    check('C01_old_reader_does_not_block_new_publication',contention)
    check('C02_mailbox_names_fail_closed',invalid_names)
    check('C03_actual_seed_apply_restrict_next_seed',actual_fixture)
    check('C04_actual_browser_rejects_wrong_ack',wrong_ack)
    check('C05_actual_failure_callback_preserves_cause',failure_observation)
finally:
    with (OUT/('checks-'+LABEL+'.json')).open('x') as f:json.dump(dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL')},socket_or_subprocess_attempts=attempts,actual_HTTP_servers=0,actual_browsers=0),f,indent=2)
    print(json.dumps(dict(counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL')},socket_or_subprocess_attempts=attempts)))
