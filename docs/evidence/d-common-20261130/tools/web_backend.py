"""Synthetic account, real source-clock product RAM/ASGI and deterministic domain chat."""
import sys, os, json, traceback
from pathlib import Path
SUBJECT=Path(r'C:\Users\qmzx3\noie-worktrees\d-common-20261130')
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True);(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT))
sys.path.insert(0,str(SUBJECT/'backend/evals'));protocol=sys.stdout;sys.stdout=sys.stderr
def emit(value):protocol.write(json.dumps(value,ensure_ascii=True,default=str)+'\n');protocol.flush()
def extension(previous,env):
    from d_common_tests import cases
    return cases(previous,{**env,'common_extension':web_cases})
def web_cases(h):
    def web(c):
        from datetime import datetime,timedelta,timezone
        from sqlalchemy import event
        from uuid import UUID
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,Memory,Message
        ids=c.identity('노트북')[1]
        mid=c.message('지금 노트북이 고장 나 있어.')
        with c.factory() as db:
            db.get(Message,mid).created_at=datetime.now(timezone.utc)-timedelta(hours=1);db.commit()
        h['record'](c,ids,'노트북을 수리했어. 지금 노트북은 정상 작동해.')
        h['record'](c,ids,'지금 노트북이 고장 나 있어.',mid)
        h['record'](c,ids,'노트북은 발열 때문에 불편했어.')
        records=[]
        def audit():
            return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),
                progress=len(c.rows(GoalProgressEvent)),memory=len(c.rows(Memory)),
                detail=c.read(ids['identity_id']),actions=[dict(id=str(a.id),tool=a.tool_name,status=a.status,attempt_count=a.attempt_count) for a in c.rows(AgentAction)])
        emit(dict(ready=True,owner=str(c.uid),conversation=str(c.cid),audit=audit()))
        for line in sys.stdin:
            try:
                item=json.loads(line);op=item['op']
                if op=='stop':emit(dict(stopped=True));break
                if op=='audit':emit(audit());continue
                if op=='invalidate':
                    with c.factory() as db:db.get(Message,UUID(item['message_id'])).content='원문 변경 격리 대조';db.commit()
                    emit(dict(invalidated=True));continue
                sql=[]
                def count(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
                event.listen(c.engine,'before_cursor_execute',count)
                try:response=c.call(item['method'],item['path'],item.get('body'))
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
