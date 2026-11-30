"""Isolated RAM/ASGI product worker. No model, provider or production connection."""
import os,sys,json,traceback
from pathlib import Path
from contextlib import nullcontext
SUBJECT=Path(r'C:\Users\qmzx3\noie-worktrees\h12-transition-20261130')
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True)
(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT),NOIE_CHAT_RECOVERY_ENABLED='1')
sys.path.insert(0,str(SUBJECT/'backend/evals'));protocol=sys.stdout;sys.stdout=sys.stderr
def emit(value):protocol.write(json.dumps(value,ensure_ascii=True,default=str)+'\n');protocol.flush()
def cases(env):
 def web(c):
  from sqlalchemy import event
  from models import Recommendation,DailyLifeEvent,GoalProgressEvent,AgentAction,Message,PlaceEvent
  from models.place_memory import PlaceEventIdentityLink,PlaceReportRevision
  env['flow'](c);model_calls=[]
  def audit():
   return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),progress=len(c.rows(GoalProgressEvent)),
    assistants=len([r for r in c.rows(Message) if r.role=='assistant']),model_calls=len(model_calls),
    place_links=len(c.rows(PlaceEventIdentityLink)),place_revisions=len(c.rows(PlaceReportRevision)),
    actions=[dict(id=str(r.action_id),tool=r.tool_name,status=r.status,attempt=r.attempt_count) for r in c.rows(AgentAction)])
  emit(dict(ready=True,owner=str(c.uid),conversation=str(c.cid),audit=audit()))
  for line in sys.stdin:
   try:
    item=json.loads(line);op=item['op']
    if op=='stop':emit(dict(stopped=True));break
    if op=='audit':emit(audit());continue
    if op=='invalidate':
     pref=next(r for r in c.rows(PlaceEvent) if r.kind=='preference')
     with c.factory() as db:db.get(Message,pref.message_id).content='이 선호 보고를 변경했어.';db.commit()
     emit(audit());continue
    sql=[]
    def count(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
    event.listen(c.engine,'before_cursor_execute',count)
    try:
     if item['method']=='POST' and item['path']=='/chat':
      real_reasoner=env['choose'](c,[])
      def reasoner(*args,**kw):model_calls.append('synthetic');return real_reasoner(*args,**kw)
      response=c.recommend(item['body']['text'],reasoner=reasoner,body_override=item['body']);status=200
     else:
      response=c.call(item['method'],item['path'],item.get('body'));status=response.status_code;response=response.json()
    finally:event.remove(c.engine,'before_cursor_execute',count)
    emit(dict(status=status,body=response,SQL=len(sql),DML=sum(x in ('INSERT','UPDATE','DELETE') for x in sql)))
   except Exception:emit(dict(error=True,traceback=traceback.format_exc()))
  c.expected_recommendations=len(c.rows(Recommendation))
 return dict(WEB=web)
sys.argv=[sys.argv[0],'--child',str(OUT),str(SUBJECT),'WEB']
from place_suggestion_tests import run
raise SystemExit(run(cases))
