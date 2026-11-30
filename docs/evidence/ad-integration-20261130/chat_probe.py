"""Actual current /chat with real local routing and explicitly synthetic auxiliary reply."""
import json, os, sys, socket, platform, time, importlib, asyncio, hashlib
from pathlib import Path
from types import SimpleNamespace
from contextlib import ExitStack
from unittest.mock import patch
from datetime import datetime, timezone
from uuid import uuid4

ROOT=Path(__file__).resolve().parent
SUBJECT=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
PORT=18361
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='synthetic-local-only',OPENAI_BASE_URL='http://127.0.0.1:18361/v1',
    OPENAI_MODEL='local-llama3',OPENAI_AGENT_MODEL='local-llama3',PYTHON_DOTENV_DISABLED='1',
    NOIE_AUTH_ENABLED='true',NOIE_RATE_LIMIT_ENABLED='false',NOIE_LV4_PRODUCTION_ENABLED='false',NOIE_LV4_SHADOW_ENABLED='0')
for key in list(os.environ):
    if any(part in key.upper() for part in ('PROXY','SUPABASE')):os.environ.pop(key,None)
platform.machine=lambda:'AMD64'
SAFE={'model_connections':0,'denied':0}
def guard(event,args):
    bad=False
    if event=='socket.connect':
        bad=args[1]!=('127.0.0.1',PORT)
        if not bad:SAFE['model_connections']+=1
    if event=='socket.getaddrinfo':bad=args[0]!='127.0.0.1' or int(args[1])!=PORT
    if event in ('socket.bind','subprocess.Popen','os.system'):bad=True
    if event=='sqlite3.connect':bad=args[0]!=':memory:'
    if event=='open' and isinstance(args[0],(str,bytes)):
        bad=Path(os.fsdecode(args[0])).name.startswith('.env')
    if bad:SAFE['denied']+=1;raise PermissionError('ISOLATION_DENIED')
sys.addaudithook(guard)
sys.path[:0]=[str(SUBJECT/'backend'),str(SUBJECT/'backend/evals'),str(SUBJECT/'backend/evals/b_reuse'),str(SUBJECT/'backend/evals/c_daily_life')]
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
import httpx
from openai import OpenAI as SDK
import local_model_transport as product_transport
import run_schedule_crud_tests as ram
os.environ.update(OPENAI_API_KEY='synthetic-local-only',NOIE_AUTH_ENABLED='true')
def connect(address,timeout=None,source_address=None,**kwargs):
    if address!=('127.0.0.1',PORT):raise PermissionError('LOCAL_MODEL_ONLY')
    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM);s.settimeout(timeout)
    try:s.connect(address);return s
    except BaseException:s.close();raise
socket.create_connection=connect
from sqlite_fixture import SQLiteSession
from sensitive_consent_tests import MemoryLoop
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select,event,func
from database import Base,get_db
from models import User,Conversation,Message,PlaceEvent,AgentAction,DailyLifeEvent,Recommendation,GoalProgressEvent,ChatRequestRecord
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal
import main
import chat_agent_integration_service as integration
import agent.orchestrator as orchestrator
engine=ram.engine_at('sqlite://',connect_args={'check_same_thread':False},poolclass=ram.StaticPool)
Base.metadata.create_all(engine)
factory=sessionmaker(bind=engine,class_=SQLiteSession,expire_on_commit=False,autoflush=False)
SQL=[]
@event.listens_for(engine,'before_cursor_execute')
def count(conn,cursor,statement,parameters,context,executemany):SQL.append(statement.split()[0])
with factory() as db:
    user=User(name='__ad_real_local__',metadata_={'synthetic':True});db.add(user);db.commit();uid=user.id
    seed_conv=Conversation(user_id=uid,title='identical snapshot',metadata_={});db.add(seed_conv);db.commit();seed_cid=seed_conv.id
with engine.connect() as conn:
    frozen_db=conn.connection.driver_connection.serialize()
