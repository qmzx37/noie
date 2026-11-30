"""Accepted offline Chrome/Expo host; only changed adaptive chat scenarios."""
import ast,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'runtime'))
source=Path(r'C:\Users\qmzx3\AppData\Local\Temp\noie-d3-long-term-judgment-20261128-1\web-tools\run_web.py')
tree=ast.parse(source.read_text('utf8'))
main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
outer=next(n for n in main.body if isinstance(n,ast.Try))
index=next(i for i,n in enumerate(outer.body) if isinstance(n,ast.If) and isinstance(n.test,ast.BoolOp))
outer.body=outer.body[:index]+ast.parse('''
for mode,case,q in [
 ('dual','ADWEB01-purposes','내가 말한 개발 목표는 뭐였어? 노트북 사용 경험을 참고해 구매나 교체를 추천해줘. 지금 10분 있어. 개발을 시작할지 쉴지 추천해줘.'),
 ('first_failure','ADWEB02-independent','내가 말한 개발 목표는 뭐였어? 노트북 사용 경험을 참고해 구매나 교체를 추천해줘. 지금 10분 있어. 개발을 시작할지 쉴지 추천해줘.'),
 ('follow','ADWEB03-bound-followup','노트북 사용 경험은 어땠어? 그 사물의 경험을 고려해 구매나 교체를 추천해줘.'),
 ('missing','ADWEB04-specific-input','휴대기기 사용 경험은 어땠어? 그 사물의 경험을 고려해 구매나 교체를 추천해줘.'),
 ('omit_required','ADWEB05-required-failure','내가 말한 개발 목표는 뭐였어? 개발 목표와 노트북 사용 경험을 함께 고려해 구매나 교체를 추천해줘. 지금 10분 있어. 개발을 시작할지 쉴지 추천해줘.')]:
 if len(sys.argv)>2 and sys.argv[2]=='delta' and mode not in {'follow','omit_required'}:continue
 STAGE=case;rpc(dict(op='mode',value=mode));before=audit();value=send(q);after=audit()
 assert page.get_by_text('이 성과를 오늘의 기록으로 남길까요?',exact=True).count()==0
 if mode=='dual':
  assert '발열' in value['reply'] and '별도로' in value['reply']
  assert '60분' not in value['reply']
 elif mode=='first_failure':
  assert '5분' in value['reply'] and '발열' not in value['reply']
  assert '보류' in value['reply']
 elif mode=='follow':
  assert '발열' in value['reply'] and '구매·교체를 결정하기 전에' in value['reply']
 elif mode=='omit_required':
  assert '5분' in value['reply'] and '사용할 수 없어' in value['reply']
  assert '구매·교체를 결정하기 전에' not in value['reply']
 else:
  assert '알려' in value['reply'] and '선택 후보:' not in value['reply']
 assert after['recommendations']==before['recommendations']+int(mode!='missing')
 assert after['daily']==before['daily'] and after['progress']==before['progress']==0
 assert after['reports']==before['reports']
 stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap(case+'-response')
 page.reload(wait_until='networkidle');page.wait_for_timeout(700)
 expect(page.get_by_text(value['reply'],exact=True).last).to_be_visible()
 assert sessions()==stored and audit()['fingerprint']==after['fingerprint']
 assert len([x for x in HTTP if x['path']=='/chat'])==chats
 snap(case+'-restored')
 RESULTS.append(dict(id=case,status='PASS',reply=value['reply'],auto_chat=0,storage_preserved=True,
  recommendation_delta=int(mode!='missing'),daily_delta=0,goal_progress_delta=0))
assert not errors and all(x.get('kind')=='reject_proxy' for x in BLOCKED)
save('BROWSER.json',dict(version=version,headless=True,results=RESULTS,page_errors=errors,actual_model='NOT_RUN',native='NOT_RUN'))
browser.close();browser=None;rpc(dict(op='stop'));worker.wait(timeout=15)
return 0
''').body
class Paths(ast.NodeTransformer):
 def visit_Constant(self,node):
  if isinstance(node.value,str):
   node.value=node.value.replace('noie-worktrees\\d3-orchestrator-20261128\\mobile','noie-worktrees\\d3-resumed-20261129\\mobile').replace('Place 채팅 검증','판단 목적과 후속 근거 검증')
  return node
exec(compile(ast.fix_missing_locations(Paths().visit(tree)),str(source),'exec'),globals())
