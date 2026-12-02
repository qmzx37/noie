"""Actual current RAM/ASGI for Chrome; captured Recommendation boundary or controlled Memory profile.
No live model transport, operating DB, persisted auth or external endpoint.
"""
import json,os,site,sys,traceback
from pathlib import Path
from unittest.mock import patch
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
sys.path[:0]=[str(H/'deps'),'C:/Users/qmzx3/AppData/Roaming/Python/Python314/site-packages',str(R/'backend/evals')]
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True);(OUT/'results').mkdir()
MODE=sys.argv[2]
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT),NOIE_CHAT_RECOVERY_ENABLED='1')
wire=sys.stdout;sys.stdout=sys.stderr
def emit(value):wire.write(json.dumps(value,default=str)+'\n');wire.flush()
def serve(c,h):
    from sqlalchemy import event
    from models import Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Message,Memory,MemoryEvidence
    from memory_schemas import SelectedMemory
    from memory_use_policy_service import bind_provenance
    calls=[];observed=[];memories=[]
    if MODE=='Memory':
        text='사용자는 조용한 공간에서 글을 쓰는 것을 선호한다고 명시했다. 도서관의 현재 혼잡도나 영업시간은 확인되지 않았다.'
        mid=c.message(text)
        with c.factory() as db:
            row=Memory(user_id=c.uid,kind='preference',content=text,metadata_={});db.add(row);db.flush()
            db.add(MemoryEvidence(memory_id=row.id,message_id=mid));db.flush();bind_provenance(db,row);db.commit();ident=row.id
        memories=[SelectedMemory(memory_id=ident,content=text,relevance=.95,confidence=.95,reason='Source-bound writing preference',evidence_message_ids=frozenset({mid}))]
    ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
    captured=next(json.loads(r['output_text']) for r in ledger['attempts'] if r['index']==115)
    def audit():
        return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),
            progress=len(c.rows(GoalProgressEvent)),assistants=len([r for r in c.rows(Message) if r.role=='assistant']),models=len(calls),
            actions=[dict(tool=a.tool_name,status=a.status,result=a.result) for a in c.rows(AgentAction)])
    emit(dict(ready=True,owner=str(c.uid),conversation=str(c.cid),mode=MODE,
        model_scope='captured actual generation115 Recommendation replay; other models controlled' if MODE=='Question' else 'controlled typed Memory candidate; NOT independent actual IC01 model PASS'))
    for line in sys.stdin:
        try:
            item=json.loads(line)
            if item['op']=='stop':emit(dict(stopped=True));break
            if item['op']=='audit':emit(audit());continue
            sql=[]
            def count(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
            event.listen(c.engine,'before_cursor_execute',count)
            try:
                if item['method']=='POST' and item['path']=='/chat':
                    def writer(data):
                        if MODE=='Question':value=captured
                        else:
                            refs=[e['evidence_ref'] for e in data['recommendation_evidence']]
                            value=dict(needs_action=True,actions=[],used_evidence_refs=refs,needs_user_input=False,input_question=None,future_work=None,
                                joint=dict(version='joint-judgment-v1',choices=[dict(operation=op,place=None,object_ref=None,
                                    activity=dict(category='writing',minutes=n),context_refs=[r for r in refs if r!='current'])
                                    for op,n in [('start_activity',20),('prepare_activity',5)]],comparison='alternatives'))
                        calls.append(dict(input=data,output=value));return value
                    body=item['body'];data=h['structured'](c,body['text'],writer,body=body,memories=memories);status=200
                    observed.append(calls[-1:])
                else:
                    res=c.call(item['method'],item['path'],item.get('body'));status=res.status_code;data=res.json()
            finally:event.remove(c.engine,'before_cursor_execute',count)
            emit(dict(status=status,body=data,SQL=len(sql),DML=sum(v in ('INSERT','UPDATE','DELETE') for v in sql),models=len(calls),observed=observed[-1:]))
        except Exception:emit(dict(error=True,traceback=traceback.format_exc()))
    c.expected_recommendations=len(c.rows(Recommendation))
sys.argv=[sys.argv[0],'--child',str(OUT),str(R),'WEB']
from d2_object_acceptance_tests import run
from d3_current_utterance_tests import cases
raise SystemExit(run(lambda previous,env:cases(previous,{**env,'current_extension':lambda h:dict(WEB=lambda c:serve(c,h))})))