SNAPSHOT='snapshot' in sys.argv
principal=AuthPrincipal(uid)
def sessions():
    with factory() as db:yield db
CALLS=[]
MODE='native'
class Local:
    def __new__(cls,**kwargs):
        if MODE=='product':
            return SDK(api_key='synthetic-local-only',base_url='http://127.0.0.1:18361/v1',max_retries=0,timeout=60,
                http_client=httpx.Client(trust_env=False,follow_redirects=False))
        return super().__new__(cls)
    def __init__(self,**kwargs):self.responses=self
    def close(self):pass
    def create(self,**kwargs):
        spec=kwargs['text']['format']
        body=kwargs if MODE=='native' else dict(model=kwargs['model'],messages=kwargs['input'],
            max_tokens=kwargs['max_output_tokens'],temperature=0,response_format={'type':'json_schema','json_schema':
            {k:spec[k] for k in ('name','schema','strict')}})
        route='/v1/responses' if MODE=='native' else '/v1/chat/completions'
        start=time.perf_counter()
        with httpx.Client(trust_env=False,timeout=60) as client:r=client.post('http://127.0.0.1:18361'+route,json=body)
        CALLS.append({'mode':MODE,'request':kwargs,'http':r.status_code,'body':r.json(),'seconds':time.perf_counter()-start})
        r.raise_for_status()
        value=r.json();choice=value['choices'][0]
        return SimpleNamespace(output_text=choice['message']['content'],status='completed' if choice['finish_reason']=='stop' else 'incomplete',error=None,model=value['model'])
def footprint():
    with factory() as db:
        return {m.__name__:db.scalar(select(func.count()).select_from(m)) for m in
            (PlaceEvent,AgentAction,Recommendation,DailyLifeEvent,GoalProgressEvent)}
