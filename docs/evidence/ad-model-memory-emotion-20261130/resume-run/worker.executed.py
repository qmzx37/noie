"""Original product component probes and tokenizer accounting, no DB/production/network."""
import ast,hashlib,json,os,sys,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
REPO=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
URL='http://127.0.0.1:18362'
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='synthetic-local-only',OPENAI_BASE_URL=URL+'/v1',
    OPENAI_MODEL='local-llama3',OPENAI_MEMORY_MODEL='local-llama3',OPENAI_AGENT_MODEL='local-llama3',
    NOIE_MODEL_TRANSPORT='local_chat_completions',PYTHON_DOTENV_DISABLED='1')
def guard(event,args):
    bad=event in ('socket.bind','subprocess.Popen','os.system','sqlite3.connect')
    if event=='socket.connect':bad=args[1]!=('127.0.0.1',18362)
    if event=='socket.getaddrinfo':bad=args[0]!='127.0.0.1' or int(args[1])!=18362
    if event=='open' and isinstance(args[0],(str,bytes)):bad=Path(os.fsdecode(args[0])).name.startswith('.env')
    if bad:raise PermissionError('LOCAL_MODEL_COMPONENTS_ONLY')
sys.addaudithook(guard)
sys.path.insert(0,str(REPO/'backend'))
import dotenv
dotenv.load_dotenv=lambda *a,**kw:False
import httpx
import agent.orchestrator
import memory_retriever as memory
import openai_analyzer as emotion
import local_model_transport as transport
from memory_schemas import MemoryRetrievalCandidate
original=json.loads((REPO/'docs/evidence/ad-integration-20261130/COMPONENT_FREEZE.json').read_text(encoding='utf8'))
plan=json.loads((ROOT/'FREEZE.json').read_text(encoding='utf8'))
calls=[];results=[]
def save():
    (ROOT/'RESULTS.json').write_text(json.dumps({'results':results,'calls':calls,'model':'actual installed Llama3, not synthetic',
        'sql':0,'full_product_chat':'NOT_RUN if routing context not supported'},ensure_ascii=False,indent=2),encoding='utf8')
implementation=transport.create_local_chat_response
def observed(client,**request):
    row={'request':request};calls.append(row);start=time.perf_counter()
    try:
        response=implementation(client,**request)
        row.update(output=response.output_text,status=response.status,usage=None if response.usage is None else vars(response.usage))
        return response
    except Exception as error:
        row['error']=type(error).__name__
        raise
    finally:row['seconds']=time.perf_counter()-start
with patch.object(transport,'create_local_chat_response',side_effect=observed):
    if plan.get('reused_product_results'):
        previous=json.loads(Path(plan['reused_product_results']).read_text(encoding='utf8'))
        calls.append(previous['calls'][0])
        results.append({**previous['results'][0],'reused_from':plan['reused_product_results']})
    else:
        start=time.perf_counter();print('EC_PRODUCT cold-prefix, unchanged60s contract',flush=True)
        try:
            value=emotion.analyze_with_openai(original['emotion_probe']['text'])
            results.append({'id':'EC_PRODUCT','status':'PASS_SCHEMA','result':value.model_dump(mode='json'),'seconds':time.perf_counter()-start})
        except Exception as error:results.append({'id':'EC_PRODUCT','status':'FAIL','error':type(error).__name__,'seconds':time.perf_counter()-start})
    emotion_request=calls[0]['request'];save()
    print('EC_PRODUCT',results[-1]['status'],round(results[-1]['seconds'],3),flush=True)

    # Runtime diagnosis only: exact text/schema/cap, explicit cold prompt, bounded180s.
    print('EC_DIAGNOSTIC start; not a product timeout change',flush=True)
    spec=emotion_request['text']['format']
    body={'model':emotion_request['model'],'messages':emotion_request['input'],'max_tokens':emotion_request['max_output_tokens'],
        'response_format':{'type':'json_schema','json_schema':{k:v for k,v in spec.items() if k!='type'}},'cache_prompt':False}
    row={'id':'EC_DIAGNOSTIC','timeout':180,'cache_prompt':False,'request':body};start=time.perf_counter()
    try:
        with httpx.Client(trust_env=False,timeout=180,follow_redirects=False) as client:r=client.post(URL+'/v1/chat/completions',json=body)
        row.update(http=r.status_code,body=r.json());r.raise_for_status()
        choice=r.json()['choices'][0]
        parsed=json.loads(choice['message']['content'])
        checked=emotion.normalize_result(parsed)
        row.update(status='PASS_SCHEMA' if choice['finish_reason']=='stop' else 'FAIL_INCOMPLETE',result=checked.model_dump(mode='json'))
    except Exception as error:row.update(status='FAIL',error=repr(error))
    row['seconds']=time.perf_counter()-start;results.append(row);save()
    print('EC_DIAGNOSTIC',row['status'],round(row['seconds'],3),flush=True)

    candidates=[MemoryRetrievalCandidate.model_validate(item) for item in original['candidates']]
    good={original['candidates'][i]['memory_id'] for i in (0,4)}
    for case in plan['memory_runs']:
        start=time.perf_counter();index=len(calls);query=original['query'] if case.get('query_source')=='original' else case['query']
        row={'id':case['id'],'query':query,'assertion':case['expected']}
        try:
            raw=memory.select_relevant_memories(query,candidates)
            resolved=memory.resolve_selected_memories(raw,candidates)
            ids={str(item.memory_id) for item in resolved}
            row.update(raw=raw,resolved=[item.model_dump(mode='json') for item in resolved],status='PASS' if ids and ids<=good else 'FAIL')
        except Exception as error:row.update(status='FAIL',error=repr(error))
        row.update(seconds=time.perf_counter()-start,calls=list(range(index,len(calls))));results.append(row);save()
        print(case['id'],row['status'],round(row['seconds'],3),flush=True)

