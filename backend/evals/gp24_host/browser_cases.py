"""Actual App login/navigation/card/HTTP evidence. One session, fail fast."""
from pathlib import Path
import datetime as dt, json, os, threading, time, traceback
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from contracts import CASES, control_filename

ROOT=Path(__file__).resolve().parent
C=json.loads((ROOT/'CONTRACT.json').read_text('utf8')); BASE=C['origin']
rows=[];calls=[];errors=[];blocked=[];current='BOOT';sequence=0;last={};page=None;boot_resources=[]

def select_cases(case_ids,available):
    if not isinstance(case_ids,list) or not case_ids or len(set(case_ids))!=len(case_ids):
        raise RuntimeError('INVALID_CASE_SELECTION')
    selected=[(case,name) for case,name in available if case in case_ids]
    if [case for case,_ in selected]!=case_ids:raise RuntimeError('UNKNOWN_OR_REORDERED_CASE_SELECTION')
    return selected

def safe_error_code(error):
    message=str(error)
    if message in ('SERVER_CONTROL_FAILED','CONTROL_ACK_BINDING_MISMATCH'):return message
    if 'Clicking the checkbox did not change its state' in message:return 'CHECKED_STATE_DID_NOT_CHANGE'
    if 'Not a checkbox or radio button' in message:return 'CHECKED_CONTROL_UNSUPPORTED'
    return 'UNCLASSIFIED_ERROR_MESSAGE_NOT_SAVED'

def save(name, value):
    (ROOT/'results'/name).write_text(json.dumps(value,ensure_ascii=True,indent=2)+'\n','ascii')

def scrub(value):
    if isinstance(value,dict): return {k:scrub(v) for k,v in value.items() if k.lower() not in
        ('authorization','cookie','set-cookie','password','apikey','access_token','refresh_token')}
    if isinstance(value,list): return [scrub(v) for v in value]
    return value

def control(case,operation='seed',**fields):
    global sequence
    sequence+=1
    value=dict(run_id=C['run_id'],sequence=sequence,case_id=case,operation=operation,**fields)
    path=ROOT/control_filename('CONTROL',sequence)
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value),'ascii');temp.replace(path)
    until=time.monotonic()+10
    while time.monotonic()<until:
        if (ROOT/'results/CONTROL_FAILURE.json').exists(): raise RuntimeError('SERVER_CONTROL_FAILED')
        path=ROOT/'results'/control_filename('CONTROL_ACK',sequence)
        if path.exists():
            ack=json.loads(path.read_text('ascii'))
            if ack['sequence']==sequence:
                if ack['run_id']!=C['run_id'] or ack['case_id']!=case:raise RuntimeError('CONTROL_ACK_BINDING_MISMATCH')
                return ack
        time.sleep(.05)
    raise TimeoutError('CONTROL_ACK_TIMEOUT')

def seed(case,existing=False):return control(case,existing=existing)
def snapshot():return json.loads((ROOT/'results'/control_filename('CONTROL_ACK',sequence)).read_text('ascii'))['snapshot']
def latest_http():
    paths=sorted((ROOT/'results').glob('http-*.json'))
    return json.loads(paths[-1].read_text('ascii')) if paths else None
def observe(response):
    u=urlsplit(response.url)
    if u.hostname!='127.0.0.1' or u.port!=C['port']: return
    if u.path in ('/web/','/static/js/bundle.js'):
        boot_resources.append(dict(path=u.path,status=response.status))
        save('BOOT_RESOURCES.json',dict(run_id=C['run_id'],resources=boot_resources))
    if not u.path.startswith('/agent/goal-progress'):return
    entry=dict(case_id=current,method=response.request.method,path=u.path,status=response.status)
    if response.request.post_data: entry['request']=scrub(json.loads(response.request.post_data))
    try:entry['response']=scrub(response.json())
    except Exception:entry['response_unavailable']=True
    calls.append(entry);last[u.path]=entry
    save('browser-http.json',dict(run_id=C['run_id'],events=calls,credentials_logged=False))

