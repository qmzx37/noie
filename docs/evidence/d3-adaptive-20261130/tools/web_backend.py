import sys,os,json,traceback
from pathlib import Path
from unittest.mock import patch

SUBJECT=Path(r'C:\Users\qmzx3\noie-worktrees\d3-resumed-20261129')
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True);(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT))
sys.path.insert(0,str(SUBJECT/'backend/evals'))
protocol=sys.stdout;sys.stdout=sys.stderr

def emit(value):
    protocol.write(json.dumps(value,ensure_ascii=True,default=str)+'\n');protocol.flush()

def extension(previous,env):
    from d3_adaptive_tests import cases
    return cases(previous,{**env,'adaptive_extension':web_cases})

def web_cases(h):
    def web(c):
        from sqlalchemy import event
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,ThingReport,Message
        h['setup'](c);mode='dual';last=None;records=[]
        def audit():
            return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),
                progress=len(c.rows(GoalProgressEvent)),reports=len(c.rows(ThingReport)),actions=[dict(id=str(a.id),tool=a.tool_name,status=a.status) for a in c.rows(AgentAction)])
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
                    with c.factory() as db:
                        row=c.rows(ThingReport)[0];db.get(Message,row.message_id).content='이전 사물 보고는 정정됐어.';db.commit()
                    emit(audit());continue
                sql=[]
                def count(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
                event.listen(c.engine,'before_cursor_execute',count)
                try:
                    if item['method']=='POST' and item['path']=='/chat':
                        with patch.object(c,'call',side_effect=observed):h['submit'](c,mode=mode,body=item['body'])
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
