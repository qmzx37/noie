"""Exact mobile hash match and installed Chrome, localhost-only product replay."""
import json,sys
from pathlib import Path
H=Path(__file__).resolve().parent
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
def capture(case_name):
    ident=next(c['id'] for c in ledger['case_allocations'] if c['name']==case_name and c['id']>=49)
    row=next(r for r in ledger['attempts'] if r.get('case_allocation_id')==ident and r['kind']=='generation'
        and (r.get('request',{}).get('text') or {}).get('format',{}).get('name')=='noie_lv4_recommendation')
    return dict(candidate=json.loads(row['output_text']),generation=row['index'])
frozen=json.loads((H/'RESIDUAL_FROZEN.json').read_text(encoding='utf8'))['cases']
captures={}
for mode,name in [('Order','ORDER-sufficient-contrast'),('Memory','IC01-original'),('Time','IC02-original')]:
    value=capture(name);case=next(c for c in frozen if c['id']==name)
    value.update(question=case['question'],memories=([case['memories'][2]] if mode=='Memory' else case['memories'][1:] if mode=='Time' else []))
    captures[mode]=value
(H/'WEB_CAPTURE.json').write_text(json.dumps(captures,ensure_ascii=False,indent=2),encoding='utf8')
source=(OLD/'web_core.py').read_text(encoding='utf8')
source=source.replace("H/'chrome-core-2'","H/'chrome-residual'")
source=source.replace("for name in ('Question','Memory'):","for name in ('Order','Memory','Time'):")
if '--order-final' in sys.argv:
    source=source.replace("H/'chrome-residual'","H/'chrome-order-final'")
    source=source.replace("for name in ('Order','Memory','Time'):","for name in ('Order',):")
start=source.index("test=ast.parse('''")+len("test=ast.parse('''");end=source.index("''').body",start)
test=r'''
query=json.loads((H/'WEB_CAPTURE.json').read_text(encoding='utf8'))[name]['question']
before=audit();result.update(id=name,chrome=browser.browser.version,scope=setup['model_scope'])
done=submit(query);answer=next(r for r in requests if r['path']=='/chat');assert answer['status']==200,answer
reply=answer['response']['reply'];assert '보류' not in reply
if name=='Order':assert '자료 수집 → 분석 → 보고서 작성' in reply and '선행 조건' in reply
elif name=='Memory':assert reply.count('선택 후보:')==2 and '조용한 공간' in reply and '고칠 부분과 수정 기준' in reply
else:assert reply.count('선택 후보:')==2 and '10분 동안' in reply and '실내에서 짧게' in reply and '친구의 의도나' not in reply
after=audit();assert after['recommendations']==before['recommendations']+1
assert after['assistants']==before['assistants']+1
assert after['daily']==before['daily'] and after['progress']==before['progress']
expect(page.get_by_text(reply,exact=True).last).to_be_visible();snap('received')
stored=sessions();chat_count=len([r for r in requests if r['path']=='/chat'])
page.reload(wait_until='networkidle');page.wait_for_timeout(800)
expect(page.get_by_text(reply,exact=True).last).to_be_visible()
assert sessions()==stored and audit()==after
assert len([r for r in requests if r['path']=='/chat'])==chat_count==1
assert any('/recommendations/display' in r['path'] for r in requests)
snap('restored-source-verified')
result.update(status='PASS',auto_chat_on_reload=0,storage_unchanged=True,duplicates=0)
'''
source=source[:start]+test+source[end:]
exec(compile(source,str(OLD/'web_core.py'),'exec'),globals())
