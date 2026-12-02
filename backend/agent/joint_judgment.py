"""Source-only joint suggestions, without model fact strings or domain execution authority."""
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,timezone
from typing import Literal
from pydantic import AwareDatetime,Field,model_validator
from agent.lv4.schemas import ContractModel,ShortText,OpinionEvidence,AgentOpinion
from agent.place_suggestion import PlaceSuggestion
from agent.activity_comparison import ActivityTarget,OPERATIONS as ACTIVITY_OPERATIONS

PROFILE='joint-judgment-v1'
_review_materials=ContextVar('joint_compiled_review_materials',default=None)


@contextmanager
def compiled_review_scope():
    token=_review_materials.set([])
    try:yield
    finally:_review_materials.reset(token)


def relative_activity_proven(request,choices):
    """Only exact expressions compiled in this request, never a public trust flag."""
    if not choices or request.recommendation_opinion.candidate_contract!='joint':return False
    sources={(e.source_type,e.evidence_ref,e.summary) for e in request.recommendation_opinion.evidence if e.source_type!='opinion'}
    for material in _review_materials.get() or ():
        if material.question!=request.current_utterance:continue
        expected={('utterance','current',material.question),*((('state' if r['domain'] in {'body','emotion','cognitive'} else r['domain']),ref,r['summary']) for ref,r in material.rows.items())}
        if sources!=expected:continue
        texts=[]
        for option in material.plan.choices:
            if not option.activity or option.operation=='order_tasks':continue
            from agent.activity_comparison import policy
            policy(option,material.question,material.rows,request.reference_time,captured_at=material.captured_at)
            text=render(option,material.question,material.rows,material.captured_at,expression_version=material.expression_version)[0]
            if not re.search(r'\d+\s*시(?!간)|\d{1,2}:\d{2}',text):texts.append(text)
        if all(c.summary in texts for c in choices):return True
    return False


class UnsupportedJointChoices(ValueError):
    """전체 묶음의 기존 검증 오류만 보존합니다. 새 후보나 실행 권한은 아닙니다."""
    def __init__(self, rejected):
        super().__init__('joint_no_supported_choice')
        self.rejected = tuple(rejected)


class JointOption(ContractModel):
    operation:Literal['consider_place','defer_place','continue_use','check_use','review_repair','review_replacement','defer_decision',
        'start_activity','prepare_activity','defer_activity','rest_now','order_tasks']
    place:PlaceSuggestion|None=None
    object_ref:Literal['object_0']|None=None
    activity:ActivityTarget|None=None
    context_refs:tuple[ShortText,...]=Field(default=(),max_length=6)

    @model_validator(mode='after')
    def target(self):
        if sum(x is not None for x in (self.place,self.object_ref,self.activity))!=1:raise ValueError('joint_target_required')
        if (self.place is not None)!=(self.operation in {'consider_place','defer_place'}):raise ValueError('joint_operation_target')
        if (self.activity is not None)!=(self.operation in ACTIVITY_OPERATIONS):raise ValueError('joint_activity_target')
        if len(set(self.refs()))!=len(self.refs()):raise ValueError('joint_duplicate_ref')
        return self

    def refs(self):return [*(self.place.refs() if self.place else (self.object_ref,) if self.object_ref else ()),*self.context_refs]


class JointPlan(ContractModel):
    version:Literal['joint-judgment-v1']
    choices:tuple[JointOption,...]=Field(min_length=1,max_length=2)
    comparison:Literal['alternatives']|None=None

    @model_validator(mode='after')
    def comparison_scope(self):
        if any(c.operation=='order_tasks' for c in self.choices) and (len(self.choices)!=1 or self.comparison):
            raise ValueError('task_order_single_sequence_required')
        if self.comparison and len({'place' if c.place else 'object' if c.object_ref else 'activity' for c in self.choices})!=1:
            raise ValueError('joint_comparison_different_problems')
        return self


