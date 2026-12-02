"""Two actual generations/four API requests, all budgeted before first transmission."""
import hashlib,json
from pathlib import Path
H=Path(__file__).resolve().parent
plan=json.loads((H/'BATCH_PLAN.json').read_text(encoding='utf8'))
assert hashlib.sha256((H/'API_LEDGER.json').read_bytes()).hexdigest()==plan['predecessor_sha256']
import luna_boundary as boundary
assert len(boundary.STATE['attempts'])==160
assert boundary.STATE['halt']=='approved_cumulative_request_limit_reached'
assert boundary.STATE['caps']==dict(requests=160,input_tokens=2500000,usd=3.0,output_per_call=8192)
boundary.STATE.setdefault('approval_events',[]).append(dict(scope='User-approved IC01 two-arm complete batch, 2026-12-02',
    old_caps=dict(boundary.STATE['caps']),new_caps=plan['approved_caps'],starting_requests=160,original_401_reservation_retained=True))
boundary.STATE['caps']=plan['approved_caps'];boundary.STATE['halt']=None;boundary.persist()
def body(r):return {k:v for k,v in r.items() if k in ('model','input','instructions','text','reasoning')}
for request in plan['requests'].values():
    assert request['model']==boundary.MODEL and request['max_output_tokens']==8192 and request['store'] is False
    assert not any(request.get(k) for k in ('tools','previous_response_id','conversation','background','stream'))
    assert len(boundary.canonical(body(request)))<=131072
before=boundary.summary();rows={}
with boundary.LOCK:
    assert len(boundary.STATE['attempts'])+4<=164
    assert before['input_tokens_counted_or_reserved']+plan['whole_batch_input_reserved']<=3000000
    assert before['cost_upper_usd']+plan['whole_batch_usd_reserved']<=3
    boundary.STATE.setdefault('boundary_batches',[]).append(dict(scope='IC01 R/I',requests=4,fully_reserved_before_dispatch=True,
        reserved_input=plan['whole_batch_input_reserved'],reserved_usd=plan['whole_batch_usd_reserved']))
    for item in plan['reservations']:
        request=plan['requests'][item['arm']]
        hash_value=hashlib.sha256(boundary.canonical(body(request) if item['kind']=='token_count' else request)).hexdigest()
        row=boundary.reserve(item['kind'],item['tokens'],item['output'],hash_value)
        row['batch_label']=item['label'];rows[item['label']]=row
    boundary.persist()
    (H/'PRE_DISPATCH_RESERVATIONS.json').write_text(json.dumps(boundary.STATE,ensure_ascii=False,indent=2),encoding='utf8')
out=dict(before=before,scope='actual current adapter two-arm boundary, no full /chat or independent actual review models',outputs={})
active=None
def save():
    out['after']=boundary.summary();(H/'MEMORY_RESULTS.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
try:
    for label in ('R','I'):
        request=plan['requests'][label]
        active=rows[label+'-token_count']
        count=boundary.SDK_CLIENT.responses.input_tokens.count(**body(request));n=count.input_tokens
        assert type(n) is int and n+1024<=16384
        boundary.finish(active,tokens=n,http=200)
        active=rows[label+'-generation'];active.update(request=request,counted_input_tokens=n);boundary.persist()
        response=boundary.SDK_CLIENT.responses.create(**request)
        usage=response.usage.model_dump(mode='json') if response.usage is not None else None
        active.update(output_text=response.output_text,status=response.status,response_model=response.model)
        boundary.finish(active,usage=usage,http=200)
        out['outputs'][label]=dict(output=response.output_text,status=response.status,usage=usage,index=active['index'],semantic_review='PENDING')
        save();assert response.status=='completed'
except Exception as error:
    name,status=boundary.sanitized_error(error)
    if active and active['state']=='reserved_before_dispatch':boundary.finish(active,error=name,http=status)
    boundary.STATE['halt']='approved_memory_batch_stopped';boundary.persist()
    out['error']=dict(type=name,http=status);save();raise SystemExit(1)
finally:
    if not out.get('error'):
        boundary.STATE['halt']='approved_memory_batch_complete_no_more_calls';boundary.persist()
    save();boundary.SDK_CLIENT.close()
print(json.dumps(out['after']),flush=True)
