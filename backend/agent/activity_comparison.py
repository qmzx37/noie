"""기존 joint 후보의 활동/시간 의미. DB 접근과 자유문장 재게시를 하지 않습니다."""
from datetime import datetime
import re
from typing import Literal
from pydantic import Field,StrictInt,model_serializer
from agent.lv4.schemas import ContractModel

OPERATIONS={'start_activity','prepare_activity','defer_activity','rest_now','order_tasks'}
LABELS={'study':'공부','development':'개발','assignment':'과제','writing':'글 다듬기','planning':'작업 순서 정리','departure':'출발 준비'}
EXTENDED_WORDS={'writing':('원고','글쓰기','글을','문장','퇴고','편집'),
    'planning':('작업순서','우선순위','일의순서','할일순서','뭐부터'),
    'departure':('출발','외출준비','나갈준비')}
WRITING_PREDICATES=('쓰','작성','다듬','고치','고쳐','수정','퇴고','편집')
READINESS_QUESTION='지금 제안할 활동에 쓸 시간 범위를 알려주실래요?'


class ReadinessRequired(ValueError):
    """기존 승인/실행과 무관한, 검증된 후보의 필수 정보 부족입니다."""


class ActivityTarget(ContractModel):
    category:Literal['study','development','assignment','writing','planning','departure']
    minutes:int|None=Field(default=None,strict=True,ge=1,le=120)
    task_order:tuple[StrictInt,...]|None=Field(default=None,min_length=2,max_length=12)

    @model_serializer(mode='wrap')
    def preserve_old_targets(self,handler):
        value=handler(self)
        if self.task_order is None:value.pop('task_order',None)
        return value


def purpose_clauses(question):
    # An explicit new own/current clause need not inherit a preceding declined noun.
    # Keep reported/third-person/hypothetical scopes outside this bounded split.
    clauses=[question]
    if not re.search(r'친구|동료|그녀|그사람|만약|가정|["“”‘’]',question):
        anchors=r'나는|저는|내가|제가'
        if re.match(r'\s*(?:새(?:로운)?|기존|다른|추가)\s+\S+(?:은|는|이|가)\s',question):
            anchors+='|오늘은|지금은|현재는'
        clauses=re.split(r'(?:않고|말고|대신)\s+(?=(?:'+anchors+r')\s)',question)
    return clauses


def mentioned_categories(text):
    """Topic relevance only, including history; never proof of current own intent."""
    from agent.lv4.recommendation_specialist import GOAL_WORDS
    text=re.sub(r'\s+','',text).lower()
    return {name for name,words in {**GOAL_WORDS,**EXTENDED_WORDS}.items()
        if any(w in text for w in words) and (name!='writing' or any(p in text for p in WRITING_PREDICATES))}


def categories(question):
    from agent.lv4.recommendation_specialist import _context_clauses
    clauses=purpose_clauses(question)
    return {name for part in clauses for clause in _context_clauses(part,nominal_subjects=('일정','상태','목표'))
        for name in mentioned_categories(clause)}


def reported_window(question):
    """Only explicit own departure/deadline intervals; never inferred task duration."""
    from agent.lv4.recommendation_specialist import _context_clauses
    values=[]
    for clause in _context_clauses(question,factual=True):
        for m in re.finditer(r'(?:출발|마감|약속|일정시작)(?:전)?까지(\d{1,3})(분|시간)남',clause):
            values.append(int(m[1])*(60 if m[2]=='분' else 3600))
        now=re.search(r'(?:지금|현재)(?:은|는)?(\d{1,2})시(?:(\d{1,2})분)?',clause)
        end=re.search(r'(\d{1,2})시(?:(\d{1,2})분)?(?:에|까지)?(?:출발|마감|나가)',clause)
        if now and end:
            nh,nm,eh,em=int(now[1]),int(now[2] or 0),int(end[1]),int(end[2] or 0)
            if nh<24 and eh<24 and nm<60 and em<60 and 0<=(eh*60+em)-(nh*60+nm)<=720:
                values.append(((eh*60+em)-(nh*60+nm))*60)
    return min(values) if values else None


