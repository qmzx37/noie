"""Actual Chrome transport transitions; frozen auth and real RAM/ASGI behind localhost only."""
import ast,hashlib,json,mimetypes,os,queue,socket,subprocess,sys,threading,traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,unquote
ROOT=Path(__file__).parent
PRIOR=Path(r'C:\Users\qmzx3\AppData\Local\Temp\noie-d-common-costs-20261130-1\web-tools')
sys.path.insert(0,str(PRIOR/'runtime'))
from playwright.sync_api import sync_playwright,expect
MODE=sys.argv[1] if len(sys.argv)>1 else 'current'
OUT=ROOT/('chrome-'+MODE+(('-'+sys.argv[2]) if len(sys.argv)>2 else ''));OUT.mkdir(exist_ok=False)
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),'utf8')
def case(name):
 out=OUT/name;out.mkdir();requests=[];errors=[];worker=None;browser=None;server=None;log=(out/'backend.log').open('w',encoding='utf8');result={}
 env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
 env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
 try:
  worker=subprocess.Popen([sys.executable,'-I','-B',str(ROOT/'web_backend.py'),str(out/'backend')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True,encoding='utf8',env=env)
  replies=queue.Queue();lock=threading.Lock()
  def drain():
   for line in worker.stdout:replies.put(line)
  threading.Thread(target=drain,daemon=True).start()
  def receive():
   value=json.loads(replies.get(timeout=90))
   if value.get('error'):raise RuntimeError(value['traceback'])
   return value
  def rpc(command):
   with lock:worker.stdin.write(json.dumps(command)+'\n');worker.stdin.flush();return receive()
  setup=receive();assert setup['ready'];save(out/'SETUP.json',setup)
  provider='22222222-2222-4222-8222-222222222222'
  ns='noie_u_'+hashlib.sha256(f"noie.account-local.v2:{provider}:{setup['owner']}".encode()).hexdigest()
  faults={'loss':False,'service':False}
  assets=ROOT/((sys.argv[2]+'/web-build') if len(sys.argv)>2 and sys.argv[2].startswith('final') else 'web-build') if MODE=='current' else PRIOR/'web-build-final'
  class Host(BaseHTTPRequestHandler):
   def request(self):
    path=urlsplit(self.path).path
    if path.startswith('/web/'):
     target=(assets/(unquote(path[5:]) or 'index.html')).resolve()
     if not target.is_relative_to(assets.resolve()) or not target.is_file():self.send_error(404);return
     raw=target.read_bytes();status=200;kind=mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
    else:
     body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0)))) if self.command=='POST' else None
     item=dict(path=self.path,method=self.command,body=body);requests.append(item)
     try:
      if path=='/auth/v1/user':status,data=200,dict(id=provider,is_anonymous=False)
      elif path=='/account':status,data=200,dict(user_id=setup['owner'])
      elif path=='/generate-title':status,data=200,dict(title='연결 전환 검증')
      elif path=='/extract-daily-trace':status,data=200,dict(has_trace=False)
      elif path=='/chat' and faults['service']:status,data=503,dict(detail='SYNTHETIC_SERVICE_OUTAGE')
      else:
       answer=rpc(dict(op='request',method=self.command,path=self.path,body=body));status,data=answer['status'],answer['body'];item.update(SQL=answer['SQL'],DML=answer['DML'])
      item.update(status=status,response=data)
      if path=='/chat' and faults['loss']:
       faults['loss']=False;item['wire']='closed_after_ASGI_commit';self.close_connection=True
       self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
     except Exception:item['error']=traceback.format_exc();status,data=500,dict(detail='BROKER_FAILURE')
     raw=json.dumps(data,ensure_ascii=False).encode();kind='application/json'
    try:
     self.send_response(status);self.send_header('Content-Type',kind+'; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(raw)
    except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
   do_GET=request;do_POST=request
   def log_message(self,*_):pass
  server=ThreadingHTTPServer(('127.0.0.1',0),Host);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  base=f'http://127.0.0.1:{server.server_port}'
  with sync_playwright() as pw:
   browser=pw.chromium.launch_persistent_context(str(out/'profile'),executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,viewport=dict(width=1365,height=1000),timezone_id='Asia/Seoul',service_workers='block',args=['--disable-background-networking'])
   browser.set_default_timeout(20000)
   def route(r):
    if urlsplit(r.request.url).netloc==urlsplit(base).netloc:r.continue_()
    else:errors.append('BLOCKED_EXTERNAL:'+r.request.url);r.abort()
   browser.route('**/*',route)
   browser.add_init_script(script='''(() => { const native = window.fetch.bind(window);window.fetch=(url,init)=>{
     const target=new URL(typeof url==='string'?url:url.url);if(['noie-restore-api.invalid','noie-restore-auth.invalid'].includes(target.hostname))
       return native(BASE+target.pathname+target.search,init);return native(url,init);}; })();'''.replace('BASE',json.dumps(base)))
   fixture=dict(id='H12-'+name,namespace=ns,needle='',session=dict(id='h12',title='연결 전환 검증',backendConversationId=setup['conversation'],messages=[],createdAt='2026-11-30T00:00:00Z',updatedAt='2026-11-30T00:00:00Z'),control=dict(id='control',title='Control',messages=[]))
   browser.add_init_script(script=(PRIOR/'observe.js').read_text('utf8')+'('+json.dumps(fixture,ensure_ascii=False)+');')
   page=browser.pages[0];page.on('pageerror',lambda error:errors.append(str(error)))
   page.goto(base+'/web/',wait_until='networkidle');expect(page.get_by_text('로그아웃',exact=True)).to_be_visible()
   def audit():return rpc(dict(op='audit'))
   def sessions():return page.evaluate('(ns)=>localStorage.getItem(ns+"_noie_chat_sessions_v1")',ns)
   def messages():return next(s for s in json.loads(sessions()) if s['id']=='h12')['messages']
   def snap(tag):
    page.screenshot(path=str(out/(tag+'.png')),full_page=True)
    save(out/(tag+'.json'),dict(DOM=page.locator('body').inner_text(),sessions=sessions(),audit=audit(),observer=page.evaluate('window.__NOIE_RESTORE_OBSERVER')))
   def submit(text):
    count=len(messages());page.get_by_placeholder('오늘의 감정을 입력해 주세요').fill(text);page.get_by_text('전송',exact=True).click()
    page.wait_for_function('p=>{const m=JSON.parse(localStorage.getItem(p.ns+"_noie_chat_sessions_v1")||"[]").find(s=>s.id==="h12")?.messages||[];return m.length>p.count&&!m.at(-1).isLoading}',arg=dict(ns=ns,count=count),timeout=75000)
    return messages()[-1]
   query='독서할 장소를 추천해줘.'
   before=audit();result.update(id=name,mode=MODE,chrome=browser.browser.version,scope='Expo Web actual Chrome transport; localhost synthetic auth + RAM/ASGI controlled model, not real model/native')
   if name=='HW01-offline-before':
    browser.set_offline(True);assert page.evaluate('navigator.onLine') is False
    reply=submit(query);snap('offline-error');stored=sessions();source=messages()[0]
    assert audit()==before and not any(r['path']=='/chat' for r in requests)
    browser.set_offline(False);page.wait_for_timeout(600);assert audit()==before
    page.reload(wait_until='networkidle');page.wait_for_timeout(600);snap('returned-restored')
    assert sessions()==stored and messages()[0]==source
    if MODE=='current':
     assert reply.get('pendingChat',{}).get('requestId') and '네트워크 연결이 없어요' in reply['text']
     assert '서버 처리 결과가 확인되지' in page.locator('body').inner_text()
     lookup=submit('이전 요청 결과를 확인해줘');assert '보류' in lookup['text']
     assert not any(r['path']=='/chat' for r in requests)
     done=submit(query);assert 'Atlas 별관' in done['text']
     assert audit()['recommendations']==before['recommendations']+1
     result['status']='PASS'
    else:result.update(status='FAIL',observed='No durable request ID; generic backend error is replaced by unreferenced policy on reload',original_assertion='Retain exact request identity and explicit uncertain result after reload')
   elif name=='HW02-committed-loss':
    faults['loss']=True;reply=submit(query);after=audit();snap('lost-response')
    assert after['recommendations']==before['recommendations']+1 and after['assistants']==before['assistants']+1
    stored=sessions();chat=next(r for r in requests if r['path']=='/chat');assert chat['status']==200
    browser.set_offline(True);page.wait_for_timeout(100);browser.set_offline(False);page.wait_for_timeout(600)
    assert audit()==after and len([r for r in requests if r['path']=='/chat'])==1
    page.reload(wait_until='networkidle');page.wait_for_timeout(500);assert sessions()==stored
    if MODE=='current':
     assert reply['pendingChat']['requestId']==chat['body']['request_id']
     submit('이전 요청 결과를 확인해줘')
     assert not any(m.get('pendingChat') for m in messages())
     expect(page.get_by_text(chat['response']['reply'],exact=True).last).to_be_visible()
     assert audit()==after and len([r for r in requests if r['path']=='/chat'])==1
     recoveries=[r for r in requests if '/recover' in r['path']];assert len(recoveries)==1 and recoveries[0]['response']==chat['response']
     assert messages()[0]['text']==query and messages()[0]['createdAt']==json.loads(stored)[0]['messages'][0]['createdAt']
     result.update(status='PASS',new_chat_on_reconnect=0,new_model_on_recovery=0)
    else:result.update(status='FAIL',observed='Server completed one recommendation; client discarded request ID and has no exact result lookup')
    snap('recovered-or-baseline')
   elif name=='HW03-stale-reconnect':
    done=submit(query);text=done['text'];page.reload(wait_until='networkidle');page.wait_for_timeout(500)
    expect(page.get_by_text(text,exact=True).last).to_be_visible();stored=sessions();count=len([r for r in requests if r['path']=='/chat'])
    browser.set_offline(True);page.wait_for_timeout(500);rpc(dict(op='invalidate'));after=audit();snap('offline-revoked')
    browser.set_offline(False);page.wait_for_timeout(1000);snap('reconnected-revoked')
    assert sessions()==stored and audit()==after and len([r for r in requests if r['path']=='/chat'])==count
    assert page.get_by_text(text,exact=True).count()==0
    result.update(status='PASS',restricted_reply_hidden=True,auto_chat=0,storage_unchanged=True)
   elif name=='HW04-service':
    faults['service']=True;reply=submit(query);assert page.evaluate('navigator.onLine') is True
    assert '서버가 요청을 마치지' in reply['text'] and '네트워크 연결이 없어요' not in reply['text'];assert audit()==before
    faults['service']=False;page.wait_for_timeout(500);assert len([r for r in requests if r['path']=='/chat'])==1
    snap('service-not-offline');result.update(status='PASS',scope='503 fault injection, not physical network loss')
   elif name=='HW05-pending-approval':
    listing=submit('장소 기록을 보여줘.');number=next(line.split('번:')[0] for line in listing['text'].splitlines() if line[:1].isdigit() and '번:' in line)
    submit(f'{number}번 장소 기록을 선택할게.')
    review=submit('이 장소 기억을 철회해줘.');assert '철회' in review['text']
    waiting=audit();assert any(a['status']=='pending_confirmation' for a in waiting['actions'])
    stored=sessions();chats=len([r for r in requests if r['path']=='/chat'])
    browser.set_offline(True);page.wait_for_timeout(400);browser.set_offline(False);page.wait_for_timeout(600)
    assert audit()==waiting and len([r for r in requests if r['path']=='/chat'])==chats
    page.reload(wait_until='networkidle');page.wait_for_timeout(500);assert sessions()==stored
    ambiguous=submit('응');assert '확정할 수 없어' in ambiguous['text'];assert audit()['place_revisions']==waiting['place_revisions']
    pending=submit('장소 변경 요청을 보여줘.');choice=next(line.split('번:')[0] for line in pending['text'].splitlines() if line[:1].isdigit() and '번:' in line)
    submit(f'{choice}번 장소 변경을 확인할게.')
    denied=submit('이 장소 변경을 거절할게.');assert '거절' in denied['text'] or '취소' in denied['text']
    assert audit()['place_links']==waiting['place_links'] and audit()['place_revisions']==waiting['place_revisions']
    snap('pending-not-authorized');result.update(status='PASS',auto_chat=0,reconnect_apply=0,ambiguous_apply=0)
   result['after']=audit();result['before']=before
   assert result['after']['daily']==before['daily'] and result['after']['progress']==before['progress']
   assert not errors,errors
   browser.close();browser=None
 except Exception as error:
  result.update(id=name,mode=MODE,status='FAIL',error=str(error),traceback=traceback.format_exc())
 finally:
  if browser:
   try:browser.close()
   except Exception:pass
  if worker and worker.poll() is None:
   try:worker.stdin.write('{"op":"stop"}\n');worker.stdin.flush();worker.wait(timeout=12)
   except Exception:worker.kill();worker.wait(timeout=12)
  if server:server.shutdown();server.server_close();thread.join(timeout=3)
  log.close();result.update(requests=requests,page_errors=errors,worker_stopped=worker is not None and worker.poll() is not None);save(out/'EVIDENCE.json',result)
 return result
names=['HW01-offline-before','HW02-committed-loss'] if MODE=='baseline' else ['HW01-offline-before','HW02-committed-loss','HW03-stale-reconnect','HW04-service','HW05-pending-approval']
results=[]
for name in names:
 value=case(name);results.append({k:v for k,v in value.items() if k not in ('requests','before','after')});print(name,value['status'],value.get('error',''),flush=True)
save(OUT/'SUMMARY.json',results)
raise SystemExit(int(any(x['status']!='PASS' for x in results)))
