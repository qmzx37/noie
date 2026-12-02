"""Actual RAM/ASGI with captured Recommendation output; no new model/API."""
import json,os,site,sys
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
sys.path[:0]=['C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps',site.getusersitepackages(),str(R/'backend/evals')]
OUT=H/'replay';OUT.mkdir();(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT))
captured=json.loads((H/'CAPTURED_REQUESTS.json').read_text(encoding='utf8'))
actual=json.loads((H/'MEMORY_RESULTS.json').read_text(encoding='utf8'))
question=json.loads(captured['R']['request']['input'][1]['content'])['current_user_utterance']
def cases(previous,env):
    from d3_current_utterance_tests import cases as current
    def extend(h):
        def replay(c,label):
            from models import Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Memory
            from memory_schemas import MemoryCreate,SelectedMemory
            from memory_service import create_memory
            text=captured[label]['source']['content'];mid=c.message(text)
            with c.factory() as db:
                row=create_memory(db,MemoryCreate(user_id=c.uid,content=text,kind='experience',importance=70,confidence=.9,evidence_message_ids=[mid]));ident=row.id
            memory=SelectedMemory(memory_id=ident,content=text,relevance=.95,confidence=.9,reason='Captured boundary replay control',evidence_message_ids=frozenset({mid}))
            calls=[]
            def writer(data):
                calls.append(data);return json.loads(actual['outputs'][label]['output'])
            value=h['structured'](c,question,writer,memories=[memory])
            count=len(c.rows(Recommendation));c.expected_recommendations=count
            c.assertEqual(c.rows(DailyLifeEvent),[]);c.assertEqual(c.rows(GoalProgressEvent),[])
            c.assertEqual(len(c.rows(AgentAction)),count)
            if label=='R':
                c.assertEqual(count,1);c.assertIn('조용한 공간',value['reply']);c.assertIn('원고',value['reply'])
                c.assertNotIn('보류',value['reply'])
            else:
                c.assertNotIn(text,value['reply'])
                if count==0:c.assertIn('보류',value['reply'])
            before=c.fingerprint();model_count=len(calls)
            again=h['structured'](c,question,writer,memories=[memory],body=dict(text=question,conversation_id=str(c.cid),request_id=value['request_id']))
            c.assertEqual(value,again);c.assertEqual(c.fingerprint(),before);c.assertEqual(len(calls),model_count)
            c.observations.append(dict(arm=label,scope='captured actual Recommendation output through actual current /chat, other models controlled',
                final=value,selected_memory_sources=[e for e in calls[0]['recommendation_evidence'] if e['source_type']=='memory'],
                counts=dict(recommendation=count,actions=len(c.rows(AgentAction)),daily=0,goal_progress=0),
                model_callbacks=len(calls),new_callbacks_on_replay=0,stored_memory_id=str(ident),
                original_IC01_two_alternatives='FAIL; model generated one option, not rewritten'))
        return dict(RP_R=lambda c:replay(c,'R'),RP_I=lambda c:replay(c,'I'))
    return current(previous,{**env,'current_extension':extend})
sys.argv=[sys.argv[0],'--child',str(OUT),str(R),'RP_R','RP_I']
from d2_object_acceptance_tests import run
raise SystemExit(run(cases))
