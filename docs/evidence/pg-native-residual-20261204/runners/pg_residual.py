"""Residual approval/revision/fencing contracts on the existing synthetic PG DB.

No schema changes, paid model, production credentials, or prior fixture mutation.
"""
import argparse
import contextlib
import contextvars
import asyncio
import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from unittest.mock import patch

ROOT = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
HOME = Path(__file__).resolve().parent
p = argparse.ArgumentParser()
p.add_argument('--out', required=True)
p.add_argument('--case', action='append')
args = p.parse_args()
OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=False)
PRIVATE = json.loads((HOME/'RUNTIME_PRIVATE.json').read_text())
assert PRIVATE['host'] == '127.0.0.1' and PRIVATE['port'] == 15436
assert PRIVATE['database'] == 'noie_residual_pg_test'
assert PRIVATE['data'] == str(HOME/'cluster')
assert PRIVATE['marker'] == 'noie-native-pg-20261204-1'
for key in list(os.environ):
    if any(s in key.upper() for s in ('OPENAI', 'SUPABASE', 'PROXY', 'DATABASE_URL')):
        os.environ.pop(key, None)
os.environ.update(PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1', DATABASE_URL='',
    OPENAI_API_KEY='', NOIE_AUTH_ENABLED='true', NOIE_RATE_LIMIT_ENABLED='false',
    NOIE_OBJECT_IDENTITY_ENABLED='true', NOIE_OBJECT_MENTION_ENABLED='true',
    NOIE_ACTIVITY_RECORDER_ENABLED='true', NOIE_LV4_PRODUCTION_ENABLED='false',
    NOIE_LV4_SHADOW_ENABLED='0', NOIE_CHAT_LEASE_ENABLED='false')
sys.path[:0] = [str(ROOT/'backend'),
    'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps']
import dotenv
dotenv.load_dotenv = lambda *a, **k: False

original_connect = socket.socket.connect
def connect(sock, address):
    if not isinstance(address, tuple) or address[:2] != ('127.0.0.1', 15436):
        raise RuntimeError('external_network_blocked')
    return original_connect(sock, address)
socket.socket.connect = connect
socket.socket.connect_ex = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('connect_ex_blocked'))

from sqlalchemy import create_engine, event, select, text, func
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from fastapi import FastAPI
import httpx
sys.path.insert(0,str(ROOT/'backend/evals/c_daily_life'))
from sensitive_consent_tests import MemoryLoop
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal
from database import get_db
from models import (User, Conversation, Message, AgentAction, PlaceEvent, ObjectIdentity,
    ObjectAlias, Activity, DailyLifeEvent, DailyLifeEventRevision, ObjectMentionIdentityLink)
from models.place_memory import PlaceReportRevision, PlaceEventIdentityLink
from models.thing_report import ThingReport, ThingReportRevision
from models.thing_transition_application import ThingTransitionApplication
from agent.action_router import router
from agent.tool_gateway import create_tool_plan
from agent.tool_schemas import GatewayAction, ToolPlanRequest
from agent import executor_service as common
from agent.executor_registry import ExecutorContext, get_executor

url = URL.create('postgresql+psycopg', username=PRIVATE['user'], password=PRIVATE['password'],
    host='127.0.0.1', port=15436, database='noie_residual_pg_test')
engine = create_engine(url, pool_size=8, max_overflow=8, hide_parameters=True,
    connect_args={'options': '-c application_name=noie_pg_residual_20261204 -c statement_timeout=15000'})
factory = sessionmaker(bind=engine, expire_on_commit=False)
slot_context = contextvars.ContextVar('residual_pg_slot',default='main')
SQL = []
SYNC = {}

@event.listens_for(engine, 'connect')
def connection_pid(dbapi, record):
    with dbapi.cursor() as cursor:
        cursor.execute('select pg_backend_pid()')
        record.info['backend_pid'] = cursor.fetchone()[0]
    dbapi.rollback()

@event.listens_for(engine, 'after_cursor_execute')
def observe(conn, cursor, statement, params, context, many):
    slot = slot_context.get()
    SQL.append(dict(slot=slot, pid=conn.info['backend_pid'], operation=statement.split()[0].upper()))
    if slot == 'first' and SYNC.get('armed') and SYNC['match'](statement.lower()):
        SYNC['armed'] = False
        SYNC['first_pid'] = conn.info['backend_pid']
        SYNC['held'].set()
        assert SYNC['release'].wait(8), 'barrier_timeout'

RESULT = dict(product='e96826d473919fcc254b499d97d3d8a68068d64d',
    database='actual PostgreSQL; independent connections; existing approved synthetic DB',
    new_paid_api_calls=0, actual_model='NOT_RUN', cases=[])
RESULT['product_field_is_baseline_not_new_commit']=True
RESULT['source_sha256']={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in (
    'backend/agent/action_service.py','backend/agent/executor_service.py','backend/chat_request_lifecycle.py',
    'backend/chat_persistence_service.py','backend/chat_recovery_service.py','backend/agent/place_memory_executor.py',
    'backend/agent/thing_report_executor.py','backend/agent/daily_revision_executor.py')}

def save():
    (OUT/'RESULTS.json').write_text(json.dumps(RESULT, indent=2, ensure_ascii=False, default=str), encoding='utf8')