class Material(ContractModel):
    plan:JointPlan
    question:ShortText
    captured_at:AwareDatetime
    rows:dict[str,dict]=Field(max_length=7)
    sources:tuple[dict,...]=Field(max_length=7)
    expression_version:Literal['comparison-v1','comparison-v2','comparison-v3','comparison-v4']='comparison-v1'

    @model_validator(mode='after')
    def current_request_only(self):
        # 외부 근거가 없는 경우에도 기존 활동 목적/시간 검증과 원문 봉인은 필요합니다.
        if (not self.rows or not self.sources) and (self.rows or self.sources or
                any(c.activity is None or c.refs() for c in self.plan.choices)):
            raise ValueError('joint_empty_external_source')
        if any(c.operation=='order_tasks' for c in self.plan.choices):
            if self.expression_version!='comparison-v4':raise ValueError('task_order_expression_version_required')
        elif any(c.activity and c.activity.category in {'writing','planning','departure'} for c in self.plan.choices) and self.expression_version!='comparison-v3':
            raise ValueError('joint_expression_version_required')
        return self

    def arguments(self):
        from agent.recommendation_schemas import RecommendationArguments
        pairs=[render(option,self.question,self.rows,self.captured_at,comparison=bool(self.plan.comparison),expression_version=self.expression_version) for option in self.plan.choices]
        if len({p[0] for p in pairs})!=len(pairs):raise ValueError('joint_duplicate_choice')
        rationale=' '.join(dict.fromkeys([*(p[2] for p in pairs if p[2]),*(p[1] for p in pairs)]))
        if self.plan.comparison:
            rationale+=' '+comparison_text(self.plan,self.rows)
        return RecommendationArguments(primary_action=pairs[0][0],alternative_action=pairs[1][0] if len(pairs)==2 else None,
            rationale=rationale,confidence=.7,recommendation_kind='tradeoff' if len(pairs)==2 else 'direct')

    def reply(self):
        args=self.arguments()
        return '\n'.join([args.rationale,'- 선택 후보: '+args.primary_action,*(['- 선택 후보: '+args.alternative_action] if args.alternative_action else [])])


def declined_operations(question):
    """현재 자신의 명시적 거부만 읽습니다. 선호 점수나 과거 보고는 금지 조건이 아닙니다."""
    from agent.recommendation_intent import forbidden
    return forbidden(question,{'review_repair':('수리',),'review_replacement':('교체',),'continue_use':('사용',)})


def assessments(plan,rows):
    """후보의 차이와 근거 의존성을 검토용으로 노출합니다. 순위나 비용을 발명하지 않습니다."""
    tradeoffs={
        'review_repair':('repair_information','수리 가능 여부와 견적을 먼저 확인하는 대안'),
        'review_replacement':('replacement_information','교체 후보와 비용을 먼저 확인하는 대안'),
        'continue_use':('maintain','보고된 정상 작동을 전제로 사용을 이어가며 경험을 살피는 대안'),
        'check_use':('check_before_change','구매·교체 전 현재 용도의 불편을 확인하는 대안'),
        'defer_decision':('defer','지금 결정을 보류하고 이후 다시 비교하는 대안'),
        'consider_place':('visit','보고한 장소에서 현재 목적의 활동을 시도하는 대안'),
        'defer_place':('defer_visit','지금 이동하지 않고 이후 장소 이용을 검토하는 대안'),
        'start_activity':('start','현재 목적의 작은 행동을 시작하는 대안'),
        'prepare_activity':('prepare','전체 수행 대신 준비 범위로 나누는 대안'),
        'defer_activity':('defer','현재 목적의 시작을 미루고 다시 선택하는 대안'),
        'rest_now':('rest','지금 과제 착수 대신 휴식을 선택하는 대안'),
        'order_tasks':('reported_order','보고된 작업과 선행 조건에 따른 순서 제안')}
    return [dict(candidate=f'candidate_{i}',operation=c.operation,target_ref=c.object_ref or (c.place.preference_ref if c.place else 'current'),
        distinction=tradeoffs[c.operation][0],tradeoff=tradeoffs[c.operation][1],evidence_refs=c.refs(),
        hard_constraint_refs=[r for r in c.refs() if rows[r]['domain']=='schedule'],
        reported_context_refs=[r for r in c.refs() if rows[r]['domain']!='schedule'],
        horizon='later' if c.operation in {'defer_place','defer_decision','defer_activity'} else 'now_or_conditional',
        benefit=tradeoffs[c.operation][1],burden='착수는 뒤로 미룸' if c.operation in {'defer_place','defer_decision','defer_activity','rest_now'} else '시간과 추가 확인이 필요',
        change_conditions=['현재 의사 변경',*[domain+' 근거의 변경·정정·철회·만료' for domain in sorted({rows[r]['domain'] for r in c.refs()})]],
        uncertainty='현재 영업·이동시간·환경은 미확인' if c.place else '실제 수행 결과·전체 소요 시간은 미확인' if c.activity else '견적·가격·사양·고장 원인·소요 시간은 미확인',
        ranking='unranked') for i,c in enumerate(plan.choices)]


