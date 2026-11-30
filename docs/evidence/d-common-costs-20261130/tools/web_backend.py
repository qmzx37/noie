"""Actual RAM/ASGI worker; deterministic Object dialogue or controlled Place proposal."""
import os,sys,json,traceback
from pathlib import Path
SUBJECT=Path(r'C:\Users\qmzx3\noie-worktrees\d-common-20261130')
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True);(OUT/'results').mkdir()
MODE=os.getenv('NOIE_HOT_WEB_MODE','object')
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT))
sys.path.insert(0,str(SUBJECT/'backend/evals'));protocol=sys.stdout;sys.stdout=sys.stderr
def emit(value):protocol.write(json.dumps(value,ensure_ascii=True,default=str)+'\n');protocol.flush()
def cases(previous=None,env=None):
    if env is None:env=previous
    def web(c):
        from sqlalchemy import event
        from uuid import UUID
        from models import Recommendation,DailyLifeEvent,GoalProgressEvent,Memory,AgentAction,Message,PlaceEvent,ObjectMentionIdentityLink
        from models.thing_transition_application import ThingTransitionApplication as Application
        from models.thing_identity_transition import ThingIdentityTransition as Plan
        from models.place_memory import PlaceEventIdentityLink,PlaceReportRevision
        if MODE=='object':c.identity('개인 노트북');c.identity('업무 노트북')
        else:env['flow'](c)
        records=[]
        def audit():
            return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),
                progress=len(c.rows(GoalProgressEvent)),memory=len(c.rows(Memory)),plans=len(c.rows(Plan)),applications=len(c.rows(Application)),
                links=[dict(id=str(r.id),identity=str(r.identity_id),status=r.status) for r in c.rows(ObjectMentionIdentityLink)],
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
                    if MODE=='place' and item['method']=='POST' and item['path']=='/chat':
                        response=c.recommend(item['body']['text'],reasoner=env['choose'](c,[]),body_override=item['body'])
                        status=200
                    else:
                        response=c.call(item['method'],item['path'],item.get('body'));status=response.status_code;response=response.json()
                finally:event.remove(c.engine,'before_cursor_execute',count)
                value=dict(status=status,body=response,SQL=len(sql),DML=sum(x in ('INSERT','UPDATE','DELETE') for x in sql))
                records.append(dict(command=item,**value));emit(value)
                (OUT/'ASGI.json').write_text(json.dumps(dict(records=records,observations=c.observations),ensure_ascii=False,indent=2,default=str),'utf8')
            except Exception:emit(dict(error=True,traceback=traceback.format_exc()))
        c.expected_recommendations=len(c.rows(Recommendation))
    return dict(WEB=web)
sys.argv=[sys.argv[0],'--child',str(OUT),str(SUBJECT),'WEB']
if MODE=='object':
    from d2_object_acceptance_tests import run
else:
    from place_suggestion_tests import run
raise SystemExit(run(cases))