def case(name, fn):
    if args.case and name not in args.case:
        return
    start = time.monotonic()
    n = len(SQL)
    try:
        data = fn()
        row = dict(id=name, status='PASS', observed=data)
    except Exception as error:
        row = dict(id=name, status='FAIL', error_type=type(error).__name__,
            error=str(error).replace(PRIVATE['password'], '[REDACTED]')[:1600],
            frames=[dict(file=Path(f.filename).name, line=f.lineno, function=f.name)
                    for f in traceback.extract_tb(error.__traceback__)[-8:]])
    row.update(seconds=round(time.monotonic()-start, 3), SQL=len(SQL)-n)
    RESULT['cases'].append(row)
    save()
    print(name, row['status'], flush=True)

class Fixture:
    def __init__(self):
        with factory() as db:
            u = User(name='__pg_residual_20261204_'+uuid4().hex, metadata_={'synthetic': True})
            db.add(u); db.flush()
            c = Conversation(user_id=u.id, title='Residual PG synthetic fixture', metadata_={})
            db.add(c); db.commit()
            self.uid, self.cid = u.id, c.id
        self.principal = AuthPrincipal(self.uid)
        self.app = FastAPI()
        self.app.include_router(router)
        def sessions():
            with factory() as db:
                yield db
        self.app.dependency_overrides.update({get_db: sessions,
            require_core_principal: lambda: self.principal})

    def message(self, content):
        with factory() as db:
            m = Message(user_id=self.uid, conversation_id=self.cid, role='user', content=content,
                metadata_={'synthetic': True})
            db.add(m); db.commit()
            return m.id

    def post(self, path, body):
        async def invoke():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid') as client:
                return await client.post(path,json=body)
        return asyncio.run(invoke(),loop_factory=MemoryLoop)

    def plan(self, tool, values, mid, *, kind='object', record=False):
        plan = create_tool_plan(ToolPlanRequest(actions=[GatewayAction(type=kind, intent=tool,
            mode='record' if record else 'execute', reason='Explicit synthetic residual PG request',
            confidence=.95, requires_confirmation=not record, execution_order=1, arguments=values)])).plans[0]
        assert plan.tool_name == tool and plan.status in {'ready', 'pending_confirmation'}, plan
        r = self.post('/agent/actions/plan', dict(user_id=str(self.uid), conversation_id=str(self.cid),
            message_id=str(mid), plans=[plan.model_dump(mode='json')]))
        assert r.status_code == 201, r.text
        return r.json()[0]

    def confirmation(self, a):
        body = dict(user_id=str(self.uid), confirmation_id=a['confirmation_id'])
        with factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(a['action_id'])))
            if row.tool_name == 'revise_daily_life_event':
                body['preview_digest'] = a['daily_revision_review']['preview_digest']
            elif row.tool_name in {'prepare_thing_identity_transition', 'apply_thing_link_correction', 'revise_thing_report'}:
                from agent.object_dialogue import stamp
                body['preview_digest'] = stamp(row)
        return body

    def confirm(self, a):
        r = self.post('/agent/actions/'+a['action_id']+'/confirm', self.confirmation(a))
        assert r.status_code == 200, r.text
        return r.json()

    def execute(self, a):
        return self.post('/agent/actions/'+a['action_id']+'/execute', dict(user_id=str(self.uid)))

    def done(self, a):
        if a['status'] == 'pending_confirmation':
            a = self.confirm(a)
        r = self.execute(a)
        assert r.status_code == 200 and r.json()['action']['status'] == 'completed', r.text
        return r.json()['action']['result']['data']

    def count(self, model):
        with factory() as db:
            return db.scalar(select(func.count()).select_from(model).where(model.user_id == self.uid))

    def place(self):
        mid = self.message('\ub098\ub294 Atlas\uc5d0 \ub2e4\ub140\uc654\uc5b4.')
        a = self.plan('record_place_event', dict(place_name='Atlas', kind='visit'), mid, kind='place', record=True)
        return UUID(self.done(a)['place_event_id'])

    def place_plan(self, rid, operation='withdraw'):
        mid = self.message('\uc774 \uc7a5\uc18c \uae30\uc5b5\uc744 \ucca0\ud68c\ud560\uac8c.')
        return self.plan('manage_place_memory', dict(place_event_id=str(rid), operation=operation,
            expected_link_revision=0, expected_report_revision=0), mid, kind='place')

    def identity(self, alias='\ub178\ud2b8\ubd81'):
        mid = self.message('\uae30\ud0c0 \uc5f0\uc2b5\ud588\uc5b4.')
        self.done(self.plan('record_daily_trace', dict(summary='\uae30\ud0c0 \uc5f0\uc2b5\ud588\uc5b4.', category=None),
            mid, kind='daily_life', record=True))
        with factory() as db:
            activity = db.scalar(select(Activity).where(Activity.user_id == self.uid, Activity.message_id == mid))
            aid = str(activity.id)
        mention = self.done(self.plan('save_object_mention', dict(activity_id=aid, kind='thing',
            label='\uae30\ud0c0', source_span=dict(start=0, end=2)), mid))
        return self.done(self.plan('create_object_identity_from_mention', dict(mention_id=mention['mention_id'],
            alias=alias, naming_basis='user_label'), mid))

    def thing(self):
        ids = self.identity()
        source = '\ub178\ud2b8\ubd81\uc740 \ubc1c\uc5f4 \ub54c\ubb38\uc5d0 \ubd88\ud3b8\ud588\uc5b4.'
        mid = self.message(source)
        from agent.thing_report_parser import parse
        report = self.done(self.plan('record_thing_report', dict(identity_id=ids['identity_id'],
            identity_revision=1, target_span=dict(start=0, end=3), payload=parse(source).model_dump(mode='json')), mid, record=True))
        return ids, report['report_id']

    def thing_plan(self, ids, rid):
        from agent.thing_report_service import current
        with factory() as db:
            view = current(db, self.uid, UUID(rid))
        return self.plan('revise_thing_report', dict(report_id=rid, identity_id=ids['identity_id'],
            expected_revision=view['revision'], expected_digest=view['digest'], operation='withdraw'),
            self.message('\uc774 \uc0ac\ubb3c \uae30\uc5b5\uc744 \ucca0\ud68c\ud560\uac8c.'))

    def daily(self):
        mid = self.message('\uc624\ub298 \uc6b4\ub3d9\ud588\uc5b4.')
        return self.done(self.plan('record_daily_trace', dict(summary='Reported exercise', category=None),
            mid, kind='daily_life', record=True))['daily_event_id']

    def daily_plan(self, rid):
        from agent.daily_revision_service import target
        with factory() as db:
            view, _ = target(db, self.uid, UUID(rid))
        return self.plan('revise_daily_life_event', dict(daily_life_event_id=rid, operation='withdraw',
            expected_revision_id=str(view.revision_id) if view.revision_id else None,
            expected_digest=view.revision_digest, summary=None, category=None),
            self.message('\uc774 \uc218\ud589 \uae30\ub85d\uc744 \ucca0\ud68c\ud560\uac8c.'), kind='daily_life')

