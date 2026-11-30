"""Reuse the actual Chrome/localhost transport harness, not API route fulfillment."""
import ast,sys
from pathlib import Path
BUNDLE=sys.argv[1];LABEL=sys.argv[2] if len(sys.argv)>2 else 'run1'
prior=Path(r'C:\Users\qmzx3\AppData\Local\Temp\noie-h12-transition-20261130-1\web_check.py')
tree=ast.parse(prior.read_text('utf8'))
for n in tree.body:
 if isinstance(n,ast.Assign):
  if any(isinstance(t,ast.Name) and t.id=='MODE' for t in n.targets):n.value=ast.Constant('current')
  if any(isinstance(t,ast.Name) and t.id=='OUT' for t in n.targets):n.value=ast.parse("ROOT/('web-'+BUNDLE+'-'+LABEL)",mode='eval').body
  if any(isinstance(t,ast.Name) and t.id=='names' for t in n.targets):n.value=ast.parse('[BUNDLE]',mode='eval').body
case=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='case')
class Setup(ast.NodeTransformer):
 def visit_Expr(self,n):
  self.generic_visit(n)
  if isinstance(n.value,ast.Call) and ast.unparse(n.value.func)=='requests.append':
   return [n,*ast.parse("if path=='/chat':faults['chat_socket']=self.connection").body]
  return n
 def visit_Call(self,n):
  self.generic_visit(n)
  if ast.unparse(n.func)=='subprocess.Popen':n.args[0].elts.append(ast.Name('BUNDLE',ast.Load()))
  return n
 def visit_Constant(self,n):
  if n.value=='web_backend.py':return ast.copy_location(ast.Constant('backend_worker.py'),n)
  if isinstance(n.value,str) and "['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname)" in n.value:
   return ast.copy_location(ast.Constant(n.value.replace("['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname)","(['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname)||(target.hostname==='127.0.0.1'&&target.port==='19291'))")),n)
  return n
case=Setup().visit(case)
# The handler's extraction reply is frozen like the original C4 Web fixture, not a real model.
for n in ast.walk(case):
 if isinstance(n,ast.Assign) and ast.unparse(n.value)=='200, dict(has_trace=False)':
  n.value=ast.parse("(200, dict(has_trace=True,type='record',date='2026-11-30',title='운동',memo=body['text'])) if BUNDLE=='C' else (200,dict(has_trace=False))",mode='eval').body
 if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='assets' for t in n.targets):n.value=ast.parse("Path(r'C:\\Users\\qmzx3\\AppData\\Local\\Temp\\noie-h12-transition-20261130-1\\final2\\web-build') if LABEL=='before' else ROOT/('nativeguard/web-build' if LABEL=='finalguard' else 'accepted/web-build' if LABEL=='final' else 'verified/web-build')",mode='eval').body
 # Preserve actual model boundary traces and not just status/SQL.
 if isinstance(n,ast.Call) and ast.unparse(n.func)=='item.update' and any(k.arg=='SQL' for k in n.keywords):
  n.keywords.extend(ast.parse("f(models=answer.get('models'),observed=answer.get('observed'))",mode='eval').body.keywords)
