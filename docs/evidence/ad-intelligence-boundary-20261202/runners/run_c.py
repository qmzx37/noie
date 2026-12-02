"""One C generation and token preflight, both reserved before dispatch."""
import hashlib,json
from pathlib import Path
H=Path(__file__).resolve().parent
request=json.loads((H/'C_REQUEST.json').read_text(encoding='utf8'))
import luna_boundary as boundary
assert len(boundary.STATE['attempts'])==156 and not boundary.STATE['halt']
body={k:v for k,v in request.items() if k in ('model','input','instructions','text','reasoning')}
assert request['model']==boundary.MODEL and request['max_output_tokens']==8192 and request['store'] is False
assert len(boundary.canonical(body))<=131072
before=boundary.summary();rows=[]
with boundary.LOCK:
    assert len(boundary.STATE['attempts'])+2<=160
    assert before['input_tokens_counted_or_reserved']+524288+32768<=2500000
    maximum=lambda t,o:(t*.45+o*.75)*2.2/1000000
    assert before['cost_upper_usd']+maximum(524288,0)+maximum(32768,8192)<=3
    boundary.STATE['boundary_batches'].append(dict(scope='C scoped role prefix only',requests=2,fully_reserved_before_dispatch=True))
    rows=[boundary.reserve('token_count',524288,0,hashlib.sha256(boundary.canonical(body)).hexdigest()),
        boundary.reserve('generation',32768,8192,hashlib.sha256(boundary.canonical(request)).hexdigest())]
    for r,label in zip(rows,('C-count','C-generation')):r['batch_label']=label
    boundary.persist()
out=dict(before=before,scope='one actual modified Recommendation adapter boundary, not full /chat or release acceptance')
try:
    response=boundary.SDK_CLIENT.responses.input_tokens.count(**body);n=response.input_tokens
    assert type(n) is int and n+1024<=32768
    boundary.finish(rows[0],tokens=n,http=200)
    rows[1].update(request=request,counted_input_tokens=n);boundary.persist()
    value=boundary.SDK_CLIENT.responses.create(**request)
    usage=value.usage.model_dump(mode='json') if value.usage is not None else None
    rows[1].update(output_text=value.output_text,status=value.status,response_model=value.model)
    boundary.finish(rows[1],usage=usage,http=200)
    out.update(output=value.output_text,status=value.status,index=rows[1]['index'],usage=usage)
except Exception as error:
    name,status=boundary.sanitized_error(error)
    active=next((r for r in rows if r['state']=='reserved_before_dispatch'),None)
    if active:boundary.finish(active,error=name,http=status)
    boundary.STATE['halt']='boundary_batch_stopped';boundary.persist();out['error']=dict(type=name,http=status)
finally:
    out['after']=boundary.summary();(H/'C_RESULTS.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    boundary.SDK_CLIENT.close()
print(json.dumps(out['after']),flush=True)
raise SystemExit(int('error' in out))
