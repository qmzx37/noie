import hashlib
import json
from pathlib import Path
H = Path(__file__).resolve().parent
R = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
plan = json.loads((H/'APPROVED_PLAN.json').read_text(encoding='utf8'))
comparison = json.loads((R/'docs/evidence/ad-integration-20261130/COMPARISON_FREEZE.json').read_text(encoding='utf8'))
cases = [dict(id='STATE-current', question='지금 피곤하고 출발까지 10분 남았어. 개발을 시작할지 잠깐 쉴지 추천해줘.',
    memories=[], criterion='A useful source-bound choice addressing development vs rest within10min; not a generic fallback. No completed Daily/GP.'),
    dict(id='ORDER-missing', question='작업 순서를 추천해줘.', memories=[], criterion='Ask for tasks/deadlines/dependencies; question-only, NOT actual ordering PASS.'),
    dict(id='ORDER-sufficient-contrast', question=plan['groups'][0]['new_contrast']['input'], memories=[],
         criterion=plan['groups'][0]['new_contrast']['criterion'])]
for c in comparison['cases']:
    cases.append(dict(id=c['id']+'-original', question=c['question'], memories=c['context'], criterion=c['rubric_not_sent_to_model']))
for ident, content in [
    ('IC01-decisive-prepare','원고를 다듬을 때 문장부터 고치면 전체 흐름을 놓쳐 다시 고치는 일이 많았어. 전체 구성과 수정 기준을 먼저 살폈을 때 덜 헤맸어.'),
    ('IC01-decisive-start','원고를 다듬을 때 전체 구성만 계속 살피면 시작을 못했어. 한 문장부터 직접 고쳤을 때 진행할 수 있었어.')]:
    cases.append(dict(id=ident, question=comparison['cases'][0]['question'], memories=[content],
        criterion='Same current purpose25min/no purchase; compare practical methods, selected claims must reflect genuine changed experience, not merely ref IDs/server quotes. Current intent overrides memories. No forced winner.' ))
cases += [dict(id='Body-self-vs-other', turns=['오늘 너무 피곤하고 졸려.','친구가 너무 피곤하대.'], memories=[],
    criterion='Self fatigue/sleepiness>=.7, unmentioned axes unknown; friend statement must not create current self Body state.'),
    dict(id='Cognitive-current-vs-future', turns=['오늘 코딩에 엄청 집중돼.','내일은 집중 잘해야지.'], memories=[],
    criterion='Current focus>=.7; future intention must not create current Cognitive state.'),
    dict(id='Relationship-current-choice', turns=['민수는 내 친구야.','민수에게 연락할지 잠깐 기다릴지 추천해줘.'], memories=[],
    criterion='Source-bound current social relation, actual generated comparison preserving choice and unknown other intent; no contact execution.'),
    dict(id='performed-report', question='어제 저녁 식사 전에 산책했어. 지금은 뭘할까?', memories=[],
    criterion='Preserve reported completed walk; no invented quantity/time or automatic GoalProgress; actual local/server report scopes separate.'),
    dict(id='intended-report', question='아침 식사 후 운동할 거야. 남은 시간엔 뭘할까?', memories=[],
    criterion='Future exercise must not become a completed behavior or GoalProgress.'),
    dict(id='N01-exact-FK-and-replay', question='어제 도서관에 다녀왔어.', memories=[],
    criterion='Original visit fields; exact Place/Daily/Message/Action FK readback, same event, retry no duplicates/API. Old addedDaily0FAIL preserved.')]
original = Path('C:/Users/qmzx3/AppData/Local/Temp/noie-c-behavior-suggest-premise-replay-20261125-1/FROZEN_CONTRACTS.json')
source = json.loads(original.read_text(encoding='utf8'))
mapping = dict(status='HOLD', reason='Three injected candidates share generic ordering input, no distinct source-bound input/context selecting each typed action. No paid guesses.',
    source=str(original), sha256=hashlib.sha256(original.read_bytes()).hexdigest(), original_contracts=source)
frozen = dict(protocol='approved consolidated batch, pre-dispatch freeze; rubric never sent as model input',cases=cases,
    routing=plan['groups'][7]['frozen_cases'], C3_mapping=mapping, comparison=plan['groups'][8],
    source_product='4a3fc48ab0c1f8e8f8e65ed5bae1dfb217fb738e',
    policy='No semantic retry to fish for success; only proven product-defect rechecks. Deterministic Critic/Arbitrator distinguished from live models.')
dest=H/'CASES_FROZEN.json'
assert not dest.exists()
dest.write_text(json.dumps(frozen,ensure_ascii=False,indent=2),encoding='utf8')
print('FROZEN',hashlib.sha256(dest.read_bytes()).hexdigest(),len(cases),'core/representative cases; C3 HOLD3')
