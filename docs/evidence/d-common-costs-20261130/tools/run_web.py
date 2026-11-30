"""Only the changed Object approval and Place restoration paths on accepted Expo assets."""
import ast,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'runtime'))
source=Path(__file__).parent/'reused_host.py'
tree=ast.parse(source.read_text('utf8'))
main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
outer=next(n for n in main.body if isinstance(n,ast.Try))
index=next(i for i,n in enumerate(outer.body) if isinstance(n,ast.If) and isinstance(n.test,ast.BoolOp))
outer.body=ast.parse("env['NOIE_HOT_WEB_MODE']=sys.argv[2]").body+outer.body[:index]+ast.parse('''
def choose_line(reply,label):
 lines=[line for line in reply.splitlines() if re.match(r'^\\d+번: '+re.escape(label)+' /',line)]
 assert len(lines)==1,(reply,label)
 return int(lines[0].split('번:')[0])
if sys.argv[2]=='object':
 STAGE='HCWEB01-object-approval';before=audit()
 listing=send('사물 목록을 보여줘');number=choose_line(listing['reply'],'개인 노트북')
 send(f'{number}번 사물을 선택할게');send('이 사물의 연결을 정정할게')
 targets=send('1번 연결을 정정할게');number=choose_line(targets['reply'],'업무 노트북')
 review=send(f'{number}번 대상으로 옮겨줘')
 assert audit()['applications']==before['applications']==0 and audit()['plans']==0
 prepared=send('이 사물 변경을 승인할게')
 assert audit()['plans']==1 and audit()['applications']==0
 done=send('이 사물 변경을 승인할게');assert '적용했어요' in done['reply']
 after=audit();assert after['applications']==1 and after['plans']==1
 assert after['daily']==before['daily'] and after['progress']==0 and after['recommendations']==0
 body=next(x['body'] for x in reversed(HTTP) if x['path']=='/chat')
 replay=rpc(dict(op='request',method='POST',path='/chat',body=body))
 assert replay['status']==200 and replay['body']==done and audit()['fingerprint']==after['fingerprint']
 stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap(STAGE+'-response')
 page.reload(wait_until='networkidle');page.wait_for_timeout(900)
 expect(page.get_by_text(done['reply'],exact=True).last).to_be_visible()
 assert page.get_by_text(review['reply'],exact=True).count()==0
 assert sessions()==stored and audit()['fingerprint']==after['fingerprint']
 assert len([x for x in HTTP if x['path']=='/chat'])==chats
 snap(STAGE+'-restored')
 RESULTS.append(dict(id=STAGE,status='PASS',reply=done['reply'],approval_before=0,application_after=1,
  auto_chat=0,storage_preserved=True,manual_ASGI_replay_same=True,old_approval_hidden=True,
  scope='Actual natural chat UI and DB; replay is controller ASGI, not a second UI send'))
else:
 STAGE='HCWEB02-place-recommendation';before=audit()
 done=send('독서할 장소를 추천해줘.')
 assert 'Atlas 별관' in done['reply'] and '사람이 많아 불편한 경험' in done['reply'] and 'Atlas 본점' not in done['reply']
 after=audit();assert after['recommendations']==before['recommendations']+1
 assert after['daily']==before['daily']==0 and after['progress']==0
 stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap(STAGE+'-response')
 page.reload(wait_until='networkidle');page.wait_for_timeout(900)
 expect(page.get_by_text(done['reply'],exact=True).last).to_be_visible()
 assert sessions()==stored and audit()['fingerprint']==after['fingerprint']
 assert len([x for x in HTTP if x['path']=='/chat'])==chats
 snap(STAGE+'-restored')
 rpc(dict(op='invalidate'));changed=audit()
 page.reload(wait_until='networkidle');page.wait_for_timeout(900)
 assert page.get_by_text(done['reply'],exact=True).count()==0
 assert sessions()==stored and audit()['fingerprint']==changed['fingerprint']
 assert len([x for x in HTTP if x['path']=='/chat'])==chats
 assert any(x['path'].startswith('/recommendations/display') and x.get('response',{}).get('state')=='restricted' for x in HTTP)
 snap(STAGE+'-changed-source')
 RESULTS.append(dict(id=STAGE,status='PASS',reply=done['reply'],recommendation_delta=1,
  auto_chat=0,storage_preserved=True,changed_source_hidden=True,
  scope='Actual UI, typed controlled model candidate, real ASGI; exact preference source changed by test controller'))
assert not errors and all(x.get('kind')=='reject_proxy' for x in BLOCKED)
save('BROWSER.json',dict(version=version,headless=True,results=RESULTS,page_errors=errors,actual_model='NOT_RUN',native='NOT_RUN'))
browser.close();browser=None;rpc(dict(op='stop'));worker.wait(timeout=15)
return 0
''').body
class Paths(ast.NodeTransformer):
 def visit_Constant(self,node):
  if isinstance(node.value,str):node.value=node.value.replace('noie-worktrees\\d3-orchestrator-20261128\\mobile','noie-worktrees\\d-common-20261130\\mobile').replace('Place 채팅 검증','공통 실행 검증')
  return node
exec(compile(ast.fix_missing_locations(Paths().visit(tree)),str(source),'exec'),globals())
