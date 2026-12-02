"""One approved project/model/origin, durable pre-dispatch caps, no credential logs."""
import hashlib,json,os,threading,time,winreg
from pathlib import Path
import httpx
from openai import OpenAI as SDK

HERE=Path(__file__).resolve().parent
LEDGER=HERE/'API_LEDGER.json'
MODEL='gpt-6-luna'
CONTEXT=1050000
LOCK=threading.RLock()

class VerificationStopped(RuntimeError):pass

def user_value(name):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment') as key:
        value,_=winreg.QueryValueEx(key,name)
    if not isinstance(value,str) or not value.strip():raise VerificationStopped('dedicated_credential_missing')
    return value.strip()

KEY=user_value('NOIE_INTEGRATION_OPENAI_API_KEY')
PROJECT=user_value('NOIE_INTEGRATION_OPENAI_PROJECT')
if not KEY.startswith('sk-') or any(c.isspace() for c in KEY):raise VerificationStopped('dedicated_key_format_invalid')
if not PROJECT.startswith('proj_'):raise VerificationStopped('dedicated_project_shape_invalid')
STATE=json.loads(LEDGER.read_text(encoding='utf8')) if LEDGER.exists() else {'model':MODEL,'attempts':[],
    'caps':{'requests':96,'input_tokens':2000000,'usd':2.0,'output_per_call':8192},
    'price_reference':'https://developers.openai.com/api/docs/models/gpt-6-luna',
    'standard_per_million':{'input':.1,'cache_read':.01,'cache_write':.125,'output':.5},
    'reserve_policy':'Conservative input plus all cache writes, full reasoning/output reservation, long-context2x/1.5x, regional1.1x and Fast2x even though default global Standard is requested. Count requests charged conservatively too.',
    'dedicated_credentials':'Windows User exact NOIE_INTEGRATION_* only; no fallback',
    'sdk_retries':0,'store':False,'count_cache':{}}

def persist():
    LEDGER.write_text(json.dumps(STATE,ensure_ascii=False,indent=2),encoding='utf8')


def apply_approved_core_budget():
    with LOCK:
        assert len(STATE['attempts'])==92
        assert STATE['halt']=='approved_input_reservation_limit_reached'
        assert STATE['caps']==dict(requests=96,input_tokens=2000000,usd=2.0,output_per_call=8192)
        assert sum(a['charged_input_tokens'] for a in STATE['attempts'])==1477698
        assert STATE['attempts'][0]['http']==401 and STATE['attempts'][0]['charged_input_tokens']==1050000
        STATE.setdefault('approval_events',[]).append(dict(scope='user-approved core four 2026-12-02',
            starting_requests=92,starting_generations=39,old_caps=dict(STATE['caps']),
            old_unknown_reservation_retained=True,prior_halt=STATE['halt']))
        STATE['caps']=dict(requests=160,input_tokens=2500000,usd=3.0,output_per_call=8192)
        STATE['halt']=None
        persist()

def reserve(kind,tokens,output,request_hash):
    # Worst official billing factors, including both input and cache writes.
    cost=(tokens*(.1+.125)*2+output*.5*1.5)*1.1*2/1000000
    with LOCK:
        caps=STATE['caps']
        if (len(STATE['attempts'])>=caps['requests'] or sum(a['charged_input_tokens'] for a in STATE['attempts'])+tokens>caps['input_tokens']
            or sum(a['cost_upper_usd'] for a in STATE['attempts'])+cost>caps['usd']):
            STATE['halt']='approved_cumulative_cap_reached';persist()
            raise VerificationStopped('approved_cap_would_be_exceeded')
        row=dict(index=len(STATE['attempts'])+1,kind=kind,request_sha256=request_hash,
            charged_input_tokens=tokens,reserved_output_tokens=output,cost_upper_usd=cost,
            state='reserved_before_dispatch',started_at=time.time())
        STATE['attempts'].append(row);persist()
        return row

def finish(row,*,tokens=None,usage=None,error=None,http=None):
    with LOCK:
        row.update(seconds=time.time()-row['started_at'],state='completed' if error is None else 'failed',http=http)
        if error:row['error']=error
        if tokens is not None:
            assert isinstance(tokens,int) and 0<=tokens<=row['charged_input_tokens']
            row['charged_input_tokens']=tokens
        if usage is not None:
            row['usage']=usage
            used=usage.get('input_tokens',row['charged_input_tokens'])
            out=usage.get('output_tokens',row['reserved_output_tokens'])
            if used>row['charged_input_tokens'] or out>row['reserved_output_tokens']:
                STATE['halt']='provider_usage_exceeds_reserved_contract';persist()
                raise VerificationStopped('provider_usage_exceeds_reserved_contract')
            row['charged_input_tokens']=used
            row['cost_upper_usd']=(used*(.1+.125)*2+out*.5*1.5)*1.1*2/1000000
            cached=(usage.get('input_tokens_details') or {}).get('cached_tokens',0) or 0
            row['standard_usage_cost_excluding_unreported_cache_writes_usd']=((used-cached)*.1+cached*.01+out*.5)/1000000
        elif tokens is not None:
            row['cost_upper_usd']=tokens*(.1+.125)*2*1.1*2/1000000
        persist()

