"""Host-only synthetic app, real product router/coordinator, no public fault API."""
from pathlib import Path
import ast, asyncio, hashlib, importlib.util, json, os, sys, threading, time, traceback
from uuid import UUID, uuid4
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT/'CONTRACT.json').read_text('utf8'))
BACKEND = Path(CFG['product_root'])/'backend'
sys.dont_write_bytecode = True
os.environ.update(DATABASE_URL='', PYTHON_DOTENV_DISABLED='1', OPENAI_API_KEY='', NOIE_C_TEST_OUTPUT=str(ROOT))
sys.argv = [__file__, 'GP24_HOST_ONLY']
sys.path[:0] = [str(BACKEND), str(BACKEND/'evals/c_goal_progress'), str(BACKEND/'evals/b_reuse')]


def write(name, value):
    path = ROOT/'results'/name
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=True, indent=2)+'\n', 'ascii'); temp.replace(path)


def note(kind, **fields):
    with (ROOT/'logs/server-events.jsonl').open('a', encoding='ascii') as f:
        f.write(json.dumps({'run_id':CFG['run_id'], 'event':kind, 'utc':time.time(), **fields})+'\n'); f.flush()


def bind_ram_network(source):
    """Only the original fixture's socket denial is bound to B6's loopback policy."""
    tree = ast.parse(source)
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'protect']
    if len(functions) != 1: raise RuntimeError('FIXTURE_POLICY_NOT_UNIQUE')
    fn = functions[0]
    expected = ast.dump(ast.parse("event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo')", mode='eval').body)
    if not isinstance(fn.body[0], ast.If) or ast.dump(fn.body[0].test) != expected:
        raise RuntimeError('FIXTURE_NETWORK_ROLE_CHANGED')
    fn.body[0].body = [ast.Expr(ast.Call(ast.Name('_host_loopback', ast.Load()), [ast.Name('event', ast.Load()), ast.Name('args', ast.Load())], []))]
    return ast.fix_missing_locations(tree)


