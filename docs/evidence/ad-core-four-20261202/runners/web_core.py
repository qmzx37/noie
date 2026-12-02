"""Reuse existing Chrome harness/build when exact current mobile source hashes match."""
import ast,hashlib,json,sys
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-approved-execution-20261201-1/web-current')
manifest=json.loads((OLD/'MOBILE_SOURCE_MANIFEST.json').read_text(encoding='utf8'))
differences=[r['path'] for r in manifest['files'] if hashlib.sha256((R/r['path']).read_bytes()).hexdigest()!=r['sha256']]
(H/'WEB_MOBILE_SOURCE_MATCH.json').write_text(json.dumps(dict(files_checked=len(manifest['files']),differences=differences,build=str(OLD/'web-build')),indent=2),encoding='utf8')
assert not differences
prior=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-h12-transition-20261130-1/web_check.py')
tree=ast.parse(prior.read_text(encoding='utf8'))
tree.body=[n for n in tree.body if not isinstance(n,(ast.For,ast.Raise)) and not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and ast.unparse(n.value.func)=='save')]
for n in tree.body:
    if isinstance(n,ast.Assign):
        if any(isinstance(t,ast.Name) and t.id=='ROOT' for t in n.targets):n.value=ast.parse('H',mode='eval').body
        if any(isinstance(t,ast.Name) and t.id=='OUT' for t in n.targets):n.value=ast.parse("H/'chrome-core-2'",mode='eval').body
case=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='case')
class Rewrite(ast.NodeTransformer):
    def visit_Call(self,n):
        self.generic_visit(n)
        if ast.unparse(n.func)=='subprocess.Popen':n.args[0].elts.append(ast.parse('name',mode='eval').body)
        return n
    def visit_Assign(self,n):
        self.generic_visit(n)
        if any(isinstance(t,ast.Name) and t.id=='assets' for t in n.targets):n.value=ast.parse("OLD/'web-build'",mode='eval').body
        return n
    def visit_Constant(self,n):
        if isinstance(n.value,str) and "['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname)" in n.value:
            return ast.copy_location(ast.Constant(n.value.replace("['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname)","(['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname)||(target.hostname==='127.0.0.1'&&target.port==='19291'))")),n)
        return n
case=Rewrite().visit(case)
outer=next(n for n in case.body if isinstance(n,ast.Try))
wn=next(n for n in outer.body if isinstance(n,ast.With))
branch=next(n for n in wn.body if isinstance(n,ast.If) and ast.unparse(n.test).startswith("name == 'HW01"))
prefix=wn.body[:wn.body.index(branch)];suffix=wn.body[wn.body.index(branch)+1:]
test=ast.parse('''
query='작업 순서를 추천해줘.' if name=='Question' else '새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?'
before=audit()
result.update(id=name,chrome=browser.browser.version,scope=setup['model_scope'])
done=submit(query)
answer=next(r for r in requests if r['path']=='/chat')
assert answer['status']==200,answer
reply=answer['response']['reply']
assert '보류' not in reply
if name=='Question':assert reply=='순서를 정할 작업과 마감·선행 조건을 알려주실래요?'
else:assert '원고' in reply and '당시 사용자 보고' in reply and '조용한 공간' in reply
after=audit()
assert after['recommendations']==before['recommendations']+(name=='Memory')
assert after['assistants']==before['assistants']+1
assert after['daily']==before['daily'] and after['progress']==before['progress']
expect(page.get_by_text(reply,exact=True).last).to_be_visible()
snap('received')
stored=sessions();chat_count=len([r for r in requests if r['path']=='/chat'])
page.reload(wait_until='networkidle');page.wait_for_timeout(800)
expect(page.get_by_text(reply,exact=True).last).to_be_visible()
assert sessions()==stored and audit()==after
assert len([r for r in requests if r['path']=='/chat'])==chat_count==1
assert any('/recommendations/display' in r['path'] for r in requests)
snap('restored-source-verified')
result.update(status='PASS',auto_chat_on_reload=0,storage_unchanged=True,duplicates=0)
''').body
wn.body=prefix+test+suffix
tree.body.extend(ast.parse('''
for name in ('Question','Memory'):
    value=case(name);results.append({k:v for k,v in value.items() if k not in ('requests','before','after')})
    print(name,value['status'],value.get('error',''),flush=True)
save(OUT/'SUMMARY.json',results)
raise SystemExit(int(any(x['status']!='PASS' for x in results)))
''').body)
exec(compile(ast.fix_missing_locations(tree),str(prior),'exec'),globals())