def comparison_text(plan,rows):
    items=assessments(plan,rows)
    if all(c.activity for c in plan.choices):
        return ('비교하면, '+' 쪽과 '.join(item['benefit'] for item in items)+' 쪽이 있어요. '
            '시작이나 준비에는 시간이 필요하고, 쉬거나 미루면 착수는 뒤로 가요. '
            '어느 쪽의 결과가 더 좋을지는 확정하지 않았으며, 상태·일정·현재 의사가 바뀌면 다시 선택할 수 있어요.')
    return ('대안 비교: '+' / '.join(f'{i+1}안은 {item["tradeoff"]}' for i,item in enumerate(items))+
        '. 비용·소요 시간·결과의 우열은 확인하지 않았으므로 순위를 확정하지 않았어요. '
        '각 후보는 별도 선택이며 순서대로 실행하는 계획이나 실행 승인이 아니에요.')


class CandidatePremise(ContractModel):
    kind:Literal['current_request','time_window','capacity','duration','direct_report','external_information']
    status:Literal['reported','proposed','unknown']
    refs:tuple[ShortText,...]=Field(default=(),max_length=7)
    value:int|None=Field(default=None,strict=True,ge=0)
    unit:Literal['seconds']|None=None


def review_material(material):
    reviews=assessments(material.plan,material.rows)
    for choice,row in zip(material.plan.choices,reviews):
        premises=[CandidatePremise(kind='current_request',status='reported',refs=('current',))]
        if choice.activity:
            from agent.activity_comparison import policy
            info=policy(choice,material.question,material.rows,material.captured_at)
            budget=info['budget_seconds']
            premises.extend([
                CandidatePremise(kind='time_window',status='reported' if budget is not None else 'unknown',
                    refs=tuple(dict.fromkeys(['current',*info['schedule_refs']])),value=int(budget) if budget is not None else None,unit='seconds'),
                CandidatePremise(kind='capacity',status='unknown',refs=tuple(info['state_refs'])),
                CandidatePremise(kind='duration',status='proposed' if choice.activity.minutes else 'unknown',
                    value=choice.activity.minutes*60 if choice.activity.minutes else None,unit='seconds')])
        else:
            premises.extend([CandidatePremise(kind='direct_report',status='reported',refs=tuple(choice.place.refs() if choice.place else (choice.object_ref,))),
                CandidatePremise(kind='external_information',status='unknown')])
        row.update(preconditions=[p.model_dump(mode='json',exclude_none=True) for p in premises],execution_authority='none',feasibility='conditional')
    return reviews


