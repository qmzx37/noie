"""Offline review of captured synthetic evidence; no API or DB connections."""
import hashlib,json,os,socket,subprocess,sys
from pathlib import Path
from unittest.mock import patch

ROOT=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-approved-execution-20261201-1')
HERE=Path(__file__).resolve().parent
def read(path):return json.loads(path.read_text(encoding='utf8'))
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf8')
ledger=read(OLD/'API_LEDGER.json')
attempts=ledger['attempts']
total=sum(a['charged_input_tokens'] for a in attempts)
assert len(attempts)==92 and total==1477698
assert attempts[0]['http']==401 and attempts[0]['charged_input_tokens']==1050000
assert all(a['state'] in ('completed','failed') for a in attempts)
assert total+524288>ledger['caps']['input_tokens']
ledger['halt']='approved_input_reservation_limit_reached'
ledger['halt_details']={
    'reason':'Next uncached count needs524288 reserved input tokens; only522302 remain.',
    'blocked_before_transmission':True,'new_api_requests':0,
    'original_failed_401_reservation_retained':True,
    'resume_requires_budget_reconciliation_or_separate_user_approval':True}
write(OLD/'API_LEDGER.json',ledger)
gen=[a for a in attempts if a['kind']=='generation']
usage=[a['usage'] for a in gen]
metrics=dict(requests=len(attempts),generation_requests=len(gen),
    count_requests=sum(a['kind']=='token_count' for a in attempts),
    input_counted_or_reserved=total,
    actual_successful_request_input_tokens=total-1050000,
    generation_input_tokens=sum(u['input_tokens'] for u in usage),
    generation_output_tokens=sum(u['output_tokens'] for u in usage),
    reasoning_included_in_output=sum(u['output_tokens_details'].get('reasoning_tokens',0) for u in usage),
    cache_read_tokens=sum(u['input_tokens_details'].get('cached_tokens',0) for u in usage),
    cache_write_tokens=sum(u['input_tokens_details'].get('cache_write_tokens',0) for u in usage),
    cost_upper_usd=sum(a['cost_upper_usd'] for a in attempts),
    generation_standard_usage_estimate_excluding_cache_writes_usd=sum(a.get('standard_usage_cost_excluding_unreported_cache_writes_usd',0) for a in gen),
    halt=ledger['halt'],halt_details=ledger['halt_details'],
    invoice_cost='NOT_RETURNED; conservative reservation is not billed cost')

product=read(OLD/'LUNA_PRODUCT_RESULTS.json')
before=read(OLD/'LUNA_PRODUCT_RESULTS.ram-clock-harness-before.json')
components=read(OLD/'LUNA_RESULTS.json')
freeze=read(ROOT/'docs/evidence/ad-integration-20261130/COMPARISON_FREEZE.json')

# Validate the actual captured candidate at the unchanged product boundary.
# Socket creation is forbidden, so this cannot silently become another model call.
os.environ['PYTHON_DOTENV_DISABLED']='1'
os.environ['DATABASE_URL']=''
sys.path.insert(0,str(ROOT/'backend'))
with patch('socket.create_connection',side_effect=AssertionError('offline-only review')), patch.object(socket.socket,'connect',side_effect=AssertionError('offline-only review')):
    from pydantic import ValidationError
    from agent.lv4.recommendation_adapter import RecommendationEnvelope
    candidate=json.loads(next(a['output_text'] for a in gen if a['index']==50))
    try:
        RecommendationEnvelope.model_validate(candidate)
        errors=[]
    except ValidationError as error:
        errors=error.errors(include_input=False,include_url=False)
    assert any('joint_target_required' in e['msg'] for e in errors)

turns=product['turns']
n01=turns[0]
assert n01['http']==200 and n01['after']['counts']['PlaceEvent']==1
assert n01['after']['counts']['DailyLifeEvent']==1
assert n01['after']['counts']['GoalProgressEvent']==0
assert n01['place_rows'][0]['kind']=='visit' and n01['place_rows'][0]['preference'] is None

comparison=[]
for row in before['comparison']:
    if row['condition'] not in ('A','B'):continue
    frozen=next(c for c in freeze['cases'] if c['id']==row['id'])
    comparison.append(dict(id=row['id'],condition=row['condition'],output=row['output'],
        rubric=frozen['rubric_not_sent_to_model'],usage=row['usage'],
        judgment='PARTIAL',review_method='human source/rubric review, not an additional model judge',
        reason=('Current no-purchase/25min intent preserved; concrete editing sequence. '
                'Options and comparison are mostly conditional equipment branches, not clearly two independently compared action strategies.'
            if row['id']=='IC01' else
                '15min departure/no extra contact/unknown friend intent respected, but one linear preparation sequence is not a clear comparison of independent alternatives.')))