def login(email):
    page.get_by_label('이메일',exact=True).fill(email)
    page.get_by_label('비밀번호',exact=True).fill('synthetic-gp24-only')
    page.get_by_role('button',name='로그인',exact=True).click()
    expect(page.get_by_text('로그아웃',exact=True)).to_be_visible(timeout=15000)
    page.get_by_text('꿈의 조각',exact=True).click()
    expect(page.get_by_text('목표 수행 기록',exact=True)).to_be_visible()

def choose(label,text):
    page.get_by_role('button',name=__import__('re').compile('^'+__import__('re').escape(label)+':')).click()
    page.get_by_role('radio').filter(has_text=text).click()

def setup_ui(case,existing=False):
    ack=seed(case,existing)
    page.reload(wait_until='networkidle')
    page.get_by_text('꿈의 조각',exact=True).click()
    page.get_by_role('button',name='대상 불러오기',exact=True).click()
    choose('목표',case+' synthetic learning goal')
    expect(page.get_by_role('button',name='반영 내용 검토',exact=True)).to_be_disabled()
    choose('일상 기록',case+' synthetic performed reading')
    return ack

def review(amount='20.001',complete=False):
    page.get_by_label('반영 후 수행량',exact=True).fill(amount)
    page.get_by_label('수행 날짜 (YYYY-MM-DD)',exact=True).fill('2026-11-01')
    page.get_by_role('checkbox',name='직접 수행했다고 보고합니다',exact=True).check()
    if complete:choose('함께 반영할 자기 보고 상태','완료했다고 보고함')
    with page.expect_response(lambda r:urlsplit(r.url).path=='/agent/goal-progress/preview') as found:
        page.get_by_role('button',name='반영 내용 검토',exact=True).click()
    assert found.value.status==200
    value=found.value.json();expect(page.get_by_role('button',name='확인하고 반영',exact=True)).to_be_visible()
    return value

def confirm():
    with page.expect_response(lambda r:urlsplit(r.url).path.endswith('/confirm-execute')) as found:
        page.get_by_role('button',name='확인하고 반영',exact=True).click()
    assert found.value.status==200
    return found.value.json()

def retry():
    with page.expect_response(lambda r:urlsplit(r.url).path.endswith('/retry')) as found:
        page.get_by_role('button',name='명시적 재시도',exact=True).click()
    assert found.value.status==200
    return found.value.json()

def assert_amount(value,amount):
    assert value['current']['reported_total']==amount
    assert latest_http()['snapshot']['projection']['reported_total']==amount
    expect(page.get_by_text('현재 수행량: '+amount,exact=True)).to_be_visible()