def render(option,question,rows,now,*,comparison=False,expression_version='comparison-v1'):
    from agent.lv4.state_specialist import fuse_state
    refs=option.refs()
    if any(ref not in rows for ref in refs):raise ValueError('joint_unknown_ref')
    if option.activity:
        from agent.activity_comparison import render_activity
        return render_activity(option,question,rows,now,expression_version=expression_version)
    if option.operation in declined_operations(question):raise ValueError('joint_current_decline')
    selected={ref:rows[ref] for ref in refs}
    states=[OpinionEvidence(source_type='state',evidence_ref=ref,summary=r['summary'],interpretation=True)
        for ref,r in selected.items() if r['domain'] in {'body','emotion','cognitive'}]
    scores=[r['confidence'] for r in selected.values() if r['domain'] in {'body','emotion','cognitive'}]
    state=AgentOpinion(agent_name='state',conclusion='Source-bound observations',evidence=states,
        confidence=min(scores) if scores and all(s is not None for s in scores) else None,result_status='OK') if states else None
    load=bool(fuse_state(state,reference_time=now,current_utterance=question).constraints)
    timed=any(r['domain']=='schedule' for r in selected.values())
    goals=[json.loads(r['summary']) for r in selected.values() if r['domain']=='goal']
    goal=''
    if goals:
        from agent.lv4.goal_context import related
        from agent.lv4.recommendation_specialist import GOAL_WORDS
        if len(goals)!=1 or not related(goals[0]['statement'],question):raise ValueError('joint_goal_unrelated')
        labels={'study':'공부','development':'개발','assignment':'과제'}
        names=[labels[k] for k,words in GOAL_WORDS.items() if any(w in goals[0]['statement'].lower() for w in words)]
        if len(names)!=1:raise ValueError('joint_goal_ambiguous')
        goal=f'과거에 선언한 {names[0]} 목표는 참고하되 현재 진행 여부나 달성을 확정하지 않았어요. '
    constraint=('보고된 부담과 예정 일정을 고려해 지금 행동을 서두르지 않는 선택이에요. ' if load and timed else
        '보고된 부담을 고려해 당장 결정을 서두르지 않는 선택이에요. ' if load else
        '예정 일정과 충돌하지 않도록 실행 시점은 뒤로 두는 선택이에요. ' if timed else '')
    if option.place:
        from agent.lv4.place_context import PlaceContext,current_preference_report
        option.place.question(question)
        summaries={ref:selected[ref]['summary'] for ref in option.place.refs()}
        if any(selected[ref]['domain']!='place' for ref in option.place.refs()):raise ValueError('joint_place_source_kind')
        option.place.arguments(summaries)
        places=[PlaceContext.model_validate({**json.loads(s),'relevance':1}) for s in summaries.values()]
        identities={selected[ref]['identity'] for ref in option.place.refs()}
        if len(identities)!=1 or None in identities or any(current_preference_report(p,question) for p in places):
            raise ValueError('joint_place_identity_or_current_report')
        identity=next(iter(identities));visits=set()
        for ref,r in rows.items():
            if r['domain']!='place':continue
            item=PlaceContext.model_validate({**json.loads(r['summary']),'relevance':1})
            if current_preference_report(item,question):raise ValueError('joint_current_preference_precedes_history')
            if r['identity']!=identity:continue
            if item.preference_status or (item.kind=='preference' and item.preference!='like'):
                raise ValueError('joint_place_conflicting_report')
            if item.kind=='visit':visits.add(ref)
        if set(option.place.experience_refs)!=visits:raise ValueError('joint_place_experience_omitted')
        if (load or timed) and option.operation!='defer_place':raise ValueError('joint_immediate_visit_unproven')
        label=json.dumps(places[0].confirmed_place_label,ensure_ascii=False)
        purpose={'reading':'독서','study':'공부','rest':'휴식'}[option.place.purpose]
        action=(f'지금 이동 대신, 일정과 현재 부담을 확인한 뒤 {label}에서 {purpose}해 보는 것을 제안해요.'
            if option.operation=='defer_place' else f'{label}에서 {purpose}해 보는 것을 제안해요.')
        reason=f'직접 보고한 선호 {json.dumps(places[0].report.quote,ensure_ascii=False)}'
        for p in places[1:]:reason+='와 경험 '+json.dumps(p.report.quote,ensure_ascii=False)
        reason+='를 바탕으로 고른 조건부 후보예요. 현재 영업·혼잡도·거리·이동시간은 확인하지 않았어요. '
    else:
        item=selected[option.object_ref]
        if item['domain']!='object':raise ValueError('joint_object_source_kind')
        from agent.lv4.object_context import named,requested_facets
        from agent.thing_transition_schemas import digest
        reference=item.get('question_reference')
        if reference is not None:
            from uuid import UUID
            if (set(reference)!={'identity_id','question_sha256'} or str(UUID(reference['identity_id']))!=reference['identity_id']
                    or reference['question_sha256']!=digest(question)):raise ValueError('joint_object_question_changed')
        if (not named(item['label'],question) and reference is None) or not requested_facets(question):raise ValueError('joint_object_unrelated')
        data=json.loads(item['summary']);current=data['current'];history=data['history']
        facts=[f for f in history if f['kind']=='evaluation' and f.get('reason')]
        if not facts:raise ValueError('joint_object_reason_missing')
        active=[f for f in facts if f['scope']=='current']
        facts=active or facts
        if len({f['value'] for f in facts})>1:raise ValueError('joint_object_evaluation_conflict')
        if item['use_unavailable'] and option.operation not in {'check_use','defer_decision'}:raise ValueError('joint_current_use_unavailable')
        if option.operation=='continue_use' and current.get('condition')!='working':raise ValueError('joint_working_unconfirmed')
        if option.operation in {'review_repair','review_replacement'} and current.get('condition')!='broken':
            raise ValueError('joint_current_fault_unconfirmed')
        if option.operation=='review_replacement' and current.get('ownership')!='owns':raise ValueError('joint_ownership_unconfirmed')
        label=json.dumps(item['label'],ensure_ascii=False)
        operations={'continue_use':f'{label}의 사용을 이어가며 보고한 경험이 현재 용도에서도 이어지는지 확인해 보세요.',
            'check_use':f'{label}의 구매·교체를 결정하기 전에 현재 용도에서도 보고한 경험이 이어지는지 확인해 보세요.',
            'review_repair':f'{label}의 수리 가능 여부를 확인하는 쪽을 검토해 보세요.',
            'review_replacement':(f'{label}의 교체 후보와 비용을 확인하는 쪽을 검토해 보세요.' if comparison else f'{label}의 수리 가능 여부와 교체 대안을 비교해 보세요.'),
            'defer_decision':f'{label}의 구매·교체 결정을 보류하고, 이후 현재 용도와 불편을 다시 확인해 보세요.'}
        action=('일정을 마친 뒤, ' if timed else '')+operations[option.operation]
        quote=json.dumps(facts[-1]['quote'],ensure_ascii=False)
        reason=f'보고하신 {quote} 경험을 판단 이유로 삼되, 이 경험만으로 지금도 고장이거나 교체가 필수라고 보지 않았어요. '
        if current.get('condition')=='working':reason+='현재 정상 작동 보고와 과거 평가는 구분했어요. '
        for ref,r in selected.items():
            if r['domain']=='memory':
                if not set(r['message_ids'])&set(item['message_ids']) or r['summary'].strip(' .!?') not in {f['quote'].strip(' .!?') for f in history}:
                    raise ValueError('joint_memory_wrong_object')
        reason+='제품 가격·사양·고장 원인은 확인하지 않았어요. '
    return action,reason,constraint+goal


