"""All three requests reserved before any transmission; exact existing transport controls."""
import hashlib,json,sys
from pathlib import Path
H=Path(__file__).resolve().parent
plan=json.loads((H/'AB_PLAN.json').read_text(encoding='utf8'))
assert hashlib.sha256((H/'API_LEDGER.json').read_bytes()).hexdigest()==plan['predecessor_sha256']
import luna_boundary as boundary
assert len(boundary.STATE['attempts'])==153 and not boundary.STATE['halt']
assert boundary.STATE['caps']==dict(requests=160,input_tokens=2500000,usd=3.0,output_per_call=8192)
def count_body(r):return {k:v for k,v in r.items() if k in ('model','input','instructions','text','reasoning')}
requests=plan['requests']
for r in requests.values():
    assert r['model']==boundary.MODEL and r['max_output_tokens']==8192 and r['store'] is False
    assert not any(r.get(k) for k in ('tools','previous_response_id','conversation','background','stream'))
    assert len(boundary.canonical(count_body(r)))<=131072
before=boundary.summary()
rows=[]
with boundary.LOCK:
    assert len(boundary.STATE['attempts'])+3<=160
    assert sum(r['charged_input_tokens'] for r in boundary.STATE['attempts'])+sum(x['tokens'] for x in plan['reservations'])<=2500000
    assert sum(r['cost_upper_usd'] for r in boundary.STATE['attempts'])+plan['whole_batch_max_reserved_usd']<=3
    boundary.STATE.setdefault('boundary_batches',[]).append(dict(scope='A/B state controlled boundary',requests=3,fully_reserved_before_dispatch=True))
    for x in plan['reservations']:
        r=requests[x['label'][0]]
        row=boundary.reserve(x['kind'],x['tokens'],x['output'],hashlib.sha256(boundary.canonical(count_body(r) if x['kind']=='token_count' else r)).hexdigest())
        row['batch_label']=x['label'];rows.append(row)
    boundary.persist()
out=dict(scope=plan['scope'],before=before,outputs={},rubric=plan['rubric_not_sent_to_model'])
def save():
    out['after']=boundary.summary();(H/'AB_RESULTS.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
try:
    count=boundary.SDK_CLIENT.responses.input_tokens.count(**count_body(requests['A']))
    n=count.input_tokens
    assert type(n) is int and n+1024<=rows[1]['charged_input_tokens'] and n+8192<=boundary.CONTEXT
    boundary.finish(rows[0],tokens=n,http=200)
    for label,row in zip(('A','B'),rows[1:]):
        request=requests[label]
        row.update(request=request,counted_input_tokens=n if label=='A' else 11608);boundary.persist()
        res=boundary.SDK_CLIENT.responses.create(**request)
        usage=res.usage.model_dump(mode='json') if res.usage is not None else None
        row.update(output_text=res.output_text,status=res.status,response_model=res.model)
        boundary.finish(row,usage=usage,http=200)
        out['outputs'][label]=dict(output=res.output_text,status=res.status,usage=usage,index=row['index'])
        save()
        assert res.status=='completed'
except Exception as error:
    name,status=boundary.sanitized_error(error)
    active=next((r for r in rows if r['state']=='reserved_before_dispatch'),None)
    if active:boundary.finish(active,error=name,http=status)
    boundary.STATE['halt']='boundary_batch_stopped';boundary.persist()
    out['error']=dict(type=name,http=status);save();raise SystemExit(1)
finally:
    save();boundary.SDK_CLIENT.close()
print(json.dumps(out['after']),flush=True)