def overlap(first, second, match):
    SYNC.clear()
    SYNC.update(armed=True, held=threading.Event(), release=threading.Event(), match=match)
    responses = [None, None]
    errors = []
    def invoke(slot, index, fn):
        slot_context.set(slot)
        try:
            responses[index] = fn()
        except Exception as e:
            errors.append(type(e).__name__+':'+str(e))
    t1 = threading.Thread(target=invoke, args=('first', 0, first), daemon=True)
    t2 = threading.Thread(target=invoke, args=('second', 1, second), daemon=True)
    observed = None
    t1.start()
    try:
        assert SYNC['held'].wait(8), 'first_did_not_reach_transaction_barrier'
        t2.start()
        until = time.monotonic()+1.8
        while time.monotonic() < until:
            with engine.connect() as c:
                rows = c.execute(text("select pid, wait_event_type, pg_blocking_pids(pid) as blockers from pg_stat_activity where application_name='noie_pg_residual_20261204' and pid<>pg_backend_pid()" )).mappings().all()
            candidates = [dict(r) for r in rows if r['pid'] != SYNC['first_pid'] and SYNC['first_pid'] in r['blockers']]
            if candidates:
                observed = candidates[0]
                break
            time.sleep(.02)
    finally:
        SYNC['release'].set()
        t1.join(18)
        if t2.ident is not None:
            t2.join(18)
        SYNC.clear()
    assert not t1.is_alive() and not t2.is_alive(), 'worker_did_not_exit'
    assert not errors, errors
    assert observed and observed['wait_event_type'] == 'Lock', 'independent_pg_lock_overlap_not_observed'
    return responses, dict(holder_pid=observed['blockers'][0],
        waiter=observed, http=[r.status_code for r in responses], bodies=[r.json() for r in responses])

def approval_race(kind):
    f = Fixture()
    if kind == 'place': a = f.place_plan(f.place())
    elif kind == 'thing':
        ids, rid = f.thing(); a = f.thing_plan(ids, rid)
    else: a = f.daily_plan(f.daily())
    table = {'place': PlaceReportRevision, 'thing': ThingReportRevision, 'daily': DailyLifeEventRevision}[kind]
    body = f.confirmation(a)
    assert f.count(table) == 0
    fn = lambda: f.post('/agent/actions/'+a['action_id']+'/confirm', body)
    rs, observed = overlap(fn, fn, lambda s:s.startswith('update agent_actions'))
    assert sorted(r.status_code for r in rs) == [200, 409], observed
    assert f.count(table) == 0
    f.done(next(r.json() for r in rs if r.status_code == 200))
    assert f.count(table) == 1
    r = f.execute(a)
    assert r.status_code == 200 and not r.json()['executor_called']
    return dict(overlap=observed, before_approval_changes=0, after_changes=1, replay_executor_called=False)

