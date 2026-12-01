"""Actual PostgreSQL migration and product tests; all data is synthetic."""
import contextlib, hashlib, importlib, json, os, sys, time, traceback
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
PRIVATE = json.loads((Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-approved-execution-20261201-1')/'PG_RUNTIME_PRIVATE.json').read_text())
assert PRIVATE['host'] == '127.0.0.1' and PRIVATE['port'] == 15432
DBS = ['noie_ad_integration_clean', 'noie_ad_integration_upgrade33']
os.environ.update(DATABASE_URL='', PYTHON_DOTENV_DISABLED='1', OPENAI_API_KEY='',
                  NOIE_AUTH_ENABLED='false', NOIE_RATE_LIMIT_ENABLED='false',
                  NOIE_LV4_PRODUCTION_ENABLED='false', NOIE_LV4_SHADOW_ENABLED='0')
for name in list(os.environ):
    if any(s in name.upper() for s in ('PROXY','SUPABASE')):
        os.environ.pop(name, None)
sys.path.insert(0, str(ROOT/'backend'))
import dotenv
dotenv.load_dotenv = lambda *a, **k: False
from sqlalchemy import create_engine, text, select, event, func
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from alembic.config import Config
from alembic import command
from alembic.script import ScriptDirectory
import models
RESULT = {'database_kind':'actual PostgreSQL; not RAM/SQLite', 'cases':[], 'model':'SYNTHETIC/NOT_RUN actual model', 'sql':{},
          'connection':'loopback15432 TCP via docker-exec nc; internal network has no native published listener'}

def url(db):
    assert db in DBS
    return URL.create('postgresql+psycopg', username=PRIVATE['user'], password=PRIVATE['password'],
                      host=PRIVATE['host'], port=PRIVATE['port'], database=db)

def engine(db):
    return create_engine(url(db), pool_size=8, max_overflow=8, hide_parameters=True)

def err(e):
    value = str(e).replace(PRIVATE['password'], '[REDACTED]')
    return {'type':type(e).__name__, 'message':value[:3500], 'frames':[
        {'file':Path(x.filename).name,'line':x.lineno,'function':x.name} for x in traceback.extract_tb(e.__traceback__)[-10:]]}

def save():
    (HERE/'PG_RESULTS.json').write_text(json.dumps(RESULT, ensure_ascii=False, indent=2, default=str), encoding='utf8')

def case(name, fn):
    requested=[s.split('=',1)[1] for s in sys.argv if s.startswith('--case=')]
    if requested and name not in requested:return True
    start=time.perf_counter()
    try:
        data=fn() or {}; RESULT['cases'].append({'id':name,'status':'PASS','observed':data,'seconds':time.perf_counter()-start})
    except Exception as e:
        RESULT['cases'].append({'id':name,'status':'FAIL','error':err(e),'seconds':time.perf_counter()-start})
    save(); print(name,RESULT['cases'][-1]['status'],flush=True)
    return RESULT['cases'][-1]['status']=='PASS'

cfg=Config()
cfg.set_main_option('script_location', str(ROOT/'backend/migrations'))
assert ScriptDirectory.from_config(cfg).get_heads()==['20261127_0035']

def migrate(db, rev):
    os.environ['DATABASE_URL']=url(db).render_as_string(hide_password=False)
    command.upgrade(cfg, rev)
    with engine(db).connect() as c:
        return dict(database=c.scalar(text('select current_database()')), revision=c.scalar(text('select version_num from alembic_version')))

def snapshot(db):
    with engine(db).connect() as c:
        names=list(c.scalars(text("select tablename from pg_tables where schemaname='public' and tablename!='alembic_version' order by tablename")))
        return {name:dict(c.execute(text(f'SELECT cast(id as text), md5(row_to_json(snapshot_row.*)::text) FROM "{name}" snapshot_row')).all())
                for name in names if name!='chat_requests'}

def seed33():
    from models import User, Conversation, Message, AgentAction, ObjectIdentity
    factory=sessionmaker(bind=engine(DBS[1]),expire_on_commit=False)
    with factory() as db:
        old=db.scalar(select(User).where(User.name=='__approved_upgrade33_synthetic__'))
        if old is not None:return {'existing_synthetic_fixture_preserved':True}
        u=User(name='__approved_upgrade33_synthetic__',metadata_={'synthetic':True});db.add(u);db.flush()
        c=Conversation(user_id=u.id,title='0033 audit preservation',metadata_={});db.add(c);db.flush()
        m=Message(user_id=u.id,conversation_id=c.id,role='user',content='기존 노트북을 사용하고 있어.',metadata_={'synthetic':True});db.add(m);db.flush()
        a=AgentAction(user_id=u.id,conversation_id=c.id,message_id=m.id,action_id=uuid4(),tool_name='create_object_identity',
            action_type='thing',intent='create_object_identity',mode='execute',status='completed',confidence=.95,
            requires_confirmation=True,execution_order=1,idempotency_key=hashlib.sha256(uuid4().bytes).hexdigest(),
            confirmation_status='confirmed',arguments={},metadata_={'synthetic':'migration-only; not a product flow PASS'})
        db.add(a);db.flush()
        identity=ObjectIdentity(user_id=u.id,agent_action_id=a.id,kind='thing',revision=3)
        db.add(identity);db.commit()
        RESULT['upgrade_fixture']={'user_id':str(u.id),'message_id':str(m.id),'identity_id':str(identity.id),'identity_revision':3}
    return RESULT['upgrade_fixture']

product_only='--product-only' in sys.argv
ok=True if product_only else case('PG-M01-clean-initial-to-0035',lambda:migrate(DBS[0],'20261127_0035'))
up=False if product_only else case('PG-M02-initial-to-0033',lambda:migrate(DBS[1],'20261121_0033'))
if up:
    case('PG-M03-synthetic-0033-source-owner-identity-audit',seed33)
    before=snapshot(DBS[1])
    for rev in ('20261127_0034','20261127_0035'):
        if not case('PG-M04-upgrade-'+rev,lambda rev=rev:migrate(DBS[1],rev)):break
        after=snapshot(DBS[1])
        case('PG-preserve-'+rev,lambda:preserved(before,after)) if 'preserved' in globals() else None
        unchanged=all(all(after.get(t,{}).get(k)==v for k,v in rows.items()) for t,rows in before.items())
        RESULT['cases'].append({'id':'PG-preserve-'+rev,'status':'PASS' if unchanged else 'FAIL','observed':{'existing_rows_identical':unchanged,'existing_row_count':sum(map(len,before.values()))}})
        save()
if ok:
    os.environ['DATABASE_URL']=url(DBS[0]).render_as_string(hide_password=False)
    # Product modules must first import against the approved clean database.
    import database
    database.engine=engine(DBS[0]);database.SessionLocal=sessionmaker(bind=database.engine,autoflush=False,expire_on_commit=False)
    try:
        import pg_product_tests
        pg_product_tests.run(RESULT,case,database.engine,database.SessionLocal)
    except Exception as e:
        RESULT['product_runner_error']=err(e)
    finally:
        database.engine.dispose()
save()