def wire_guard(request):
    if (request.url.scheme!='https' or request.url.host!='api.openai.com' or request.url.port not in (None,443)
        or request.url.path not in ('/v1/responses','/v1/responses/input_tokens') or request.method!='POST'):
        raise VerificationStopped('unapproved_api_destination')

SDK_CLIENT=SDK(api_key=KEY,project=PROJECT,organization='',base_url='https://api.openai.com/v1',
    max_retries=0,timeout=60,http_client=httpx.Client(trust_env=False,follow_redirects=False,
        event_hooks={'request':[wire_guard]}))

def sanitized_error(error):
    # Never stringify SDK exceptions: they can include a partial key or auth body.
    return type(error).__name__,getattr(error,'status_code',None)

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()

def count_request(request):
    if STATE.get('halt'):raise VerificationStopped('previous_boundary_halt')
    if request.get('model')!=MODEL:raise VerificationStopped('unapproved_model')
    body={k:v for k,v in request.items() if k in ('model','input','instructions','text','reasoning')}
    if len(canonical(body))>131072:raise VerificationStopped('product_input_byte_cap_exceeded')
    inputs=body.get('input')
    if not (isinstance(inputs,str) or isinstance(inputs,list) and all(
        isinstance(m,dict) and isinstance(m.get('content'),str) for m in inputs)):
        raise VerificationStopped('text_only_count_preflight_required')
    digest=hashlib.sha256(canonical(body)).hexdigest()
    if digest in STATE['count_cache']:return STATE['count_cache'][digest]
    # Fixed conservative reservation for byte-capped text-only requests, not a
    # measured token count. Successful preflight always replaces it with the
    # provider's exact count; the original failed full-context reservation stays.
    row=reserve('token_count',524288,0,digest)
    try:
        response=SDK_CLIENT.responses.input_tokens.count(**body)
        n=response.input_tokens
        finish(row,tokens=n,http=200)
        with LOCK:STATE['count_cache'][digest]=n;persist()
        return n
    except Exception as error:
        name,status=sanitized_error(error);finish(row,error=name,http=status)
        if status in (401,403,404,429):STATE['halt']='model_or_project_access_unavailable';persist()
        raise VerificationStopped('token_count_failed:'+name) from None

class LunaClient:
    max_retries=0
    def __init__(self,**kwargs):self.responses=self
    def with_options(self,**kwargs):
        if kwargs.get('max_retries',0)!=0:raise VerificationStopped('automatic_retry_forbidden')
        return self
    def close(self):pass
    def create(self,**request):
        if STATE.get('halt'):raise VerificationStopped('previous_boundary_halt')
        if request.get('model')!=MODEL:raise VerificationStopped('unapproved_model')
        if any(request.get(k) for k in ('tools','previous_response_id','conversation','background','stream')):
            raise VerificationStopped('unapproved_model_tool_or_history')
        if request.get('store') is True:raise VerificationStopped('store_true_forbidden')
        request=dict(request,store=False,service_tier='default')
        output=request.get('max_output_tokens')
        if type(output) is not int or not 16<=output<=8192:raise VerificationStopped('output_cap_invalid')
        n=count_request(request)
        if n+output>CONTEXT:raise VerificationStopped('actual_input_output_exceeds_context')
        digest=hashlib.sha256(canonical(request)).hexdigest()
        row=reserve('generation',n+1024,output,digest)
        row['counted_input_tokens']=n;row['request']=request;persist()
        try:
            response=SDK_CLIENT.responses.create(**request)
            usage=response.usage.model_dump(mode='json') if response.usage is not None else None
            row.update(output_text=response.output_text,status=response.status,response_model=response.model)
            finish(row,usage=usage,http=200)
            return response
        except Exception as error:
            name,status=sanitized_error(error);finish(row,error=name,http=status)
            if status in (400,401,403,404,429):STATE['halt']='model_or_project_access_or_request_unavailable';persist()
            raise VerificationStopped('approved_model_request_failed:'+name) from None

def summary():
    a=STATE['attempts']
    return dict(requests=len(a),generations=sum(x['kind']=='generation' for x in a),
        input_tokens_counted_or_reserved=sum(x['charged_input_tokens'] for x in a),
        cost_upper_usd=sum(x['cost_upper_usd'] for x in a),halt=STATE.get('halt'))
