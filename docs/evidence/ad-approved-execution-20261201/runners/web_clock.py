"""Actual Chrome, exact existing build when current mobile hashes match."""
import ast,hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
SOURCE=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
OLD=HERE/'web-current'
manifest=json.loads((OLD/'MOBILE_SOURCE_MANIFEST.json').read_text(encoding='utf8'))
differences=[]
for row in manifest['files']:
    path=SOURCE/row['path']
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
        differences.append(row['path'])
(HERE/'WEB_MOBILE_SOURCE_MATCH.json').write_text(json.dumps({'build':str(OLD/'web-build'),
    'subject':str(SOURCE),'files_checked':len(manifest['files']),'differences':differences},indent=2),encoding='utf8')
assert not differences,'existing mobile build is not current; prepare a current build before browser execution'
prior=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-h12-transition-20261130-1/web_check.py')
tree=ast.parse(prior.read_text(encoding='utf8'))
tree.body=[n for n in tree.body if not isinstance(n,(ast.For,ast.Raise))
    and not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and ast.unparse(n.value.func)=='save')]
for n in tree.body:
    if isinstance(n,ast.Assign):
        if any(isinstance(t,ast.Name) and t.id=='ROOT' for t in n.targets):n.value=ast.parse('HERE',mode='eval').body
        if any(isinstance(t,ast.Name) and t.id=='OUT' for t in n.targets):n.value=ast.parse("HERE/'chrome-clock-after-run2'",mode='eval').body
case=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='case')
class Rewrite(ast.NodeTransformer):
    def visit_Call(self,n):
        self.generic_visit(n)
        if ast.unparse(n.func)=='subprocess.Popen':n.args[0].elts.append(ast.Constant('C3'))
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
withnode=next(n for n in outer.body if isinstance(n,ast.With))
branch=next(n for n in withnode.body if isinstance(n,ast.If) and ast.unparse(n.test).startswith("name == 'HW01"))
prefix=withnode.body[:withnode.body.index(branch)]
suffix=withnode.body[withnode.body.index(branch)+1:]
test=ast.parse('''
query='작업 순서를 추천해줘.'
before=audit()
result.update(id=name,chrome=browser.browser.version,scope='actual Expo Web Chrome / current backend RAM ASGI / synthetic model; host clock offset -2 seconds')
if name=='WC02-response-loss':faults['loss']=True
done=submit(query)
answer=next(r for r in requests if r['path']=='/chat')
assert answer['status']==200,answer
assert '의존 관계를 그래프로' in answer['response']['reply']
after=audit();assert after['recommendations']==before['recommendations']+1 and after['assistants']==before['assistants']+1
assert after['daily']==before['daily'] and after['progress']==before['progress']
if name=='WC02-response-loss':
 assert done.get('pendingChat',{}).get('requestId')==answer['body']['request_id']
 submit('이전 요청 결과를 확인해줘')
 assert audit()==after
else:assert done['dailyBackendSource']['messageId']==answer['response']['user_message_id']
expect(page.get_by_text(answer['response']['reply'],exact=True).last).to_be_visible()
snap('received-or-explicitly-recovered')
stored=sessions();chat_count=len([r for r in requests if r['path']=='/chat'])
page.reload(wait_until='networkidle');page.wait_for_timeout(700)
expect(page.get_by_text(answer['response']['reply'],exact=True).last).to_be_visible()
assert sessions()==stored and audit()==after
assert len([r for r in requests if r['path']=='/chat'])==chat_count==1
snap('restored-source-verified')
result.update(status='PASS',auto_chat_on_reload=0,duplicate_recommendations=0,stored_sessions_unchanged=True)
''').body
withnode.body=prefix+test+suffix
tree.body.extend(ast.parse("""
for name in ('WC01-normal-reload','WC02-response-loss'):
 value=case(name);results.append({k:v for k,v in value.items() if k not in ('requests','before','after')})
 print(name,value['status'],value.get('error',''),flush=True)
save(OUT/'SUMMARY.json',results)
raise SystemExit(int(any(x['status']!='PASS' for x in results)))
""").body)
exec(compile(ast.fix_missing_locations(tree),str(prior),'exec'),globals())