def revision_race(kind, *, daily_product_contract=False):
    f = Fixture()
    if kind == 'place':
        rid=f.place(); actions=[f.place_plan(rid),f.place_plan(rid)]; table=PlaceReportRevision
    elif kind == 'thing':
        ids,rid=f.thing(); actions=[f.thing_plan(ids,rid),f.thing_plan(ids,rid)]; table=ThingReportRevision
    else:
        rid=f.daily(); actions=[f.daily_plan(rid),f.daily_plan(rid)]; table=DailyLifeEventRevision
    approved=[f.confirm(a) for a in actions]
    assert f.count(table)==0
    rs, observed=overlap(lambda:f.execute(approved[0]),lambda:f.execute(approved[1]),
        lambda s:s.startswith('insert into '+table.__tablename__))
    completed=[r for r in rs if r.status_code==200 and r.json()['action']['status']=='completed']
    assert len(completed)==1 and f.count(table)==1, observed
    other=next(i for i,r in enumerate(rs) if r not in completed)
    retry=f.execute(actions[other])
    if daily_product_contract:
        # Existing revision_tests.py:test_ordered_competition_rejects_stale_revision
        # returns the Executor's failed Action, not an HTTP conflict response.
        assert kind=='daily' and retry.status_code==200, retry.text
        assert retry.json()['action']['status']=='failed' and retry.json()['action']['result'] is None, retry.text
    else:
        assert retry.status_code==409, retry.text
    assert f.count(table)==1
    return dict(overlap=observed, changes=1, stale_retry_http=retry.status_code,
        stale_retry_action=retry.json().get('action',{}).get('status'),
        existing_daily_contract=daily_product_contract)

def cross_identity():
    from models.thing_identity_transition import ThingIdentityTransition
    from agent.thing_transition_schemas import digest
    f=Fixture(); source=f.identity('Source device'); target=f.identity('Target device')
    with factory() as db:
        link=db.get(ObjectMentionIdentityLink,UUID(source['link_id']))
        request=dict(transition_type='correct_link',source_identity_id=source['identity_id'],source_revision=1,
            target_identity_id=target['identity_id'],target_revision=1,items=[dict(record_type='link',record_id=str(link.id),
                before_identity_id=source['identity_id'],proposed_identity_id=target['identity_id'],
                evidence_action_id=str(link.agent_action_id),reason_code='user_correction')])
    prepared=f.done(f.plan('prepare_thing_identity_transition',request,f.message('Explicit single Link correction plan')))
    with factory() as db:
        plan=db.get(ThingIdentityTransition,UUID(prepared['transition_id']))
        author=db.get(AgentAction,plan.agent_action_id)
        stamp=digest(dict(transition_id=str(plan.id),approval_digest=plan.approval_digest,
            source_digest=plan.source_digest,arguments=author.arguments))
    values=dict(transition_id=prepared['transition_id'],plan_digest=stamp,source_revision=1,target_revision=1)
    actions=[f.confirm(f.plan('apply_thing_link_correction',values,f.message('Explicit separate apply approval '+str(i)))) for i in range(2)]
    assert f.count(ThingTransitionApplication)==0
    rs,observed=overlap(lambda:f.execute(actions[0]),lambda:f.execute(actions[1]),
        lambda s:s.startswith('insert into thing_transition_applications'))
    assert sum(r.status_code==200 and r.json()['action']['status']=='completed' for r in rs)==1, observed
    assert f.count(ThingTransitionApplication)==1 and f.count(ObjectMentionIdentityLink)==3
    with factory() as db:
        old=db.get(ObjectMentionIdentityLink,UUID(source['link_id']))
        other=db.get(ObjectMentionIdentityLink,UUID(target['link_id']))
        assert old.status=='superseded' and other.status=='active' and other.identity_id==UUID(target['identity_id'])
        assert db.get(ObjectIdentity,UUID(source['identity_id'])).revision==2
        assert db.get(ObjectIdentity,UUID(target['identity_id'])).revision==2
        assert len(list(db.scalars(select(ObjectMentionIdentityLink).where(ObjectMentionIdentityLink.mention_id==old.mention_id,
            ObjectMentionIdentityLink.status=='active'))))==1
    return dict(overlap=observed,applications=1,old_link_preserved=True,unrelated_link_unchanged=True,
        source_revision=2,target_revision=2)