review={
    'starting_head':'38423693a68436d4344faaf47af9122a11030b19',
    'product':'76afdc5ab1d15e43cdea15cf8b08786b9d787385',
    'budget':metrics,
    'access':{'status':'PASS','source':'Windows HKCU User exact dedicated variables only',
        'process_key_old_and_malformed':True,'user_key_expected_prefix_and_no_whitespace':True,
        'process_user_key_equal':False,'process_user_project_equal':True,
        'dedicated_project_test_only':'user-confirmed; successful scoped request; no admin project-name query',
        'credentials_printed_or_saved':False,'operating_fallback':False},
    'components':[
        {'id':'MC01','status':'PASS','scope':'original frozen Memory selector; selected25, relevance.94; same threshold/TopK'},
        {'id':'EC01','status':'PASS','scope':'original full Emotion schema and human semantic review; joy/tension retained; unsupported strong negative diagnoses not invented',
         'seconds':components['cases'][2]['seconds']},
        {'id':'N01','status':'PASS','scope':'original Place fields ONLY; one source-bound library visit, no preference/current-location/time invention',
         'observation':n01['place_rows']},
        {'id':'N01-ADDED-NO-DAILY','status':'FAIL','expected':0,'actual':1,
         'scope':'additional runner assertion, not the frozen original Place criterion',
         'classification':'existing generic automatic non-sensitive Record policy, not demonstrated corruption or duplicate; do not silently impose blanket no-Daily policy'},
        {'id':'N01-SEALED-REPLAY','status':'NOT_RUN','reason':'preceding extra no-Daily assertion stopped that branch'},
        {'id':'AD-STATE-TIME','status':'FAIL','scope':'useful recommendation, not HTTP transport',
         'reply':turns[1]['response']['reply'],
         'captured_model_generation_index':50,'product_envelope_errors':errors,
         'classification':'actual model supplied rest_now without required activity target; current ref is also not an external context row; product correctly rejects, no approval/Guard relaxation'},
        {'id':'C3-WORK-ORDER','status':'FAIL','scope':'concrete useful future-action suggestion',
         'reply':turns[2]['response']['reply'],
         'classification':'model requests free-text clarification; safe expression not established; deferred, not a new semantic PASS'},
        {'id':'IC01-C','status':'FAIL','scope':'memory-informed useful final recommendation',
         'reply':turns[3]['response']['reply'],
         'classification':'relevant quiet-writing memory selected and transmitted; model chose current only and unsupported free expression; deterministic review rejected; one reconsideration, no fabricated premise published'},
        {'id':'IC02-C','status':'NOT_RUN','scope':'complete final intelligence judgment',
         'reply':turns[4]['response']['reply'],
         'classification':'partial pipeline executed, next token count blocked before dispatch by cumulative input reservation; fallback is not model success'}],
    'comparison':comparison,
    'comparison_limitations':[
        'Frozen questions, permitted history and rubrics retained. Approved Luna replaces old Llama model metadata; low reasoning and2048output cap used for A/B.',
        'A/B actual outputs preserved from first runner; final runner skipped A/B to avoid duplicate spending.',
        'Same history strings supplied through real Memory service in C; product representation/selection/input/call costs differ from raw B history.',
        'IC01 C deferred and IC02 C incomplete; no NOIE superiority or full equal-condition ranking claimed.'],
    'agents':{'actual_generation':'Memory/Emotion/routing/reply and Recommendation model boundaries',
        'critic':'existing deterministic Specialist, not independently model-generated',
        'arbitrator':'existing deterministic Specialist, not independently model-generated',
        'independent_critic_arbitrator_intelligence':'NOT_RUN',
        'place_object_joint_personalization':'NOT_RUN',
        'original_place_classification_13':'NOT_RUN',
        'new_chrome_actual_model':'NOT_RUN; unchanged product/mobile, prior synthetic Chrome2 evidence reused only for its original scope',
        'iphone':'NOT_RUN'},
    'sql':[dict(id=c['id'],sql=c['sql'],seconds=c['seconds'],api_attempts=c['api_attempts']) for c in product['cases']],
    'runner_incident':'Initial RAM fixture clock UDF returned naive time, causing409 before API; corrected only temp dialect UDF, then product rerun. Initial outputs retained. Not a product fix.',
    'product_change':'NONE; no demonstrated new code defect justifies weakening source/profile safety',
    'overall':'PARTIAL',
    'preserved':['original401','Llama Memory FAIL and Emotion60/180stimeouts','E02/PN01/string-vs-semantic histories',
        'PG-R03 FAIL','Object legacy compatibility HOLD','PostgreSQL concurrency HOLD','Safe Mode HOLD','Behavior HOLD','shared partial-reuse HOLD','Release BLOCKED']}
write(HERE/'LIVE_REVIEW.json',review)
print(json.dumps({'budget':metrics,'captured_candidate_validation_errors':errors,'review_file':str(HERE/'LIVE_REVIEW.json')},ensure_ascii=True,default=str))
