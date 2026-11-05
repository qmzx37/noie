"""Real SDK MockTransport + real RAM SQLite/ASGI; no paid model or Native DB."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_completion_tests as previous
from contextlib import contextmanager
import json,os,unittest
from datetime import timedelta
from uuid import UUID
from unittest.mock import patch
import httpx
from openai import OpenAI
from sqlalchemy import select,func,event
from models import Schedule,ScheduleSeries,AgentAction,ChatRequestRecord
from agent.schedule_semantic_schemas import ScheduleSemanticEnvelope
from agent.schedule_semantics import grounded_inputs
from agent.schedule_schemas import CreateScheduleArguments

TRACES={};SDK_REQUESTS={};SDK_OUTPUTS={}


def span(text,value):
    start=text.index(value);return {'start':start,'end':start+len(value),'text':value}


def proposal(text,kind,title=None,target=None,times=(),scope=None,recurrence=None,directive=None):
    p={'kind':kind,'directive':span(text,directive),'times':[span(text,t) for t in times],'conditions':[]}
    if kind=='CREATE':p.update(title=span(text,title),recurrence=span(text,recurrence) if recurrence else None)
    if kind in {'UPDATE','CANCEL'}:p.update(target=span(text,target),scope={'value':scope[0],'source':span(text,scope[1])} if scope else None)
    return {'profile':'schedule-semantic-v1','source':'current','proposal':p}


CREATE='내일 오후 3시에 병원 방문을 캘린더에 남겨줘'


class Cases(previous.Cases):
    def setUp(self):
        super().setUp();self.sdk=[];self.sdk_outputs=[];self.active=0
        self.stack.enter_context(patch.dict(os.environ,{'NOIE_SCHEDULE_SEMANTIC_ENABLED':'true','OPENAI_API_KEY':'synthetic-no-network'}))
        def begin(conn):self.active+=1
        def end(conn):self.active-=1
        for name,fn in [('begin',begin),('commit',end),('rollback',end)]:
            event.listen(self.engine,name,fn);self.stack.callback(lambda n=name,f=fn:event.remove(self.engine,n,f))

    def tearDown(self):
        TRACES[self._testMethodName]=self.trace;SDK_REQUESTS[self._testMethodName]=self.sdk
        SDK_OUTPUTS[self._testMethodName]=self.sdk_outputs
        super().tearDown()

    @contextmanager
    def model(self,value,*,http_status=200,hook=None,client_hook=None):
        def handler(request):
            self.assertEqual(self.active,0,'DB transaction held during SDK request')
            body=json.loads(request.content);self.sdk.append(body)
            self.assertEqual(str(request.url),'https://api.openai.com/v1/responses')
            self.assertEqual(body['model'],'gpt-6-luna');self.assertFalse(body['store'])
            self.assertEqual(set(json.loads(body['input'][1]['content'])),{'current_user_utterance','reference_time','timezone_name'})
            if hook:hook()
            if http_status!=200:
                self.sdk_outputs.append({'http':http_status,'synthetic_error':'invalid_request_error'})
                return httpx.Response(http_status,json={'error':{'message':'Synthetic rejected','type':'invalid_request_error'}})
            payload=value(body) if callable(value) else value
            raw=payload if isinstance(payload,str) else json.dumps(payload,ensure_ascii=True)
            self.sdk_outputs.append({'http':200,'output_text':raw,'synthetic_not_billable':True})
            return httpx.Response(200,json={'id':'resp_synthetic','object':'response','created_at':0,'model':'gpt-6-luna','status':'completed',
                'output':[{'id':'msg_synthetic','type':'message','role':'assistant','status':'completed',
                    'content':[{'type':'output_text','text':raw,'annotations':[]}]}],
                'usage':{'input_tokens':100,'output_tokens':100,'total_tokens':200}})
        def client(**kwargs):
            self.assertEqual(kwargs['max_retries'],0)
            if client_hook:client_hook()
            return OpenAI(api_key='synthetic-no-network',max_retries=0,http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        with patch('agent.orchestrator.OpenAI',side_effect=client) as ctor:yield ctor

    def create_proposal(self,text=CREATE):
        return proposal(text,'CREATE',title='병원 방문',times=('내일','오후 3시'),directive='캘린더에 남겨줘')

    def test_S01_SDK_create_preview_then_explicit_approval(self):
        before=self.domain()
        with self.model(self.create_proposal()):flow=self.start_flow(CREATE)
        self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        self.assertTrue(flow['capabilities']['model_called']);self.assertEqual(self.domain(),before)
        self.assertEqual(flow['semantic']['status'],'VERIFIED')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['title'],'병원 방문')
        self.assertEqual(flow['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        with self.factory() as db:self.assertEqual(db.scalar(select(func.count()).select_from(AgentAction)),0)
        self.assertIn('병원 방문',self.trace[-1]['body']['reply']);self.assertIn('아직 저장하지',self.trace[-1]['body']['reply'])
        self.assertEqual(self.sdk[0]['text']['format']['schema'],ScheduleSemanticEnvelope.model_json_schema())
        schema=self.sdk[0]['text']['format']['schema']
        self.assertEqual(schema['type'],'object');self.assertNotIn('anyOf',schema)
        def inspect(node):
            if isinstance(node,dict):
                self.assertTrue(not {'if','then','else','allOf','not'}&set(node))
                if node.get('type')=='object':
                    self.assertFalse(node['additionalProperties']);self.assertEqual(set(node['required']),set(node['properties']))
                for value in node.values():inspect(value)
            elif isinstance(node,list):
                for value in node:inspect(value)
        inspect(schema)
        staged=self.stage(flow);result=self.approve(staged)
        self.assertEqual(result['status'],'EXECUTED');self.assertFalse(self.approve(staged)['action']['executor_called'])
        self.assertEqual(len(self.sdk),1);self.assert_no_model_or_personal_reads()

    def test_S02_SDK_read_existing_owned_records(self):
        self.create(title='Owned appointment',start_at=self.start+timedelta(days=1),end_at=None)
        text='이번 주 일정을 펼쳐줘';before=self.domain()
        with self.model(proposal(text,'READ',times=('이번 주',),directive='일정을 펼쳐줘')):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'READ_ONLY',flow)
        self.assertIn('Owned appointment',[r['title'] for r in flow['schedules']]);self.assertEqual(self.domain(),before)
        self.assertNotIn('Owned appointment',self.sdk[0]['input'][1]['content'])

    def test_S03_SDK_update_following_resolves_owned_revision(self):
        sid=self.classes(weekdays=(0,),count=5);before=self.domain()
        text='다음 주부터 수업을 오전 10시로 조정해 줘'
        value=proposal(text,'UPDATE',target='수업',times=('다음 주부터','오전 10시'),
            scope=('THIS_AND_FOLLOWING','다음 주부터'),directive='조정해 줘')
        with self.model(value):flow=self.start_flow(text,answers={'conflict_check_until':(self.start+timedelta(days=40)).isoformat()},
            review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=40)).isoformat())
        self.assertEqual(flow['status'],'PREVIEW_READY',flow);self.assertEqual(self.domain(),before)
        args=flow['interpretation']['candidate']['arguments']
        self.assertEqual(args['scope'],'THIS_AND_FOLLOWING');self.assertEqual(args['series_id'],str(sid))
        self.assertEqual(args['expected_revision'],1);self.assertEqual(args['occurrence_index'],2)
        self.assertEqual(self.approve(self.stage(flow))['status'],'EXECUTED')
        rows=self.rows(sid,to_at=self.start+timedelta(days=40))
        self.assertEqual(rows[0]['start_at'].hour,9);self.assertTrue(all(r['start_at'].hour==10 for r in rows[1:]))

    def test_S04_SDK_cancel_this_then_entire(self):
        sid=self.classes(weekdays=(0,),count=5)
        for text,times,scope in [('이번 주 월요일 수업 하나만 빼 줘',('이번 주 월요일',),('THIS_OCCURRENCE','하나만')),
                ('매주 월요일 수업 전체 빼 줘',('매주 월요일',),('ENTIRE_SERIES','전체'))]:
            with self.subTest(scope=scope):
                value=proposal(text,'CANCEL',target='수업',times=times,scope=scope,directive='빼 줘');before=self.domain()
                with self.model(value):flow=self.start_flow(text,review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=40)).isoformat())
                self.assertEqual(flow['status'],'PREVIEW_READY',flow);self.assertEqual(self.domain(),before)
                staged=self.stage(flow);self.assertEqual(self.approve(staged)['status'],'EXECUTED')
                self.assertFalse(self.approve(staged)['action']['executor_called'])
        self.assertEqual(self.rows(sid,to_at=self.start+timedelta(days=40)),[])

    def test_S05_ambiguous_and_foreign_targets_never_selected(self):
        for day in (7,8):self.create(title='약속',start_at=self.start+timedelta(days=day),end_at=None)
        text='다음 주 약속을 빼 줘';value=proposal(text,'CANCEL',target='약속',times=('다음 주',),scope=None,directive='빼 줘')
        before=self.domain()
        with self.model(value):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION');self.assertIsNone(flow['interpretation']['candidate'])
        self.actor=self.oid
        applied=self.approve(self.stage(self.start_flow('내일 오후 4시에 외부 약속 추가')))
        foreign_id=applied['action']['result']['data']['schedule_id']
        with self.factory() as db:self.assertEqual(db.get(Schedule,UUID(foreign_id)).user_id,self.oid)
        self.actor=self.uid;text='내일 외부 약속을 빼 줘'
        before=self.domain()
        with self.model(proposal(text,'CANCEL',target='외부 약속',times=('내일',),scope=None,directive='빼 줘')):unknown=self.start_flow(text)
        self.assertEqual(unknown['status'],'NEEDS_CLARIFICATION');self.assertNotIn(foreign_id,json.dumps(unknown,default=str))
        self.assertEqual(self.domain(),before)

    def test_S06_fixed_deterministic_examples_skip_model(self):
        self.classes(weekdays=(0,),count=5)
        texts=['내일 병원 가야겠어.','내일 오후 3시에 병원 예약 등록해 줘.','이번 주 일정 알려줘.',
            '이번 주 월요일 수업만 취소해.','다음 주부터 수업을 10시로 옮겨줘.',
            '매주 월요일 수업 전부 취소해.','그 약속 다음 주로 미뤄줘.','점심 이후에 운동 일정 잡아줘.']
        with self.model(self.create_proposal()) as ctor:
            flows=[self.start_flow(text,review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=40)).isoformat()) for text in texts]
        self.assertEqual(ctor.call_count,0);self.assertEqual(flows[0]['status'],'MENTION')
        self.assertEqual(flows[1]['status'],'PREVIEW_READY');self.assertEqual(flows[2]['status'],'READ_ONLY')
        self.assertEqual(flows[3]['interpretation']['candidate']['arguments']['scope'],'THIS_OCCURRENCE')
        self.assertEqual(flows[5]['interpretation']['candidate']['arguments']['scope'],'ENTIRE_SERIES')
        for index in (4,6,7):self.assertEqual(flows[index]['status'],'NEEDS_CLARIFICATION')

    def test_S07_invalid_schema_and_source_spans_fail_closed(self):
        variants=[]
        for key,value in [('kind','EXECUTE'),('title',None),('invented_id','foreign-id')]:
            item=json.loads(json.dumps(self.create_proposal()));item['proposal'][key]=value;variants.append(item)
        item=self.create_proposal();item['proposal']['title']['text']='Invented title';variants.append(item)
        item=self.create_proposal();del item['proposal']['directive'];variants.append(item)
        item=self.create_proposal();item['source']='memory';variants.append(item)
        variants.append('{incomplete JSON')
        for item in variants:
            with self.subTest(item=item):
                before=self.domain()
                with self.model(item):flow=self.start_flow(CREATE)
                self.assertEqual(flow['status'],'NEEDS_CLARIFICATION');self.assertEqual(self.domain(),before)
                self.assertIsNone(flow['interpretation']['candidate'])
        with self.factory() as db:self.assertEqual(db.scalar(select(func.count()).select_from(AgentAction)),0)

    def test_S08_omitted_modifiers_and_scope_forgery_rejected(self):
        item=self.create_proposal();item['proposal']['times']=[span(CREATE,CREATE)]
        item['proposal']['title']=span(CREATE,'병원')
        with self.model(item):flow=self.start_flow(CREATE)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
        text='다음 주부터 수업을 오전 10시로 조정해 줘'
        item=proposal(text,'UPDATE',target='수업',times=('다음 주부터','오전 10시'),scope=('ENTIRE_SERIES','다음 주부터'),directive='조정해 줘')
        with self.model(item):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
        self.assertEqual(self.counts_series(),(0,0,0,0))

    def test_S09_model_clarification_and_unresolved_conditions(self):
        item={'profile':'schedule-semantic-v1','source':'current','proposal':{'kind':'CLARIFY','operation':'CREATE','missing':['clock','condition']}}
        with self.model(item):flow=self.start_flow(CREATE)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION');self.assertIn('시작 시각',' '.join(flow['questions']))
        self.assertEqual(self.counts(),(0,0))
        text='내일 점심 이후에 병원 방문을 캘린더에 남겨줘'
        item=proposal(text,'CREATE',title='병원 방문',times=('내일',),directive='캘린더에 남겨줘')
        item['proposal']['conditions']=[span(text,'점심 이후')]
        with self.model(item):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION');self.assertIsNone(flow['interpretation']['candidate'])

    def test_S10_source_changed_after_SDK_is_blocked(self):
        def tamper():
            with self.factory() as db:
                from models import Message
                source=db.scalars(select(Message).where(Message.user_id==self.uid,Message.role=='user',Message.content==CREATE)).one()
                source.content='Synthetic source changed';db.commit()
        with self.model(self.create_proposal(),hook=tamper):
            response,_=self.send(CREATE,schedule={'reference_at':self.reference.isoformat(),'timezone_name':'UTC'})
        self.assertIn(response.status_code,{403,409,503});self.assertEqual(self.counts(),(0,0))

    def test_S11_resolution_clarification_reuses_stored_proposal(self):
        text='내일 병원 방문을 캘린더에 남겨줘'
        item=proposal(text,'CREATE',title='병원 방문',times=('내일',),directive='캘린더에 남겨줘')
        with self.model(item) as ctor:
            flow=self.start_flow(text);self.assertEqual(flow['status'],'NEEDS_CLARIFICATION')
            ready=self.follow(flow,state=flow['interpretation']['state'],answers={'start_at':(self.start+timedelta(days=1,hours=6)).isoformat()})
        self.assertEqual(ready['status'],'PREVIEW_READY',ready);self.assertEqual(ctor.call_count,1)
        self.assertTrue(ready['capabilities']['reused_proposal']);self.assertFalse(ready['capabilities']['model_called'])
        self.assertEqual(self.counts(),(0,0))

    def test_S12_model_preview_keeps_503_and_bound_retry(self):
        with self.model(self.create_proposal()):flow=self.start_flow(CREATE)
        staged=self.stage(flow);response,_=self.failed_assistant(staged)
        self.assertEqual(response.json()['detail']['operation_status'],'COMPLETED')
        before=self.domain();self.assertFalse(self.approve(staged)['action']['executor_called'])
        self.assertEqual(self.domain(),before)

    def test_S13_no_retry_or_auto_fallback_on_SDK_rejection(self):
        with self.model({},http_status=429) as ctor:flow=self.start_flow(CREATE)
        self.assertEqual(len(self.sdk),1);self.assertEqual(ctor.call_count,1)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION');self.assertEqual(self.counts(),(0,0))

    def test_S14_default_off_and_unsupported_personal_profile(self):
        with patch.dict(os.environ,{'NOIE_SCHEDULE_SEMANTIC_ENABLED':'false'}):
            with self.model(self.create_proposal()) as ctor:flow=self.start_flow(CREATE)
            self.assertEqual(ctor.call_count,0);self.assertEqual(flow['status'],'MENTION')
            with self.model(self.create_proposal()) as ctor:unsupported=self.start_flow('내일 오후 3시에 병원 예약을 캘린더에 남겨줘')
            self.assertEqual(ctor.call_count,0);self.assertEqual(unsupported['status'],'NEEDS_CLARIFICATION')
            self.assertIsNone(unsupported['interpretation']['candidate'])
        with self.model(self.create_proposal()) as ctor:flow=self.start_flow(CREATE,context_profile='STATE_RELATIONSHIP')
        self.assertEqual(ctor.call_count,0);self.assertEqual(flow['status'],'NOT_SUPPORTED')
        self.assert_no_model_or_personal_reads()

    def test_S15_semantic_recurrence_requires_bounded_review(self):
        text='매주 월요일 오전 9시에 수업을 캘린더에 남겨줘'
        item=proposal(text,'CREATE',title='수업',times=('매주 월요일','오전 9시'),recurrence='매주 월요일',directive='캘린더에 남겨줘')
        before=self.domain()
        with self.model(item):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'NEEDS_CLARIFICATION');self.assertEqual(self.domain(),before)
        ready=self.follow(flow,state=flow['interpretation']['state'],answers={
            'conflict_check_until':(self.start+timedelta(days=30)).isoformat()},
            review_from=self.start.isoformat(),review_to=(self.start+timedelta(days=30)).isoformat())
        self.assertEqual(ready['status'],'PREVIEW_READY',ready)
        self.assertEqual(ready['interpretation']['candidate']['arguments']['recurrence']['frequency'],'weekly')
        self.assertEqual(ready['interpretation']['preview']['outside_window'],'NOT_VERIFIED')
        self.assertEqual(self.domain(),before);self.assertEqual(self.approve(self.stage(ready))['status'],'EXECUTED')
        self.assertEqual(len(self.sdk),1)

    def test_S16_permission_revoked_before_transmission(self):
        def restrict():
            import models
            from models import Message
            from memory_use_policy_service import bind_provenance,update_policy,content_hash
            from memory_schemas import MemoryUsePolicyRequest
            from auth_context import AuthPrincipal
            from uuid import uuid4
            with self.factory() as db:
                source=db.scalars(select(Message).where(Message.user_id==self.uid,Message.content==CREATE)).one()
                memory=models.Memory(user_id=self.uid,content=source.content,kind='fact',metadata_={})
                db.add(memory);db.flush();db.add(models.MemoryEvidence(memory_id=memory.id,message_id=source.id));db.flush()
                bind_provenance(db,memory);db.commit()
                update_policy(db,AuthPrincipal(self.uid),memory.id,MemoryUsePolicyRequest(operation_id=uuid4(),
                    expected_use_policy_revision=memory.use_policy_revision,content_version=content_hash(memory.content),
                    action='RESTRICT',policy='RECOMMENDATION_RESTRICTED'))
        with self.model(self.create_proposal(),client_hook=restrict):
            response,_=self.send(CREATE,schedule={'reference_at':self.reference.isoformat(),'timezone_name':'UTC'})
        self.assertEqual(len(self.sdk),0);self.assertEqual(response.status_code,403);self.assertEqual(self.counts(),(0,0))

    def test_S17_model_explicit_title_and_revision_binding(self):
        text='내일 오후 3시에 제목은 "오후 6시 카페"로 캘린더에 남겨줘'
        item=proposal(text,'CREATE',title='오후 6시 카페',times=('내일','오후 3시'),directive='캘린더에 남겨줘')
        with self.model(item):flow=self.start_flow(text)
        self.assertEqual(flow['status'],'PREVIEW_READY',flow)
        self.assertEqual(flow['interpretation']['candidate']['arguments']['start_at'],'2030-01-08T15:00:00Z')
        bad=json.loads(json.dumps(item));bad['proposal']['title']=span(text,'카페')
        with self.model(bad):rejected=self.start_flow(text)
        self.assertEqual(rejected['status'],'NEEDS_CLARIFICATION');self.assertEqual(self.counts(),(0,0))
        self.assertEqual(self.approve(self.stage(flow))['status'],'EXECUTED')
        with self.factory() as db:self.assertEqual(db.scalar(select(Schedule)).title,'오후 6시 카페')


REGRESSION=['test_A2_committed_failure_notice_status_and_idempotency','test_B1_command_titles',
    'test_B2_explicit_title_preserves_meaningful_time_and_command_words','test_B6_preview_tampering_rejected',
    'test_T12_new_conflict_after_approval_stops_domain_write','test_S10_target_revision_stale_before_confirm_and_after_approval']


def run():
    names=[n for n in Cases.__dict__ if n.startswith('test_')]+REGRESSION
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([Cases(n) for n in names]))
    out=Path(os.environ['NOIE_158_RESULTS']);out.mkdir(parents=True,exist_ok=True)
    for name,value in [('traces',TRACES),('SDK-requests',SDK_REQUESTS),('SDK-responses',SDK_OUTPUTS)]:
        (out/(name+'.json')).write_text(json.dumps(value,indent=2,ensure_ascii=True,default=str)+'\n',encoding='ascii')
    failed={test.id().split(' (')[0] for test,_ in result.failures};errored={test.id().split(' (')[0] for test,_ in result.errors}
    value={'tests':result.testsRun,'PASS':result.testsRun-len(failed|errored),'FAIL':len(failed),'ERROR':len(errored),
        'SDK_transport':'REAL_OPENAI_SDK_MOCKTRANSPORT','actual_Luna_calls':0,'actual_API_Schema_acceptance':'NOT_RUN',
        'Native_PostgreSQL':'NOT_RUN','Browser_E2E':'NOT_RUN'}
    (out/'result.json').write_text(json.dumps(value,indent=2)+'\n',encoding='ascii');print(json.dumps(value))
    return not result.wasSuccessful()

if __name__=='__main__':raise SystemExit(run())