outer=next(n for n in case.body if isinstance(n,ast.Try))
withnode=next(n for n in outer.body if isinstance(n,ast.With))
branch=next(n for n in withnode.body if isinstance(n,ast.If) and ast.unparse(n.test).startswith("name == 'HW01"))
prefix=withnode.body[:withnode.body.index(branch)]
# Existing auth fixture has no secrets and seeds only once per browser profile.
fixture_index=next(i for i,n in enumerate(prefix) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='fixture' for t in n.targets))
prefix[fixture_index+1:fixture_index+1]=ast.parse('''
if BUNDLE=='Project':
 browser.add_init_script(script="""(() => { const ns=NS; if(!localStorage.getItem('__h12_project_seed')) {
 localStorage.setItem(ns+'_noie_projects_v1',JSON.stringify([{id:'project-h12',title:'프로젝트 연결 시험',goal:'소스 검증',createdAt:'2026-11-30T00:00:00Z',updatedAt:'2026-11-30T00:00:00Z',status:'active'}]));
 localStorage.setItem('__h12_project_seed','1');}})();""".replace('NS',json.dumps(ns)))
''').body
for i,n in enumerate(prefix):
 if isinstance(n,ast.FunctionDef) and n.name=='sessions':
  prefix[i]=ast.parse("def sessions():return page.evaluate('(p)=>localStorage.getItem(p.ns+(p.project?\"_noie_project_messages_v1\":\"_noie_chat_sessions_v1\"))',dict(ns=ns,project=BUNDLE=='Project'))").body[0]
 if isinstance(n,ast.FunctionDef) and n.name=='messages':prefix[i]=ast.parse("def messages():return json.loads(sessions() or '[]') if BUNDLE=='Project' else next(s for s in json.loads(sessions()) if s['id']=='h12')['messages']").body[0]
 if isinstance(n,ast.FunctionDef) and n.name=='submit':
  prefix[i]=ast.parse('''
def submit(text):
 count=len(messages());page.get_by_placeholder('프로젝트 작업을 입력해 주세요' if BUNDLE=='Project' else '오늘의 감정을 입력해 주세요').fill(text);page.get_by_text('전송',exact=True).click()
 page.wait_for_function('p=>{const s=JSON.parse(localStorage.getItem(p.ns+(p.project?"_noie_project_messages_v1":"_noie_chat_sessions_v1"))||"[]");const m=p.project?s:(s.find(x=>x.id==="h12")?.messages||[]);return m.length>p.count&&!m.at(-1).isLoading}',arg=dict(ns=ns,project=BUNDLE=='Project',count=count),timeout=75000)
 return messages()[-1]
''').body[0]
tests=ast.parse('''
if BUNDLE=='Project':
 page.get_by_text('프로젝트 연결 시험',exact=True).click()
 before=audit();done=submit('현재 작업을 정리해줘.');answer=next(r for r in reversed(requests) if r['path']=='/chat')['response']
 snap('project-received')
 assert done.get('dailyBackendSource',{}).get('messageId')==answer['user_message_id']
 stored=sessions()
 browser.set_offline(True);page.wait_for_timeout(400);rpc(dict(op='invalidate',message=answer['user_message_id']));changed=audit()
 browser.set_offline(False);page.wait_for_timeout(700)
 assert page.get_by_text(answer['reply'],exact=True).count()==0 and sessions()==stored and audit()==changed
 page.reload(wait_until='networkidle');page.get_by_text('프로젝트 연결 시험',exact=True).click();page.wait_for_timeout(500)
 assert page.get_by_text(answer['reply'],exact=True).count()==0 and sessions()==stored
 snap('project-source-restricted');result.update(status='PASS',source=answer['user_message_id'],auto_chat=0)
elif BUNDLE=='C':
 result['stage']='online-report'
 before=audit();done=submit('오늘 운동했어.');assert audit()['daily']==0 and audit()['progress']==0
 result['stage']='offline-local-save'
 snap('report-before-offline');browser.set_offline(True);assert page.evaluate('navigator.onLine') is False
 page.get_by_text('남기기',exact=True).click();page.wait_for_timeout(400)
 local=page.evaluate('(ns)=>JSON.parse(localStorage.getItem(ns+"_noie_daily_traces_v1")||"[]")',ns)
 snap('local-offline')
 assert len(local)==1 and audit()['daily']==0,(local,audit(),page.locator('body').inner_text());stored_local=local;chats=len([r for r in requests if r['path']=='/chat'])
 result['stage']='return-no-auto-sync'
 browser.set_offline(False);page.wait_for_timeout(600);assert audit()['daily']==0 and len([r for r in requests if r['path']=='/chat'])==chats
 result['stage']='explicit-list'
 submit('서버에도 기록');assert audit()['daily']==0
 result['stage']='explicit-save'
 saved=submit('1번 서버에도 기록해줘');assert '서버에 기록했어요' in saved['text'] and audit()['daily']==1
 local=page.evaluate('(ns)=>JSON.parse(localStorage.getItem(ns+"_noie_daily_traces_v1")||"[]")',ns);daily=local[0]['serverDaily']['dailyId']
 assert local[0]['memo']==stored_local[0]['memo'] and local[0]['createdAt']==stored_local[0]['createdAt']
 page.reload(wait_until='networkidle');page.wait_for_timeout(500)
 assert page.evaluate('(ns)=>JSON.parse(localStorage.getItem(ns+"_noie_daily_traces_v1"))[0].serverDaily.dailyId',ns)==daily
 submit('서버에도 기록');submit('1번 서버에도 기록해줘');assert audit()['daily']==1 and audit()['progress']==0
 snap('explicit-daily-after-return')
 result['stage']='goal-explicit-approval'
 page.get_by_text('꿈의 조각',exact=True).first.click();page.get_by_role('button',name='대상 불러오기',exact=True).click()
 page.get_by_role('button',name='목표: 선택',exact=True).click();page.get_by_role('radio',name='운동 10회 실천하기').click()
 page.get_by_role('button',name='일상 기록: 선택',exact=True).click();page.get_by_role('radio',name='오늘 운동했어.').click()
 page.get_by_label('반영 후 수행량',exact=True).fill('1');page.get_by_label('수행 날짜 (YYYY-MM-DD)',exact=True).fill('2026-11-30')
 page.get_by_role('checkbox',name='직접 수행했다고 보고합니다',exact=True).click()
 page.get_by_label('목표량',exact=True).fill('10');page.get_by_role('button',name='단위: 쪽',exact=True).click();page.get_by_role('radio',name='회',exact=False).click()
 page.get_by_label('기간 시작 (YYYY-MM-DD)',exact=True).fill('2026-01-01');page.get_by_label('기간 끝 (YYYY-MM-DD)',exact=True).fill('2026-12-31')
 page.get_by_role('button',name='반영 내용 검토',exact=True).click();expect(page.get_by_role('button',name='확인하고 반영',exact=True)).to_be_visible()
 browser.set_offline(True);page.wait_for_timeout(250);browser.set_offline(False);page.wait_for_timeout(400);assert audit()['progress']==0
 page.get_by_role('button',name='확인하고 반영',exact=True).click();expect(page.get_by_text('요청한 처리를 마쳤습니다.',exact=True)).to_be_visible()
 effect=next(r for r in requests if r['path'].endswith('/confirm-execute'))
 assert effect['response']['state']=='COMPLETED' and float(effect['response']['current']['reported_total'])==1 and audit()['progress']==2
 preview=next(r for r in requests if r['path']=='/agent/goal-progress/preview');assert preview['body']['daily_id']==daily and preview['body']['goal_id']==setup['goal_id']
 snap('goal-after-explicit-confirm');result.update(status='PASS',daily=daily,goal=setup['goal_id'],local_only_while_offline=True,auto_sync=0,auto_goal_apply=0,chat_calls=chats)
elif BUNDLE=='DObject':
 before=audit();listing=submit('사물 목록을 보여줘');number=next(line.split('번:')[0] for line in listing['text'].splitlines() if '번: 개인 노트북 /' in line)
 submit(f'{number}번 사물을 선택할게');submit('이 사물의 연결을 정정할게');targets=submit('1번 연결을 정정할게')
 number=next(line.split('번:')[0] for line in targets['text'].splitlines() if '번: 업무 노트북 /' in line)
 submit(f'{number}번 대상으로 옮겨줘');submit('이 사물 변경을 승인할게');waiting=audit();chats=len([r for r in requests if r['path']=='/chat'])
 browser.set_offline(True);page.wait_for_timeout(300);browser.set_offline(False);page.wait_for_timeout(500)
 assert audit()==waiting and len([r for r in requests if r['path']=='/chat'])==chats
 faults['loss']=True;failed=submit('이 사물 변경을 승인할게');after=audit();assert after['links']!=waiting['links']
 submit('이전 요청 결과를 확인해줘');assert audit()==after
 snap('object-explicit-apply-recovered');result.update(status='PASS',auto_apply=0,duplicate_apply=0)
elif BUNDLE=='Multi':
 before=audit()
 for i in range(2):faults['loss']=True;submit('작업 순서를 추천해줘.')
 after=audit();assert after['recommendations']==before['recommendations']+2
 submitted=len([r for r in requests if r['path']=='/chat']);listing=submit('이전 요청 결과를 확인해줘');assert '2번:' in listing['text']
 assert len([r for r in requests if '/recover' in r['path']])==0
 page.reload(wait_until='networkidle');page.wait_for_timeout(400)
 submit('2번 이전 요청 결과를 확인해줘');assert len([r for r in requests if '/recover' in r['path']])==0
 submit('2번 이전 요청 결과를 확인해줘');assert len([r for r in requests if '/recover' in r['path']])==1
 assert audit()==after and len([r for r in requests if r['path']=='/chat'])==submitted
 snap('multiple-explicit-result-choice');result.update(status='PASS',expired_selection_write=0,new_generation=0)
else:
 before=audit();query={'A':'노트북을 교체할지 사용 경험을 고려해서 알려줘.','B':'지금 피곤해.','C3':'작업 순서를 추천해줘.','CFlight':'작업 순서를 추천해줘.','DPlan':'지금은 10분밖에 없어. 개발을 시작할지 쉴지 추천해줘.'}[BUNDLE]
 if BUNDLE=='CFlight':
  page.get_by_placeholder('오늘의 감정을 입력해 주세요').fill(query);page.get_by_text('전송',exact=True).click()
  import time
  limit=time.monotonic()+10
  while not any(r['path']=='/chat' for r in requests):
   assert time.monotonic()<limit;page.wait_for_timeout(20)
  browser.set_offline(True)
  channel=faults['chat_socket'];channel.shutdown(socket.SHUT_RDWR);channel.close()
  page.wait_for_timeout(1900);failed=messages()[-1];browser.set_offline(False)
  result['disconnect_mechanism']='Actual Chrome offline plus local socket close during controlled generation; not physical WiFi'
 else:faults['loss']=True;failed=submit(query)
 chat=next(r for r in requests if r['path']=='/chat');after=audit()
 assert failed.get('pendingChat',{}).get('requestId')==chat['body']['request_id']
 if BUNDLE=='B':assert after['body']==before['body']+1 and after['recommendations']==before['recommendations']
 elif BUNDLE=='A':
  assert after['recommendations']==before['recommendations']
  assert chat['observed'][0]['selected']
 else:assert after['recommendations']==before['recommendations']+1
 if BUNDLE in ('C3','CFlight'):assert '의존 관계를 그래프로' in chat['response']['reply']
 if BUNDLE=='DPlan':assert '5분' in chat['response']['reply'] and after['models']==2
 stored=sessions();snap('committed-response-lost');browser.set_offline(True);page.wait_for_timeout(300)
 browser.set_offline(False);page.wait_for_timeout(500);assert audit()==after and len([r for r in requests if r['path']=='/chat'])==1
 page.reload(wait_until='networkidle');page.wait_for_timeout(500);assert sessions()==stored
 submit('이전 요청 결과를 확인해줘');assert audit()==after and len([r for r in requests if r['path']=='/chat'])==1
 expect(page.get_by_text(chat['response']['reply'],exact=True).last).to_be_visible();snap('same-result-recovered')
 if BUNDLE in ('A','C3','CFlight'):
  page.reload(wait_until='networkidle');page.wait_for_timeout(500);stored=sessions()
  browser.set_offline(True);rpc(dict(op='invalidate',message=chat['response']['user_message_id']));changed=audit()
  browser.set_offline(False);page.wait_for_timeout(800);assert page.get_by_text(chat['response']['reply'],exact=True).count()==0
  assert sessions()==stored and audit()==changed;snap('invalid-evidence-hidden')
 if BUNDLE=='DPlan':
  extra=rpc(dict(op='independent'));assert extra['observation']['trace']['tasks']=={'first':'held','second':'completed'}
  result['independent_ASGI']=extra
 result.update(status='PASS',auto_chat=0,recovery_new_model=0,same_request=chat['body']['request_id'])
result['after']=audit();result['before']=before
assert not errors,errors
browser.close();browser=None
''').body
# Project scope is not selected until the existing project control becomes visible.
withnode.body=prefix+tests
exec(compile(ast.fix_missing_locations(tree),str(prior),'exec'),globals())