def main():
    # The preserved B6 local_only policy is loaded as source, not run as an entry point.
    old = Path(CFG['b6_run_local'])
    policy_tree = ast.parse(old.read_text('utf8'))
    policy = [n for n in policy_tree.body if isinstance(n, ast.FunctionDef) and n.name == 'local_only']
    if len(policy) != 1: raise RuntimeError('B6_POLICY_NOT_UNIQUE')
    scope = {'network': dict(allowed_loopback=0, blocked_external=0, ram_sqlite_connections=0, blocked_file_db=0)}
    exec(compile(ast.Module(body=policy, type_ignores=[]), 'preserved_b6_loopback', 'exec'), scope)
    source_path = BACKEND/'evals/b_reuse/relationship_regression.py'
    module = importlib.util.module_from_spec(importlib.util.spec_from_file_location('relationship_regression', source_path))
    def network(event, args):
        try: scope['local_only'](event, args)
        except Exception:
            module.SAFE['network_attempts'] += 1; raise
    module._host_loopback = network
    sys.modules['relationship_regression'] = module
    exec(compile(bind_ram_network(source_path.read_text('utf8')), str(source_path), 'exec'), module.__dict__)
    import card_tests as existing
    from fastapi import Request, HTTPException
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from sqlalchemy import select, event
    from models import AgentAction, GoalDailyLink, Message, DreamGoal, DailyLifeEvent, Schedule
    from models.goal_progress_event import GoalProgressEvent
    from models.goal_progress_spec import GoalProgressSpec
    from auth_context import AuthPrincipal, resolve_auth_principal
    from auth_ownership import require_core_principal
    from agent import goal_progress_service as progress, goal_progress_executor as progress_executor
    from agent import goal_daily_link_executor as link_executor, executor_service as common
    from agent.executor_registry import get_executor, register_executor
    from agent.goal_progress_card_router import router
    import uvicorn

    fixture = existing.Cases('runTest'); fixture.setUp()
    app = fixture.app; app.include_router(router)
    tokens = {uuid4().hex: fixture.uid, uuid4().hex: fixture.oid}
    owner_token, foreign_token = tokens
    refresh = {uuid4().hex: owner_token, uuid4().hex: foreign_token}
    state = dict(case='BOOT', command=0, fault='none', restricted=set(), seq=0, writes=0, errors=[])
    lock = asyncio.Lock()
    def actor(request):
        token = request.headers.get('authorization', '').removeprefix('Bearer ')
        uid = tokens.get(token)
        if uid is None: raise HTTPException(401, 'Synthetic login required')
        return uid
    def principal(request: Request): return AuthPrincipal(actor(request))
    app.dependency_overrides[resolve_auth_principal] = principal
    app.dependency_overrides[require_core_principal] = principal
    original_source = progress.source_view
    def source_view(db, owner, message, *a, **kw):
        if str(message.id) in state['restricted']:
            from memory_use_policy_service import MemoryUseDenied
            raise MemoryUseDenied('synthetic source restriction')
        return original_source(db, owner, message, *a, **kw)
    fixture.stack.enter_context(patch.object(progress, 'source_view', side_effect=source_view))
    old_link = get_executor('link_goal_daily'); old_progress = get_executor(progress.TOOL); finish = common._finish_success
    def consume(kind):
        if state['fault'] != kind: return False
        state['fault'] = 'none'; note('FAULT_INJECTED', case_id=state['case'], boundary=kind); return True
    def injected(kind):
        def fn():
            if consume(kind): raise RuntimeError('synthetic GP24 domain failure')
        return fn
    register_executor('link_goal_daily', lambda context: link_executor.execute_goal_daily_link(context, before_commit=injected('link_domain')))
    register_executor(progress.TOOL, lambda context: progress_executor.execute_goal_progress(context, before_commit=injected('progress_domain')))
    def finalize(lease, result):
        fault = 'progress_finalize' if lease.tool_name == progress.TOOL else 'link_finalize'
        if consume(fault): raise RuntimeError('synthetic GP24 finalize failure')
        return finish(lease, result)
    fixture.stack.enter_context(patch.object(common, '_finish_success', side_effect=finalize))
    def sql(conn, cursor, statement, params, context, many):
        if statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE'): state['writes'] += 1
    event.listen(fixture.engine, 'before_cursor_execute', sql)

    def snapshot():
        with fixture.factory() as db:
            links = [dict(id=str(r.id), owner=str(r.user_id), goal=str(r.goal_id), daily=str(r.daily_life_event_id),
                creator=str(r.create_action_id), status=r.status) for r in db.scalars(select(GoalDailyLink))]
            actions = [dict(id=str(r.id), public_id=str(r.action_id), owner=str(r.user_id), tool=r.tool_name, status=r.status,
                confirmation_id=str(r.confirmation_id), confirmation_status=r.confirmation_status, attempts=r.attempt_count,
                arguments=r.arguments) for r in db.scalars(select(AgentAction))]
            events = [dict(id=str(r.id), action_id=str(r.action_id), goal=str(r.goal_id), daily=str(r.daily_life_event_id),
                link=str(r.link_id), kind=r.kind, quantity=format(r.quantity_after,'.3f') if r.quantity_after is not None else None,
                sequence=r.goal_sequence, state=r.reported_state_after) for r in db.scalars(select(GoalProgressEvent))]
            domain = {m.__tablename__: [dict(r) for r in db.execute(m.__table__.select()).mappings()]
                for m in (DreamGoal, DailyLifeEvent, GoalDailyLink, GoalProgressSpec, GoalProgressEvent, Schedule)}
        return dict(links=links, actions=actions, events=events, domain_fingerprint=fixture.domain_fingerprint(),
            goal_domain_fingerprint=existing.original.prior.digest(domain),
            records_fingerprint=existing.original.prior.digest({k:v for k,v in domain.items() if k in ('dream_goals','daily_life_events')}),
            projection=fixture.view(), FK_on_every_checkout=all(fixture.checkouts))

    async def controls():
        from contracts import CASES, FAULTS, control_filename
        while not server.should_exit:
            async with lock:
                if (ROOT/'shutdown.request').exists(): server.should_exit = True
                path = ROOT/control_filename('CONTROL',state['command']+1)
                if path.exists():
                    control = json.loads(path.read_text('ascii'))
                    if control['sequence'] > state['command']:
                        assert control['case_id'] in dict(CASES) and control['run_id'] == CFG['run_id']
                        state['case'] = control['case_id']
                        mode = control['operation']
                        if mode == 'seed':
                            state.update(fault='none', restricted=set())
                            records = existing.original.links.original
                            prefix = control['case_id']
                            label = prefix+' synthetic learning goal'+(' with a deliberately long visible description '*5 if prefix=='W12' else '')
                            with patch.dict(records.SPECS['G'], args={'statement': label, 'kind':'goal'}), \
                                 patch.dict(records.SPECS['D'], args={'summary': prefix+' synthetic performed reading', 'category':None}):
                                fixture.gid, fixture.did, _, _ = fixture.c_pair()
                            fixture.configure()
                            if control.get('existing'): fixture.linked(fixture.gid, fixture.did)
                        elif mode == 'fault':
                            assert control['fault'] in FAULTS; state['fault'] = control['fault']
                        elif mode == 'source_change':
                            from models import DailyLifeEvent
                            with fixture.factory() as db:
                                daily = db.get(DailyLifeEvent, fixture.did)
                                db.get(Message, daily.message_id).content = 'Synthetic source changed after review'; db.commit()
                        elif mode == 'restrict':
                            from models import DailyLifeEvent
                            with fixture.factory() as db: state['restricted'].add(str(db.get(DailyLifeEvent, fixture.did).message_id))
                        else: raise RuntimeError('INVALID_CONTROL')
                        state['command'] = control['sequence']
                        write(control_filename('CONTROL_ACK',state['command']), dict(run_id=CFG['run_id'], sequence=state['command'], case_id=state['case'],
                            goal_id=str(fixture.gid), daily_id=str(fixture.did), snapshot=snapshot()))
                        note('CONTROL_APPLIED', case_id=state['case'], operation=mode, sequence=state['command'])
                if server.started and not (ROOT/'results/SERVER_READY.json').exists():
                    write('SERVER_READY.json', dict(run_id=CFG['run_id'], pid=os.getpid(), port=CFG['port'], host='127.0.0.1'))
            await asyncio.sleep(.05)

    @app.on_event('startup')
    async def start_controls():
        def done(task):
            if not task.cancelled() and task.exception():
                error=task.exception()
                write('CONTROL_FAILURE.json', dict(run_id=CFG['run_id'],error_type=type(error).__name__,case_id=state['case'],
                    sequence=state['command'],errno=getattr(error,'errno',None),winerror=getattr(error,'winerror',None),
                    frames=[dict(file=Path(f.filename).name,function=f.name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)]))
                server.should_exit = True
        task = asyncio.create_task(controls()); task.add_done_callback(done)

    @app.middleware('http')
    async def environment(request: Request, call_next):
        path = request.url.path
        async with lock:
            before = state['writes']; state['seq'] += 1; seq = state['seq']; case = state['case']
            try:
                if request.method == 'OPTIONS' and path in ('/auth/v1/token','/auth/v1/user'):
                    response = JSONResponse(dict(status='ready'))
                elif path == '/auth/v1/token':
                    body = await request.json(); email = body.get('email')
                    token = owner_token if email == 'owner@example.invalid' else foreign_token if email == 'foreign@example.invalid' else refresh.get(body.get('refresh_token'))
                    if token is None: raise HTTPException(401, 'Synthetic login rejected')
                    response = JSONResponse(dict(access_token=token, refresh_token=next(k for k,v in refresh.items() if v==token), expires_in=3600))
                elif path == '/auth/v1/user': response = JSONResponse(dict(id=str(actor(request)), is_anonymous=False))
                elif path == '/auth/bootstrap': actor(request); response = JSONResponse(dict(status='ready'))
                elif path == '/account': response = JSONResponse(dict(user_id=str(actor(request))))
                elif path in ('/generate-title','/extract-daily-trace','/chat'):
                    raise HTTPException(403, 'Outside GP24 session scope')
                elif request.method in ('GET','HEAD') and path == '/static/js/bundle.js':
                    response = await call_next(request)
                elif path.startswith('/web/') or path.startswith('/agent/goal-progress/') or \
                    __import__('re').fullmatch(r'/agent/actions/[a-f0-9-]{36}(?:/execute)?', path):
                    response = await call_next(request)
                else: raise HTTPException(403, 'Outside GP24 session scope')
            except HTTPException as error: response = JSONResponse({'detail':error.detail}, status_code=error.status_code)
            if path.endswith('/confirm-execute') and consume('response_delay'):
                write('RESPONSE_DELAY_COMMITTED.json',dict(case_id=case,run_id=CFG['run_id'],method=request.method,path=path,
                    produced_status=response.status_code,delay_seconds=16,snapshot=snapshot()))
                await asyncio.sleep(16)  # 실제 client의15초 timeout 이후에도 저장 결과를 복원·재실행하지 않습니다.
            response.headers['X-NOIE-Run'] = CFG['run_id']
            response.headers['Content-Security-Policy'] = "default-src 'self'; connect-src 'self' https://noie-b6-auth.invalid; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; font-src 'self' data:; object-src 'none'; frame-src 'none'"
            row = dict(run_id=CFG['run_id'], case_id=case, sequence=seq, method=request.method, path=path,
                status=response.status_code, DML=state['writes']-before, utc=time.time())
            if path.startswith('/agent/'):
                row['snapshot'] = snapshot()
                write('http-'+str(seq).zfill(4)+'.json', row)
            note('HTTP_RESULT', **{k:v for k,v in row.items() if k != 'snapshot' and k != 'run_id'})
            return response

    app.mount('/web', StaticFiles(directory=CFG['web_root'], html=True), name='actual-app-web')
    app.mount('/static', StaticFiles(directory=Path(CFG['web_root'])/'static'), name='actual-app-static')
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=CFG['port'], log_level='warning', access_log=False))
    note('SERVER_START', host='127.0.0.1', port=CFG['port'])
    try: server.run()
    finally:
        write('SERVER_FINAL.json', dict(run_id=CFG['run_id'], safety=module.SAFE, network=scope['network'], snapshot=snapshot()))
        register_executor('link_goal_daily', old_link); register_executor(progress.TOOL, old_progress)
        fixture.tearDown(); note('SERVER_STOP', graceful=True)


if __name__ == '__main__': main()
