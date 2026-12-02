"""Offline classification of existing artifacts; no model, DB or authority mutation."""
import hashlib,json,socket,sys
from pathlib import Path
sys.dont_write_bytecode=True
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
H=Path(__file__).resolve().parent
P=R/'docs/evidence/ad-residual-intelligence-20261202'
T=Path('C:/Users/qmzx3/AppData/Local/Temp')
ledger_path=P/'raw/API_LEDGER.json'
ledger_bytes=ledger_path.read_bytes();ledger=json.loads(ledger_bytes)
assert len(ledger['attempts'])==576
assert sum(r['kind']=='generation'for r in ledger['attempts'])==307
assert sum(r['charged_input_tokens']for r in ledger['attempts'])==4167376
first=dict(ledger['attempts'][0]);assert first['http']==401
network_attempts=[]
def denied(*a,**kw):
    network_attempts.append(True);raise AssertionError('offline assessment forbids network')
socket.socket.connect=denied;socket.create_connection=denied
sys.path[:0]=[str(R/'backend'),str(T/'noie-ad-core-four-20261202-1/deps'),
 'C:/Users/qmzx3/AppData/Roaming/Python/Python314/site-packages']
call=next(r for r in ledger['attempts']if r['index']==559)
payload=json.loads(call['request']['input'][1]['content']);candidate=json.loads(call['output_text'])
domain=json.loads((P/'raw/RESULTS_domains.json').read_text(encoding='utf8'))
case=next(c for c in domain['cases']if c['id']=='corrected-place-purpose-experience')
assert case['observed']['turn']['response']['reply']==domain['pipeline'][-1]['result']['recommendation_opinion']['conclusion']
assert candidate['place_suggestion'] is None and candidate['needs_user_input'] is True
assert domain['pipeline'][-1]['evidence_complete'] is True
summaries={e['evidence_ref']:e['summary']for e in payload['recommendation_evidence']if e['source_type']=='place'}
from agent.place_suggestion import PlaceSuggestion
from agent.lv4.place_question import PlaceQuestion
question=PlaceQuestion.model_validate(candidate['place_question']).render(payload['current_user_utterance'],summaries)
assert question==case['observed']['turn']['response']['reply']
probe=PlaceSuggestion(version='place-suggestion-v1',purpose='reading',preference_ref='place_0',experience_refs=('place_1',))
probe.question(payload['current_user_utterance']);arguments=probe.arguments(summaries)
assert 'Atlas 별관' in arguments.primary_action
original_path=T/'noie-c-behavior-suggest-premise-replay-20261125-1/FROZEN_CONTRACTS.json'
freeze_path=T/'noie-c-future-action-expression-20261126-1/PRE_EXECUTION_FREEZE.json'
matrix_path=T/'noie-c-future-action-expression-20261126-1/RESULT_MATRIX.json'
freeze=json.loads(freeze_path.read_text(encoding='utf8'));original=json.loads(original_path.read_text(encoding='utf8'))
matrix=json.loads(matrix_path.read_text(encoding='utf8'))
assert hashlib.sha256(original_path.read_bytes()).hexdigest()==freeze['original_sha256']
c3=[]
for ident in ('B13-C01','B13-C02','B13-C03'):
    spec=next(c for c in original['specs']if c['id']==ident)
    typed=next(c for c in freeze['cases']if c['id']==ident+'-TYPED')
    result=next(c for c in matrix if c['id']==ident+'-TYPED')
    assert typed['original']==spec
    assert result['literal']['status']=='FAIL' and result['semantic']['meaning_preserved'] is True
    c3.append(dict(id=ident,original=spec,typed_mapping=typed['future'],
        preserved_assertion=result['literal']['expectation'],historical_literal='FAIL',historical_typed_meaning='PASS',
        current_mapping='FOUND_FOR_CONTROLLED_ORIGINAL',actual_model='NOT_RUN/HOLD; no distinct original input context'))
assert {c['original']['text']for c in c3}=={'작업 순서를 추천해줘.'}
assert ledger_path.read_bytes()==ledger_bytes and not network_attempts
result=dict(product='181f6fc44c05dd9bbce16be13af1a35cb72d80f4',start_handoff='de7b746d1e6563de62c08a3f6caa8f0363e9cfff',
 scope='Offline evidence/contract diagnosis only; not a new /chat, live model, DB or browser PASS',
 place=dict(original_question=payload['current_user_utterance'],model_call_index=559,
   transmitted_evidence=payload['recommendation_evidence'],actual_model_candidate=candidate,
   final_reply=question,pipeline_status=domain['pipeline'][-1]['result']['pipeline_status'],
   evidence_complete=True,original_concrete_recommendation='FAIL_RETAINED',
   current_objective_facts='unknown; not required to assert for a conditional attributed candidate',
   information='reported preference, purpose, experience and confirmed label present; no demonstrated required input omission',
   contract_probe=dict(kind='hypothetical existing typed candidate, NOT actual model output or full source/Guard validation',
     result='shape and expression eligible using exact captured summaries',primary_action=arguments.primary_action),
   first_observed_boundary='model returns place_question and place_suggestion=null before Critic/Arbitrator/Guard',
   cause='observed model/profile selection; prompt ambiguity possible but causal defect NOT_PROVEN; no intrinsic model-capacity conclusion',
   product_fix='NONE; converting this question into a suggestion would force a decision not made by the model'),
 c3=dict(rows=c3,missing='original discriminating context, if it existed; not the three injected candidate strings',
   live_hold_unchanged=True,similar_inputs_used=False),
 reviewers=dict(status='NOT_RUN independent actual-model reasoning',
   evidence=['docs/LV4_SPEC.md:72-73,99-100','docs/A2_CRITIC_ARGUMENTS.md:87-95','docs/A2_ARBITRATOR_DEEPENING.md:99-108'],
   product='existing bounded deterministic Specialists; not a newly identified broken model adapter',
   disposition='retain evaluation limitation; do not invent a mandatory new independent LLM Agent'),
 budget=dict(new_api_requests=0,new_generations=0,network_attempts=0,ledger_sha256=hashlib.sha256(ledger_bytes).hexdigest(),
   unchanged=True,requests=576,generations=307,input_counted_or_reserved=4167376,upper_usd='4.24811904',
   first_401_sha256=hashlib.sha256(json.dumps(first,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
   first_401_preserved=True,ledger_halt=ledger['halt'],credentials_read=False),
 evidence_source_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest()for p in (original_path,freeze_path,matrix_path)},
 possible_future_place_recheck=dict(execute=False,requires_separate_user_approval=True,cases=1,
   maximum_api_requests_including_counts=20,maximum_generations=10,maximum_output_each=8192,
   maximum_input_counted_or_reserved=1169408,conservative_increment_usd='1.29288192',
   existing_sample=dict(api=12,generations=7,upper_usd='0.08461629'),
   purpose='only if concrete Place acceptance is re-evaluated after an approved change or explicit quality decision; not success fishing',
   c3_requests_before_context_recovery=0))
(H/'EVIDENCE.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print('Offline evidence extracted; paid API0, network0, ledger bytes unchanged; controlled C3 originals3 mapped; no new model PASS')
