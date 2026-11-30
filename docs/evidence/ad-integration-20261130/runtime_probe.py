"""Task-local, loopback-only runtime checks; never modifies a product prompt."""
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parent
SUBJECT = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
URL = 'http://127.0.0.1:18361'
os.environ.update(DATABASE_URL='', OPENAI_API_KEY='synthetic-local-only',
    OPENAI_BASE_URL=URL+'/v1', OPENAI_MODEL='local-llama3', OPENAI_AGENT_MODEL='local-llama3',
    PYTHON_DOTENV_DISABLED='1', NOIE_AUTH_ENABLED='true', NOIE_RATE_LIMIT_ENABLED='false',
    NOIE_LV4_PRODUCTION_ENABLED='false', NOIE_LV4_SHADOW_ENABLED='0')
for key in list(os.environ):
    if any(part in key.upper() for part in ('PROXY', 'SUPABASE')):
        os.environ.pop(key, None)

def guard(event, args):
    if event == 'socket.connect' and args[1] != ('127.0.0.1', 18361):
        raise PermissionError('LOOPBACK_MODEL_ONLY')
    if event == 'socket.getaddrinfo' and (args[0] != '127.0.0.1' or int(args[1]) != 18361):
        raise PermissionError('LOOPBACK_MODEL_ONLY')
    if event in ('socket.bind', 'subprocess.Popen', 'os.system'):
        raise PermissionError('NO_OTHER_SERVER_OR_PROCESS')
    if event == 'sqlite3.connect' and args[0] != ':memory:':
        raise PermissionError('RAM_ONLY')
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(os.fsdecode(args[0])).name.startswith('.env'):
        raise PermissionError('NO_ENV_FILES')

sys.addaudithook(guard)
sys.path[:0] = [str(SUBJECT/'backend')]
import dotenv
dotenv.load_dotenv = lambda *a, **k: False
import httpx
from types import SimpleNamespace
from unittest.mock import patch
from agent import orchestrator

OUT = {'subject':str(SUBJECT), 'endpoint':URL, 'full_product_input_unchanged':True}
def save():
    (ROOT/'RUNTIME_RESULTS.json').write_text(json.dumps(OUT, ensure_ascii=False, indent=2), encoding='utf8')

with httpx.Client(trust_env=False, timeout=60) as http:
    OUT['health'] = http.get(URL+'/health').json()
    OUT['props'] = http.get(URL+'/props').json()
    OUT['models'] = http.get(URL+'/v1/models').json()
    smoke = dict(model='local-llama3', messages=[{'role':'user','content':'Return JSON with ok=true.'}],
        temperature=0, seed=1729, max_tokens=32,
        response_format={'type':'json_schema','json_schema':{'name':'smoke','strict':True,
            'schema':{'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}}})
    start=time.perf_counter(); r=http.post(URL+'/v1/chat/completions', json=smoke)
    OUT['smoke']={'http':r.status_code,'body':r.json(),'seconds':time.perf_counter()-start}
    r=http.post(URL+'/v1/responses',json={'model':'local-llama3','input':'Return ok.','max_output_tokens':32})
    OUT['native_responses']={'http':r.status_code,'body':r.json()}

    class Capture:
        responses=None
        def __init__(self, **kw): self.responses=self
        def create(self, **kw):
            OUT['routing_request']=kw
            raise RuntimeError('CAPTURE_ONLY')
    with patch.object(orchestrator,'OpenAI',Capture):
        try: orchestrator.orchestrate_with_openai('어제 도서관에 다녀왔어.')
        except RuntimeError: pass
    request=OUT['routing_request']
    translated={'model':request['model'],'messages':request['input'],
        'max_tokens':request['max_output_tokens'],'temperature':0,
        'response_format':{'type':'json_schema','json_schema':{
            key:request['text']['format'][key] for key in ('name','schema','strict')}}}
    OUT['translation_limits']={'changes':['Responses input->messages','text.format->response_format.json_schema',
        'max_output_tokens->max_tokens'], 'truncation':False, 'production_adapter':False}
    r=http.post(URL+'/apply-template',json={'messages':request['input'],'add_generation_prompt':True})
    OUT['template_http']=r.status_code
    if r.status_code==200:
        prompt=r.json()['prompt']
        tok=http.post(URL+'/tokenize',json={'content':prompt,'add_special':False}).json()
        OUT['routing_input_tokens']=len(tok['tokens'])
        OUT['routing_input_sha256']=hashlib.sha256(prompt.encode()).hexdigest()
    start=time.perf_counter(); r=http.post(URL+'/v1/chat/completions',json=translated)
    OUT['full_routing_chat_completion']={'http':r.status_code,'body':r.json(),'seconds':time.perf_counter()-start}
    save()
print(json.dumps({k:OUT.get(k) for k in ('health','routing_input_tokens','native_responses','full_routing_chat_completion')},ensure_ascii=False))