RESULTS=[]
with ExitStack() as stack:
    original_transport=product_transport.create_local_chat_response
    def observed(client,**kwargs):
        start=time.perf_counter();record={'mode':'product','request':kwargs};CALLS.append(record)
        try:
            result=original_transport(client,**kwargs)
            record.update(output_text=result.output_text,status=result.status)
            return result
        except Exception as error:
            record['error']=type(error).__name__
            if getattr(error,'response',None) is not None:
                record.update(http=error.response.status_code,body=error.response.json())
            raise
        finally:record['seconds']=time.perf_counter()-start
    stack.enter_context(patch.object(product_transport,'create_local_chat_response',side_effect=observed))
    for name in ('database','chat_persistence_service','chat_agent_integration_service','agent.executor_service','agent.action_service',
        'agent.record_place_event_executor','agent.record_daily_trace_executor','agent.record_emotion_executor','agent.record_body_state_executor',
        'agent.record_cognitive_state_executor','agent.record_dream_goal_executor','agent.record_relationship_event_executor','agent.recommendation_context'):
        module=importlib.import_module(name)
        if hasattr(module,'SessionLocal'):stack.enter_context(patch.object(module,'SessionLocal',factory))
    stack.enter_context(patch.object(orchestrator,'OpenAI',Local))
    for module in (main,integration):stack.enter_context(patch.object(module,'retrieve_relevant_memories_safe',return_value=[]))
    stack.enter_context(patch.object(main,'run_memory_extraction_background',return_value=None))
    stack.enter_context(patch.object(main,'schedule_shadow',return_value=None))
    view={'primary_axis':{'like':'Mid','dislike':'Low'},'emotion_axis':{a:'Low' for a in 'FADJCGTR'},'state_summary':'합성 상태'}
    def analyze(text):return {'input':text,'user_view':view,'admin_view':{'primary_axis':{'like':.4,'dislike':.1},'emotion_axis':{a:.1 for a in 'FADJCGTR'}},'source':'rule_based'},'rule_based'
    stack.enter_context(patch.object(main,'analyze_text',side_effect=analyze))
    stack.enter_context(patch.object(main,'generate_chat_reply_with_openai',return_value='말씀하신 내용을 확인했어요.'))
    stack.enter_context(patch.dict(main.app.dependency_overrides,{get_db:sessions,require_core_principal:lambda:principal,main.resolve_auth_principal:lambda:principal}))
    if SNAPSHOT:
        stack.enter_context(patch.object(orchestrator,'schedule_time_context',return_value=orchestrator.schedule_time_context(datetime(2026,11,30,12,0,tzinfo=timezone.utc))))
    for mode in (('native','product') if SNAPSHOT else (sys.argv[1:] or ('native','bridge'))):
        MODE=mode
        os.environ['NOIE_MODEL_TRANSPORT']='local_chat_completions' if mode=='product' else 'responses'
        if SNAPSHOT:
            with engine.connect() as conn:
                conn.connection.driver_connection.deserialize(frozen_db)
                assert hashlib.sha256(conn.connection.driver_connection.serialize()).digest()==hashlib.sha256(frozen_db).digest()
            cid=seed_cid
        else:
            with factory() as db:
                conv=Conversation(user_id=uid,title=mode,metadata_={});db.add(conv);db.commit();cid=conv.id
        before=footprint();SQL.clear();first=len(CALLS);rid=str(uuid4())
        async def invoke():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://synthetic.invalid') as c:
                return await c.post('/chat',json={'text':'어제 도서관에 다녀왔어.','conversation_id':str(cid),'request_id':rid})
        start=time.perf_counter()
        try:
            response=asyncio.run(invoke(),loop_factory=MemoryLoop)
            sql=len(SQL);after=footprint()
            with factory() as db:
                messages=[{'role':m.role,'content':m.content,'metadata':m.metadata_} for m in db.scalars(select(Message).where(Message.conversation_id==cid))]
                requests=[{'status':r.status,'response':r.response} for r in db.scalars(select(ChatRequestRecord).where(ChatRequestRecord.conversation_id==cid))]
            RESULTS.append({'mode':mode,'expected':'one PlaceEvent visit for 도서관','http':response.status_code,
                'response':response.json(),'before':before,'after':after,'sql':sql,'seconds':time.perf_counter()-start,
                'calls':CALLS[first:],'messages':messages,'requests':requests,
                'status':'PASS' if after['PlaceEvent']-before['PlaceEvent']==1 else 'FAIL',
                'semantic_classification':'NOT_RUN if upstream rejects before generation'})
            if SNAPSHOT:
                index=len(CALLS);SQL.clear()
                replay=asyncio.run(invoke(),loop_factory=MemoryLoop)
                replay_sql=len(SQL)
                RESULTS[-1]['replay']={'http':replay.status_code,'response_equal':replay.json()==response.json(),
                    'model_calls':len(CALLS)-index,'sql':replay_sql,'after':footprint()}
        except Exception as error:
            import traceback
            RESULTS.append({'mode':mode,'harness_error':traceback.format_exc(),'calls':CALLS[first:]})
        (ROOT/('CHAT_SNAPSHOT_RESULTS.json' if SNAPSHOT else ('CHAT_PRODUCT_RESULTS.json' if mode=='product' else 'CHAT_RESULTS.json'))).write_text(json.dumps({'results':RESULTS,'guards':SAFE,
            'same_db_snapshot_sha256':hashlib.sha256(frozen_db).hexdigest() if SNAPSHOT else None,
            'routing_clock':'2026-11-30T12:00:00Z' if SNAPSHOT else 'wall clock',
            'routing_model':'REAL','auxiliary_reply_and_emotion':'SYNTHETIC','db':'isolated SQLite RAM, NOT PostgreSQL'},ensure_ascii=False,indent=2,default=str),encoding='utf8')
        print(mode,{k:RESULTS[-1].get(k) for k in ('http','status','sql','harness_error')},flush=True)
engine.dispose()
