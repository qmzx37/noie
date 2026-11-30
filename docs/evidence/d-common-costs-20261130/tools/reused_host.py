"""Isolated actual Expo Web, only natural chat controls for Place."""
import ast,hashlib,json,mimetypes,os,queue,re,subprocess,sys,threading,time,traceback,urllib.request,urllib.error
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,unquote
from playwright.sync_api import sync_playwright,expect
PACKAGE=Path(__file__).resolve().parent
ROOT=PACKAGE/('web-'+sys.argv[1]);ROOT.mkdir(exist_ok=False)
for name in ('logs','screenshots','profile'):(ROOT/name).mkdir()
STATIC=[];BLOCKED=[];STAGE='INIT';HTTP=[];RESULTS=[];BROWSER=[]
old=ast.parse((PACKAGE/'web_helpers_original.py').read_text('utf8'))
exec(compile(ast.Module(body=[n for n in old.body if isinstance(n,ast.ClassDef) and n.name in {'Static','RejectProxy'}],type_ignores=[]),'reused_local_hosts','exec'),globals())
def save(name,value):(ROOT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),'utf8')


def main():
    global STAGE
    servers=[];threads=[];worker=None;browser=None;page=None;pw=None;errors=[]
    log=(ROOT/'logs/backend.txt').open('w',encoding='utf8');responses=queue.Queue();lock=threading.Lock()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
    try:
        worker=subprocess.Popen([r'C:\Users\qmzx3\AppData\Local\Temp\noie-b5-action-status-ux-20261115-1\.venv\Scripts\python.exe','-I','-B',str(PACKAGE/'web_backend.py'),str(ROOT/'backend')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True,encoding='utf8',env=env)
        def read():
            for line in worker.stdout:responses.put(line)
        threading.Thread(target=read,daemon=True).start()
        def receive():
            value=json.loads(responses.get(timeout=45))
            if value.get('error'):raise RuntimeError(json.dumps(value,ensure_ascii=False))
            return value
        def rpc(command):
            with lock:worker.stdin.write(json.dumps(command,ensure_ascii=True)+'\n');worker.stdin.flush();return receive()
        setup=receive();assert setup['ready'];owner=setup['owner'];provider='22222222-2222-4222-8222-222222222222'
        namespace='noie_u_'+hashlib.sha256(f'noie.account-local.v2:{provider}:{owner}'.encode()).hexdigest()
        save('SETUP.json',setup)
        class Broker(BaseHTTPRequestHandler):
            def handle_request(self):
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0')))) if self.command=='POST' else None
                item=dict(stage=STAGE,method=self.command,path=self.path,body=body);HTTP.append(item)
                try:
                    if self.path=='/account':status,data=200,dict(user_id=owner)
                    elif self.path=='/generate-title':status,data=200,dict(title='Place 채팅 검증')
                    elif self.path=='/extract-daily-trace':status,data=200,dict(has_trace=False)
                    else:
                        result=rpc(dict(op='request',method=self.command,path=self.path,body=body))
                        status,data=result.get('browser_status',result['status']),result.get('browser_body',result['body'])
                        item.update(asgi_status=result['status'],SQL=result['SQL'],DML=result['DML'])
                except Exception:status,data=500,dict(detail='LOCAL_BROKER_ERROR');item['error']=traceback.format_exc()
                item.update(status=status,response=data)
                raw=json.dumps(data,ensure_ascii=False).encode('utf8');self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            do_GET=handle_request;do_POST=handle_request
            def log_message(self,*_):pass
        for handler in (Static,RejectProxy,Broker):
            server=ThreadingHTTPServer(('127.0.0.1',0),handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();servers.append(server);threads.append(thread)
        base,proxy,api=[f'http://127.0.0.1:{s.server_port}' for s in servers]
        save('ENVIRONMENT.json',dict(web=base,proxy=proxy,broker=api,source=r'C:\Users\qmzx3\noie-worktrees\d3-orchestrator-20261128\mobile',synthetic_auth=True,actual_model='NOT_RUN',native='NOT_RUN'))
        pw=sync_playwright().start()
        browser=pw.chromium.launch_persistent_context(str(ROOT/'profile'),executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,chromium_sandbox=True,viewport=dict(width=1365,height=1000),timezone_id='Asia/Seoul',service_workers='block',proxy=dict(server=proxy,bypass='127.0.0.1'))
        browser.set_default_timeout(15000);expect.set_options(timeout=15000)
        version=browser.browser.version
        def route(r):
            u=urlsplit(r.request.url);method=r.request.method
            if u.scheme=='http' and u.netloc==urlsplit(base).netloc and u.path.startswith('/web/'):r.continue_();return
            item=dict(stage=STAGE,method=method,url=r.request.url);BROWSER.append(item)
            headers={'content-type':'application/json','access-control-allow-origin':base,'access-control-allow-headers':'authorization,apikey,content-type','access-control-allow-methods':'GET,POST,OPTIONS'}
            allowed=u.hostname in {'noie-restore-auth.invalid','noie-restore-api.invalid','127.0.0.1'}
            if method=='OPTIONS' and allowed:r.fulfill(status=204,headers=headers,body='');return
            if u.hostname=='noie-restore-auth.invalid' and u.path=='/auth/v1/user':r.fulfill(status=200,headers=headers,body=json.dumps(dict(id=provider,is_anonymous=False)));return
            if allowed and u.hostname!='noie-restore-auth.invalid' and (u.path in {'/account','/chat','/generate-title','/extract-daily-trace','/recommendations/display'} or u.path.startswith('/place-events/') or u.path.startswith('/agent/actions/')):
                payload=r.request.post_data.encode() if r.request.post_data is not None else None
                request=urllib.request.Request(api+u.path+('?'+u.query if u.query else ''),data=payload,method=method,headers={'Content-Type':'application/json'})
                try:
                    with urllib.request.urlopen(request,timeout=50) as response:data=response.read();status=response.status
                except urllib.error.HTTPError as error:data=error.read();status=error.code
                item['status']=status;r.fulfill(status=status,headers=headers,body=data);return
            BLOCKED.append(item);r.abort()
        browser.route('**/*',route)
        fixture=dict(id='PCHAT',namespace=namespace,needle='',session=dict(id='place-web',title='Place 채팅 검증',messages=[],createdAt='2026-11-27T00:00:00Z',updatedAt='2026-11-27T00:00:00Z'),control=dict(id='control',title='Control',messages=[]))
        browser.add_init_script(script=(PACKAGE/'observe.js').read_text('utf8')+'('+json.dumps(fixture,ensure_ascii=False)+');')
        page=browser.pages[0];page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(base+'/web/',wait_until='networkidle');expect(page.get_by_text('로그아웃',exact=True)).to_be_visible()
        def audit():return rpc(dict(op='audit'))
        def sessions():return page.evaluate('(ns)=>localStorage.getItem(ns+"_noie_chat_sessions_v1")',namespace)
        def snap(name):
            page.screenshot(path=str(ROOT/'screenshots'/f'{name}.png'),full_page=True)
            save(name+'.json',dict(body=page.locator('body').inner_text(),audit=audit(),sessions=sessions()))
        def no_cards():
            assert page.get_by_test_id('place-memory-card').count()==0
            assert page.get_by_test_id('place-review').count()==0
            assert page.get_by_role('button',name='장소 변경 승인',exact=True).count()==0
            assert not any(x['path'].startswith('/agent/actions/') or x['path'].startswith('/place-events/') for x in HTTP if x.get('method')=='POST')
        def send(text,loss=False):
            page.get_by_placeholder('오늘의 감정을 입력해 주세요').fill(text)
            with page.expect_response(lambda response:urlsplit(response.url).path=='/chat' and response.request.method=='POST') as received:page.get_by_text('전송',exact=True).click()
            response=received.value;value=response.json()
            if loss:
                assert response.status==503;page.wait_for_timeout(500);return value
            assert response.status==200,value
            if value.get('user_message_id'):
                page.wait_for_function("p=>{const s=JSON.parse(localStorage.getItem(p.ns+'_noie_chat_sessions_v1')||'[]').find(x=>x.id==='place-web');const m=s?.messages.at(-1);return m?.role==='assistant'&&!m.isLoading&&m.dailyBackendSource?.messageId===p.id;}",arg=dict(ns=namespace,id=value['user_message_id']))
            expect(page.get_by_text(value['reply'],exact=True).last).to_be_visible();no_cards();return value
        def select_record(statement):
            listing=send('장소 기록을 보여줘.')
            lines=[x for x in listing['reply'].splitlines() if '번:' in x and statement in x]
            assert len(lines)==1,(statement,listing)
            number=int(lines[0].split('번:')[0]);send(f'{number}번 장소 기록을 선택할게.')
        def link_to(label):
            result=send('장소 후보를 "Atlas"로 찾아줘.')
            lines=[x for x in result['reply'].splitlines() if re.match(r'^\d+번: '+re.escape(label)+' /',x)]
            assert len(lines)==1,result
            number=int(lines[0].split('번:')[0]);return send(f'{number}번 장소로 연결해줘.')

        if len(sys.argv)>2 and sys.argv[2]=='goal':
            STAGE='GOALWEB01'
            q='지금 공부를 짧게 시작할지 쉴지 추천해줘. 저장한 목표와 피로, 다가오는 일정을 고려해줘.'
            before=audit();value=send(q)
            for word in ('5분 공부해볼까요?','이전에 직접 보고한 공부 목표','신체 부담','시간 범위'):assert word in value['reply']
            assert audit()['recommendations']==before['recommendations']+1 and audit()['daily']==audit()['progress']==0
            stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap('GOALWEB01-response')
            page.reload(wait_until='networkidle');page.wait_for_timeout(700)
            expect(page.get_by_text(value['reply'],exact=True)).to_be_visible()
            assert sessions()==stored and len([x for x in HTTP if x['path']=='/chat'])==chats
            snap('GOALWEB01-restored');RESULTS.append(dict(id=STAGE,status='PASS',reply=value['reply'],auto_chat=0,storage_preserved=True))
            STAGE='GOALWEB02'
            rpc(dict(op='withdraw_goal'));before=audit()
            page.reload(wait_until='networkidle');page.wait_for_timeout(700)
            assert page.get_by_text(value['reply'],exact=True).count()==0
            assert sessions()==stored and audit()['fingerprint']==before['fingerprint']
            assert len([x for x in HTTP if x['path']=='/chat'])==chats
            snap('GOALWEB02-old-hidden');RESULTS.append(dict(id=STAGE,status='PASS',auto_chat=0,storage_preserved=True,
                scope='Source Message invalidation fault injection from test controller, not a new Goal withdrawal API'))
            STAGE='RELWEB01'
            rpc(dict(op='seed_relationship'));before=audit()
            value=send('지금 피곤해. 그 친구에게 연락할지 내 대화 선호도 고려해서 추천해줘.')
            assert '초안' in value['reply'] and '기다리고 있어' not in value['reply']
            assert audit()['recommendations']==before['recommendations']+1
            assert audit()['daily']==audit()['progress']==0
            stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap('RELWEB01-response')
            page.reload(wait_until='networkidle');page.wait_for_timeout(700)
            expect(page.get_by_text(value['reply'],exact=True)).to_be_visible()
            assert sessions()==stored and len([x for x in HTTP if x['path']=='/chat'])==chats
            snap('RELWEB01-restored');RESULTS.append(dict(id=STAGE,status='PASS',reply=value['reply'],auto_chat=0,storage_preserved=True,
                scope='Source-only semantic choices, State-based existing option order; Memory causal contribution NOT_PROVEN'))
            assert not errors and not any(x.get('kind')!='reject_proxy' for x in BLOCKED)
            save('BROWSER.json',dict(version=version,headless=True,page_errors=errors,results=RESULTS,actual_model='NOT_RUN',native='NOT_RUN'))
            browser.close();browser=None;rpc(dict(op='stop'));worker.wait(timeout=15)
            return 0
        STAGE='JOINTWEB01'
        q='공부가 내 목표야. 지금은 공부를 짧게 시작하고 싶어. 피로와 다가오는 일정을 고려해 공부할지 쉴지 추천해줘.'
        before=audit();answer=send(q);now=audit()
        assert '5분 공부해볼까요?' in answer['reply'] and '60분 공부' not in answer['reply']
        for word in ('시간 범위','공부 목표','신체 부담'):assert word in answer['reply']
        assert now['recommendations']==before['recommendations']+1 and now['daily']==now['progress']==0
        stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat']);snap('JOINTWEB01-response')
        page.reload(wait_until='networkidle');page.wait_for_timeout(700)
        expect(page.get_by_text(answer['reply'],exact=True)).to_be_visible()
        assert sessions()==stored and audit()['fingerprint']==now['fingerprint']
        assert len([x for x in HTTP if x['path']=='/chat'])==chats
        snap('JOINTWEB01-restored');RESULTS.append(dict(id=STAGE,status='PASS',reply=answer['reply'],auto_chat=0,storage_preserved=True))
        STAGE='JOINTWEB02'
        revised=rpc(dict(op='revise'));assert revised['schedule_revision']==2
        before=audit();stored=sessions();chats=len([x for x in HTTP if x['path']=='/chat'])
        page.reload(wait_until='networkidle');page.wait_for_timeout(700)
        assert page.get_by_text(answer['reply'],exact=True).count()==0
        assert sessions()==stored and audit()['fingerprint']==before['fingerprint']
        assert len([x for x in HTTP if x['path']=='/chat'])==chats
        snap('JOINTWEB02-old-hidden')
        current=send(q);assert '5분 공부해볼까요?' in current['reply'] and current['reply']!=answer['reply']
        assert audit()['recommendations']==before['recommendations']+1
        snap('JOINTWEB02-new');RESULTS.append(dict(id=STAGE,status='PASS',old_hidden=True,reply=current['reply'],auto_chat=0,schedule_revision=2,storage_preserved=True,revision_input='Actual API from controlled fixture, not mobile Schedule edit UX'))
        STAGE='JOINTWEB03'
        rpc(dict(op='case',name='critic'));value=send(q)
        assert '5분 공부해볼까요?' in value['reply'] and '에너지가 높' not in value['reply']
        snap('JOINTWEB03-reviewed');RESULTS.append(dict(id=STAGE,status='PASS',reply=value['reply'],unsupported_cause_hidden=True,meaning='Safe existing alternative retained; not a rich personalized explanation'))
        assert not errors and not any(x.get('kind')!='reject_proxy' for x in BLOCKED)
        save('BROWSER.json',dict(version=version,headless=True,page_errors=errors,results=RESULTS,actual_model='NOT_RUN',native='NOT_RUN'))
        browser.close();browser=None;rpc(dict(op='stop'));worker.wait(timeout=15)
    except Exception as error:
        RESULTS.append(dict(id=STAGE,status='FAIL',error=str(error),traceback=traceback.format_exc()))
        if page:
            try:snap('FAILURE')
            except Exception:pass
    finally:
        if browser:
            try:browser.close()
            except Exception:pass
        if pw:
            try:pw.stop()
            except Exception:pass
        if worker and worker.poll() is None:
            try:worker.stdin.write('{"op":"stop"}\n');worker.stdin.flush();worker.wait(timeout=8)
            except Exception:worker.kill();worker.wait(timeout=8)
        for s in servers:s.shutdown();s.server_close()
        for t in threads:t.join(timeout=3)
        log.close();save('EVIDENCE.json',dict(results=RESULTS,HTTP=HTTP,browser_requests=BROWSER,blocked=BLOCKED,cleanup=dict(worker_stopped=worker is not None and worker.poll() is not None,servers_stopped=all(not t.is_alive() for t in threads))))
    print(json.dumps([dict(id=x['id'],status=x['status'],error=x.get('error')) for x in RESULTS],ensure_ascii=False))
    return int(len(RESULTS)!=3 or any(x['status']!='PASS' for x in RESULTS))
if __name__=='__main__':raise SystemExit(main())