def main():
    global page,current
    selected=select_cases(C['case_ids'],CASES); selected_ids={case for case,_ in selected}
    os.environ.pop('DEBUG',None)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=C['browser_path'],headless=True,chromium_sandbox=True,timeout=15000)
        profile_names=[p.name for p in (ROOT/'tmp').iterdir() if p.is_dir() and p.name.startswith('playwright')]
        save('PROFILE_OWNERSHIP.json',dict(run_id=C['run_id'],temporary_root=str(ROOT/'tmp'),new_owned_names=profile_names,contents_collected=False))
        context=browser.new_context(viewport={'width':1365,'height':900},service_workers='block')
        def route(r):
            u=urlsplit(r.request.url)
            if u.scheme=='https' and u.hostname=='noie-b6-auth.invalid' and u.path in ('/auth/v1/token','/auth/v1/user'):
                forwarded={k:v for k,v in r.request.headers.items() if k.lower() in ('authorization','content-type','apikey')}
                response=context.request.fetch(BASE+u.path+('?' +u.query if u.query else ''),method=r.request.method,
                    data=r.request.post_data,headers=forwarded,max_redirects=0)
                r.fulfill(status=response.status,body=response.body(),headers={'content-type':'application/json',
                    'access-control-allow-origin':BASE,'access-control-allow-headers':'authorization,apikey,content-type',
                    'access-control-allow-methods':'GET,POST,OPTIONS'})
            elif u.scheme=='http' and u.hostname=='127.0.0.1' and u.port==C['port']:r.continue_()
            else:blocked.append(dict(case_id=current,host=u.hostname));r.abort()
        context.route('**/*',route);page=context.new_page();page.set_default_timeout(10000)
        page.on('response',observe);page.on('pageerror',lambda error:errors.append(dict(case_id=current,type=type(error).__name__)))
        try:
            save('BOOT_STATE.json',dict(run_id=C['run_id'],stage='APP_NAVIGATION_BEGIN'))
            page.goto(BASE+'/web/',wait_until='networkidle')
            if not any(r['path']=='/static/js/bundle.js' and r['status']==200 for r in boot_resources):
                raise RuntimeError('APP_ENTRY_RESOURCE_NOT_READY')
            save('BOOT_STATE.json',dict(run_id=C['run_id'],stage='ENTRY_RESOURCES_READY'))
            login('owner@example.invalid')
            save('BOOT_STATE.json',dict(run_id=C['run_id'],stage='APP_LOGIN_READY'))
            # API probes use fresh synthetic credentials only in memory; never save auth responses/headers.
            token_response=context.request.post(BASE+'/auth/v1/token',data={'email':'owner@example.invalid','password':'synthetic-gp24-only'})
            assert token_response.status==200
            headers={'Authorization':'Bearer '+token_response.json()['access_token']}
            def api(method,path,data=None,auth=headers):
                response=context.request.fetch(BASE+path,method=method,data=data,headers=auth,max_redirects=0)
                return response.status,response.json()
            def http_owner():
                ack=seed('H01');before=ack['snapshot']['goal_domain_fingerprint']
                assert api('GET','/agent/goal-progress/targets',auth={})[0]==401
                assert api('GET','/agent/goal-progress/targets')[0]==200
                got=latest_http();assert got['DML']==0 and got['snapshot']['goal_domain_fingerprint']==before
                other=context.request.post(BASE+'/auth/v1/token',data={'email':'foreign@example.invalid','password':'synthetic-gp24-only'}).json()
                foreign={'Authorization':'Bearer '+other['access_token']}
                assert api('GET','/agent/goal-progress/goals/'+ack['goal_id'],auth=foreign)[0]==404
                draft=dict(request_id=__import__('uuid').uuid4().hex,goal_id=ack['goal_id'],daily_id=ack['daily_id'],effects=[],user_id=ack['goal_id'],approved=True)
                assert api('POST','/agent/goal-progress/preview',draft)[0]==422
                return dict(read_DML=0,unauthenticated=401,foreign=404,body_authority=422)
            def http_binding():
                ack=seed('H02')
                draft=dict(request_id=str(__import__('uuid').uuid4()),goal_id=ack['goal_id'],daily_id=ack['daily_id'],
                    effects=[dict(kind='apply',daily_life_event_id=ack['daily_id'],performed_on='2026-11-01',quantity_after='1.001',unit='page',user_reported_performed=True)])
                status,p=api('POST','/agent/goal-progress/preview',draft);assert status==200
                status,ready=api('POST','/agent/goal-progress/cards',p['review']);assert status==200
                wrong=dict(card_digest=p['review']['card_digest'],confirmation_digest='0'*64)
                assert api('POST','/agent/goal-progress/cards/'+draft['request_id']+'/confirm-execute',wrong)[0]==409
                for step in ready['steps']:
                    expected=401 if step['tool']=='update_dream_progress' else 409
                    # Actual product tool name comes from the approval, not an assumed status label.
                    status,_=api('POST','/agent/actions/'+step['action_id']+'/execute',{'user_id':p['review']['owner']})
                    assert status==expected
                assert latest_http()['snapshot']['projection']['reported_total']=='0.000'
                return dict(mixed_confirmation=409,internal_actions_denied=True)
            def normal(case,existing=False,amount='20.001',complete=False):
                ack=setup_ui(case,existing);p=review(amount,complete);before=latest_http()['snapshot']['records_fingerprint'];done=confirm();assert_amount(done,amount)
                state=latest_http()['snapshot'];assert state['records_fingerprint']==before
                link=next(x for x in state['links'] if x['id']==done['link_id'])
                events=[e for e in state['events'] if e['goal']==ack['goal_id'] and e['kind']=='apply']
                assert len(events)==1 and events[0]['link']==link['id']
                if not existing:
                    assert len({x['confirmation_id'] for x in done['confirmations']})==2
                    producer=next(a for a in state['actions'] if a['id']==link['creator'])
                    assert producer['public_id']==p['review']['link_action_id'] and producer['tool']=='link_goal_daily'
                consumer=next(a for a in state['actions'] if a['id']==events[0]['action_id'])
                assert consumer['tool']=='update_dream_progress' and consumer['arguments']['goal_id']==ack['goal_id']
                assert consumer['arguments']['effects'][0]['quantity_after']==amount
                return p,done
            def minimum():
                p,d=normal('W01',amount='0.001',complete=True)
                assert d['current']['reported_state']=='completed' and d['current']['quantity_progress']['percent']!='100.0'
                assert p['review']['progress']['arguments']['effects'][0]['quantity_after']=='0.001'
                return dict(amount='0.001',two_distinct_approvals=True,reported_completion_below_100=True)
            def maximum():
                _,d=normal('W02',True,'999999999999999.999')
                assert d['current']['reported_state']=='unreported' and d['current']['quantity_progress']['percent']=='100.0'
                return dict(exact_quantity='999999999999999.999',not_auto_completed=True)
            def cancel_duplicate():
                setup_ui('W03');p=review();before=latest_http()['snapshot']['goal_domain_fingerprint']
                page.get_by_role('button',name='남은 실행 취소',exact=True).click()
                assert not any(e['case_id']=='W03' and e['path'].endswith('/cards') for e in calls)
                assert api('GET','/agent/goal-progress/targets')[0]==200
                assert latest_http()['snapshot']['goal_domain_fingerprint']==before and latest_http()['DML']==0
                p=review();button=page.get_by_role('button',name='확인하고 반영',exact=True)
                button.evaluate('(el)=>{el.click();el.click();}')
                expect(page.get_by_text('현재 수행량: 20.001',exact=True)).to_be_visible()
                done=last['/agent/goal-progress/cards/'+p['review']['request_id']+'/confirm-execute']['response']
                assert_amount(done,'20.001')
                repeated=api('POST','/agent/goal-progress/cards/'+p['review']['request_id']+'/retry',{'card_digest':p['review']['card_digest']})
                assert repeated[0]==200 and repeated[1]['current']['reported_total']=='20.001'
                assert sum(e['case_id']=='W03' and e['path'].endswith('/confirm-execute') for e in calls)==1
                return dict(double_click_actual_posts=1,replay_total='20.001',preview_cancel_no_registration=True)
            def stale():
                setup_ui('W04');p=review();control('W04','source_change')
                with page.expect_response(lambda r:urlsplit(r.url).path=='/agent/goal-progress/cards') as found:
                    page.get_by_role('button',name='확인하고 반영',exact=True).click()
                assert found.value.status==409
                expect(page.get_by_text(__import__('re').compile('새로 검토해 주세요'))).to_be_visible()
                assert not any(e['case_id']=='W04' and e['path'].endswith('/confirm-execute') for e in calls)
                assert latest_http()['snapshot']['projection']['reported_total']=='0.000'
                return dict(stale_rejected=409,no_execution=True)
            def failure(case,fault,state,amount):
                setup_ui(case);review();control(case,'fault',fault=fault);done=confirm()
                assert done['state']==state;assert_amount(done,amount)
                prior=len([e for e in calls if e['case_id']==case and e['method']=='POST'])
                page.wait_for_timeout(200)
                assert len([e for e in calls if e['case_id']==case and e['method']=='POST'])==prior
                after=retry();assert_amount(after,'20.001')
                if done['link_id']:assert after['link_id']==done['link_id']
                assert len([r for r in latest_http()['snapshot']['links'] if r['goal']==after['review']['goal_id'] and r['status']=='active'])==1
                assert len([e for e in latest_http()['snapshot']['events'] if e['goal']==after['review']['goal_id'] and e['kind']=='apply'])==1
                return dict(fault=fault,observed_state=state,before_retry=amount,after_retry='20.001')
            def lost():
                setup_ui('W09');review()
                control('W09','fault',fault='response_delay')
                page.get_by_role('button',name='확인하고 반영',exact=True).click()
                expect(page.get_by_text(__import__('re').compile('저장 결과를 확인하지 못했습니다')).first).to_be_visible(timeout=20000)
                proof=json.loads((ROOT/'results/RESPONSE_DELAY_COMMITTED.json').read_text('ascii'))
                assert proof['case_id']=='W09' and proof['produced_status']==200 and proof['snapshot']['projection']['reported_total']=='20.001'
                n=sum(e['case_id']=='W09' and e['method']=='POST' for e in calls)
                with page.expect_response(lambda r:'/cards/' in urlsplit(r.url).path and r.request.method=='GET') as found:
                    page.get_by_role('button',name='결과 확인',exact=True).click()
                assert_amount(found.value.json(),'20.001')
                assert sum(e['case_id']=='W09' and e['method']=='POST' for e in calls)==n
                return dict(real_server_commit=True,delay_seconds=16,client_timeout_seconds=15,lost_response=True,readback_total='20.001',auto_resend=False)
            def downward():
                normal('W10',amount='20.000',complete=True)
                # Reload only restores authentication; the card does not replay automatically.
                before_posts=sum(e['case_id']=='W10' and e['method']=='POST' for e in calls)
                page.reload(wait_until='networkidle');page.get_by_text('꿈의 조각',exact=True).click()
                assert sum(e['case_id']=='W10' and e['method']=='POST' for e in calls)==before_posts
                page.get_by_role('button',name='대상 불러오기',exact=True).click()
                choose('목표','W10 synthetic learning goal');choose('일상 기록','W10 synthetic performed reading')
                for amount,selection,state in [('10.000','완료 보고 유지','completed'),('5.000','진행 중으로 재개','in_progress')]:
                    if state=='in_progress':
                        page.get_by_role('button',name='대상 불러오기',exact=True).click()
                        choose('목표','W10 synthetic learning goal');choose('일상 기록','W10 synthetic performed reading')
                    choose('처리','수행량 정정');choose('기존 수행 기록','2026-11-01')
                    page.get_by_label('반영 후 수행량',exact=True).fill(amount)
                    checkbox=page.get_by_role('checkbox',name='직접 수행했다고 보고합니다',exact=True)
                    if not checkbox.is_checked():checkbox.check()
                    expect(page.get_by_role('button',name='하향 정정 후 상태 (필수): 선택',exact=True)).to_be_visible()
                    choose('하향 정정 후 상태 (필수)',selection)
                    with page.expect_response(lambda r:urlsplit(r.url).path.endswith('/preview')):
                        page.get_by_role('button',name='반영 내용 검토',exact=True).click()
                    d=confirm();assert_amount(d,amount);assert d['current']['reported_state']==state
                control('W10','source_change');page.get_by_role('button',name='결과 확인',exact=True).click()
                expect(page.get_by_text('현재 수치 진행률: 평가 보류',exact=True)).to_be_visible()
                return dict(keep_then_reopen=True,current_percent_null=True)
            def privacy():
                p,d=normal('W11');control('W11','restrict')
                page.get_by_role('button',name='결과 확인',exact=True).click()
                expect(page.get_by_text('근거에 접근할 수 없어 이전 카드 내용을 가렸습니다.',exact=True)).to_be_visible()
                assert 'W11 synthetic' not in page.locator('body').inner_text()
                page.get_by_text('로그아웃',exact=True).click();login('foreign@example.invalid')
                assert 'W11 synthetic' not in page.locator('body').inner_text()
                page.get_by_text('로그아웃',exact=True).click();login('owner@example.invalid')
                return dict(redacted_without_fallback=True,account_switch_cleared=True)
            def layout():
                setup_ui('W12',True);review('123456789012345.678')
                assert latest_http()['snapshot']['projection']['reported_total']=='0.000'
                assert not any(e['case_id']=='W12' and e['path'].endswith('/cards') for e in calls)
                for width,height in [(1365,900),(390,844)]:
                    page.set_viewport_size({'width':width,'height':height})
                    button=page.get_by_role('button',name='확인하고 반영',exact=True);button.scroll_into_view_if_needed()
                    box=button.bounding_box();assert box and box['x']>=-1 and box['x']+box['width']<=width+1 and box['height']>=40
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
                    page.screenshot(path=str(ROOT/'screenshots'/('W12-'+str(width)+'.png')),full_page=True)
                return dict(viewports=[1365,390],horizontal_overflow=False,unapproved_effects=False)

            functions=[http_owner,http_binding,minimum,maximum,cancel_duplicate,stale,
                lambda:failure('W05','link_domain','LINK_FAILED_PROGRESS_NOT_RUN','0.000'),
                lambda:failure('W06','progress_domain','LINKED_NOT_APPLIED','0.000'),
                lambda:failure('W07','link_finalize','LINK_COMMITTED_FINALIZE_FAILED','0.000'),
                lambda:failure('W08','progress_finalize','APPLIED_FINALIZE_PENDING','20.001'),lost,downward,privacy,layout]
            for (case,name),fn in zip(CASES,functions):
                if case not in selected_ids:continue
                current=case;save('case-start-'+case+'.json',dict(run_id=C['run_id'],case_id=case,contract=name,utc=dt.datetime.now(dt.timezone.utc).isoformat()))
                def expired(cid=case):
                    save('CASE_TIMEOUT.json',dict(case_id=cid,timeout_seconds=75 if cid=='W10' else 45));os._exit(124)
                timer=threading.Timer(75 if case=='W10' else 45,expired);timer.daemon=True;timer.start()
                try:
                    evidence=fn();assert not errors and not blocked
                    page.screenshot(path=str(ROOT/'screenshots'/(case+'.png')),full_page=True)
                    rows.append(dict(case_id=case,contract=name,status='PASS',evidence=evidence,snapshot=latest_http()['snapshot'],screenshot=case+'.png'))
                except Exception as error:
                    try:page.screenshot(path=str(ROOT/'screenshots'/(case+'-failure.png')),full_page=True)
                    except Exception:pass
                    rows.append(dict(case_id=case,contract=name,status='FAIL' if isinstance(error,AssertionError) else 'ERROR',error_type=type(error).__name__,
                        error_code=safe_error_code(error),
                        frames=[dict(file=Path(f.filename).name,function=f.name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)]))
                    break
                finally:timer.cancel();save('CASES.json',dict(run_id=C['run_id'],cases=rows))
        finally:
            context.close();browser.close()
            save('BROWSER_CLEANUP.json',dict(run_id=C['run_id'],context_closed=True,browser_closed=True,
                owned_profile_names=profile_names,credentials_or_storage_state_exported=False))
    for case,name in selected:
        if not any(r['case_id']==case for r in rows):rows.append(dict(case_id=case,contract=name,status='NOT_RUN'))
    counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','ERROR','NOT_RUN')}
    save('BROWSER_RESULT.json',dict(run_id=C['run_id'],cases=rows,counts=counts,actual_browser_execution=True,
        errors=errors,blocked_external=blocked,automatic_retries=0))
    return 0 if counts['PASS']==len(selected) else 1

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as error:
        save('BROWSER_FAILURE.json',dict(run_id=C['run_id'],case_id=current,error_type=type(error).__name__,
            frames=[dict(file=Path(f.filename).name,function=f.name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)]))
        raise SystemExit(1)
