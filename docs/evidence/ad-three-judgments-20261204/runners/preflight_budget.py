"""Free tests of verification bounds; no SDK, credentials or ledger mutation."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import runpy
from types import SimpleNamespace


def main():
    scripts=Path(__file__).resolve().parent
    root=scripts.parents[3]
    ledger_path=root/'docs/evidence/ad-residual-intelligence-20261202/raw/API_LEDGER.json'
    original=ledger_path.read_bytes();ledger=json.loads(original)
    assert len(ledger['attempts'])==576 and sum(r['kind']=='generation' for r in ledger['attempts'])==307
    module=runpy.run_path(str(scripts/'reservation_pool.py'))
    Pool,Stopped,cost=module['ReservationPool'],module['PoolStopped'],module['cost']
    state=copy.deepcopy(ledger);state['halt']=None
    pool=Pool(state,lambda:None);pool.start('offline-approved-shape',27)
    assert pool.active['initial']==dict(requests=54,generations=27,input_tokens=1436672,usd=1.78725888)
    allocation=dict(pool.active['initial'])
    for _ in range(27):
        row=pool.reserve('token_count',524288,0,'offline',0)
        old_tokens,old_cost=row['charged_input_tokens'],row['cost_upper_usd']
        row.update(charged_input_tokens=16384,cost_upper_usd=cost(16384),state='completed')
        pool.refund_known_difference(row,old_tokens,old_cost)
        pool.reserve('generation',17408,8192,'offline',0)['state']='completed'
    try:pool.reserve('token_count',524288,0,'too-many',0)
    except Stopped:pass
    else:raise AssertionError('API cap bypass')
    pool.close()
    pending_state=copy.deepcopy(ledger);pending_state['halt']=None
    pending=Pool(pending_state,lambda:None);pending.start('offline-pending',27)
    pending.reserve('token_count',524288,0,'unknown',0)
    try:pending.close()
    except Stopped:pass
    else:raise AssertionError('unknown reserve released')
    # Exercise the real copied client's input/output checks with an in-memory transport.
    tree=ast.parse((scripts/'base_boundary.py').read_text(encoding='utf8'))
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='LunaClient')
    class Stop(RuntimeError):pass
    calls=[];count=[16385];local={'halt':None}
    fake=SimpleNamespace(responses=SimpleNamespace(create=lambda **kw:calls.append(kw) or SimpleNamespace(
        status='completed',output_text='{}',model='gpt-6-luna',usage=None)))
    scope=dict(STATE=local,MODEL='gpt-6-luna',CONTEXT=1050000,VerificationStopped=Stop,
        count_request=lambda request:count[0],persist=lambda:None,canonical=lambda x:b'fixture',
        hashlib=hashlib,reserve=lambda *a:{},SDK_CLIENT=fake,finish=lambda *a,**k:None,sanitized_error=lambda e:('mock',None))
    exec(compile(ast.Module(body=[cls],type_ignores=[]),'real-client-bound-checks','exec'),scope)
    client=scope['LunaClient']();request=dict(model='gpt-6-luna',input='fixture',max_output_tokens=8192)
    try:client.create(**request)
    except Stop:pass
    else:raise AssertionError('16385 input accepted')
    assert not calls and local['halt']=='approved_16384_input_limit_exceeded'
    local['halt']=None;count[0]=16384
    client.create(**request);assert len(calls)==1
    try:client.create(**dict(request,max_output_tokens=8193))
    except Stop:pass
    else:raise AssertionError('output cap bypass')
    assert len(calls)==1
    assert ledger_path.read_bytes()==original and state['attempts'][0]==ledger['attempts'][0]
    return dict(status='PASS',allocation=allocation,input_16385_blocked_before_generation=True,
        input_16384_allowed=True,output_8193_blocked=True,unknown_usage_not_released=True,
        original_401_preserved=True,ledger_sha256=hashlib.sha256(original).hexdigest(),new_api=0,
        scope='Free in-memory budget/client checks, not actual model intelligence')


if __name__=='__main__':print(json.dumps(main(),indent=2))
