"""Actual Expo/React DOM restoration; static localhost + frozen API responses only."""
import functools
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import socket
import sys
import threading
import time
import traceback
from urllib.parse import parse_qs, unquote, urlsplit

PACKAGE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else PACKAGE
FIXTURES = json.loads((PACKAGE/'FIXTURES.json').read_text('utf8'))['cases']
NOTICE = '이전 제안의 출처를 확인할 수 없어 표시를 보류했어요.'
ROWS, REQUESTS, STATIC, BLOCKED, ERRORS = [], [], [], [], []
STAGE = 'INITIALIZE'


def save(name, value):
    (ROOT/'results'/name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')


def lifecycle(stage, **value):
    with (ROOT/'results/lifecycle.jsonl').open('a', encoding='utf8') as f:
        f.write(json.dumps(dict(stage=stage, time=time.time(), **value))+'\n')


class Static(BaseHTTPRequestHandler):
    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if not path.startswith('/web/'):
            self.send_error(404); return
        relative = path[5:] or 'index.html'
        target = (PACKAGE/'web-build-final'/relative).resolve()
        if not target.is_relative_to((PACKAGE/'web-build-final').resolve()) or not target.is_file():
            self.send_error(404); return
        content = target.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', (mimetypes.guess_type(target.name)[0] or 'application/octet-stream')+'; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers(); self.wfile.write(content)
        STATIC.append(dict(path=path, status=200, sha256=hashlib.sha256(content).hexdigest()))

    def log_message(self, *_): pass


class RejectProxy(BaseHTTPRequestHandler):
    def reject(self):
        BLOCKED.append(dict(stage=STAGE, kind='reject_proxy', method=self.command, target=self.path))
        try: self.send_error(403)
        except (ConnectionAbortedError, BrokenPipeError): pass
    do_CONNECT = reject
    do_GET = reject
    do_POST = reject
    def log_message(self, *_): pass


def run():
    global STAGE
    from playwright.sync_api import sync_playwright, expect
    servers, threads, context = [], [], None
    cleanup = dict(browser_closed=False, servers_closed=False, ports_released=False)
    try:
        for handler in (Static, RejectProxy):
            server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start(); servers.append(server); threads.append(thread)
        base = f'http://127.0.0.1:{servers[0].server_port}'
        proxy = f'http://127.0.0.1:{servers[1].server_port}'
        save('ENVIRONMENT.json', dict(origin=base, proxy=proxy, browser_executable='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True, chromium_sandbox=True, product_commit='93bf3b15d042a03823c70a694b4c937225295df8', actual_backend=False, synthetic_auth=True, fixture_response_only=True, production_connected=False))
        with sync_playwright() as pw:
            for fixture in FIXTURES:
                STAGE = fixture['id']+'_BROWSER_LAUNCH'
                lifecycle(STAGE)
                result = dict(id=fixture['id'], purpose=fixture['purpose'], status='NOT_RUN', stages=[], classification=fixture.get('classification','not_evaluated'))
                start_requests, start_errors = len(REQUESTS), len(ERRORS)
                profile = ROOT/'profile'/fixture['id']
                try:
                    context = pw.chromium.launch_persistent_context(str(profile), executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True, chromium_sandbox=True,
                        timeout=15000, viewport=dict(width=1365,height=900), timezone_id='Asia/Seoul', service_workers='block',
                        proxy=dict(server=proxy, bypass='127.0.0.1'))
                    lifecycle(fixture['id']+'_CONTEXT_READY')
                    browser = context.browser
                    result['browser_version'] = browser.version if browser else 'persistent-context'
                    result['profile'] = str(profile)
                    context.set_default_timeout(12000)
                    context.set_default_navigation_timeout(20000)
                    def route(r):
                        request, u = r.request, urlsplit(r.request.url)
                        if u.scheme=='http' and u.netloc==urlsplit(base).netloc and u.path.startswith('/web/'):
                            r.continue_(); return
                        item = dict(case=fixture['id'],stage=STAGE,method=request.method,host=u.hostname,path=u.path,query=u.query)
                        REQUESTS.append(item)
                        headers = {'content-type':'application/json','access-control-allow-origin':base,'access-control-allow-headers':'authorization,apikey,content-type','access-control-allow-methods':'GET,POST,OPTIONS'}
                        status, body = 500, {'detail':'SYNTHETIC_UNEXPECTED_ROUTE'}
                        if request.method=='OPTIONS' and u.hostname in {'noie-restore-api.invalid','noie-restore-auth.invalid'}:
                            status, body = 204, None
                        elif u.hostname=='noie-restore-auth.invalid' and u.path=='/auth/v1/user' and request.method=='GET':
                            status, body = 200, dict(id=fixture['provider'],is_anonymous=False)
                        elif u.hostname=='noie-restore-api.invalid' and u.path=='/account' and request.method=='GET':
                            status, body = 200, dict(user_id=fixture['owner'])
                        elif u.hostname=='noie-restore-api.invalid' and u.path=='/recommendations/display' and request.method=='GET' and fixture.get('lookup'):
                            expected = fixture['lookup']['body']; query = parse_qs(u.query)
                            assert query.get('message_id')==[expected['message_id']] and query.get('conversation_id')==[expected['conversation_id']], 'SOURCE_ECHO_MISMATCH'
                            time.sleep(.3)
                            status, body = fixture['lookup']['status'], expected
                        else:
                            BLOCKED.append(item); item['blocked']=True; r.abort(); return
                        item.update(status=status, response=body, transport='Playwright.fulfill_existing_fixture_no_network')
                        r.fulfill(status=status, headers=headers, body='' if body is None else json.dumps(body,ensure_ascii=False))
                    context.route('**/*', route)
                    lifecycle(fixture['id']+'_ROUTE_READY')
                    script = (PACKAGE/'observe.js').read_text('utf8')
                    context.add_init_script(script=script+'('+json.dumps(fixture,ensure_ascii=False)+');')
                    lifecycle(fixture['id']+'_INIT_SCRIPT_READY')
                    page = context.pages[0] if context.pages else context.new_page()
                    lifecycle(fixture['id']+'_PAGE_READY')
                    page.on('pageerror', lambda error: ERRORS.append(dict(stage=STAGE,error_type=type(error).__name__,message=str(error))))
                    page.on('console', lambda msg: lifecycle('BROWSER_CONSOLE_ERROR',message=msg.text[:300]) if msg.type=='error' else None)
                    def observe_stage(name):
                        expect(page.get_by_text('로그아웃',exact=True)).to_be_visible()
                        expect(page.get_by_text('감정 분석 채팅 · '+fixture['session']['title'],exact=True)).to_be_visible()
                        if fixture['expect']=='legacy': expect(page.get_by_test_id('restored-proposal-notice')).to_have_text(NOTICE)
                        elif fixture['expect']=='restricted': expect(page.get_by_test_id('restored-proposal-notice')).to_have_text('현재 표시할 수 없는 이전 응답이에요.')
                        else: expect(page.get_by_text(fixture['session']['messages'][-1].get('reply') or fixture['session']['messages'][-1]['text'],exact=True)).to_be_visible()
                        page.wait_for_timeout(150)
                        value = page.evaluate('''namespace=>({observer:window.__NOIE_RESTORE_OBSERVER,stored:localStorage.getItem(namespace+'_noie_chat_sessions_v1'),body:document.getElementById('root').innerText})''',fixture['namespace'])
                        obs=value['observer']
                        row=dict(stage=name,observer=obs,storage_preserved=value['stored']==obs['initialSessions'],body=value['body'])
                        result['stages'].append(row)
                        assert obs['readyState']=='loading', 'OBSERVER_NOT_INSTALLED_BEFORE_APP'
                        assert obs['mutationCount']>0, 'NO_DOM_OBSERVATIONS'
                        assert row['storage_preserved'], 'ORIGINAL_CACHE_CHANGED'
                        assert not any(s['valueChanged'] for s in obs['storage']), 'CACHE_VALUE_CHANGED_TRANSIENTLY'
                        assert not obs['blockedSockets'], 'UNEXPECTED_SOCKET'
                        if fixture['expect'] in {'legacy','restricted'}:
                            assert obs['exposures']==[], 'PAST_BODY_APPEARED_IN_DOM'
                            assert fixture['needle'] not in value['body'], 'PAST_BODY_VISIBLE'
                        elif fixture.get('lookup'):
                            assert obs['responses'], 'LOOKUP_NOT_OBSERVED'
                            assert all(e['at']>=obs['responses'][0]['at'] for e in obs['exposures']), 'BODY_APPEARED_BEFORE_SERVER_CONFIRMATION'
                        else:
                            assert obs['exposures'], 'UNMARKED_DISPLAY_NOT_OBSERVED'
                        page.screenshot(path=str(ROOT/'screenshots'/(fixture['id']+'-'+name+'.png')),full_page=True)
                        save(fixture['id']+'.json',result)
                    STAGE=fixture['id']+'_INITIAL_LOAD';lifecycle(STAGE);page.goto(base+'/web/',wait_until='networkidle');observe_stage('initial')
                    STAGE=fixture['id']+'_REFRESH';page.reload(wait_until='networkidle');observe_stage('refresh')
                    STAGE=fixture['id']+'_CONTROL';page.get_by_text('UI CONTROL',exact=True).click();expect(page.get_by_text('검증용 빈 대화입니다.',exact=True)).to_be_visible()
                    STAGE=fixture['id']+'_REENTRY';page.get_by_text(fixture['session']['title'],exact=True).click();observe_stage('reentry')
                    calls=REQUESTS[start_requests:]
                    assert not any(c['method']=='POST' or c['path']=='/chat' for c in calls), 'AUTOMATIC_WRITE_REQUEST'
                    lookups=[c for c in calls if c['path']=='/recommendations/display' and c['method']=='GET']
                    assert len(lookups)==(3 if fixture.get('lookup') else 0), 'UNEXPECTED_SOURCE_LOOKUP_COUNT'
                    assert len(ERRORS)==start_errors, 'BROWSER_PAGE_ERROR'
                    result.update(status='PASS',source_gets=len(lookups),automatic_chat_calls=0,requests=calls)
                except Exception as error:
                    result.update(status='FAIL' if isinstance(error,AssertionError) else 'ERROR',error_type=type(error).__name__,message=str(error),traceback=traceback.format_exc())
                    save(fixture['id']+'-FIRST_ERROR.json',result)
                    lifecycle(fixture['id']+'_PRIMARY_ERROR',error_type=type(error).__name__,message=str(error)[:400])
                    if context:
                        try:
                            page=context.pages[0];result['failure_dom']=page.content();page.screenshot(path=str(ROOT/'screenshots'/(fixture['id']+'-failure.png')),full_page=True)
                            result['failure_observer']=page.evaluate('window.__NOIE_RESTORE_OBSERVER')
                        except Exception: pass
                finally:
                    ROWS.append(result);save(fixture['id']+'.json',result)
                    if context:
                        lifecycle(fixture['id']+'_BROWSER_CLOSE_BEGIN')
                        context.close();context=None;lifecycle(fixture['id']+'_BROWSER_CLOSED')
                if result['status']!='PASS': break
            cleanup['browser_closed']=context is None
    except Exception as error:
        lifecycle('FIRST_EXECUTION_ERROR',error_type=type(error).__name__,message=str(error))
        save('EXECUTION_ERROR.json',dict(stage=STAGE,error_type=type(error).__name__,message=str(error),traceback=traceback.format_exc()))
    finally:
        if context:
            try: context.close();cleanup['browser_closed']=True
            except Exception: pass
        ports=[s.server_port for s in servers]
        for server in servers: server.shutdown();server.server_close()
        for thread in threads: thread.join(timeout=3)
        cleanup['servers_closed']=all(not thread.is_alive() for thread in threads)
        released=[]
        for port in ports:
            with socket.socket() as probe: released.append(probe.connect_ex(('127.0.0.1',port))!=0)
        cleanup['ports_released']=bool(ports) and all(released)
        save('CLEANUP.json',cleanup)
        present={r['id'] for r in ROWS}
        for f in FIXTURES:
            if f['id'] not in present: ROWS.append(dict(id=f['id'],purpose=f['purpose'],status='NOT_RUN',reason='earlier_execution_failure_or_fail_fast'))
        save('REQUESTS.json',dict(intercepted=REQUESTS,static=STATIC,blocked=BLOCKED,page_errors=ERRORS))
        summary=dict(cases=[dict(id=r['id'],purpose=r['purpose'],status=r['status']) for r in ROWS],counts={s:sum(r['status']==s for r in ROWS) for s in ('PASS','FAIL','ERROR','NOT_RUN')},cleanup=cleanup,external_connections=0,blocking_proxy=True,existing_pass_suites_executed=False)
        save('SUMMARY.json',summary);print(json.dumps(summary,ensure_ascii=True),flush=True)
    return int(any(r['status']!='PASS' for r in ROWS) or not all(cleanup.values()))


if __name__=='__main__': raise SystemExit(run())