def independent_worker(post_domain=False):
    f=Fixture(); a=f.confirm(f.place_plan(f.place())); aid=UUID(a['action_id'])
    from agent import place_memory_executor
    route=contextvars.ContextVar('worker_factory',default=factory)
    def routed():return route.get()()
    held=threading.Event(); take=threading.Event(); stale=threading.Event(); complete=threading.Event()
    errors=[]; data={}
    with engine.connect() as old_connection, engine.connect() as new_connection:
        data['old_pid']=old_connection.scalar(text('select pg_backend_pid()'));old_connection.rollback()
        data['new_pid']=new_connection.scalar(text('select pg_backend_pid()'));new_connection.rollback()
        assert data['old_pid']!=data['new_pid']
        old_factory=sessionmaker(bind=old_connection,expire_on_commit=False)
        new_factory=sessionmaker(bind=new_connection,expire_on_commit=False)
        def old_worker():
            route.set(old_factory)
            try:
                _,old=common._acquire_lease(aid,f.uid)
                ctx=ExecutorContext(str(aid),str(f.uid),old.tool_name,old.attempt_count)
                receipt=place_memory_executor.execute_place_memory(ctx) if post_domain else None
                data['old_attempt']=old.attempt_count;held.set()
                assert take.wait(10)
                refused=False
                try:place_memory_executor.execute_place_memory(ctx)
                except ValueError:refused=True
                assert refused
                if post_domain:
                    row,fenced=common._finish_success(old,receipt)
                    assert fenced and row.status=='processing' and row.attempt_count==old.attempt_count+1
                data['old_write_rejected']=True;stale.set()
                assert complete.wait(10)
                row,fenced=common._finish_failure(old,RuntimeError('late old worker failure'))
                assert fenced and row.status=='completed' and row.attempt_count==old.attempt_count+1
                data['late_old_failure_fenced']=True
            except Exception as e:errors.append(dict(worker='old',type=type(e).__name__,error=str(e)))
            finally:held.set();stale.set()
        def new_worker():
            route.set(new_factory)
            try:
                assert held.wait(10)
                time.sleep(1.15)  # natural expiry of the test's one-second Action lease
                _,new=common._acquire_lease(aid,f.uid)
                data['new_attempt']=new.attempt_count;take.set()
                assert stale.wait(10)
                result=place_memory_executor.execute_place_memory(ExecutorContext(str(aid),str(f.uid),new.tool_name,new.attempt_count))
                row,fenced=common._finish_success(new,result)
                assert not fenced and row.status=='completed'
            except Exception as e:errors.append(dict(worker='new',type=type(e).__name__,error=str(e)))
            finally:take.set();complete.set()
        with patch.object(common,'SessionLocal',routed),patch.object(place_memory_executor,'SessionLocal',routed),patch.object(common,'PROCESSING_TIMEOUT_SECONDS',1):
            threads=[threading.Thread(target=old_worker),threading.Thread(target=new_worker)]
            for t in threads:t.start()
            for t in threads:t.join(25)
            assert all(not t.is_alive() for t in threads)
    assert not errors,errors
    assert f.count(PlaceReportRevision)==1
    replay=f.execute(a)
    assert replay.status_code==200 and not replay.json()['executor_called']
    return dict(**data,domain_committed_before_takeover=post_domain,revision_count=1,replay_executor_called=False,
        actual_independent_workers=True)

def alias_race():
    f=Fixture(); ids=f.identity()
    actions=[f.plan('add_thing_identity_alias',dict(identity_id=ids['identity_id'],expected_revision=1,
        alias='Residual '+str(i),naming_basis='user_label'),f.message('Explicit synthetic alias request')) for i in range(2)]
    actions=[f.confirm(a) for a in actions]
    rs,observed=overlap(lambda:f.execute(actions[0]),lambda:f.execute(actions[1]),lambda s:s.startswith('insert into object_aliases'))
    assert sum(r.status_code==200 and r.json()['action']['status']=='completed' for r in rs)==1, observed
    assert f.count(ObjectAlias)==2
    with factory() as db:
        assert db.get(ObjectIdentity,UUID(ids['identity_id'])).revision==2
    return dict(overlap=observed, aliases=2, identity_revision=2)

def worker_fence(post_domain=False):
    f=Fixture(); a=f.confirm(f.place_plan(f.place()))
    aid=UUID(a['action_id'])
    _,old=common._acquire_lease(aid,f.uid)
    oldctx=ExecutorContext(str(aid),str(f.uid),old.tool_name,old.attempt_count)
    writer=get_executor(old.tool_name)
    committed=writer(oldctx) if post_domain else None
    with factory() as db:
        row=db.scalar(select(AgentAction).where(AgentAction.action_id==aid).with_for_update())
        row.lease_expires_at=datetime.now(timezone.utc)-timedelta(seconds=2)
        db.commit()
    _,new=common._acquire_lease(aid,f.uid)
    assert new.attempt_count==old.attempt_count+1
    stale_rejected=False
    try:writer(oldctx)
    except Exception:stale_rejected=True
    assert stale_rejected
    if post_domain:
        late,fenced=common._finish_success(old,committed)
        assert fenced and late.attempt_count==new.attempt_count and late.status=='processing'
    current=writer(ExecutorContext(str(aid),str(f.uid),new.tool_name,new.attempt_count))
    done,fenced=common._finish_success(new,current)
    assert not fenced and done.status=='completed' and f.count(PlaceReportRevision)==1
    replay=f.execute(a)
    assert replay.status_code==200 and not replay.json()['executor_called']
    return dict(old_attempt=old.attempt_count,new_attempt=new.attempt_count,stale_writer_rejected=True,
        late_finalize_fenced=post_domain,revision_count=1,replay_executor_called=False)

