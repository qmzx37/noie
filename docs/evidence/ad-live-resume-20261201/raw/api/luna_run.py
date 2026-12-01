"""Approved actual model, exact frozen component inputs and product prompt profiles."""
import contextlib,hashlib,importlib,json,os,platform,socket,sys,time
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
ROOT=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',OPENAI_API_KEY='isolated-boundary-only',
    NOIE_MODEL_TRANSPORT='responses',OPENAI_MODEL='gpt-6-luna',OPENAI_AGENT_MODEL='gpt-6-luna',OPENAI_MEMORY_MODEL='gpt-6-luna')
for name in list(os.environ):
    if any(x in name.upper() for x in ('PROXY','SUPABASE')) or name in ('OPENAI_BASE_URL','OPENAI_ORG_ID','OPENAI_PROJECT_ID'):
        os.environ.pop(name,None)
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'backend/evals')]
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
platform.machine=lambda:'AMD64'
import luna_boundary as boundary
if '--resume-corrected-credential' in sys.argv:
    assert boundary.STATE.get('halt')=='model_or_project_access_unavailable'
    assert boundary.STATE['attempts'][-1]['http']==401
    boundary.STATE.pop('halt')
    boundary.STATE.setdefault('resume_events',[]).append(dict(reason='user-confirmed dedicated key replacement',
        prior_attempts=len(boundary.STATE['attempts']),time=time.time(),old_failed_reservation_retained=True))
    boundary.STATE['count_preflight_reservation']='Fixed524288 token upper reservation for text-only product requests with131072-byte hard cap; NOT a token measurement. Actual counts come only from API. Original failed1050000 reservation unchanged.'
    boundary.persist()
RESULT={'model':'gpt-6-luna','data':'synthetic only; original component freeze retained','profiles':[],'cases':[]}
def save():
    RESULT['budget']=boundary.summary()
    (HERE/'LUNA_RESULTS.json').write_text(json.dumps(RESULT,ensure_ascii=False,indent=2,default=str),encoding='utf8')
def check(name,fn):
    before=len(boundary.STATE['attempts']);start=time.perf_counter()
    try:
        observed=fn();RESULT['cases'].append(dict(id=name,status='PASS',observed=observed))
    except Exception as e:
        RESULT['cases'].append(dict(id=name,status='FAIL',error=type(e).__name__,safe_reason=str(e) if isinstance(e,boundary.VerificationStopped) else None))
    RESULT['cases'][-1].update(seconds=time.perf_counter()-start,api_attempts=len(boundary.STATE['attempts'])-before)
    save();print(name,RESULT['cases'][-1]['status'],flush=True)
    return RESULT['cases'][-1]['status']=='PASS'

class Captured(RuntimeError):pass
class Capture:
    max_retries=0
    def __init__(self):self.responses=self;self.requests=[]
    def with_options(self,**kw):return self
    def close(self):pass
    def create(self,**request):self.requests.append(request);raise Captured()

import agent.orchestrator
import run_luna_live_release_tests as profiles
REQUESTS=[]
for role in profiles.EFFORT:
    case=profiles.LunaLiveReleaseTests();case.setUp();capture=Capture()
    try:
        case.sdk(capture)
        try:profiles.invoke(role)
        except Exception:pass
        assert len(capture.requests)==1,'profile capture missing or unexpected fanout'
        REQUESTS.append((role,capture.requests[0]))
    finally:case.doCleanups()

try:
    for role,request in REQUESTS:
        tokens=boundary.count_request(request)
        cap=request['max_output_tokens']
        assert tokens+cap<=boundary.CONTEXT
        RESULT['profiles'].append(dict(role=role,input_tokens=tokens,output_reserved=cap,total=tokens+cap,
            context=boundary.CONTEXT,scope='representative existing product profile, not arbitrary future DB history',
            request_sha256=hashlib.sha256(boundary.canonical(request)).hexdigest()))
        save();print('PROFILE',role,tokens,flush=True)
    RESULT['access']='token-count endpoint authorized for exact dedicated project and model'
except Exception as e:
    RESULT['access']='HOLD';RESULT['preflight_error']=dict(type=type(e).__name__,reason=str(e) if isinstance(e,boundary.VerificationStopped) else None)
    save();print('PREFLIGHT_BLOCKED',type(e).__name__,flush=True);sys.exit(0)

client=boundary.LunaClient()
def smoke():
    r=client.create(model=boundary.MODEL,input=[{'role':'user','content':'합성 검증입니다. status는 ok로 답하세요.'}],
        reasoning={'effort':'low'},max_output_tokens=2048,text={'format':dict(type='json_schema',name='integration_smoke',strict=True,
            schema={'type':'object','properties':{'status':{'type':'string','enum':['ok']}},'required':['status'],'additionalProperties':False})})
    assert r.status=='completed' and json.loads(r.output_text)=={'status':'ok'}
    return dict(model=r.model,output=json.loads(r.output_text),usage=r.usage.model_dump(mode='json'))
if not check('LUNA-ACCESS-STRUCTURED-SMOKE',smoke):sys.exit(0)

plan_path=ROOT/'docs/evidence/ad-integration-20261130/COMPONENT_FREEZE.json'
plan=json.loads(plan_path.read_text(encoding='utf8'))
RESULT['freeze_sha256']=hashlib.sha256(plan_path.read_bytes()).hexdigest()
with contextlib.ExitStack() as stack:
    stack.enter_context(patch('openai.OpenAI',boundary.LunaClient))
    for module in profiles.MODULES:
        mod=importlib.import_module(module)
        if hasattr(mod,'OpenAI'):stack.enter_context(patch.object(mod,'OpenAI',boundary.LunaClient))
    os.environ.update(OPENAI_API_KEY='isolated-boundary-only',OPENAI_MODEL='gpt-6-luna',OPENAI_AGENT_MODEL='gpt-6-luna',OPENAI_MEMORY_MODEL='gpt-6-luna')
    def memory():
        import memory_retriever
        from memory_schemas import MemoryRetrievalCandidate
        candidates=[MemoryRetrievalCandidate.model_validate(x) for x in plan['candidates']]
        raw=memory_retriever.select_relevant_memories(plan['query'],candidates)
        resolved=memory_retriever.resolve_selected_memories(raw,candidates)
        ids={str(x.memory_id) for x in resolved};good={plan['candidates'][0]['memory_id'],plan['candidates'][4]['memory_id']}
        observed=dict(query=plan['query'],raw=raw,resolved=[x.model_dump(mode='json') for x in resolved],
                      expected='nonempty subset of original 21/25; original threshold .55 and TopK4')
        RESULT['memory_observed']=observed
        assert ids and ids<=good
        return observed
    check('MC01-ORIGINAL-MEMORY',memory)
    def emotion():
        import openai_analyzer
        value=openai_analyzer.analyze_with_openai(plan['emotion_probe']['text'])
        RESULT['emotion_observed']=value
        axes=value['emotion_axis']
        assert axes['J']>.2 and axes['T']>.2
        assert all(axes[a]<.7 for a in 'FADC')
        assert isinstance(value['state_summary'],str) and value['state_summary'].strip()
        return dict(value=value,semantic_scope='original joy/tension, unsupported strong F/A/D/C excluded; human summary review separate')
    check('EC01-ORIGINAL-EMOTION',emotion)
    try:
        import luna_chat_tests
        luna_chat_tests.run(RESULT,check,boundary)
    except Exception as e:
        RESULT['chat_harness_error']=dict(type=type(e).__name__)
save()
print(json.dumps(boundary.summary()),flush=True)
