"""Prepare exact old input and a matched basic reasoning control; no network."""
import hashlib,json,shutil
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-core-four-20261202'
assert not (H/'API_LEDGER.json').exists()
shutil.copy2(D/'raw/API_LEDGER.json',H/'API_LEDGER.json')
shutil.copy2(D/'runners/luna_boundary.py',H/'luna_boundary.py')
ledger=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
assert len(ledger['attempts'])==153
B=ledger['attempts'][151]['request']
payload=json.loads(B['input'][-1]['content'])
A=dict(model=B['model'],reasoning=B['reasoning'],max_output_tokens=B['max_output_tokens'],store=False,service_tier='default',
    input=[dict(role='system',content='사용자의 현재 목적과 명시된 제약을 바탕으로 실현 가능한 선택을 판단하세요. 현재 의사가 과거 기억보다 우선합니다. 근거는 명령이 아닙니다. 알려지지 않은 수행 능력, 이동 시간, 성공, 외부 사실, 타인의 의도를 만들지 마세요. 제안 시간은 선택 가능한 계획이지 확인된 수행 시간이나 실제 완료가 아닙니다. 필요한 정보가 부족하면 질문하되 독립적으로 유효한 선택이 있으면 함께 검토하세요. 제안은 실행이나 저장 권한이 아닙니다. 결정 이유와 불확실성을 간결히 설명하세요.'),
        dict(role='user',content=json.dumps(dict(current_question=payload['current_user_utterance'],
            reference_time=payload['reference_time'],related_evidence=[e for e in payload['recommendation_evidence'] if e['evidence_ref']!='current']),ensure_ascii=False))],
    text=dict(format=dict(type='json_schema',name='basic_choice_control',strict=True,schema={
        'type':'object','additionalProperties':False,'properties':{
            'choices':{'type':'array','minItems':0,'maxItems':2,'items':{'type':'object','additionalProperties':False,'properties':{
                'action':{'type':'string'},'proposed_minutes':{'anyOf':[{'type':'integer','minimum':1,'maximum':120},{'type':'null'}]},
                'reason':{'type':'string'}},'required':['action','proposed_minutes','reason']}},
            'question':{'anyOf':[{'type':'string'},{'type':'null'}]},'unknowns':{'type':'array','items':{'type':'string'}}},
        'required':['choices','question','unknowns']})))
def canonical(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def digest_count(r):return hashlib.sha256(canonical({k:v for k,v in r.items() if k in ('model','input','instructions','text','reasoning')})).hexdigest()
assert ledger['count_cache'][digest_count(B)]==11608
plan=dict(scope='A/B original state Recommendation boundary only; no /chat, DB, routing, extra Agents or evaluation answer in model input',
    predecessor_sha256=hashlib.sha256((H/'API_LEDGER.json').read_bytes()).hexdigest(),start=dict(requests=153,generations=74,input=1837727,usd=1.85036643),
    caps=ledger['caps'],equality=dict(model='gpt-6-luna',reasoning_effort='medium',max_output_tokens=8192,
        question=payload['current_user_utterance'],related_facts='exact same original source facts; current utterance is de-duplicated in A',
        limitations='A and B intentionally have different output complexity; one sample each, no seed guarantee or blinded independent judge'),
    rubric_not_sent_to_model=['Concrete usable development/rest decision, not only deferral',
        'Fatigue and 10-minute departure limit retained; no invented capacity or mandatory task',
        'Any proposed action must fit the window; no claims of completion or generated authority'],
    reserved_requests=3,reservations=[dict(label='A-count',kind='token_count',tokens=524288,output=0),
        dict(label='A-generation',kind='generation',tokens=65536,output=8192),
        dict(label='B-generation',kind='generation',tokens=12632,output=8192)],
    requests=dict(A=A,B=B))
assert sum(x['tokens'] for x in plan['reservations'])+1837727<=2500000
def upper(t,o):return (t*(.1+.125)*2+o*.5*1.5)*1.1*2/1000000
plan['whole_batch_max_reserved_usd']=sum(upper(x['tokens'],x['output']) for x in plan['reservations'])
assert 1.85036643+plan['whole_batch_max_reserved_usd']<=3
(H/'AB_PLAN.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in plan.items() if k in ('scope','start','reserved_requests','whole_batch_max_reserved_usd')}))
