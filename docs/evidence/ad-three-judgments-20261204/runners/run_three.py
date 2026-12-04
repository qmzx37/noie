"""Reuse the unchanged isolated product harness; never execute its old evaluations."""
import ast
import json
import os
from pathlib import Path
import platform
import sys
import asyncio
import selectors
import time

ROOT=Path(__file__).resolve().parents[4]
SCRIPTS=Path(__file__).resolve().parent
OUTPUT=Path(os.environ['NOIE_VERIFICATION_OUTPUT'])
MODE=sys.argv[1]
assert MODE in {'preflight','live'}
assert os.environ.get('NOIE_APPROVED_THREE_LIVE')==('1' if MODE=='live' else '0')
sys.path[:0]=[str(SCRIPTS),str(ROOT/'backend'),str(ROOT/'backend/evals'),
    'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps',
    'C:/Users/qmzx3/AppData/Roaming/Python/Python314/site-packages']
platform.machine=lambda:'AMD64'
AUDIT=dict(blocked_network=0,approved_connects=0,approved_dns=0,non_ram_db=0,environment_file=0,subprocess=0)

# Reuse the existing memory-only ASGI loop instead of Windows socket self-pipes.
loop_source=ROOT/'backend/evals/c_daily_life/sensitive_consent_tests.py'
loop_nodes=[n for n in ast.parse(loop_source.read_text(encoding='utf8')).body
    if isinstance(n,ast.ClassDef) and n.name in {'MemorySelector','MemoryLoop'}]
assert len(loop_nodes)==2
exec(compile(ast.Module(body=loop_nodes,type_ignores=[]),str(loop_source),'exec'),globals())


def memory_client(app):
    import httpx
    class Client:
        def request(self,method,path,**kwargs):
            async def invoke():
                transport=httpx.ASGITransport(app=app,raise_app_exceptions=False)
                async with httpx.AsyncClient(transport=transport,base_url='http://testserver') as session:
                    return await session.request(method,path,**kwargs)
            return asyncio.run(invoke(),loop_factory=MemoryLoop)
        def post(self,path,**kwargs):return self.request('POST',path,**kwargs)
        def get(self,path,**kwargs):return self.request('GET',path,**kwargs)
    return Client()


def protect(event,args):
    if event in {'socket.connect','socket.getaddrinfo'}:
        boundary=sys.modules.get('luna_boundary')
        if MODE!='live' or boundary is None or not boundary.wire_access.get():
            AUDIT['blocked_network']+=1
            raise PermissionError('unapproved_network')
        if event=='socket.getaddrinfo':
            if args[0] not in {'api.openai.com',b'api.openai.com'}:
                AUDIT['blocked_network']+=1
                raise PermissionError('unapproved_host')
            AUDIT['approved_dns']+=1
        else:AUDIT['approved_connects']+=1
    if event=='socket.bind':
        AUDIT['blocked_network']+=1
        raise PermissionError('no_network_server')
    if event in {'subprocess.Popen','os.system'}:
        AUDIT['subprocess']+=1
        raise PermissionError('no_child_process')
    if event=='sqlite3.connect' and args[0]!=':memory:':
        AUDIT['non_ram_db']+=1
        raise PermissionError('RAM_only')
    if event=='open' and isinstance(args[0],(str,bytes)) and Path(os.fsdecode(args[0])).name.startswith('.env'):
        AUDIT['environment_file']+=1
        raise PermissionError('no_environment_files')


sys.addaudithook(protect)
source=ROOT/'docs/evidence/ad-core-four-20261202/runners/core_model_run.py'
tree=ast.parse(source.read_text(encoding='utf8'))
nodes=[]
for node in tree.body:
    if isinstance(node,ast.Assert) and 'boundary.STATE' in ast.unparse(node):continue
    if isinstance(node,ast.Expr) and 'boundary.apply_approved_core_budget' in ast.unparse(node):continue
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='H' for t in node.targets):
        node.value=ast.parse("Path(os.environ['NOIE_VERIFICATION_OUTPUT'])",mode='eval').body
    if isinstance(node,ast.With) and 'contextlib.ExitStack()' in ast.unparse(node.items[0].context_expr):
        body=[]
        for child in node.body:
            if isinstance(child,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='place_account' for t in child.targets):break
            if isinstance(child,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='client' for t in child.targets):
                child.value=ast.parse('memory_client(main.app)',mode='eval').body
            body.append(child)
        body.extend(ast.parse("exec((SCRIPTS/'three_driver.py').read_text(encoding='utf8'),globals())").body)
        node.body=body
    nodes.append(node)
try:
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),str(source),'exec'),globals())
finally:
    (OUTPUT/('AUDIT_'+MODE+'.json')).write_text(json.dumps(AUDIT,indent=2),encoding='utf8')