def chat_epoch_fence():
    """Actual /chat domain commit, new Recovery authority, then late old completion."""
    from fastapi import BackgroundTasks
    from models import ChatRequestRecord, Recommendation
    import main
    import chat_persistence_service as persistence
    import chat_agent_integration_service as integration
    import lv4_production_service as production
    from agent.lv4.context_bridge import ContextProviders,Lv4ContextBridge,SOURCES
    from agent.lv4.recommendation_specialist import RecommendationDecision
    from agent.recommendation_schemas import RecommendationArguments
    from agent.chat_recommendation_binding import _read_binding
    from chat_request_lifecycle import guard_context,ChatLeaseLost
    f=Fixture(); capture={}; calls=[]; armed=[True]; request=uuid4()
    original_complete=main.complete_chat_request
    original_finish=common._finish_success
    def complete(*a,**kw):
        capture['complete']=(a,kw)
        return original_complete(*a,**kw)
    def finish(lease,result):
        capture['lease']=lease;capture['result']=result
        return original_finish(lease,result)
    def fail_assistant(mapper,connection,target):
        if armed[0] and target.role=='assistant' and target.conversation_id==f.cid:
            armed[0]=False
            raise RuntimeError('synthetic assistant rollback for stale-worker test setup')
    def reasoner(context,evidence):
        calls.append(1)
        from agent.future_work_suggest import FutureWork
        choice=FutureWork(version='future-work-v1',operation='visualize',target_category='dependency_relations',scope='generic')
        return RecommendationDecision(recommendation=choice.arguments(),future_work=choice,used_evidence_refs=['current'])
    def bridge(*a):return Lv4ContextBridge(ContextProviders(**{name:lambda *a:[] for name in SOURCES}))
    view=dict(primary_axis=dict(like='Mid',dislike='Low'),emotion_axis={k:'Low' for k in 'FADJCGTR'},state_summary='Synthetic state')
    analysis=dict(input='synthetic',user_view=view,admin_view=dict(primary_axis=dict(like=.4,dislike=.1),emotion_axis={k:.1 for k in 'FADJCGTR'}),source='rule_based')
    def post(path,body=None):
        async def invoke():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://synthetic.invalid') as c:
                return await c.post(path,json=body)
        return asyncio.run(invoke(),loop_factory=MemoryLoop)
    def sessions():
        with factory() as db:yield db
    with contextlib.ExitStack() as stack:
        import database
        # main and dynamically loaded providers imported the initially disabled DB
        # factory by value. Bind all backend-local aliases to this test DB only.
        disabled_factory=database.SessionLocal
        for module in list(sys.modules.values()):
            file=getattr(module,'__file__',None)
            if file and Path(file).is_relative_to(ROOT/'backend') and getattr(module,'SessionLocal',object()) is disabled_factory:
                stack.enter_context(patch.object(module,'SessionLocal',factory))
        stack.enter_context(patch.object(database,'SessionLocal',factory))
        for module in (persistence,integration):stack.enter_context(patch.object(module,'SessionLocal',factory))
        stack.enter_context(patch.dict(os.environ,NOIE_LV4_PRODUCTION_ENABLED='true',NOIE_CHAT_LEASE_ENABLED='true',
            NOIE_CHAT_LEASE_SECONDS='60',NOIE_CHAT_HEARTBEAT_SECONDS='10',NOIE_CHAT_RECOVERY_ENABLED='true',
            NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',NOIE_CHAT_RECOVERY_POLICY_VERSION='explicit-chat-recovery-v1'))
        stack.enter_context(patch.dict(main.app.dependency_overrides,{get_db:sessions,require_core_principal:lambda:f.principal,
            main.resolve_auth_principal:lambda:f.principal}))
        stack.enter_context(patch.object(main,'analyze_text',return_value=(analysis,'rule_based')))
        stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='Synthetic acknowledgement'))
        stack.enter_context(patch.object(main,'retrieve_relevant_memories_safe',return_value=[]))
        stack.enter_context(patch.object(main,'prepare_chat_recommendation',return_value=(None,None)))
        stack.enter_context(patch.object(main,'complete_chat_request',side_effect=complete))
        stack.enter_context(patch.object(common,'_finish_success',side_effect=finish))
        stack.enter_context(patch.object(production,'_make_bridge',side_effect=bridge))
        stack.enter_context(patch.object(production,'OpenAIRecommendationAdapter',return_value=reasoner))
        stack.enter_context(patch.object(BackgroundTasks,'add_task',lambda *a,**kw:None))
        event.listen(Message,'before_insert',fail_assistant)
        try:first=post('/chat',dict(text='\uc791\uc5c5 \uc21c\uc11c\ub97c \ucd94\ucc9c\ud574\uc918.',request_id=str(request),conversation_id=str(f.cid)))
        finally:event.remove(Message,'before_insert',fail_assistant)
        assert first.status_code in (403,503),first.text
        with factory() as db:
            row=db.get(ChatRequestRecord,request)
            rec=db.scalar(select(Recommendation).where(Recommendation.user_id==f.uid))
            author=db.get(AgentAction,rec.agent_action_id) if rec else None
            assert row.status=='failed' and row.fence_epoch==1 and rec is not None and author.status=='completed'
            seal=_read_binding(author)
            assert seal.evidence_complete and seal.grounding_complete and seal.recovery_policy
            saved_id=rec.id
        old_args,old_kw=capture['complete'];old_context=old_args[0]
        old_lease,old_result=capture['lease'],capture['result']
        rejected=[]
        def late():
            try:original_complete(*old_args,**old_kw)
            except Exception as e:
                rejected.append(type(e).__name__)
                return httpx.Response(409,json={'internal_stale_completion_rejected':type(e).__name__})
            raise AssertionError('old completion was accepted')
        rs,overlapped=overlap(lambda:post(f'/chat/requests/{request}/recover'),late,
            lambda s:s.startswith('update chat_requests'))
        assert rs[0].status_code==200 and rs[1].status_code==409,rejected
        with factory() as db:
            row=db.get(ChatRequestRecord,request)
            assert row.status=='completed' and row.fence_epoch==2 and row.response==rs[0].json()
            assert db.get(Message,row.assistant_message_id).content==row.response['reply']
            with contextlib.suppress(ChatLeaseLost):
                guard_context(db,old_context)
                raise AssertionError('old request epoch was accepted')
        for fn,values in ((original_finish,(old_lease,old_result)),(common._finish_failure,(old_lease,RuntimeError('late old worker')))):
            refused=False
            try:fn(*values)
            except ChatLeaseLost:refused=True
            assert refused
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(Recommendation).where(Recommendation.user_id==f.uid))==1
            assert db.scalar(select(Recommendation.id).where(Recommendation.user_id==f.uid))==saved_id
            messages=list(db.scalars(select(Message).join(Conversation).where(Conversation.user_id==f.uid,
                Message.conversation_id==f.cid,Message.metadata_['request_id'].as_string()==str(request))))
            assert sorted(m.role for m in messages)==['assistant','user']
        assert len(calls)==1
    return dict(overlap=overlapped,request_epoch_before=1,request_epoch_after=2,stale_completion_rejected=rejected,
        stale_action_success_and_failure_rejected=True,recommendations=1,actions=1,users=1,assistants=1,
        controlled_model_callbacks=1,actual_model='NOT_RUN',setup_recovery_is_not_recounted_as_prior_R05=True)

