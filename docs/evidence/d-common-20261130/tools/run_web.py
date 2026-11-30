"""Reuse accepted offline Expo hosts; changed source-clock reply and restoration only."""
import ast,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'runtime'))
source=Path(__file__).parent/'reused_host.py'
tree=ast.parse(source.read_text('utf8'))
main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
outer=next(n for n in main.body if isinstance(n,ast.Try))
index=next(i for i,n in enumerate(outer.body) if isinstance(n,ast.If) and isinstance(n.test,ast.BoolOp))
outer.body=outer.body[:index]+ast.parse('''
STAGE='DCWEB01-source-clock'
before=audit();assert before['detail']['report_state']['condition']=='working'
send('사물 목록을 보여줘');send('1번 사물을 선택할게')
value=send('이 사물을 교체할지 추천해줘')
assert '현재 정상 작동한다는' in value['reply'] and '발열' in value['reply']
after=audit();assert after['recommendations']==before['recommendations']+1
assert after['daily']==before['daily'] and after['progress']==before['progress']==0
stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap(STAGE+'-response')
page.reload(wait_until='networkidle');page.wait_for_timeout(700)
expect(page.get_by_text(value['reply'],exact=True).last).to_be_visible()
assert sessions()==stored and audit()['fingerprint']==after['fingerprint']
assert len([x for x in HTTP if x['path']=='/chat'])==chats
snap(STAGE+'-restored')
RESULTS.append(dict(id=STAGE,status='PASS',reply=value['reply'],auto_chat=0,storage_preserved=True,
 recommendation_delta=1,daily_delta=0,goal_progress_delta=0,
 scope='Late recording of older source must not override newer repair report; domain-owned response, not real-model judgment'))
STAGE='DCWEB02-changed-source'
rpc(dict(op='invalidate',message_id=value['user_message_id']))
before=audit();page.reload(wait_until='networkidle');page.wait_for_timeout(900)
assert page.get_by_text(value['reply'],exact=True).count()==0
assert sessions()==stored and audit()['fingerprint']==before['fingerprint']
assert len([x for x in HTTP if x['path']=='/chat'])==chats
assert any(x.get('status')==409 and value['user_message_id'] in x['path'] for x in HTTP)
snap(STAGE+'-restored')
RESULTS.append(dict(id=STAGE,status='PASS',old_reply_hidden=True,auto_chat=0,storage_preserved=True,
 scope='Exact root Message changed by test controller; existing display409, not a new revision API'))
assert not errors and all(x.get('kind')=='reject_proxy' for x in BLOCKED)
save('BROWSER.json',dict(version=version,headless=True,results=RESULTS,page_errors=errors,actual_model='NOT_RUN',native='NOT_RUN'))
browser.close();browser=None;rpc(dict(op='stop'));worker.wait(timeout=15)
return 0
''').body
class Paths(ast.NodeTransformer):
 def visit_Constant(self,node):
  if isinstance(node.value,str):node.value=node.value.replace('noie-worktrees\\d3-orchestrator-20261128\\mobile','noie-worktrees\\d-common-20261130\\mobile').replace('Place 채팅 검증','공통 시간 문맥 검증')
  return node
exec(compile(ast.fix_missing_locations(Paths().visit(tree)),str(source),'exec'),globals())
