"""Socket-free checks for the observed static-entry and result handoff defects."""
from pathlib import Path
import ast, contextlib, hashlib, importlib.util, io, json, os, platform, shutil, sys, traceback
from html.parser import HTMLParser
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
OUT=Path(sys.argv[1]).resolve(); LABEL=sys.argv[2]; WEB=Path(sys.argv[3]).resolve()
rows=[]; attempts=[]
def no_socket(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo'):
        attempts.append(event); raise PermissionError('REPAIR_CHECK_NO_SOCKET')
sys.addaudithook(no_socket); sys.dont_write_bytecode=True
platform.machine=lambda:'AMD64'
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',OPENAI_API_KEY='')
def check(name,fn):
    try: detail=fn(); rows.append(dict(case_id=name,status='PASS',detail=detail))
    except Exception as error:
        rows.append(dict(case_id=name,status='FAIL',error_type=type(error).__name__,
            frames=[dict(file=Path(f.filename).name,line=f.lineno,function=f.name) for f in traceback.extract_tb(error.__traceback__)]))
        raise
def static_entry():
    work=OUT/('asgi-'+LABEL); work.mkdir()
    for n in ('results','logs'): (work/n).mkdir()
    for n in ('server_fixture.py','contracts.py'): shutil.copy2(HERE/n,work/n)
    cfg=dict(product_root=str(HERE.parents[2]),run_id='REPAIR_ASGI_ONLY',port=19524,web_root=str(WEB),
        b6_run_local=r'C:\Users\qmzx3\AppData\Local\Temp\noie-b-step5-b6-ast-origin-repair-20261118-1\host-ui\template\run_local.py')
    (work/'CONTRACT.json').write_text(json.dumps(cfg),'ascii')
    spec=importlib.util.spec_from_file_location('_repair_server',work/'server_fixture.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);sys.path.insert(0,str(work))
    import uvicorn
    observed={}
    class Scripts(HTMLParser):
        def __init__(self):super().__init__();self.sources=[]
        def handle_starttag(self,tag,attrs):
            if tag=='script':self.sources.extend(v for k,v in attrs if k=='src')
    class Server:
        def __init__(self,config):self.config=config;self.should_exit=False;self.started=False
        def run(self):
            from card_api_tests import MemoryLoop
            from fastapi.testclient import TestClient
            with TestClient(self.config.app,backend_options={'loop_factory':MemoryLoop}) as c:
                html=c.get('/web/');assert html.status_code==200
                parser=Scripts();parser.feed(html.text);assert parser.sources==['/static/js/bundle.js']
                response=c.get(parser.sources[0]);observed.update(html_status=200,bundle_status=response.status_code)
                (OUT/('asset-observation-'+LABEL+'.json')).write_text(json.dumps(observed),'ascii')
                assert response.status_code==200, 'HTML_ENTRY_SCRIPT_NOT_SERVED'
                expected=hashlib.sha256((WEB/'static/js/bundle.js').read_bytes()).hexdigest()
                assert hashlib.sha256(response.content).hexdigest()==expected
                observed['asset_sha256']=expected
                assert c.head(parser.sources[0]).status_code==200
                for method,path in [('POST',parser.sources[0]),('GET','/static/js/unknown.js'),('GET','/static/../CONTRACT.json')]:
                    assert c.request(method,path).status_code==403
                assert c.get('/agent/goal-progress/targets').status_code==401
                creds=c.post('/auth/v1/token',json={'email':'owner@example.invalid','password':'synthetic-gp24-only'}).json()
                assert c.get('/agent/goal-progress/targets',headers={'Authorization':'Bearer '+creds['access_token']}).status_code==200
                self.should_exit=True
    with patch.object(uvicorn,'Server',Server), contextlib.redirect_stdout(io.StringIO()):module.main()
    events=[json.loads(n) for n in (work/'logs/server-events.jsonl').read_text('ascii').splitlines()]
    assert all(e['DML']==0 for e in events if e['event']=='HTTP_RESULT')
    final=json.loads((work/'results/SERVER_FINAL.json').read_text('ascii'))
    assert all(final['safety'][k]==0 for k in ('network_attempts','subprocess_attempts','non_ram_database_attempts','environment_file_attempts','paid_calls'))
    assert not (work/'results/SERVER_READY.json').exists()
    return dict(**observed,wrong_path_and_method_rejected=True,auth_preserved=True,DML=0,HTTP_servers=0)

def result_checks():
    tree=ast.parse((HERE/'host_session.py').read_text('utf8'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='collect_browser_result')
    scope={'json':json,'Path':Path}
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'result_boundary_only','exec'),scope)
    collect=scope['collect_browser_result']; plan=[dict(case_id='H01',contract='probe')]
    root=OUT/('result-'+LABEL);root.mkdir()
    def scenario(name,content,code=0,failure=None):
        p=root/name;p.mkdir()
        for file,value in content.items():(p/file).write_text(value if isinstance(value,str) else json.dumps(value),'ascii')
        result,error=collect(p,'REPAIR_RUN',plan,code)
        assert (error or {}).get('code')==failure
        return result,error
    def valid():
        r,e=scenario('valid',{'BROWSER_RESULT.json':dict(run_id='REPAIR_RUN',cases=[dict(case_id='H01',contract='probe',status='PASS')])})
        assert r['cases'][0]['status']=='PASS' and e is None
        return dict(valid_result_retained=True)
    check('R02_valid_result_not_overwritten',valid)
    def primary():
        r,e=scenario('primary',{'BROWSER_FAILURE.json':dict(run_id='REPAIR_RUN',case_id='BOOT',error_type='TimeoutError',frames=[dict(file='browser_cases.py',line=53,function='login')])},1,'BROWSER_EXECUTION_FAILED')
        assert e['error_type']=='TimeoutError' and e['case_id']=='BOOT' and e['frames'][0]['line']==53
        assert e['result_issue']=='BROWSER_RESULT_MISSING'
        return dict(primary_preserved=True,secondary_missing_separate=True)
    check('R03_boot_primary_preserved',primary)
    check('R04_missing_result_is_error',lambda:scenario('missing',{},0,'BROWSER_RESULT_MISSING') and dict(rejected=True))
    check('R05_damaged_result_is_error',lambda:scenario('bad',{'BROWSER_RESULT.json':'{'},0,'BROWSER_RESULT_INVALID') and dict(rejected=True))
    check('R06_wrong_run_rejected',lambda:scenario('run',{'BROWSER_RESULT.json':dict(run_id='OTHER',cases=[])},0,'BROWSER_RESULT_INVALID') and dict(rejected=True))
    check('R07_duplicate_case_rejected',lambda:scenario('duplicate',{'BROWSER_RESULT.json':dict(run_id='REPAIR_RUN',cases=[dict(case_id='H01',contract='probe',status='PASS')]*2)},0,'BROWSER_RESULT_INVALID') and dict(rejected=True))
    def nonzero():
        r,e=scenario('nonzero',{'BROWSER_RESULT.json':dict(run_id='REPAIR_RUN',cases=[dict(case_id='H01',contract='probe',status='PASS')])},1,'BROWSER_PROCESS_EXIT')
        assert r['cases'][0]['status']=='PASS'
        return dict(cases_retained=True,exit_failure_separate=True)
    check('R08_nonzero_exit_not_hidden',nonzero)

try:
    check('R01_actual_html_static_route',static_entry)
    result_checks()
finally:
    assert not attempts
    result=dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL')},
        socket_attempts=attempts,actual_HTTP_servers=0,actual_browsers=0,Native='NOT_RUN')
    with (OUT/('checks-'+LABEL+'.json')).open('x') as f:json.dump(result,f,indent=2)
    print(json.dumps(dict(counts=result['counts'],socket_attempts=attempts)))
