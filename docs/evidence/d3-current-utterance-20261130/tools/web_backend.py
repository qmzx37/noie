"""Synthetic owner, actual current RAM/ASGI candidate and production adapters."""
import sys,os,json,traceback
from pathlib import Path
from unittest.mock import patch
SUBJECT=Path(r'C:\Users\qmzx3\noie-worktrees\d3-resumed-20261129')
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True);(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT))
sys.path.insert(0,str(SUBJECT/'backend/evals'));protocol=sys.stdout;sys.stdout=sys.stderr
def emit(value):protocol.write(json.dumps(value,ensure_ascii=True,default=str)+'\n');protocol.flush()
def extension(previous,env):
    from d3_current_utterance_tests import cases
    return cases(previous,{**env,'current_extension':web_cases})
def web_cases(h):
    def web(c):
        from sqlalchemy import event
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,Memory,Message
        mode='free';last=None;records=[]
        def audit():
            return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),
                progress=len(c.rows(GoalProgressEvent)),memory=len(c.rows(Memory)),actions=[dict(id=str(a.id),tool=a.tool_name,
                status=a.status,attempt_count=a.attempt_count) for a in c.rows(AgentAction)])
        call=c.call
        def observed(*a,**kw):
            nonlocal last
            last=call(*a,**kw);return last
        emit(dict(ready=True,owner=str(c.uid),conversation=str(c.cid),audit=audit()))
        for line in sys.stdin:
            try:
                item=json.loads(line);op=item['op']
                if op=='stop':emit(dict(stopped=True));break
                if op=='audit':emit(audit());continue
                if op=='mode':mode=item['value'];emit(dict(mode=mode));continue
                if op=='invalidate':
                    from uuid import UUID
                    with c.factory() as db:db.get(Message,UUID(item['message_id'])).content='이전 현재 발화 요청은 철회했어.';db.commit()
                    emit(audit());continue
                sql=[]
                def count(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
                event.listen(c.engine,'before_cursor_execute',count)
                try:
                    if item['method']=='POST' and item['path']=='/chat':
                        body=item['body'];q=body['text'];generated=[];graph=None
                        if mode=='independent':
                            first='지금은 2분밖에 없어. 공부를 추천해줘.'
                            graph=dict(version='request-tasks-v2',tasks=[h['h']['task'](q,'first','judge',first),h['h']['task'](q,'second','judge',h['question'])])
                        def writer(data):
                            generated.append(data)
                            if mode=='repair':return h['joint'](data,minutes=60 if len(generated)==1 else 5)
                            if mode=='missing':return h['joint'](data,minutes=None)
                            if mode=='independent' and data['current_user_utterance']!=h['question']:return h['joint'](data,minutes=60,category='study')
                            return h['free'](data)
                        with patch.object(c,'call',side_effect=observed):h['send'](c,q,writer=writer,graph=graph,body=body)
                        response=last
                    else:response=c.call(item['method'],item['path'],item.get('body'))
                finally:event.remove(c.engine,'before_cursor_execute',count)
                value=dict(status=response.status_code,body=response.json(),SQL=len(sql),DML=sum(x in ('INSERT','UPDATE','DELETE') for x in sql))
                records.append(dict(command=item,**value));emit(value)
                (OUT/'ASGI.json').write_text(json.dumps(dict(records=records,observations=c.observations),ensure_ascii=False,indent=2,default=str),'utf8')
            except Exception:emit(dict(error=True,traceback=traceback.format_exc()))
        c.expected_recommendations=len(c.rows(Recommendation))
    return dict(WEB=web)
sys.argv=[sys.argv[0],'--child',str(OUT),str(SUBJECT),'WEB']
from d2_object_acceptance_tests import run
raise SystemExit(run(extension))
