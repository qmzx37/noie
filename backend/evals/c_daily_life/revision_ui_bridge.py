"""Daily-only stdio fixture: real routes on guarded RAM ASGI, never a server."""
import contextlib,io,json,os,sys,time
from pathlib import Path

root=Path(os.environ['NOIE_C_TEST_OUTPUT']).resolve(strict=True)
sys.stdin.reconfigure(encoding='utf-8');sys.stdout.reconfigure(encoding='utf-8')
sys.argv=[__file__,'daily-revision-ui']
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'c_goal_daily'))
with contextlib.redirect_stdout(io.StringIO()):
    import c_regression as fixture
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from sensitive_consent_tests import MemoryLoop
    from fastapi import FastAPI
    import asyncio,httpx
    from auth_context import AuthPrincipal
    from auth_ownership import require_core_principal
    from account_router import router as account,require_account_principal
    from agent.action_router import router as actions
    from agent.daily_life_event_router import router as reads
    from chat_storage_router import router as storage
    from agent import daily_revision_executor as writer
    from database import get_db,Base
    from models import DailyLifeEventRevision,DailyLifeEvent,AgentAction,Message,Memory,MemoryEvidence
    from sqlalchemy import select,event
    from unittest.mock import patch
    from uuid import UUID,uuid4
    from datetime import datetime,timezone

case=None;requests=[];observations=[];statements=[];principal=None;fail_confirmation=False;clock=None

class FixedDatetime(datetime):
    @classmethod
    def now(cls,tz=None):
        return clock.astimezone(tz) if tz is not None else clock.replace(tzinfo=None)

def set_clock(value):
    global clock
    clock=datetime.fromisoformat(value.replace('Z','+00:00'))
    assert clock.tzinfo is not None
    return clock.isoformat()
def setup(command):
    global case,app,principal,source,daily,fail_confirmation
    if case is not None:case.tearDown();case.doCleanups()
    case=fixture.Cases('runTest');case.setUp();Base.metadata.create_all(case.engine)
    if command.get('clock_now'):
        set_clock(command['clock_now'])
        from agent import action_service,daily_write_admission,daily_revision_service
        for module in (action_service,fixture.common,daily_write_admission,daily_revision_service):
            case.stack.enter_context(patch.object(module,'datetime',FixedDatetime))
        # Only the RAM fixture's defaults and approval clocks use this fixed instant.
        with case.engine.connect() as connection:
            raw=connection.connection.driver_connection
            for name in ('now','current_timestamp'):
                raw.create_function(name,0,lambda:clock.astimezone(timezone.utc).replace(tzinfo=None).isoformat(' '))
    case.stack.enter_context(patch.object(writer,'SessionLocal',case.factory))
    def fk(connection,record,proxy):assert connection.execute('PRAGMA foreign_keys').fetchone()[0]==1
    event.listen(case.engine,'checkout',fk);case.addCleanup(lambda:event.remove(case.engine,'checkout',fk))
    plan=case.c_plan('D',args=dict(summary='오늘 운동 2시간 했어.',category='activity'))
    source=case.message('오늘 운동 2시간 했어.');case.save_state(plan,source,case.cid)
    outcome=fixture.common.execute_action(plan.action_id,case.uid);assert outcome.action.status=='completed'
    from uuid import UUID
    daily=UUID(outcome.action.result['data']['daily_event_id'])
    if command.get('record_created_at'):
        with case.factory() as db:
            original=db.get(DailyLifeEvent,daily)
            original.created_at=datetime.fromisoformat(command['record_created_at'].replace('Z','+00:00'))
            db.commit()
    principal=AuthPrincipal(case.uid)
    fail_confirmation=False
    app=FastAPI();app.include_router(account);app.include_router(actions);app.include_router(reads);app.include_router(storage)
    app.dependency_overrides[require_core_principal]=lambda:principal
    app.dependency_overrides[require_account_principal]=lambda:principal
    def db():
        with case.factory() as s:yield s
    app.dependency_overrides[get_db]=db
    event.listen(case.engine,'before_cursor_execute',lambda conn,cursor,sql,*args:statements.append(sql.lstrip().split()[0].upper()))
    return dict(owner=str(case.uid),other=str(case.oid),daily=str(daily),source=str(source))

