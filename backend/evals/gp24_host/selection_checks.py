"""Offline selection/error handoff checks using the saved W01 result, no services."""
from pathlib import Path
import ast,json,sys

HERE=Path(__file__).resolve().parent; OUT=Path(sys.argv[1]); OLD=Path(sys.argv[2]);rows=[]
def deny(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo','subprocess.Popen'):raise PermissionError('OFFLINE_ONLY')
sys.addaudithook(deny)
def function(path,name):
    tree=ast.parse(path.read_text('utf8')); return next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
def check(name,fn):
    try: detail=fn();rows.append(dict(case_id=name,status='PASS',detail=detail))
    except Exception as e:rows.append(dict(case_id=name,status='FAIL',error_type=type(e).__name__));raise
scope={'Path':Path,'json':json}
for file,name in [('browser_cases.py','select_cases'),('browser_cases.py','safe_error_code'),('host_session.py','collect_browser_result')]:
    exec(compile(ast.Module(body=[function(HERE/file,name)],type_ignores=[]),'boundary_only','exec'),scope)
available=[(p['case_id'],p['contract']) for p in json.loads((OLD/'PLAN.json').read_text('utf8'))['cases']]
selected=[c for c,_ in available if c.startswith('W')]
def selection():
    assert len(selected)==12 and scope['select_cases'](selected,available)==available[2:]
    return dict(selected=selected,reused=['H01','H02'],original_contracts_unchanged=True)
def invalid():
    for value in ([],['W01','W01'],['X01'],['W02','W01'],None):
        try:scope['select_cases'](value,available)
        except RuntimeError:pass
        else:raise AssertionError('INVALID_SELECTION_ACCEPTED')
    return dict(rejected_variants=5)
def actual_failure():
    run=OLD/'runs/noie-gp24-web-20261120-e0bd9a20/results'
    plan=[dict(case_id=c,contract=n) for c,n in available]
    result,error=scope['collect_browser_result'](run,'noie-gp24-web-20261120-e0bd9a20',plan,1)
    assert [r['case_id'] for r in result['cases'] if r['status']=='PASS']==['H01','H02']
    assert error['case_id']=='W01' and error['error_type']=='Error' and error['code']=='BROWSER_CASE_FAILED'
    assert any(f['function']=='review' and f['line']==80 for f in error['frames'])
    return dict(saved_cases_retained=True,primary_case='W01',original_exception_message='NOT_PRESERVED')
def classification():
    assert scope['safe_error_code'](Exception('Clicking the checkbox did not change its state'))=='CHECKED_STATE_DID_NOT_CHANGE'
    assert scope['safe_error_code'](Exception('Not a checkbox or radio button'))=='CHECKED_CONTROL_UNSUPPORTED'
    assert scope['safe_error_code'](Exception('SYNTHETIC_PRIVATE_VALUE'))=='UNCLASSIFIED_ERROR_MESSAGE_NOT_SAVED'
    return dict(known_codes_only=True,raw_messages_saved=False)
try:
    check('S01_selected_UI_cases_keep_order',selection)
    check('S02_invalid_selection_fail_closed',invalid)
    check('S03_saved_actual_case_failure_forwarded',actual_failure)
    check('S04_safe_error_classification',classification)
finally:
    result=dict(cases=rows,counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL')},actual_HTTP_servers=0,actual_browsers=0)
    with (OUT/'results/selection.json').open('x') as f:json.dump(result,f,indent=2)
    print(json.dumps(result['counts']))
