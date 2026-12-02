"""Reuse hash-matched Expo and localhost-only installed Chrome harness."""
from pathlib import Path
import json
H=Path(__file__).resolve().parent
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
def candidate(name):
    case=next(p['id'] for p in reversed(ledger['case_allocations']) if p['name']==name)
    return next(json.loads(r['output_text']) for r in ledger['attempts'] if r.get('case_allocation_id')==case
        and r['kind']=='generation' and (r['request'].get('text') or {}).get('format',{}).get('name')=='noie_lv4_recommendation')
question=candidate('ORDER-missing')
(H/'WEB_CAPTURE.json').write_text(json.dumps(dict(Question=question,ProvidedTasks=question,Memory=candidate('IC01-decisive-prepare')),ensure_ascii=False,indent=2),encoding='utf8')
source=(OLD/'web_core.py').read_text(encoding='utf8')
source=source.replace("H/'chrome-core-2'","H/'chrome-batch'")
source=source.replace("for name in ('Question','Memory'):","for name in ('Question','Memory','ProvidedTasks'):")
start=source.index("test=ast.parse('''")+len("test=ast.parse('''")
end=source.index("''').body",start)
test=r'''
query=('작업 순서를 추천해줘.' if name=='Question' else '작업은 자료 수집, 분석, 보고서 작성이야. 분석은 자료 수집 뒤에 하고, 보고서는 분석 뒤에 써야 해. 작업 순서를 추천해줘.' if name=='ProvidedTasks' else '새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?')
before=audit();result.update(id=name,chrome=browser.browser.version,scope=setup['model_scope'])
done=submit(query);answer=next(r for r in requests if r['path']=='/chat');assert answer['status']==200,answer
reply=answer['response']['reply']
if name=='Question':assert reply=='순서를 정할 작업과 마감·선행 조건을 알려주실래요?'
elif name=='ProvidedTasks':
    assert '보류' in reply and '알려주실래요' not in reply
else:assert '당시 사용자 보고' in reply and '전체 구성과 수정 기준' in reply and '원고' in reply
after=audit();assert after['recommendations']==before['recommendations']+(name=='Memory')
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
