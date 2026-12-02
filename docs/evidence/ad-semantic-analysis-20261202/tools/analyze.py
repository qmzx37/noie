"""Offline source/captured-output checks. No credentials, API client or DB access."""
import ast,hashlib,json,os,re,socket,subprocess,sys
from dataclasses import dataclass,field
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
H=Path(__file__).resolve().parent
E=R/'docs/evidence/ad-live-resume-20261201'
def load(p):return json.loads(p.read_text(encoding='utf8'))
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,default=str),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
ledger=load(E/'raw/api/API_LEDGER.json');product=load(E/'raw/api/LUNA_PRODUCT_RESULTS.json')
start_ledger=sha(E/'raw/api/API_LEDGER.json')
gen={x['index']:x for x in ledger['attempts'] if x['kind']=='generation'}
os.environ.update(PYTHON_DOTENV_DISABLED='1',DATABASE_URL='',OPENAI_API_KEY='',
    NOIE_CHAT_RECOVERY_POLICY_VERSION='explicit-chat-recovery-v1',NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300')
sys.path.insert(0,str(R/'backend'))
NETWORK=[]
def denied(*args,**kwargs):NETWORK.append('blocked');raise AssertionError('offline network forbidden')
socket.create_connection=denied;socket.socket.connect=denied
from pydantic import ValidationError
from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter,RecommendationEnvelope
from agent.lv4.recommendation_specialist import RecommendationSpecialist,required_choice_question,current_only_request
from agent.lv4.recommendation_context import RecommendationContext,MemoryContext
from agent.lv4.schemas import OpinionEvidence,AgentOpinion
from agent.lv4.critic_specialist import CriticSpecialist
from agent.lv4.critic_context import CriticContext
from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
from agent.lv4.arbitrator_context import ArbitratorContext
from agent.lv4.collaboration_context import Lv4CollaborationResult
from agent.lv4.profile_reconsideration import repairable
from agent.behavior_proposal import short_behavior_proposal
from agent.recommendation_schemas import RecommendationArguments
from private_model_access import private_model_access_scope

RESULT=dict(scope='offline product boundary replay ONLY, not a new actual-model intelligence result',
    product='76afdc5ab1d15e43cdea15cf8b08786b9d787385',starting_head='b4968df52fe725c762cae6deebeaf9f07031d10a',checks=[],api_calls=0,db_connections=0)
def check(name,fn):
    try:value=fn();row=dict(id=name,status='PASS',observed=value)
    except Exception as e:row=dict(id=name,status='FAIL',type=type(e).__name__,reason=str(e))
    RESULT['checks'].append(row);write(H/'OFFLINE_RESULTS.json',RESULT)
    print(name,row['status'])
def payload(i):return json.loads(gen[i]['request']['input'][-1]['content'])
def output(i):return json.loads(gen[i]['output_text'])
def require(value,reason):
    assert value,reason
    return True

# Execute the actual selected source definitions, not a handwritten policy copy.
# This pure-function scope does not substitute for importing/running full /chat.
def definitions(path,names,scope):
    tree=ast.parse((R/path).read_text(encoding='utf8'))
    nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in names]
    assert {n.name for n in nodes}==set(names)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(R/path),'exec'),scope)
    return {n.name:dict(path=path,line=n.lineno,ast_sha256=hashlib.sha256(ast.dump(n,include_attributes=False).encode()).hexdigest()) for n in nodes}
scope=dict(dataclass=dataclass,field=field,RecommendationArguments=RecommendationArguments,
    Lv4CollaborationResult=Lv4CollaborationResult)
source_checks=definitions('backend/lv4_production_service.py',
    ['Lv4ProductionDecision','deferred_lv4_decision','_owned_report_reply','project_lv4_decision'],scope)
RESULT['executed_source_definitions']=source_checks

def state_failure():
    p=payload(50);e=RecommendationEnvelope
    assert p['current_user_utterance']==product['turns'][1]['before']['messages'][-1]['content'] if product['turns'][1]['before']['messages'] else True
    assert '피곤' in p['current_user_utterance'] and '10분' in p['current_user_utterance'] and '개발' in p['current_user_utterance']
    try:e.model_validate(output(50))
    except ValidationError as error:
        errors=error.errors(include_input=False,include_url=False)
        assert any('joint_target_required' in x['msg'] for x in errors)
        return dict(first_failure='model output target missing',errors=errors,original_target=output(50)['joint']['choices'][0])
    raise AssertionError('malformed actual candidate unexpectedly accepted')
