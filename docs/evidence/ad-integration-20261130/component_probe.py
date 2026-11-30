"""Real model, existing product prompts/validation, explicit component-only scope."""
import os,sys,json,time,hashlib
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
SUBJECT=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='synthetic-local-only',OPENAI_BASE_URL='http://127.0.0.1:18361/v1',
    OPENAI_MODEL='local-llama3',OPENAI_MEMORY_MODEL='local-llama3',PYTHON_DOTENV_DISABLED='1',
    NOIE_MODEL_TRANSPORT='local_chat_completions')
for key in list(os.environ):
    if any(k in key.upper() for k in ('PROXY','SUPABASE')):os.environ.pop(key,None)
def guard(event,args):
    bad=event in ('socket.bind','subprocess.Popen','os.system','sqlite3.connect')
    if event=='socket.connect':bad=args[1]!=('127.0.0.1',18361)
    if event=='socket.getaddrinfo':bad=args[0]!='127.0.0.1' or int(args[1])!=18361
    if event=='open' and isinstance(args[0],(str,bytes)):bad=Path(os.fsdecode(args[0])).name.startswith('.env')
    if bad:raise PermissionError('LOCAL_MODEL_NO_DB_ONLY')
sys.addaudithook(guard)
sys.path.insert(0,str(SUBJECT/'backend'))
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
import local_model_transport as transport
import agent.orchestrator
import memory_retriever as memory
import openai_analyzer as emotion
from memory_schemas import MemoryRetrievalCandidate
plan=json.loads((ROOT/'COMPONENT_FREEZE.json').read_text(encoding='utf8'))
calls=[];results=[]
original=transport.create_local_chat_response
def observed(client,**kwargs):
    row={'request':kwargs};calls.append(row);start=time.perf_counter()
    try:
        result=original(client,**kwargs)
        row.update(output=result.output_text,status=result.status,usage=None if result.usage is None else vars(result.usage))
        return result
    except Exception as error:row['error']=type(error).__name__;raise
    finally:row['seconds']=time.perf_counter()-start
with patch.object(transport,'create_local_chat_response',side_effect=observed):
    first=len(calls)
    try:
        candidates=[MemoryRetrievalCandidate.model_validate(row) for row in plan['candidates']]
        raw=memory.select_relevant_memories(plan['query'],candidates)
        resolved=memory.resolve_selected_memories(raw,candidates)
        ids={str(row.memory_id) for row in resolved}
        good={plan['candidates'][0]['memory_id'],plan['candidates'][4]['memory_id']}
        results.append({'id':'MC01','raw':raw,'resolved':[row.model_dump(mode='json') for row in resolved],
            'status':'PASS' if ids and ids<=good else 'FAIL','calls':calls[first:]})
    except Exception as error:results.append({'id':'MC01','status':'FAIL','error':repr(error),'calls':calls[first:]})
    first=len(calls)
    try:
        result=emotion.analyze_with_openai(plan['emotion_probe']['text'])
        results.append({'id':'EC01','status':'PASS_SCHEMA_ONLY','result':result.model_dump(mode='json'),'calls':calls[first:]})
    except Exception as error:results.append({'id':'EC01','status':'FAIL','error':repr(error),'calls':calls[first:]})
(ROOT/'COMPONENT_RESULTS.json').write_text(json.dumps({'freeze_sha256':hashlib.sha256((ROOT/'COMPONENT_FREEZE.json').read_bytes()).hexdigest(),
    'scope':'real model product component; no DB /chat or final personalized answer', 'results':results},ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps([{k:v for k,v in row.items() if k not in ('calls','raw','resolved','result')} for row in results],ensure_ascii=False),flush=True)