def compile_material(plan,context,evidence,links,*,used_refs=None):
    from agent.chat_recommendation_binding import SourceBinding,digest
    by_ref={e.evidence_ref:e for e in evidence if e.source_type!='utterance'}
    sources={link.evidence_ref:link for link in links}
    rows={}
    for ref,item in by_ref.items():
        link=sources[ref]
        if link.validity!='VERIFIED_SOURCE':raise ValueError('joint_unverified_source')
        if link.domain not in {'place','object','goal','body','emotion','cognitive','schedule','memory'}:raise ValueError('joint_unsupported_source')
        row=dict(domain=link.domain,summary=item.summary,message_ids=[str(x) for x in link.message_ids])
        if link.domain=='schedule':
            s=link.snapshot[0];row['window']=dict(start_at=s['start_at'],end_at=s['end_at'])
        if link.domain=='object':
            from agent.lv4.object_context import question_reference
            row.update(label=context.objects[0].label,use_unavailable=context.objects[0]._origin['use_unavailable'])
            reference=question_reference(context.objects[0],context.current_utterance)
            if reference is not None:row['question_reference']=reference
        if link.domain=='place':
            ident=next(p._source_origin.identity_id for i,p in enumerate(context.places) if f'place_{i}'==ref)
            row['identity']=str(ident) if ident is not None else None
        if link.domain in {'body','emotion','cognitive'}:row['confidence']=getattr(context.state_context,link.domain).confidence
        rows[ref]=row
    valid=[];rejected=[];seen=set()
    for i,option in enumerate(plan.choices):
        try:
            # Missing a supplied state/time constraint cannot authorize immediate activity.
            required={ref for ref,r in rows.items() if r['domain'] in {'body','emotion','cognitive','schedule'}}
            if not required<=set(option.refs()):raise ValueError('joint_constraint_omitted')
            render(option,context.current_utterance,rows,context.reference_time,comparison=bool(plan.comparison),
                expression_version='comparison-v4' if option.operation=='order_tasks' else 'comparison-v3' if option.activity and option.activity.category in {'writing','planning','departure'} else 'comparison-v2')
            target=(rows[option.object_ref].get('question_reference',{}).get('identity_id',option.object_ref) if option.object_ref else
                rows[option.place.preference_ref]['identity'] if option.place else option.activity.category)
            key=(target,option.operation)
            if key in seen:raise ValueError('joint_duplicate_meaning')
            seen.add(key)
            valid.append(option)
        except (ValueError,KeyError,TypeError) as error:rejected.append((i,str(error)))
    if not valid:
        if (all(o.activity and o.activity.minutes is None for o in plan.choices)
                and len(rejected)==len(plan.choices) and all(code=='activity_duration_missing' for _,code in rejected)):
            from agent.activity_comparison import ReadinessRequired
            raise ReadinessRequired('activity_duration_missing')
        raise UnsupportedJointChoices(rejected)
    from agent.activity_comparison import order
    valid=order(valid,context.current_utterance,rows,context.reference_time)
    proofs=tuple(SourceBinding(domain=link.domain,evidence_ref=ref,owner_id=link.owner_id,record_id=link.record_id,
        message_ids=link.message_ids,snapshot_sha256=digest(link.snapshot),
        usage='MODEL_REPORTED_USED' if used_refs is None or ref in used_refs else 'SUPPLIED_TO_ADAPTER').model_dump(mode='json')
        for ref,link in sources.items())
    from agent.task_plan import current_task_plan
    runtime=current_task_plan();captured=context.reference_time
    if not rows and runtime is not None and runtime.plan.version=='request-tasks-v2':
        if runtime.query()!=context.current_utterance or runtime.reported_at is None:raise ValueError('joint_current_report_unbound')
        captured=runtime.reported_at
    result=Material(plan=JointPlan(version=PROFILE,choices=tuple(valid),comparison=plan.comparison if len(valid)>1 else None),question=context.current_utterance,
        captured_at=captured,rows=rows,sources=proofs,expression_version='comparison-v4' if any(c.operation=='order_tasks' for c in valid) else 'comparison-v3' if any(
            c.activity and c.activity.category in {'writing','planning','departure'} for c in valid) else 'comparison-v2')
    result.arguments()
    active=_review_materials.get()
    if active is not None:active.append(result)
    return result,rejected