def handle(command):
    global principal,fail_confirmation
    op=command.get('op')
    if op=='setup':return setup(command)
    if op=='set_clock':return set_clock(command['clock_now'])
    if op=='principal':principal=AuthPrincipal(case.oid if command['other'] else case.uid);return True
    if op=='fail_next_confirm':fail_confirmation=True;return True
    from agent.daily_revision_input import SOURCE,KEY as INPUT_KEY
    if op in ('tamper_source','tamper_action','tamper_binding','remove_binding'):
        with case.factory() as db:
            if op=='tamper_source':
                msg=db.scalar(select(Message).where(Message.metadata_[SOURCE].as_string().is_not(None)))
                msg.content='오늘 다른 실제 사건을 말했어.'
            else:
                action=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(command['action_id'])))
                if op=='tamper_action':action.arguments={**action.arguments,'summary':'오늘 다른 사건을 말했어.'}
                elif op=='remove_binding':action.metadata_={k:v for k,v in action.metadata_.items() if k!=INPUT_KEY}
                else:action.metadata_={**action.metadata_,INPUT_KEY:{**action.metadata_[INPUT_KEY],'schema':'unknown'}}
            db.commit()
        return True
    if op=='context':
        import chat_persistence_service as chat
        with case.factory() as db:return str(chat._resolve_context(db,case.uid).conversation_id)
    if op=='private_model_denied':
        from memory_use_policy_service import source_view,MemoryUseDenied
        with case.factory() as db:
            msg=db.scalar(select(Message).where(Message.metadata_[SOURCE].as_string().is_not(None)))
            try:source_view(db,case.uid,msg,'SELF_ANALYSIS')
            except MemoryUseDenied:return True
            return False
    if op=='context_rows':
        from agent.daily_derived_binding import snapshot
        from datetime import datetime,timezone
        from sqlalchemy import true
        with case.factory() as db:return len(snapshot(db,case.uid,datetime.now(timezone.utc),lambda _:true(),'SELF_ANALYSIS')[0])
    if op=='restrict':
        from memory_use_policy_service import bind_provenance,update_policy,content_hash
        from memory_schemas import MemoryUsePolicyRequest
        case.stack.enter_context(patch.dict(os.environ,NOIE_MEMORY_USE_RESTRICTION_ENABLED='1'))
        with case.factory() as db:
            target_source=source
            if command.get('private'):
                target_source=db.scalar(select(Message.id).where(Message.metadata_[SOURCE].as_string().is_not(None)))
            memory=Memory(user_id=case.uid,content=db.get(Message,target_source).content,kind='fact',metadata_={})
            db.add(memory);db.flush();db.add(MemoryEvidence(memory_id=memory.id,message_id=target_source));db.flush();bind_provenance(db,memory);db.commit()
            update_policy(db,AuthPrincipal(case.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'))
        return True
    if op=='audit':
        with case.factory() as db:
            private=list(db.scalars(select(Message).where(Message.metadata_[SOURCE].as_string().is_not(None))))
            original=db.get(DailyLifeEvent,daily)
            return dict(revisions=len(list(db.scalars(select(DailyLifeEventRevision)))),
                original_created_at=original.created_at.isoformat(),original_updated_at=original.updated_at.isoformat(),
                revision_times=[t.isoformat() for t in db.scalars(select(DailyLifeEventRevision.created_at).order_by(DailyLifeEventRevision.sequence))],
                original_summaries=list(db.scalars(select(DailyLifeEvent.summary))),
                private_sources=[dict(id=str(m.id),conversation_id=str(m.conversation_id),content=m.content) for m in private],
                domain=case.domain_rows(),safety=fixture.prior.SAFE)
    if op!='request':raise ValueError('unknown_fixture_command')
    async def invoke():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://synthetic.invalid') as client:
            return await client.request(command['method'],command['path'],**({'json':command['body']} if 'body' in command else {}))
    statements.clear()
    fault=fail_confirmation and command['path'].split('?')[0].endswith('/confirm')
    if fault:fail_confirmation=False
    from sqlalchemy.orm import Session
    from sqlalchemy.exc import SQLAlchemyError
    with patch.object(Session,'commit',side_effect=SQLAlchemyError('synthetic confirmation fault')) if fault else contextlib.nullcontext():
        started=time.perf_counter();response=asyncio.run(invoke(),loop_factory=MemoryLoop)
    entry=dict(method=command['method'],path=command['path'],status=response.status_code,SQL=len(statements),
        DML=sum(s in ('INSERT','UPDATE','DELETE') for s in statements),milliseconds=round((time.perf_counter()-started)*1000,3))
    entry['scenario']=command.get('scenario')
    if response.status_code>=400:entry['error']=response.json()
    requests.append(entry)
    return dict(status=response.status_code,body=response.json(),observation=entry)

try:
    for line in sys.stdin:
        command=json.loads(line)
        if command.get('op')=='close':break
        try:
            with contextlib.redirect_stdout(io.StringIO()):value=handle(command)
            response=dict(id=command['id'],value=value)
        except Exception as error:
            import traceback
            response=dict(id=command['id'],error=type(error).__name__,trace=traceback.format_exc())
            with (root/'bridge-errors.jsonl').open('a',encoding='utf-8') as errors:errors.write(json.dumps(response)+'\n')
        print(json.dumps(response,default=str),flush=True)
finally:
    if case is not None:case.tearDown();case.doCleanups()
    (root/'results'/'asgi-bridge.json').write_text(json.dumps(dict(requests=requests,safety=fixture.prior.SAFE,
        scope='STDIO_REAL_DAILY_ROUTES_RAM_MEMORY_ASGI_NOT_SOCKET'),indent=2),'ascii')