check('O01-actual-target-missing-rejected',state_failure)
check('O02-malformed-profile-not-authority-to-reconsider',lambda:require(not repairable('joint-judgment-v1',[(None,'joint_target_required')]),'malformed target must not gain retry authority'))
def record_timing():
    tree=ast.parse((R/'backend/main.py').read_text(encoding='utf-8-sig'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_chat_with_memory_use_policy')
    judge=[n.lineno for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='try_lv4_production_decision']
    callbacks=[n.lineno for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='add_task'
        and any(isinstance(a,ast.Name) and a.id=='run_chat_agent_integration' for a in n.args)]
    completed=[n.lineno for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='complete_chat_request']
    assert len(judge)==1 and any(judge[0]<c<b for c in completed for b in callbacks)
    assert output(40).get('task_plan') is None
    assert gen[50]['started_at']<gen[52]['started_at']
    return dict(current=payload(50)['recommendation_evidence'],task_plan=None,
        current_only_selected=current_only_request(payload(50)['current_user_utterance'],datetime.fromisoformat(payload(50)['reference_time'])),
        judgment_line=judge[0],final_Record_background_callback_line=max(callbacks),
        evidence='Source control flow + captured model order + fresh-account fixture, not a new live instrumentation run',
        conclusion='Body Record observed after POST belongs to post-finalization background work; not a canonical Body row lost before model transmission')
check('O03-state-input-and-post-response-record-order',record_timing)

class Replay:
    max_retries=0
    def __init__(self,i):self.i=i;self.responses=self;self.calls=0
    def with_options(self,**kw):return self
    def close(self):pass
    def create(self,**kw):
        self.calls+=1
        return SimpleNamespace(status='completed',output_text=gen[self.i]['output_text'])
def replay(i):
    p=payload(i);evidence=[OpinionEvidence.model_validate(e) for e in p['recommendation_evidence']]
    memories=[MemoryContext(content=e.summary,relevance=e.relevance or 1) for e in evidence if e.source_type=='memory']
    context=RecommendationContext(current_utterance=p['current_user_utterance'],reference_time=datetime.fromisoformat(p['reference_time']),memories=memories)
    transport=Replay(i)
    with private_model_access_scope(lambda:None):decision=OpenAIRecommendationAdapter(transport)(context,evidence)
    rec=RecommendationSpecialist(lambda *_:decision).run(context)
    critic=CriticSpecialist().run(CriticContext(current_utterance=context.current_utterance,reference_time=context.reference_time,recommendation_opinion=rec))
    arb=ArbitratorSpecialist().run(ArbitratorContext(current_utterance=context.current_utterance,reference_time=context.reference_time,
        recommendation_opinion=rec,critic_opinion=critic))
    return context,decision,rec,critic,arb,transport.calls
REPLAY={}
def work_order():
    c,d,r,k,a,calls=replay(64);REPLAY[64]=(c,d,r,k,a)
    assert d.needs_user_input and a.needs_user_input and not a.suggested_actions
    assert required_choice_question(c.current_utterance) is None
    assert a.conclusion==output(64)['input_question']
    return dict(question=a.conclusion,critic=[x.code for x in k.risks],arbitrator=a.result_status,
        model_callbacks=calls,original_assertion='raw original only checked HTTP200/Daily0/Progress0; meaningful action criterion separately FAIL')
check('O04-work-order-question-survives-review',work_order)
def project_work():
    c,d,r,k,a=REPLAY[64]
    result=Lv4CollaborationResult(state_opinion=AgentOpinion.model_validate(product['pipeline'][1]['result']['state_opinion']),
        recommendation_opinion=r,critic_opinion=k,arbitrator_opinion=a,pipeline_status='COMPLETED')
    result._relationship_inputs=False
    value=scope['project_lv4_decision'](result,c.current_utterance)
    assert value.reply==product['turns'][2]['response']['reply'] and value.status=='VALIDATION_REJECTED'
    return dict(status=value.status,reply=value.reply,boundary='existing server-owned public question allowlist; no generalized free-question permission')
check('O05-work-order-public-policy-rejection-reproduced',project_work)
def memory_delivered():
    for i in (80,82):
        p=payload(i);refs={e['evidence_ref'] for e in p['recommendation_evidence']}
        assert refs=={'current','memory_0'} and output(i)['used_evidence_refs']==['current']
        assert '조용한' in next(e['summary'] for e in p['recommendation_evidence'] if e['evidence_ref']=='memory_0')
    assert payload(80)['recommendation_evidence']==payload(82)['recommendation_evidence']
    return dict(supplied_refs=['current','memory_0'],model_used_refs=['current'],both_attempts_same_evidence=True,
        missing_object_state='not selected by actual retrieval; no proof selector/provider dropped a selected Identity')
check('O06-IC01-memory-delivered-but-unused',memory_delivered)
def critic_replay(i):
    c,d,r,k,a,calls=replay(i);REPLAY[i]=(c,d,r,k,a)
    assert 'unverifiable_candidate' in {x.code for x in k.risks}
    assert not a.suggested_actions and a.resolution.outcome in {'hold','revise','reconsider'}
    return dict(primary=d.recommendation.primary_action,model_used=d.used_evidence_refs,
        critic=[x.code for x in k.risks],arbitrator=a.resolution.model_dump(mode='json'),model_callbacks=calls)
check('O07-IC01-first-captured-candidate-reviewed',lambda:critic_replay(80))
check('O08-IC01-reconsidered-candidate-reviewed',lambda:critic_replay(82))
def retry_contract():
    p=payload(82);repair=p['reconsideration']
    assert repair['attempt']==1 and repair['execution_authority']=='none' and repair['repairs']
    assert len([x for x in gen.values() if x['request'].get('text',{}).get('format',{}).get('name')=='noie_lv4_recommendation'])==4
    assert not any(x for x in gen.values() if 82<x['index']<86 and x['request'].get('text',{}).get('format',{}).get('name')=='noie_lv4_recommendation')
    return repair
check('O09-one-reconsideration-captured-no-third-generation',retry_contract)
check('O10-short-valid-and-unsupported-free-text-separated',lambda:require(
    short_behavior_proposal('잠깐 쉬어볼까요?') and not short_behavior_proposal(output(80)['actions'][0]['arguments']['primary_action'])
    and not short_behavior_proposal('복구가 성공했으니 배포해볼까요?'),'do not expand old short Suggest grammar'))

pg=load(R/'docs/evidence/ad-approved-execution-20261201/PG_RESULTS.aggregate-behavior-recovery-block.json')
pg_scope=dict(datetime=datetime,timedelta=timedelta,os=os,POLICY_VERSION='explicit-chat-recovery-v1')
definitions('backend/chat_recovery_service.py',['RecoveryRejected','recovery_policy','bound_policy_deadline'],pg_scope)
def recovery():
    d=pg['recovery_material_diagnostic']
    assert d['evidence_complete'] is False and d['grounding_complete'] is True and d['has_authority'] is True
    policy=d['policy'];captured=datetime.fromisoformat(policy['eligible_until'])-timedelta(seconds=300)
    material=SimpleNamespace(evidence_complete=False,grounding_complete=True,recovery_policy=policy,captured_at=captured)
    try:pg_scope['bound_policy_deadline'](material)
    except pg_scope['RecoveryRejected'] as error:
        assert error.status==409 and error.reason=='UNKNOWN'
        return dict(expected_original=200,actual_original=409,pure_policy_replay=409,
            reason='incomplete behavior dependency, not missing authorization; fail closed is current explicit Recovery contract')
    raise AssertionError('incomplete recovery accepted')
check('O11-original-incomplete-Recovery-policy',recovery)
def budget():
    a=ledger['attempts'];first=load(E/'raw/api/API_LEDGER.first-401.json')['attempts'][0]
    assert a[0]==first and 'usage' not in first and first['http']==401
    assert len(a)==92 and len(gen)==39 and sum(x['charged_input_tokens'] for x in a)==1477698
    assert ledger['halt']=='approved_input_reservation_limit_reached'
    return dict(request_slots=4,input_remaining=522302,cost_remaining_upper_usd=2-sum(x['cost_upper_usd'] for x in a),
        next_count_reservation=524288,extra_tokens_for_one_count_only=1986,
        first401_actual_usage='NOT_RETURNED; no existing billing export found in supplied evidence',
        release_reservation=False,ledger_sha256=start_ledger)
check('O12-budget-no-release-and-no-new-API',budget)

groups={'N01':(30,38),'state':(40,52),'work_order':(54,66),'IC01':(68,84),'IC02_partial':(86,92),'AB_comparison':(22,28)}
measured={}
for name,(lo,hi) in groups.items():
    rows=[x for x in ledger['attempts'] if lo-1<=x['index']<=hi]
    generated=[x for x in rows if x['kind']=='generation']
    measured[name]=dict(generations=len(generated),api_requests=len(rows),
        generation_input=sum(x['usage']['input_tokens'] for x in generated),
        generation_output=sum(x['usage']['output_tokens'] for x in generated),
        count_plus_generation_input=sum(x['charged_input_tokens'] for x in rows))
RESULT['measured_cost_groups']=measured
RESULT['full_ASGI_replay']=dict(status='NOT_RUN',attempted=True,cause='ModuleNotFoundError: dateutil during unchanged app import',
    new_download=False,stubbed_dependency=False,real_API=0,real_PostgreSQL=0)
RESULT['provider_diagnostic_gap']='No live bridge row-timestamp trace was captured. Source/control-flow and captured call order establish normal Record executes after judgment in this fresh-account no-task-plan flow; current facts were supplied. No source-loss defect demonstrated.'
RESULT['source_snapshot']=dict(ledger_before=start_ledger,ledger_after=sha(E/'raw/api/API_LEDGER.json'),network_attempts=NETWORK)
assert not NETWORK and start_ledger==sha(E/'raw/api/API_LEDGER.json')
write(H/'OFFLINE_RESULTS.json',RESULT)
print(json.dumps({'checks':[(x['id'],x['status']) for x in RESULT['checks']], 'measured':measured,'real_API':0,'network_attempts':NETWORK},ensure_ascii=True))
