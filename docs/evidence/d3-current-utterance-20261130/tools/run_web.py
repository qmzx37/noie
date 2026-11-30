"""Existing offline Chrome host, changed current-utterance paths only."""
import ast,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'runtime'))
source=Path(r'C:\Users\qmzx3\AppData\Local\Temp\noie-d3-long-term-judgment-20261128-1\web-tools\run_web.py')
tree=ast.parse(source.read_text('utf8'))
main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
outer=next(n for n in main.body if isinstance(n,ast.Try))
index=next(i for i,n in enumerate(outer.body) if isinstance(n,ast.If) and isinstance(n.test,ast.BoolOp))
outer.body=outer.body[:index]+ast.parse('''
question='지금은 10분밖에 없어. 개발을 시작할지 쉴지 추천해줘.'
first_answer=None;independent=None
for mode,case,q in [('free','CUWEB01-current',question),('repair','CUWEB02-repaired',question),
 ('missing','CUWEB03-time-required',question),
 ('independent','CUWEB04-independent','지금은 2분밖에 없어. 공부를 추천해줘. '+question)]:
 if len(sys.argv)>2 and sys.argv[2]=='time-only' and mode!='missing':continue
 if len(sys.argv)>2 and sys.argv[2]=='current-only' and mode not in {'free','repair'}:continue
 STAGE=case;rpc(dict(op='mode',value=mode));before=audit();value=send(q);after=audit()
 assert page.get_by_text('이 성과를 오늘의 기록으로 남길까요?',exact=True).count()==0
 if mode=='free':assert '5분 개발' in value['reply'];first_answer=value
 elif mode=='repair':assert '5분' in value['reply'] and '60분' not in value['reply']
 elif mode=='missing':assert '시간 범위' in value['reply'] and '선택 후보:' not in value['reply'] and '소요 범위' in value['reply'] and '알려주실래요' not in value['reply']
 else:assert '5분 개발' in value['reply'] and '60분' not in value['reply'] and '보류' in value['reply'];independent=value
 assert after['recommendations']==before['recommendations']+int(mode!='missing')
 assert after['daily']==before['daily']==after['progress']==before['progress']==after['memory']==before['memory']==0
 stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap(case+'-response')
 page.reload(wait_until='networkidle');page.wait_for_timeout(700)
 expect(page.get_by_text(value['reply'],exact=True).last).to_be_visible()
 assert sessions()==stored and audit()['fingerprint']==after['fingerprint']
 assert len([x for x in HTTP if x['path']=='/chat'])==chats
 snap(case+'-restored')
 RESULTS.append(dict(id=case,status='PASS',reply=value['reply'],auto_chat=0,storage_preserved=True,
  recommendation_delta=int(mode!='missing'),daily_delta=0,goal_progress_delta=0,memory_delta=0))
if first_answer is not None and independent is not None:
 STAGE='CUWEB05-source-changed'
 rpc(dict(op='invalidate',message_id=first_answer['user_message_id']))
 before=audit();stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat'])
 page.reload(wait_until='networkidle');page.wait_for_timeout(1000)
 assert page.get_by_text(first_answer['reply'],exact=True).count()==0
 expect(page.get_by_text(independent['reply'],exact=True).last).to_be_visible()
 assert sessions()==stored and audit()['fingerprint']==before['fingerprint']
 assert len([x for x in HTTP if x['path']=='/chat'])==chats
 assert any(x.get('status')==409 and first_answer['user_message_id'] in x['path'] for x in HTTP)
 snap(STAGE+'-restored')
 RESULTS.append(dict(id=STAGE,status='PASS',old_reply_hidden=True,independent_reply_preserved=True,auto_chat=0,storage_preserved=True,
  scope='Test controller changed exact root Message; existing source-display409, not explicit restricted DTO or new withdrawal API'))
assert not errors and all(x.get('kind')=='reject_proxy' for x in BLOCKED)
save('BROWSER.json',dict(version=version,headless=True,results=RESULTS,page_errors=errors,actual_model='NOT_RUN',native='NOT_RUN'))
browser.close();browser=None;rpc(dict(op='stop'));worker.wait(timeout=15)
return 0
''').body
class Paths(ast.NodeTransformer):
 def visit_Constant(self,node):
  if isinstance(node.value,str):node.value=node.value.replace('noie-worktrees\\d3-orchestrator-20261128\\mobile','noie-worktrees\\d3-resumed-20261129\\mobile').replace('Place 채팅 검증','현재 발화 판단 검증')
  return node
exec(compile(ast.fix_missing_locations(Paths().visit(tree)),str(source),'exec'),globals())
