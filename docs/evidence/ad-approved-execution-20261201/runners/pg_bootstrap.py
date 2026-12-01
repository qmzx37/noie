"""Approved disposable PostgreSQL only; never log credentials or remove resources."""
import json, os, secrets, socket, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
NAME = 'noie-ad-pg-20261130'
NETWORK, VOLUME = NAME + '-net', NAME + '-data'
IMAGE = 'sha256:721873c34ceb9f8d8fc265984940dc982404c105f19ad51be9fdc5970a6080ea'
DBS = ['noie_ad_integration_clean', 'noie_ad_integration_upgrade33']
MARKER = secrets.token_hex(12)
OUT = {'marker': MARKER, 'databases': DBS, 'image': IMAGE, 'steps': []}

def docker(*args, env=None):
    p = subprocess.run(['docker', '--context', 'desktop-linux', *args], env=env,
                       capture_output=True, text=True, encoding='utf8')
    if p.returncode:
        raise RuntimeError('Docker command failed: ' + args[0])
    return p.stdout.strip()

def save():
    (HERE/'PG_BOOTSTRAP.json').write_text(json.dumps(OUT, indent=2), encoding='utf8')

started = False
try:
    context = json.loads(docker('context', 'inspect', 'desktop-linux'))[0]
    assert context['Endpoints']['docker']['Host'] == 'npipe:////./pipe/dockerDesktopLinuxEngine'
    assert not docker('ps', '-a', '--filter', f'name=^/{NAME}$', '--format', '{{.ID}}'), 'container collision'
    assert not docker('volume', 'ls', '--filter', f'name=^{VOLUME}$', '--format', '{{.Name}}'), 'volume collision'
    assert not docker('network', 'ls', '--filter', f'name=^{NETWORK}$', '--format', '{{.Name}}'), 'network collision'
    s = socket.socket(); s.bind(('127.0.0.1', 15432)); s.close()
    info = json.loads(docker('image', 'inspect', IMAGE))[0]
    assert info['Id'] == IMAGE and 'postgres@'+IMAGE in info['RepoDigests']
    OUT['image_digests'] = info['RepoDigests']
    OUT['context_host'] = context['Endpoints']['docker']['Host']
    OUT['preflight'] = 'PASS'
    label = 'noie.approved-execution=' + MARKER
    OUT['network_id'] = docker('network', 'create', '--internal', '--label', label, NETWORK)
    docker('volume', 'create', '--label', label, VOLUME)
    password = secrets.token_urlsafe(36)
    user = 'noie_integration_' + secrets.token_hex(4)
    child = dict(os.environ, POSTGRES_PASSWORD=password, POSTGRES_USER=user, POSTGRES_DB=DBS[0])
    OUT['container_id'] = docker('run', '-d', '--pull=never', '--name', NAME, '--label', label,
        '--network', NETWORK, '-p', '127.0.0.1:15432:5432', '-v', VOLUME+':/var/lib/postgresql/data',
        '-e', 'POSTGRES_PASSWORD', '-e', 'POSTGRES_USER', '-e', 'POSTGRES_DB', IMAGE, env=child)
    started = True
    import psycopg
    params = dict(host='127.0.0.1', port=15432, user=user, password=password, dbname=DBS[0], connect_timeout=2)
    for attempt in range(45):
        try:
            conn = psycopg.connect(**params, autocommit=True); break
        except psycopg.OperationalError:
            time.sleep(1)
    else:
        raise RuntimeError('test PostgreSQL did not become ready')
    with conn:
        actual = conn.execute('select current_database(), inet_server_addr()::text, inet_server_port(), version(), pg_backend_pid()').fetchone()
        assert actual[0] == DBS[0] and actual[2] == 5432
        OUT['server'] = dict(zip(('database','container_address','container_port','version','pid'), actual))
        from psycopg import sql
        conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(DBS[1])))
    private = HERE/'PG_RUNTIME_PRIVATE.json'
    private.write_text(json.dumps(dict(params, marker=MARKER, container=NAME)), encoding='utf8')
    account = subprocess.run(['whoami'], capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(['icacls', str(private), '/inheritance:r', '/grant:r', account+':F'], capture_output=True, check=True)
    OUT['credential_file'] = 'task-local ACL-restricted runtime file; excluded from evidence/Git'
    save()
    p = subprocess.run([sys.executable, str(HERE/'pg_verify.py')], cwd=ROOT)
    OUT['verification_exit'] = p.returncode
except Exception as error:
    OUT['error_type'] = type(error).__name__
    OUT['status'] = 'HOLD'
    # Exception messages may contain connection credentials; do not serialize them.
finally:
    if started:
        try:
            docker('stop', '--time', '15', NAME)
            OUT['task_container_stopped'] = True
        except Exception:
            OUT['task_container_stopped'] = False
    OUT['resources_deleted'] = False
    save()
    print(json.dumps(OUT, indent=2))
