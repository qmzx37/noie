"""Bundle-specific product routes, synthetic model boundaries, guarded RAM only."""
import json,os,sys,traceback
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from uuid import UUID
ROOT=Path(__file__).parent;SUBJECT=Path(r'C:\Users\qmzx3\noie-worktrees\h12-transition-20261130')
MODE=sys.argv[2];OUT=Path(sys.argv[1]);OUT.mkdir(parents=True);(OUT/'results').mkdir()
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(OUT),NOIE_CHAT_RECOVERY_ENABLED='1')
sys.path.insert(0,str(SUBJECT/'backend/evals'));wire=sys.stdout;sys.stdout=sys.stderr
def emit(x):wire.write(json.dumps(x,ensure_ascii=True,default=str)+'\n');wire.flush()
def serve(c,h):
 from sqlalchemy import event
 from models import Message,Recommendation,AgentAction,DailyLifeEvent,GoalProgressEvent,Memory,BodyStateEvent,PlaceEvent,ObjectMentionIdentityLink,ChatRequestRecord
 import main
 import chat_agent_integration_service as integration
 from agent.lv4.recommendation_specialist import RecommendationDecision
 from agent.future_work_suggest import FutureWork
 from agent.schemas import OrchestratorResult
 from memory_use_policy_service import content_hash
 from uuid import uuid4
 calls=[];source=None;observed=[];goal_id=None
 if MODE=='C':
  import agent.goal_progress_executor as gp_exec,agent.goal_daily_link_executor as link_exec
  for module in (gp_exec,link_exec):c.stack.enter_context(patch.object(module,'SessionLocal',c.factory))
  mid=c.message('내 목표는 운동 10회 실천하기야.')
  plans=c.post('/agent/tool-plan',dict(actions=[dict(type='dream_goal',intent='record_dream_goal',mode='record',reason='Existing C4 synthetic goal fixture',confidence=.95,requires_confirmation=False,execution_order=1,arguments=dict(statement='운동 10회 실천하기',kind='goal'))]))['plans']
  action=c.post('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=str(mid),plans=plans),201)[0]
  done=c.post(f"/agent/actions/{action['action_id']}/execute",dict(user_id=str(c.uid)))
  goal_id=done['action']['result']['data']['dream_goal_id']
 if MODE=='A':source,_=h['object_source'](c)
 if MODE=='DObject':c.identity('개인 노트북');c.identity('업무 노트북')
 def audit():
  return dict(fingerprint=c.fingerprint(),recommendations=len(c.rows(Recommendation)),daily=len(c.rows(DailyLifeEvent)),progress=len(c.rows(GoalProgressEvent)),
   body=len(c.rows(BodyStateEvent)),memory=len(c.rows(Memory)),assistants=len([m for m in c.rows(Message) if m.role=='assistant']),models=len(calls),
   actions=[dict(id=str(a.action_id),tool=a.tool_name,status=a.status,attempt=a.attempt_count,result=a.result) for a in c.rows(AgentAction)],
   links=[dict(id=str(l.id),identity=str(l.identity_id),status=l.status) for l in c.rows(ObjectMentionIdentityLink)],
   requests=[dict(id=str(r.request_id),status=r.status,user_message=str(r.user_message_id)) for r in c.rows(ChatRequestRecord)])
 def inherited(body):
  import httpx
  post=httpx.AsyncClient.post
  async def forward(client,url,**kw):
   if url=='/chat':kw={**kw,'json':body}
   return await post(client,url,**kw)
  with patch.object(httpx.AsyncClient,'post',new=forward):
   prior=c.observations;c.observations={}
   try:return c.send(body['text'],request_id=UUID(body['request_id']))
   finally:prior.append(dict(inherited=c.observations));c.observations=prior
 emit(dict(ready=True,owner=str(c.uid),conversation=str(c.cid),goal_id=goal_id,audit=audit()))
 for line in sys.stdin:
  try:
   item=json.loads(line);op=item['op']
   if op=='stop':emit(dict(stopped=True));break
   if op=='audit':emit(audit());continue
   if op=='invalidate':
    if MODE=='A':
     row=next(m for m in c.rows(Memory) if m.id==source)
     r=c.call('PUT',f'/memories/{source}/use-policy',dict(operation_id=str(uuid4()),expected_use_policy_revision=row.use_policy_revision,
       content_version=content_hash(row.content),action='RESTRICT',policy='PERSONALIZATION_RESTRICTED'));assert r.status_code==200,r.text
    else:
     mid=UUID(item['message'])
     with c.factory() as db:db.get(Message,mid).content='이전 보고 원문을 정정했어.';db.commit()
    emit(audit());continue
   if op=='independent':
    fresh=c.__class__('test_PV05_current_user_report_not_relabelled_as_proposal');fresh.setUp()
    try:h['independent'](fresh);value=dict(observation=fresh.observations[-1],scope='Separate fresh RAM fixture; original assertions unmodified')
    finally:fresh.tearDown();fresh.doCleanups()
    emit(value);continue
   sql=[]
   def count(conn,cursor,statement,*args):sql.append(statement.split()[0].upper())
   event.listen(c.engine,'before_cursor_execute',count)
   try:
    body=item.get('body');path=item['path']
    if item['method']=='POST' and path=='/chat':
     if MODE=='A':
      data,trace=h['send'](c,body['text'],body=body,joint=True);calls.extend(['memory_select']*trace['selector_calls']);calls.extend(['recommendation']*len(trace['judgment']))
      observed.append(trace);status=200
     elif MODE=='DPlan':
      outputs=[]
      def writer(data):outputs.append(data);return h['joint'](data,minutes=60 if len(outputs)==1 else 5)
      data,generated,trace=h['send'](c,body['text'],writer=writer,body=body);calls.extend(['recommendation']*len(generated));observed.append(dict(trace=trace,candidates=generated));status=200
     elif MODE=='C':
      response=inherited(body);status=response.status_code;data=response.json()
     elif MODE in ('C3','CFlight','B','Project','Multi'):
      actions=[]
      if MODE=='B':actions=[dict(type='body_state',intent='record_body_state',mode='record',reason='Controlled current fatigue report',confidence=.95,requires_confirmation=False,execution_order=1,arguments=dict(fatigue=.8,confidence=.95))]
      def reasoner(*args):
       if MODE=='CFlight':
        import time
        time.sleep(1.5)
       calls.append('recommendation')
       if MODE in ('C3','CFlight','Multi'):
        future=FutureWork(version='future-work-v1',operation='visualize',target_category='dependency_relations',scope='generic')
        return RecommendationDecision(recommendation=future.arguments(),future_work=future,used_evidence_refs=['current'])
       return RecommendationDecision(recommendation=None,used_evidence_refs=['current'])
      with patch.object(main,'generate_project_chat_reply_with_checkpoint_openai',return_value=dict(reply='말씀하신 작업 내용을 확인했어요.',checkpoint_draft=None)):
       data=c.recommend(body['text'],reasoner=reasoner if MODE in ('C3','CFlight','Multi') else None,extra_actions=actions,body_override=body);status=200
     else:
      response=inherited(body);status=response.status_code;data=response.json()
    else:
     response=c.call(item['method'],path,body);status=response.status_code;data=response.json()
   finally:event.remove(c.engine,'before_cursor_execute',count)
   emit(dict(status=status,body=data,SQL=len(sql),DML=sum(v in ('INSERT','UPDATE','DELETE') for v in sql),models=len(calls),observed=observed[-1:]));
  except Exception:emit(dict(error=True,traceback=traceback.format_exc()))
 c.expected_recommendations=len(c.rows(Recommendation))
sys.argv=[sys.argv[0],'--child',str(OUT),str(SUBJECT),'WEB']
if MODE in ('B','C','C3','CFlight','Project','Multi'):
 from place_suggestion_tests import run
 raise SystemExit(run(lambda env:dict(WEB=lambda c:serve(c,env))))
from d2_object_acceptance_tests import run
def extend(previous,env):
 if MODE=='A':
  from a2_memory_tests import cases
  return cases(previous,{**env,'a2_memory_extension':lambda h:dict(WEB=lambda c:serve(c,h))})
 if MODE=='DPlan':
  from d3_current_utterance_tests import cases
  return cases(previous,{**env,'current_extension':lambda h:dict(WEB=lambda c:serve(c,h))})
 return dict(WEB=lambda c:serve(c,env))
raise SystemExit(run(extend))
