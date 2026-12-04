"""Fresh native PostgreSQL cluster only; never use a service or existing data."""
import argparse
import json
import os
from pathlib import Path
import secrets
import site
import subprocess
import sys
import time

H = Path(__file__).resolve().parent
BIN = H/'distribution/pgsql/bin'
DATA = H/'cluster'
PORT = 15436
DB = 'noie_residual_pg_test'
ROLE = 'noie_residual_admin'
ROOT = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
p = argparse.ArgumentParser()
p.add_argument('mode', choices=['initialize', 'start', 'stop', 'schema'])
a = p.parse_args()
env = {k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
env.update(PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1', OPENAI_API_KEY='')

def run(name, *args):
    if name == 'pg_ctl.exe':
        # Windows server descendants can inherit pipe handles after pg_ctl exits.
        log = H/('pg_ctl-'+str(args[-1])+'.log')
        with log.open('w',encoding='utf8') as output:
            r = subprocess.run([str(BIN/name), *map(str,args)], env=env, stdout=output,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW, timeout=55)
        r.stdout = log.read_text(encoding='utf8',errors='replace')
        r.stderr = r.stdout
    else:
        r = subprocess.run([str(BIN/name), *map(str,args)], env=env, capture_output=True, text=True, encoding='utf8', errors='replace',timeout=90)
    if r.returncode:
        print(json.dumps(dict(program=name, exit=r.returncode, diagnostic=r.stderr[-2500:]), ensure_ascii=True))
        raise RuntimeError('task native binary failed')
    return r.stdout

def private():
    v = json.loads((H/'RUNTIME_PRIVATE.json').read_text())
    assert (v['host'],v['port'],v['database'],v['data']) == ('127.0.0.1',PORT,DB,str(DATA))
    return v

if a.mode == 'initialize':
    assert not DATA.exists(), 'never initialize or overwrite an existing cluster'
    assert run('postgres.exe','--version').strip() == 'postgres (PostgreSQL) 16.15'
    password = secrets.token_urlsafe(40)
    who = subprocess.run(['whoami'],capture_output=True,text=True,check=True).stdout.strip()
    def protect(path):
        subprocess.run(['icacls',str(path),'/inheritance:r','/grant:r',who+':F'],capture_output=True,check=True)
    pw = H/'INIT_PASSWORD.private'
    pw.write_text(password+'\n',encoding='ascii');protect(pw)
    (H/'RUNTIME_PRIVATE.json').write_text(json.dumps(dict(host='127.0.0.1',port=PORT,database=DB,user=ROLE,
        password=password,data=str(DATA),marker='noie-native-pg-20261204-1')),encoding='ascii')
    protect(H/'RUNTIME_PRIVATE.json')
    try:
        run('initdb.exe','-D',DATA,'-U',ROLE,'--pwfile',pw,'--auth=scram-sha-256','--encoding=UTF8','--locale=C')
    finally:
        pw.unlink()
    # Restrict the entire new synthetic cluster, not any pre-existing location.
    subprocess.run(['icacls',str(DATA),'/inheritance:r','/grant:r',who+':(OI)(CI)F'],capture_output=True,check=True)
    print('NATIVE_CLUSTER_INITIALIZED; isolated new data; scram; no service or PATH change')
elif a.mode == 'start':
    v = private()
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1',PORT))
    run('pg_ctl.exe','-D',DATA,'-l',H/'postgres-server.log','-w','-t','40',
        '-o','-h 127.0.0.1 -p 15436 -c password_encryption=scram-sha-256 -c log_connections=off -c log_disconnections=off -c log_statement=none','start')
    print('TASK_NATIVE_SERVER_STARTED loopback15436')
elif a.mode == 'stop':
    private()
    run('pg_ctl.exe','-D',DATA,'-w','-t','30','-m','fast','stop')
    print('TASK_NATIVE_SERVER_STOPPED; synthetic cluster retained')
else:
    v = private()
    import psycopg
    from psycopg import sql
    with psycopg.connect(host=v['host'],port=v['port'],dbname='postgres',user=v['user'],password=v['password'],autocommit=True) as c:
        assert c.execute('select current_user,inet_server_port(),version()').fetchone()[:2] == (ROLE,PORT)
        assert Path(c.execute('show data_directory').fetchone()[0]).resolve() == DATA.resolve()
        if not c.execute('select 1 from pg_database where datname=%s',(DB,)).fetchone():
            c.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(DB)))
    from sqlalchemy.engine import URL
    env['DATABASE_URL'] = URL.create('postgresql+psycopg',username=v['user'],password=v['password'],host=v['host'],port=v['port'],database=DB).render_as_string(hide_password=False)
    code = "import sys,os;sys.path[:0]=[sys.argv[1],sys.argv[3]];import dotenv;dotenv.load_dotenv=lambda *a,**k:False;from alembic.config import Config;from alembic import command;c=Config();c.set_main_option('script_location',sys.argv[2]);command.upgrade(c,'head')"
    r = subprocess.run([sys.executable,'-B','-c',code,str(ROOT/'backend'),str(ROOT/'backend/migrations'),site.getusersitepackages()],env=env,capture_output=True,text=True,encoding='utf8',errors='replace')
    if r.returncode:
        print(r.stderr.replace(v['password'],'[REDACTED]')[-3000:]);raise RuntimeError('new test schema setup failed')
    with psycopg.connect(host=v['host'],port=v['port'],dbname=DB,user=v['user'],password=v['password']) as c:
        version,rev,pid=c.execute('select version(),(select version_num from alembic_version),pg_backend_pid()').fetchone()
        assert 'PostgreSQL 16.15' in version and rev=='20261127_0035'
    (H/'SCHEMA_SETUP.json').write_text(json.dumps(dict(version=version,migration_head=rev,pid=pid,
        database=DB,port=PORT,new_cluster=True,existing_data_accessed=False,
        migration_role='new environment setup only; previous Migration PASS not repeated or recounted'),indent=2),encoding='utf8')
    print('NEW_SYNTHETIC_SCHEMA_READY PostgreSQL16.15 head0035')
