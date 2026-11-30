import os,sys,json,time
from pathlib import Path
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',NOIE_MODEL_TRANSPORT='local_chat_completions')
sys.path.insert(0,'C:/Users/qmzx3/noie-worktrees/ad-integration-20261130/backend')
from openai import OpenAI
from resource_budget import create_model_response,model_budget_scope
root=Path(__file__).resolve().parent
request={'model':'local-llama3','input':[{'role':'user','content':'Return JSON with ok=true.'}],
    'max_output_tokens':32,'text':{'format':{'type':'json_schema','name':'smoke','strict':True,
        'schema':{'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}}}}
start=time.perf_counter()
with OpenAI(api_key='synthetic-do-not-forward',base_url='http://127.0.0.1:18361/v1',max_retries=0) as client:
    with model_budget_scope() as budget:
        response=create_model_response(client,**request)
        out={'status':'PASS' if json.loads(response.output_text)=={'ok':True} else 'FAIL',
            'request':request,'output':response.output_text,'response_status':response.status,'usage':vars(response.usage),
            'reserved_calls':budget.calls,'reserved_output_tokens':budget.output_tokens,'seconds':time.perf_counter()-start}
(root/'FINAL_TRANSPORT_SMOKE.json').write_text(json.dumps(out,indent=2),encoding='utf8')
print(json.dumps(out))
