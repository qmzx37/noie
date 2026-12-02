"""Source-bound two-arm model boundary preparation; RAM only, no API."""
import json,os,site,sys
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
sys.path[:0]=['C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps',site.getusersitepackages(),str(R/'backend/evals')]
OUT=H/'capture-valid';OUT.mkdir();(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT),OPENAI_MODEL='gpt-6-luna',OPENAI_AGENT_MODEL='gpt-6-luna',NOIE_MODEL_TRANSPORT='responses')
source=R/'docs/evidence/ad-intelligence-boundary-20261202'
old=json.loads((source/'raw/API_LEDGER.json').read_text(encoding='utf8'))
payload=json.loads(old['attempts'][128]['request']['input'][1]['content'])
question=payload['current_user_utterance']
related=next(e['summary'] for e in payload['recommendation_evidence'] if e['evidence_ref']=='memory_0')
arms=dict(R=related,I='사용자는 도서관에서 대출 기간을 문의했다고 보고했다.')

def capture(c):
    from types import SimpleNamespace
    from models import Message,Memory,MemoryEvidence,Recommendation,AgentAction
    from memory_schemas import MemoryCreate,SelectedMemory
    from memory_service import create_memory
    from memory_use_policy_service import use_selected
    from private_model_access import private_model_access_scope
    from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter
    from agent.lv4.recommendation_context import RecommendationContext,MemoryContext
    from agent.lv4.schemas import OpinionEvidence
    result={}
    current=c.message(question)
    for label,text in arms.items():
        mid=c.message(text)
        with c.factory() as db:
            row=create_memory(db,MemoryCreate(user_id=c.uid,content=text,kind='experience',importance=70,confidence=.9,evidence_message_ids=[mid]))
            ident=row.id
        selected=SelectedMemory(memory_id=ident,content=text,relevance=.95,confidence=.9,reason='Frozen counterfactual boundary fixture, not a retrieval-score result',evidence_message_ids=frozenset({mid}))
        def permitted():
            with c.factory() as db:
                values=use_selected(db,c.uid,[selected],'RECOMMENDATION')
                c.assertEqual(len(values),1);c.assertEqual(values[0].content,text)
                c.assertEqual(db.get(Memory,ident).user_id,c.uid)
                c.assertEqual(db.get(Message,mid).role,'user')
            return values[0]
        allowed=permitted();requests=[]
        class Client:
            def __init__(self):self.responses=self
            def create(self,**kw):
                requests.append(kw)
                return SimpleNamespace(status='completed',output_text=json.dumps(dict(needs_action=False,actions=[],
                    used_evidence_refs=['current'],needs_user_input=False,input_question=None,future_work=None)))
        context=RecommendationContext(current_utterance=question,reference_time=payload['reference_time'],
            memories=[MemoryContext(content=allowed.content,relevance=.95,confidence=.9)])
        evidence=[OpinionEvidence(source_type='utterance',summary=question,evidence_ref='current'),
            OpinionEvidence(source_type='memory',summary=allowed.content,evidence_ref='memory_0')]
        with private_model_access_scope(lambda:permitted()):OpenAIRecommendationAdapter(Client())(context,evidence)
        c.assertEqual(len(requests),1)
        result[label]=dict(request=dict(requests[0],store=False,service_tier='default'),
            source=dict(owner=str(c.uid),conversation=str(c.cid),current_message=str(current),memory=str(ident),evidence_message=str(mid),
                content=text,stored_memory_count=len(c.rows(Memory)),permission='existing use_selected(RECOMMENDATION) rechecked before and after capture'))
    c.assertEqual(c.rows(Recommendation),[]);c.assertEqual(c.rows(AgentAction),[])
    a=result['R']['request'];b=result['I']['request']
    c.assertEqual(a['input'][0],b['input'][0]);c.assertEqual(a['text'],b['text'])
    x=json.loads(a['input'][1]['content']);y=json.loads(b['input'][1]['content'])
    c.assertEqual(x['current_user_utterance'],y['current_user_utterance']);c.assertEqual(x['reference_time'],y['reference_time'])
    changes=[]
    def compare(a,b,path=''):
        if type(a)!=type(b):changes.append(path);return
        if isinstance(a,dict):
            c.assertEqual(set(a),set(b))
            for k in a:compare(a[k],b[k],path+'/'+str(k))
        elif isinstance(a,list):
            c.assertEqual(len(a),len(b))
            for i,(u,v) in enumerate(zip(a,b)):compare(u,v,path+'/'+str(i))
        elif a!=b:changes.append(path)
    compare(x,y)
    c.assertEqual(set(changes),{'/recommendation_evidence/1/summary','/review_facts/0/value'})
    c.assertEqual(x['review_facts'][0]['subject_ref'],'memory_0')
    result['controls']=dict(exact_schema=True,exact_system=True,exact_question=True,exact_reference_time=True,changed_payload_paths=changes,
        model='gpt-6-luna',reasoning='medium',output8192=True,scope='negative-control source deliberately supplied to adapter; not a new retrieval benchmark or full /chat')
    (H/'CAPTURED_REQUESTS.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    c.observations.append(dict(scope='actual Memory service/source/permission then current adapter capture; no API',arms={k:v['source'] for k,v in result.items() if k in arms},controls=result['controls']))

sys.argv=[sys.argv[0],'--child',str(OUT),str(R),'PREPARE']
from d2_object_acceptance_tests import run
raise SystemExit(run(lambda previous,env:dict(PREPARE=capture)))