def goal_fixture():
    f=Fixture()
    goal=f.done(f.plan('record_dream_goal',dict(statement='Keep learning',kind='goal'),
        f.message('Keep learning'),kind='dream_goal',record=True))['dream_goal_id']
    return f,UUID(goal),UUID(f.daily())

def service_result(fn):
    """Only an observation container for direct services, NOT an HTTP API claim."""
    try:
        value=fn()
        return httpx.Response(200,json=dict(action=dict(status=value.action.status),executor_called=value.executor_called))
    except (common.ExecutorConflictError,common.ExecutorBusyError) as e:
        return httpx.Response(409,json=dict(rejected=type(e).__name__))

def goal_link_race():
    from agent import goal_daily_link_service as service
    from models import GoalDailyLink
    f,gid,did=goal_fixture()
    preview=service.preview_goal_daily_link(factory,f.principal,gid,did)
    with factory() as db:
        a=service.prepare_goal_daily_link(db,f.principal,uuid4(),gid,did,preview.evidence_digest)
    def approve():
        with factory() as db:
            try:
                approved=service.confirm_goal_daily_operation(db,f.principal,a.action_id,a.confirmation_id,preview.evidence_digest)
                return httpx.Response(200,json=dict(status=approved.status))
            except Exception as e:
                from agent.action_service import ActionConflictError
                if not isinstance(e,ActionConflictError):raise
                return httpx.Response(409,json=dict(rejected=type(e).__name__))
    rs,observed=overlap(approve,approve,lambda s:s.startswith('update agent_actions'))
    assert sorted(r.status_code for r in rs)==[200,409] and f.count(GoalDailyLink)==0, observed
    result=service.execute_goal_daily_operation(f.principal,a.action_id)
    assert result.action.status=='completed' and f.count(GoalDailyLink)==1
    assert not service.execute_goal_daily_operation(f.principal,a.action_id).executor_called
    return dict(overlap=observed,transport='actual product service/Gateway/Executor; response wrappers are NOT HTTP endpoint evidence',
        changes_before_approval=0,link_count=1,replay_executor_called=False)

def goal_progress_race():
    from agent import goal_progress_service as service
    from models.goal_progress_spec import GoalProgressSpec
    from models.goal_progress_event import GoalProgressEvent
    f,gid,did=goal_fixture()
    definition=dict(target_quantity='100',unit='page',period_start='2026-01-01',period_end='2026-12-31',timezone='UTC')
    pending=[]
    for _ in range(2):
        preview=service.preview_goal_progress(factory,f.principal,gid,[dict(kind='configure')],definition=definition)
        with factory() as db:a=service.prepare_goal_progress(db,f.principal,uuid4(),preview.arguments)
        with factory() as db:service.confirm_goal_progress(db,f.principal,a.action_id,a.confirmation_id,preview.arguments.evidence_digest)
        pending.append(a.action_id)
    assert f.count(GoalProgressEvent)==0 and f.count(GoalProgressSpec)==0
    rs,observed=overlap(lambda:service_result(lambda:service.execute_goal_progress(f.principal,pending[0])),
        lambda:service_result(lambda:service.execute_goal_progress(f.principal,pending[1])),
        lambda s:s.startswith('insert into goal_progress_events'))
    assert sum(r.status_code==200 and r.json()['action']['status']=='completed' for r in rs)==1,observed
    assert f.count(GoalProgressEvent)==1 and f.count(GoalProgressSpec)==1
    with factory() as db:
        rows=list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.user_id==f.uid)))
        assert rows[0].goal_sequence==1 and rows[0].kind=='configure'
    return dict(overlap=observed,transport='actual product service/Gateway/Executor; response wrappers are NOT HTTP endpoint evidence',
        specs=1,events=1,goal_sequence=1,progress_not_automatically_applied=True)