def marked(decision):return isinstance(decision,dict) and 'joint_judgment' in decision


def output_schema(evidence, activity_categories, task_inventory=None):
    """Mirror target coupling before generation; runtime source checks still apply."""
    from copy import deepcopy
    schema=JointPlan.model_json_schema()
    option=schema['$defs']['JointOption']
    external=[e.evidence_ref for e in evidence if e.source_type!='utterance']
    refs={'type':'array','items':{'type':'string'},'maxItems':6 if external else 0}
    if external:refs['items']['enum']=external
    branches=[]
    def branch(operations,target,value):
        properties=deepcopy(option['properties'])
        properties.update(operation={'type':'string','enum':operations},context_refs=deepcopy(refs))
        for name in ('place','object_ref','activity'):properties[name]=value if name==target else {'type':'null'}
        branches.append({'type':'object','properties':properties,'required':list(properties),'additionalProperties':False})
    kinds={e.source_type for e in evidence}
    if 'place' in kinds:branch(['consider_place','defer_place'],'place',{'$ref':'#/$defs/PlaceSuggestion'})
    # Intersect supplied evidence with the existing runtime target contract.
    object_types=option['properties']['object_ref'].get('anyOf',[])
    object_refs=[e.evidence_ref for e in evidence if e.source_type=='object' and any(
        b.get('const')==e.evidence_ref or e.evidence_ref in b.get('enum',()) for b in object_types)]
    if object_refs:branch(['continue_use','check_use','review_repair','review_replacement','defer_decision'],'object_ref',{
        'type':'string','enum':object_refs})
    if activity_categories:
        for ops,minutes in ((['start_activity','prepare_activity'],{'anyOf':[{'type':'integer','minimum':1,'maximum':120},{'type':'null'}]}),
                (['rest_now','defer_activity'],{'type':'null'})):
            branch(ops,'activity',{'type':'object','properties':{'category':{'type':'string','enum':sorted(activity_categories)},'minutes':minutes},
                'required':['category','minutes'],'additionalProperties':False})
    if task_inventory is not None and 'planning' in activity_categories:
        branch(['order_tasks'],'activity',{'type':'object','properties':{'category':{'type':'string','enum':['planning']},
            'minutes':{'type':'null'},'task_order':{'type':'array','items':{'type':'integer','enum':[t['ref'] for t in task_inventory['tasks']]},
                'minItems':len(task_inventory['tasks']),'maxItems':len(task_inventory['tasks'])}},
            'required':['category','minutes','task_order'],'additionalProperties':False})
    schema['$defs']['JointOption']={'anyOf':branches}
    return schema


