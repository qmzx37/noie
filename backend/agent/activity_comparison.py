"""기존 joint 후보의 활동/시간 의미. DB 접근과 자유문장 재게시를 하지 않습니다."""
from datetime import datetime
from typing import Literal
from pydantic import Field
from agent.lv4.schemas import ContractModel

OPERATIONS={'start_activity','prepare_activity','defer_activity','rest_now'}
LABELS={'study':'공부','development':'개발','assignment':'과제'}
READINESS_QUESTION='지금 제안할 활동에 쓸 시간 범위를 알려주실래요?'


class ReadinessRequired(ValueError):
    """기존 승인/실행과 무관한, 검증된 후보의 필수 정보 부족입니다."""


class ActivityTarget(ContractModel):
    category:Literal['study','development','assignment']
    minutes:int|None=Field(default=None,strict=True,ge=1,le=120)


def categories(question):
    from agent.lv4.recommendation_specialist import GOAL_WORDS,_context_clauses
    return {name for clause in _context_clauses(question,nominal_subjects=('일정','상태','목표'))
        for name,words in GOAL_WORDS.items() if any(w in clause for w in words)}


def policy(option,question,rows,now,*,captured_at=None):
    from agent.lv4.recommendation_specialist import GOAL_WORDS
    from agent.recommendation_intent import operation_attitudes
    from agent.lv4.state_specialist import fuse_state
    from agent.lv4.schemas import AgentOpinion,OpinionEvidence
    target=option.activity
    if target is None or target.category not in categories(question):raise ValueError('activity_current_purpose_unconfirmed')
    if option.operation not in OPERATIONS:raise ValueError('activity_operation_invalid')
    if option.operation in {'rest_now','defer_activity'} and target.minutes is not None:raise ValueError('activity_duration_irrelevant')
    attitudes=operation_attitudes(question,GOAL_WORDS)
    attitude=attitudes.get(target.category)
    if option.operation in {'start_activity','prepare_activity'} and attitude and attitude.kind=='forbid':raise ValueError('activity_current_decline')
    selected={ref:rows[ref] for ref in option.refs()}
    budgets=[];busy=False;schedule_refs=[]
    for ref,row in selected.items():
        if row['domain']!='schedule':continue
        window=row.get('window')
        if not window:raise ValueError('activity_schedule_window_missing')
        start=datetime.fromisoformat(window['start_at']);end=datetime.fromisoformat(window['end_at']) if window['end_at'] else None
        if start<=now and (end is None or end>=now):busy=True
        if start>now:budgets.append(int((start-now).total_seconds()))
        schedule_refs.append(ref)
    # 기존 현재 발화 시간 계약만 재사용하고 이동/작업 소요를 추측하지 않습니다.
    from agent.lv4.recommendation_specialist import contextual_candidate_order
    from agent.lv4.recommendation_context import RecommendationContext
    _,current=contextual_candidate_order([],fuse_state(None,reference_time=now,current_utterance=question),
        RecommendationContext(current_utterance=question,reference_time=now),[])
    if current['budget_seconds'] is not None:
        elapsed=max(0,(now-captured_at).total_seconds()) if captured_at else 0
        budgets.append(max(0,current['budget_seconds']-elapsed))
    budget=min(budgets) if budgets else None
    if busy and option.operation!='defer_activity':raise ValueError('activity_ongoing_schedule')
    if option.operation in {'start_activity','prepare_activity'} and budget is not None:
        if budget<=0:raise ValueError('activity_time_unproven')
        if target.minutes is None:raise ValueError('activity_duration_missing')
        if target.minutes*60>budget:raise ValueError('activity_time_unproven')
    observations=[OpinionEvidence(source_type='state',evidence_ref=ref,summary=r['summary'],interpretation=True)
        for ref,r in selected.items() if r['domain'] in {'body','emotion','cognitive'}]
    confidences=[r['confidence'] for r in selected.values() if r['domain'] in {'body','emotion','cognitive'} and r['confidence'] is not None]
    state=AgentOpinion(agent_name='state',conclusion='Source-bound observations',evidence=observations,
        confidence=min(confidences) if confidences else None,result_status='OK') if observations else None
    fusion=fuse_state(state,reference_time=now,current_utterance=question)
    return dict(budget_seconds=budget,busy=busy,load=bool(fusion.constraints),schedule_refs=schedule_refs,
        current_attitude=attitude.kind if attitude else None,state_refs=[e.evidence_ref for e in observations])


def render_activity(option,question,rows,now,*,expression_version='comparison-v1'):
    info=policy(option,question,rows,now);label=LABELS[option.activity.category];minutes=option.activity.minutes
    amount=f'{minutes}분 동안 ' if minutes else '작은 범위에서 '
    actions={
        'start_activity':f'{amount}{label}를 시작해 보는 쪽을 제안해요.',
        'prepare_activity':f'{amount}{label}에서 할 일을 나누고 한 가지를 고르는 준비를 제안해요.',
        'defer_activity':f'지금 {label} 시작은 미루고, 일정과 의사를 다시 확인한 뒤 선택해 보세요.',
        'rest_now':f'지금은 잠시 쉬는 쪽을 제안해요. {label}를 할지는 이후 다시 선택할 수 있어요.'}
    action=actions[option.operation]
    if expression_version=='comparison-v1':
        if info['budget_seconds'] is None and option.operation in {'start_activity','prepare_activity'}:action='그 시간을 낼 수 있다면, '+action
    elif option.operation in {'start_activity','prepare_activity'}:
        if minutes is None:action='가능한 시간과 부담을 확인한 뒤, '+action
        elif info['budget_seconds'] is None:action=f'{minutes}분을 낼 수 있고 현재 상태에 무리가 없다면, '+action
        else:action='현재 상태에서 무리가 없다면, '+action
    reason=''
    if info['load']:reason+='보고된 부담을 고려했지만 실제 수행 능력이나 휴식 효과를 확정한 것은 아니에요. '
    if info['schedule_refs'] or info['budget_seconds'] is not None:reason+='확인된 시간 제약 안에서만 시작 후보를 남겼어요. '
    if info['current_attitude']=='avoid':reason+='내키지 않는다는 현재 선호는 금지와 구분해 참고했어요. '
    if any(row['domain']=='goal' for row in rows.values()):reason+='과거 목표 선언은 장기적 참고이며 현재 진행 여부나 당장의 의무는 확인하지 않았어요. '
    reason+='시작·준비·휴식의 실제 결과와 작업 전체 소요 시간은 확인하지 않았어요. '
    return action,reason,''


def order(options,question,rows,now):
    activities=[o for o in options if o.activity]
    if len(activities)!=len(options):return options
    info=policy(activities[0],question,rows,now)
    # 의료적 불능/의무 판단이 아닌 기존 상태 부담의 제한적인 후보 우선 검토입니다.
    if info['load'] and info['current_attitude'] not in {'allow','prefer'}:
        return sorted(options,key=lambda o:o.operation not in {'rest_now','prepare_activity','defer_activity'})
    return options