def correction_race(kind):
    f=Fixture(); actions=[]
    if kind=='place':
        rid=f.place();table=PlaceReportRevision
        for _ in range(2):
            text_value='\ub098\ub294 \ub3c5\uc11c\ud560 \ub54c \ub3c4\uc11c\uad00\uc5d0\uc11c \uc0ac\ub78c\uc774 \ub9ce\uc544 \ubd88\ud3b8\ud55c \uacbd\ud5d8\uc744 \uacaa\uc5c8\uc5b4.'
            mid=f.message(text_value)
            start=text_value.index('\ub3c4\uc11c\uad00')
            actions.append(f.plan('manage_place_memory',dict(place_event_id=str(rid),operation='correct_report',
                expected_link_revision=0,expected_report_revision=0,replacement=dict(place_name='\ub3c4\uc11c\uad00',kind='visit',
                    report_spans=dict(statement=dict(start=0,end=len(text_value)),target=dict(start=start,end=start+3)))),mid,kind='place'))
    elif kind=='thing':
        from agent.thing_report_service import current
        from agent.thing_report_parser import parse
        ids,rid=f.thing();table=ThingReportRevision
        with factory() as db:view=current(db,f.uid,UUID(rid));original=db.get(ThingReport,UUID(rid)).payload
        for _ in range(2):
            text_value='\ub178\ud2b8\ubd81\uc740 \uc18c\uc74c \ub54c\ubb38\uc5d0 \ubd88\ud3b8\ud588\uc5b4.'
            actions.append(f.plan('revise_thing_report',dict(identity_id=ids['identity_id'],report_id=rid,
                expected_revision=1,expected_digest=view['digest'],operation='correct',replacement=dict(
                    identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=0,end=3),
                    payload=parse(text_value).model_dump(mode='json'))),f.message(text_value)))
    else:
        from agent.daily_revision_service import target
        rid=f.daily();table=DailyLifeEventRevision
        with factory() as db:view,_=target(db,f.uid,UUID(rid))
        for _ in range(2):
            text_value='\uc624\ub298 \uc0b0\ucc45\ud588\uc5b4.'
            actions.append(f.plan('revise_daily_life_event',dict(daily_life_event_id=rid,operation='correct',
                expected_revision_id=None,expected_digest=view.revision_digest,summary=text_value,category=None),
                f.message(text_value),kind='daily_life'))
    approved=[f.confirm(a) for a in actions]
    assert f.count(table)==0
    rs,observed=overlap(lambda:f.execute(approved[0]),lambda:f.execute(approved[1]),
        lambda s:s.startswith('insert into '+table.__tablename__))
    assert sum(r.status_code==200 and r.json()['action']['status']=='completed' for r in rs)==1,observed
    assert f.count(table)==1
    with factory() as db:
        if kind=='place':
            from agent.place_memory_service import project
            base=db.get(PlaceEvent,rid)
            assert base.place_name=='Atlas' and project(db,base).place_name=='\ub3c4\uc11c\uad00'
        elif kind=='thing':
            assert db.get(ThingReport,UUID(rid)).payload==original
            assert '\uc18c\uc74c' in current(db,f.uid,UUID(rid))['facts'][0]['reason_text']
        else:
            assert db.get(DailyLifeEvent,UUID(rid)).summary=='Reported exercise'
            assert target(db,f.uid,UUID(rid))[0].summary=='\uc624\ub298 \uc0b0\ucc45\ud588\uc5b4.'
    return dict(overlap=observed,revision_count=1,original_report_preserved=True,current_corrected_projection=True)

with contextlib.ExitStack() as stack:
    modules=['executor_service','record_daily_trace_executor','record_place_event_executor','save_object_mention_executor',
        'create_object_identity_executor','place_memory_executor','thing_management_executor','thing_report_executor',
        'daily_revision_executor','thing_transition_executor','record_dream_goal_executor','goal_daily_link_executor','goal_progress_executor']
    for name in modules:
        stack.enter_context(patch.object(importlib.import_module('agent.'+name),'SessionLocal',factory))
    with engine.connect() as c:
        server=c.execute(text('select current_database(),version(),pg_backend_pid()')).one()
        assert server[0]=='noie_residual_pg_test' and 'PostgreSQL 16.15' in server[1]
        assert c.scalar(text('select version_num from alembic_version'))=='20261127_0035'
        RESULT['server']=dict(database=server[0],version=server[1],pid=server[2])
    for kind in ('place','thing','daily'):
        case('PG-RA-'+kind+'-approval',lambda kind=kind:approval_race(kind))
        case('PG-RC-'+kind+'-revision',lambda kind=kind:revision_race(kind))
    case('PG-RC-object-alias',alias_race)
    case('PG-F01-stale-domain-worker',worker_fence)
    case('PG-F02-post-domain-late-finalize',lambda:worker_fence(True))
    case('PG-RC-daily-existing-product-contract',lambda:revision_race('daily',daily_product_contract=True))
    case('PG-RC-cross-identity-link',cross_identity)
    case('PG-F03-independent-stale-worker',independent_worker)
    case('PG-F04-independent-post-domain-completion',lambda:independent_worker(True))
    case('PG-F05-chat-epoch-post-domain-fencing',chat_epoch_fence)
    case('PG-RA-goal-daily-approval',goal_link_race)
    case('PG-RC-goal-progress-head',goal_progress_race)
    for kind in ('place','thing','daily'):
        case('PG-RC-'+kind+'-content-correction',lambda kind=kind:correction_race(kind))
engine.dispose()
raise SystemExit(int(any(c['status']=='FAIL' for c in RESULT['cases'])))