def policy(option,question,rows,now,*,captured_at=None):
    from agent.lv4.recommendation_specialist import GOAL_WORDS
    from agent.recommendation_intent import operation_attitudes
    from agent.lv4.state_specialist import fuse_state
    from agent.lv4.schemas import AgentOpinion,OpinionEvidence
    target=option.activity
    if target is None or target.category not in categories(question):raise ValueError('activity_current_purpose_unconfirmed')
    if option.operation not in OPERATIONS:raise ValueError('activity_operation_invalid')
    if option.operation=='order_tasks':
        from agent.task_order_suggest import validate
        if target.category!='planning' or target.minutes is not None:raise ValueError('task_order_target_invalid')
        validate(target.task_order,question)
    elif target.task_order is not None:raise ValueError('task_order_operation_invalid')
    if option.operation in {'rest_now','defer_activity'} and target.minutes is not None:raise ValueError('activity_duration_irrelevant')
    attitudes={}
    for part in purpose_clauses(question):attitudes.update(operation_attitudes(part,{**GOAL_WORDS,**EXTENDED_WORDS}))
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
    reported=reported_window(question)
    if reported is not None:
        elapsed=max(0,(now-captured_at).total_seconds()) if captured_at else 0
        budgets.append(max(0,reported-elapsed))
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
    if option.operation=='order_tasks':
        if expression_version!='comparison-v4':raise ValueError('task_order_expression_version_required')
        from agent.task_order_suggest import render
        return render(option.activity.task_order,question)
    amount=f'{minutes}분 동안 ' if minutes else '작은 범위에서 '
    actions={
        'start_activity':f'{amount}{label}를 시작해 보는 쪽을 제안해요.',
        'prepare_activity':f'{amount}{label}에서 할 일을 나누고 한 가지를 고르는 준비를 제안해요.',
        'defer_activity':f'지금 {label} 시작은 미루고, 일정과 의사를 다시 확인한 뒤 선택해 보세요.',
        'rest_now':f'지금은 잠시 쉬는 쪽을 제안해요. {label}를 할지는 이후 다시 선택할 수 있어요.'}
    action=actions[option.operation]
    memory_reason=''
    if expression_version=='comparison-v3' and option.activity.category in EXTENDED_WORDS:
        category=option.activity.category
        if category=='writing':
            actions['start_activity']=f'{amount}원고의 한 부분을 골라 문장을 다듬는 쪽을 제안해요.'
            actions['prepare_activity']=f'{amount}고칠 부분과 수정 기준을 먼저 표시한 뒤 원고를 다듬는 쪽을 제안해요.'
        elif category=='planning':
            actions['start_activity']=f'{amount}할 일을 적고, 마감과 선행 조건을 확인해 먼저 할 일을 고르는 쪽을 제안해요.'
            actions['prepare_activity']=f'{amount}작업들을 작은 단계로 나누고, 먼저 필요한 단계부터 순서를 정하는 쪽을 제안해요.'
        elif category=='departure':
            actions['start_activity']=f'{amount}출발에 필요한 준비물을 확인하고 챙기는 쪽을 제안해요.'
            actions['prepare_activity']=f'{amount}출발 전 필요한 준비를 적고 한 가지씩 확인하는 쪽을 제안해요.'
        action=actions[option.operation]
        selected=[rows[r] for r in option.refs() if rows[r]['domain']=='memory']
        relevant=[r for r in rows.values() if r['domain']=='memory' and any(w in r['summary'] for w in EXTENDED_WORDS[category])]
        if selected and (len(selected)>2 or any(r not in relevant for r in selected)):
            raise ValueError('activity_memory_unrelated')
        if relevant and not selected:raise ValueError('activity_memory_omitted')
        if selected:
            import json
            quotes=' / '.join(json.dumps(r['summary'][:120]+('...' if len(r['summary'])>120 else ''),ensure_ascii=False) for r in selected)
            memory_reason=f'당시 사용자 보고 {quotes}를 현재 {label}의 방식 선택에 참고했어요. 현재 의사가 우선이며 장소나 사물의 객관적 특성을 확인한 것은 아니에요. '
            if option.operation=='start_activity':
                action='위 사용자 보고가 현재 작업 조건에도 맞는지 직접 확인한 뒤, '+action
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
    reason+=memory_reason+'시작·준비·휴식의 실제 결과와 작업 전체 소요 시간은 확인하지 않았어요. '
    return action,reason,''


def method_contract(category):
    """Expose existing renderer meanings, without ranking or selecting an answer."""
    return {
        'writing':dict(start_activity='원고의 한 부분을 골라 문장을 직접 다듬기',prepare_activity='고칠 부분과 수정 기준을 먼저 표시한 뒤 다듬기'),
        'planning':dict(start_activity='할 일과 마감·선행 조건을 적고 먼저 할 일을 고르기',prepare_activity='작업을 작은 단계로 나누어 선행 단계 확인하기'),
        'departure':dict(start_activity='출발 준비물을 확인하고 챙기기',prepare_activity='필요한 준비를 적고 하나씩 확인하기'),
    }.get(category,dict(start_activity='현재 활동의 작은 범위에 착수하기',prepare_activity='착수 전 할 일을 나누고 준비하기'))


def order(options,question,rows,now):
    activities=[o for o in options if o.activity]
    if len(activities)!=len(options):return options
    info=policy(activities[0],question,rows,now)
    # 의료적 불능/의무 판단이 아닌 기존 상태 부담의 제한적인 후보 우선 검토입니다.
    if info['load'] and info['current_attitude'] not in {'allow','prefer'}:
        return sorted(options,key=lambda o:o.operation not in {'rest_now','prepare_activity','defer_activity'})
    return options