print('Token accounting, no further semantic generations',flush=True)
with httpx.Client(trust_env=False,timeout=60,follow_redirects=False) as client:
    def tokens(text):
        r=client.post(URL+'/tokenize',json={'content':text,'add_special':False});r.raise_for_status();return len(r.json()['tokens'])
    def formatted(request):
        r=client.post(URL+'/apply-template',json={'messages':request['input'],'add_generation_prompt':True});r.raise_for_status()
        return r.json()['prompt']
    def measure(request):
        prompt=formatted(request);payload=json.loads(request['input'][1]['content']) if request['input'][1]['content'].startswith('{') else None
        schema=request['text']['format']['schema']
        return {'system':{'chars':len(request['input'][0]['content']),'tokens':tokens(request['input'][0]['content'])},
            'user_message_tokens':tokens(request['input'][1]['content']),
            'user_payload_fields':None if payload is None else {key:{'tokens_standalone':tokens(json.dumps(value,ensure_ascii=False)),
                'bytes':len(json.dumps(value,ensure_ascii=False).encode())} for key,value in payload.items()},
            'output_schema_document_tokens':tokens(json.dumps(schema,ensure_ascii=False,separators=(',',':'))),
            'template_prompt_tokens_no_extra_bos':tokens(prompt),'plain_message_content_tokens':tokens(''.join(item['content'] for item in request['input'])),
            'output_reserved':request['max_output_tokens'],'prompt_and_reserved':tokens(prompt)+request['max_output_tokens'],
            'request_sha256':hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
            'caveat':'Standalone counts are not additive; schema is transmitted as grammar, not assumed model-visible prompt text'}
    routing=json.loads((REPO/'docs/evidence/ad-integration-20261130/MODEL_REQUEST.json').read_text(encoding='utf8'))
    accounting={'routing':measure(routing),'emotion':measure(emotion_request),'memory':measure(calls[-1]['request']),
        'props':client.get(URL+'/props').json(),'routing_capacity_probes':[]}
    for include_schema in (False,True):
        body={'model':routing['model'],'messages':routing['input'],'max_tokens':routing['max_output_tokens']}
        if include_schema:
            spec=routing['text']['format'];body['response_format']={'type':'json_schema','json_schema':{k:v for k,v in spec.items() if k!='type'}}
        r=client.post(URL+'/v1/chat/completions',json=body)
        accounting['routing_capacity_probes'].append({'schema_present':include_schema,'http':r.status_code,'body':r.json()})
    (ROOT/'TOKEN_ACCOUNTING.json').write_text(json.dumps(accounting,ensure_ascii=False,indent=2),encoding='utf8')
print('Worker complete; full /chat semantics not attempted beyond demonstrated capacity',flush=True)