def require_arguments(arguments,decision):
    material=Material.model_validate(decision['joint_judgment'])
    if decision.get('status')!='ADOPTED' or decision.get('source')!='lv4' or arguments!=material.arguments():raise ValueError('joint_arguments_changed')
    return material


def validate_saved(db,context,row,action,envelope,*,now=None):
    from agent.place_read_scope import read_scope
    with read_scope(db):return _validate_saved(db,context,row,action,envelope,now=now)


def _validate_saved(db,context,row,action,envelope,*,now=None):
    from models import Message
    decision=action.metadata_['chat_delivery']['decision']
    return validate_material(db,context.user_id,db.get(Message,context.user_message_id).content,
        action.arguments,envelope.response['reply'],decision,envelope.evidence,now=now)


def validate_material(db,owner,question,arguments,reply,decision,evidence,*,now=None):
    """The same source-owned expression check for a sealed task's exact question span."""
    from agent.chat_recommendation_binding import SourceBinding,_source_snapshot,digest
    from agent.recommendation_schemas import RecommendationArguments
    material=Material.model_validate(decision['joint_judgment'])
    if material.question!=question:
        raise ValueError('joint_question_changed')
    if tuple(SourceBinding.model_validate(s) for s in material.sources)!=evidence:raise ValueError('joint_sources_changed')
    if set(material.rows)!={s.evidence_ref for s in evidence}:raise ValueError('joint_rows_changed')
    now=now or datetime.now(timezone.utc)
    for source in evidence:
        if source.owner_id!=owner:raise ValueError('joint_owner_changed')
        snapshot=_source_snapshot(db,source,now,question=material.question)
        if digest(snapshot)!=source.snapshot_sha256:raise ValueError('joint_source_changed')
        r=material.rows[source.evidence_ref]
        if r['domain']!=source.domain or r['message_ids']!=[str(x) for x in source.message_ids]:raise ValueError('joint_row_changed')
        if source.domain=='object' and (r['summary']!=snapshot[0]['projection']['summary'] or r['label']!=snapshot[0]['projection']['label']
                or r['use_unavailable']!=snapshot[0]['use_unavailable']):raise ValueError('joint_object_changed')
        if source.domain=='object' and r.get('question_reference') is not None:
            from agent.thing_transition_schemas import digest as question_digest
            if (snapshot[0]['question']!=material.question or r['question_reference']!=dict(
                    identity_id=snapshot[0]['identity'],question_sha256=question_digest(material.question))):
                raise ValueError('joint_object_identity_changed')
        if source.domain=='place':
            from agent.place_experience_service import read_place_source
            origin=read_place_source(db,source.owner_id,source.record_id,now,material.question)
            if r['summary']!=origin.summary or r['identity']!=str(origin.identity_id):raise ValueError('joint_place_changed')
        if source.domain=='memory' and r['summary']!=snapshot[0]:raise ValueError('joint_memory_changed')
        if source.domain=='goal':
            from agent.lv4.goal_context import GoalContext
            expected=GoalContext(statement=snapshot[0]['statement'],reported_at=snapshot[0]['reported_at']).summary()
            if r['summary']!=expected:raise ValueError('joint_goal_changed')
        if source.domain in {'body','emotion','cognitive'}:
            from agent.lv4.read_providers import read_body_source,read_emotion_source,read_cognitive_source
            from agent.lv4.state_specialist import AXES
            origin={'body':read_body_source,'emotion':read_emotion_source,'cognitive':read_cognitive_source}[source.domain](db,source.owner_id,source.record_id,now)
            expected=source.domain+': '+', '.join(f'{axis}={value}' for axis,value in zip(AXES[source.domain],origin.values) if value is not None)
            expected+='; time_basis=recorded_at; actual_observed_at=unknown'
            if r['summary']!=expected or r['confidence']!=origin.values[-1]:raise ValueError('joint_state_changed')
        if source.domain=='schedule':
            s=snapshot[0];expected=f"{s['title'][:120]}; start_at={s['start_at']}; end_at={s['end_at'] or 'unknown'}"
            if r['summary']!=expected:raise ValueError('joint_schedule_changed')
            if 'window' in r and r['window']!=dict(start_at=s['start_at'],end_at=s['end_at']):raise ValueError('joint_schedule_window_changed')
    # 봉인된 표현은 유지하되 제안한 시간 여유가 사라진 응답은 재게시하지 않습니다.
    from agent.activity_comparison import policy
    for choice in material.plan.choices:
        if choice.activity:policy(choice,material.question,material.rows,now,captured_at=material.captured_at)
    require_arguments(RecommendationArguments.model_validate(arguments),decision)
    if material.reply()!=reply:raise ValueError('joint_reply_changed')
    return material


def opinion_stamp(opinion):
    from agent.chat_recommendation_binding import digest
    return digest(dict(conclusion=opinion.conclusion,actions=[a.model_dump() for a in opinion.suggested_actions],
        evidence=[e.model_dump() for e in opinion.evidence]))


def reviewed_opinion(opinion):
    return opinion is not None and any(r.code=='joint_source_contract' and r.summary==opinion_stamp(opinion) for r in opinion.risks)
