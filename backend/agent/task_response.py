"""Independent source-owned answers; one existing judgment, never a new executor."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field,model_serializer
from agent.task_plan import RequestTasks
from agent.chat_recommendation_binding import SourceBinding, digest

KEY = 'task_response_v1'
STATUSES = {
    'empty': '이 요청에서 확인할 수 있는 관련 근거를 찾지 못했어요.',
    'failed': '이 질문의 근거를 확인하지 못했어요. 다른 질문의 결과와 구분해 남겨둘게요.',
    'blocked': '필요한 선행 결과를 확인하지 못해 이 작업은 진행하지 않았어요.',
    'unavailable': '해당 근거가 변경되었거나 사용할 수 없어 답변에 포함하지 않았어요.',
    'approval_required': '승인 절차가 필요한 변경이라 실행하지 않았어요. 기존 확인 절차에서 대상을 확인해 주세요.',
    'needs_input': '대상과 요청 내용을 더 확인해야 해서 이 작업은 진행하지 않았어요.',
    'held': '판단 근거를 확인하지 못해 이 제안은 보류했어요.',
    'duration_unavailable': '말씀하신 시간 범위는 확인했지만 제안 후보의 소요 범위가 없어 이 판단은 보류했어요.',
}


class Part(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_id: str
    status: Literal['completed','empty','failed','blocked','unavailable','approval_required','needs_input','held','time_required','duration_unavailable']
    sources: tuple[SourceBinding,...] = Field(default=(),max_length=7)
    facts: tuple[str,...] = Field(default=(),max_length=7)
    judgment: dict | None = None
    action_proof: dict | None = None


class Material(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal['task-response-v1'] = 'task-response-v1'
    plan: RequestTasks
    input_sha256: str
    parts: tuple[Part,...] = Field(min_length=1,max_length=12)
    expression_version: Literal['task-expression-v1','task-expression-v2']='task-expression-v1'

    @model_serializer(mode='wrap')
    def preserve_old_seals(self,handler):
        value=handler(self)
        if self.expression_version=='task-expression-v1':value.pop('expression_version',None)
        return value


def marked(decision):
    return isinstance(decision,dict) and 'task_response' in decision


def query_for(plan, task):
    from agent.task_plan import task_query
    return task_query(plan,task)


def snapshot(db, binding, query, now):
    if binding.domain=='goal':
        from agent.lv4.goal_context import read_source
        origin=read_source(db,binding.owner_id,binding.record_id,now,query,for_read=True)
        if origin.message_ids!=binding.message_ids:raise ValueError('task_goal_changed')
        return origin.snapshot
    from agent.chat_recommendation_binding import _source_snapshot
    return _source_snapshot(db,binding,now,question=query)


def source_fact(binding, value):
    if binding.domain=='goal':return '당시 선언한 목표: '+value[0]['statement']+' (현재 진행·달성 여부는 확인하지 않았어요.)'
    if binding.domain=='schedule':
        row=value[0]
        return '저장된 일정: '+row['title']+' / 시작 '+row['start_at']+' / 종료 '+str(row['end_at'] or '미확인')
    if binding.domain=='memory':return '원문에 결속된 기억: '+value[0]
    if binding.domain=='object':
        projection=value[0]['projection'];data=json.loads(projection['summary'])
        history=' / '.join('보고: '+r['quote'] for r in data['history'])
        current=json.dumps(data['current'],ensure_ascii=False,sort_keys=True)
        return projection['label']+' / 현재 보고 상태: '+current+' / '+history+' (사용 경험을 소유 사실로 확대하지 않아요.)'
    raise ValueError('task_fact_domain_unsupported')


def _binding(domain,ref,owner,ident,ids,value,usage='PRODUCT_USED'):
    return SourceBinding(domain=domain,evidence_ref=ref,owner_id=owner,record_id=ident,
        message_ids=ids,snapshot_sha256=digest(value),usage=usage)


def read_part(runtime,task,parts,factory,memories):
    query=query_for(runtime.plan,task);now=datetime.now(timezone.utc);owner=runtime.owner
    from memory_use_policy_service import independent_read_scope
    with independent_read_scope(owner,'RECOMMENDATION'),factory() as db,db.no_autoflush:
        bindings=[]
        runtime.tool_calls.append(dict(task=task.task_id,tool=task.tool,source=task.source))
        if task.source=='goal':
            from agent.lv4.goal_context import candidates,read_source
            rows=candidates(db,owner,query)
            if len(rows)==1:
                origin=read_source(db,owner,rows[0].id,now,query,for_read=True)
                bindings=[_binding('goal','goal_0',owner,origin.record_id,origin.message_ids,origin.snapshot)]
        elif task.source=='object':
            from agent.lv4.object_context import read
            if task.tool=='object_detail':
                previous=parts[task.result_from]
                if len(previous.sources)!=1 or previous.sources[0].domain!='object':raise ValueError('task_result_not_unique')
                from agent.thing_app_service import read_thing
                from auth_context import AuthPrincipal
                target=previous.sources[0].record_id
                detail=read_thing(db,AuthPrincipal(owner),target)
                if detail.reference.identity_id!=target:raise ValueError('task_result_identity_changed')
            for item in read(db,owner,query,purpose='RECOMMENDATION'):
                origin=item._origin
                bindings.append(_binding('object','object_0',owner,UUID(origin['identity']),
                    tuple(UUID(v) for v in origin['messages']),(origin,)))
        elif task.source=='schedule':
            from agent.lv4.schedule_source import read_sources
            bindings=[_binding('schedule',o.evidence_ref,owner,o.record_id,o.message_ids,o.snapshot)
                for o in read_sources(db,owner,now,query)]
        elif task.source=='memory':
            from agent.lv4.read_providers import read_evidence_links
            from agent.lv4.schemas import OpinionEvidence
            links=read_evidence_links(session_factory=factory,user_id=owner,memories=memories,
                evidence=[OpinionEvidence(source_type='memory',summary=m.content,evidence_ref=f'memory_{i}')
                    for i,m in enumerate(memories[:4])],reference_time=now,question=query)
            bindings=[_binding(l.domain,l.evidence_ref,owner,l.record_id,l.message_ids,l.snapshot)
                for l in links if l.validity=='VERIFIED_SOURCE']
        else:raise ValueError('task_read_contract_unavailable')
        facts=tuple(source_fact(b,snapshot(db,b,query,now)) for b in bindings)
        return Part(task_id=task.task_id,status='completed' if bindings else 'empty',sources=tuple(bindings),facts=facts)


def render(material):
    by_id={t.task_id:t for t in material.plan.tasks};sections=[]
    parts={p.task_id:p for p in material.parts}
    for part in material.parts:
        task=by_id[part.task_id]
        if not task.answer and task.kind!='judge':continue
        if part.status=='time_required':
            from agent.activity_comparison import READINESS_QUESTION
            body=READINESS_QUESTION
        elif material.expression_version=='task-expression-v2' and part.status=='needs_input' and task.kind=='judge':
            body='이 판단은 아직 진행하지 않았어요. 한 요청에는 추천 한 건만 저장할 수 있어서, 이 질문을 별도로 보내 주세요.'
        elif material.expression_version=='task-expression-v2' and part.status=='blocked' and task.depends_on:
            missing=[by_id[d] for d in task.depends_on if parts[d].status=='empty']
            failed=[by_id[d] for d in task.depends_on if parts[d].status=='failed']
            if missing:
                prompts={'object':'대상 사물과 판단에 사용할 경험을 알려 주세요. 이름이 같다면 어느 사물인지 구분해 주세요.',
                    'goal':'어떤 목표를 뜻하는지와 판단에 사용할 원문을 알려 주세요.',
                    'schedule':'판단에 필요한 일정과 시간 범위를 알려 주세요.',
                    'memory':'어떤 경험을 참고하면 좋을지 알려 주세요.'}
                body='이번 요청에서 확인할 수 있는 선행 근거가 부족해 판단하지 않았어요. '+prompts.get(missing[0].source,'대상과 근거를 알려 주세요.')
            elif failed:body='선행 조회 결과를 확인하지 못해 이 판단은 진행하지 않았어요. 저장된 근거가 없다고 단정하지는 않았어요.'
            else:body=STATUSES[part.status]
        elif part.status!='completed':body=STATUSES[part.status]
        elif part.judgment is not None:body=part.judgment['reply']
        elif task.kind=='record':body='요청하신 보고를 기록했어요. 다른 작업의 완료를 뜻하지는 않아요.'
        else:body='\n'.join(part.facts)
        sections.append('질문: '+task.text+'\n'+body)
    return '\n\n'.join(sections)


def validate_expression(material):
    nodes={t.task_id:t for t in material.plan.tasks}
    if (material.plan.version!='request-tasks-v2' or len(nodes)!=len(material.plan.tasks)
            or len(set(p.task_id for p in material.parts))!=len(material.parts)
            or set(nodes)!={p.task_id for p in material.parts}
            or sum(p.judgment is not None for p in material.parts)>1
            or (material.expression_version=='task-expression-v1' and sum(t.kind=='judge' for t in material.plan.tasks)>1)):
        raise ValueError('task_parts_invalid')
    seen=set()
    for part in material.parts:
        task=nodes.get(part.task_id)
        if task is None:raise ValueError('task_part_unbound')
        if any(d not in seen for d in task.depends_on):raise ValueError('task_dependency_order_invalid')
        seen.add(task.task_id)
        if task.result_from is not None and (task.tool!='object_detail' and task.kind!='judge' or task.result_from not in task.depends_on
                or nodes[task.result_from].source!='object' or nodes[task.result_from].tool!='context'):
            raise ValueError('task_tool_changed')
        if task.kind=='judge' and task.result_from is not None:
            from agent.lv4.object_context import unresolved_reference
            if not unresolved_reference(task.text):raise ValueError('task_judgment_reference_changed')
        if part.status!='completed' and (part.sources or part.facts or part.judgment or part.action_proof):raise ValueError('task_failed_claims')
        if part.judgment is not None:
            from lv4_production_service import validate_suggest_reply
            from agent.recommendation_schemas import RecommendationArguments
            value=part.judgment
            if part.facts or part.action_proof:raise ValueError('task_judgment_mixed_authority')
            if task.kind!='judge' or 'task_response' in value['decision']:raise ValueError('task_nested_authority')
            validate_suggest_reply(value['reply'],RecommendationArguments.model_validate(value['arguments']),value['source'],
                decision=value['decision'],relationship_bound=value.get('relationship_bound',False))
        elif task.kind=='record' and part.status=='completed':
            if not part.action_proof or part.sources or part.facts:raise ValueError('task_record_unverified')
        elif part.status=='completed' and (task.kind!='read' or not part.sources or len(part.facts)!=len(part.sources)):
            raise ValueError('task_completed_without_source')


def validate_sources(db,owner,task,part,plan):
    from memory_use_policy_service import independent_read_scope
    with independent_read_scope(owner,'RECOMMENDATION'):
        if part.judgment is not None:
            from agent.joint_judgment import validate_material
            value=part.judgment
            from agent import current_utterance_judgment as current
            if current.marked(value['decision']):
                if part.sources:raise ValueError('task_current_judgment_external_source')
                current.check(value['arguments'],value['reply'],value['decision'],query_for(plan,task))
                return
            validate_material(db,owner,query_for(plan,task),value['arguments'],value['reply'],value['decision'],part.sources)
            return
        values=[]
        for binding in part.sources:
            if binding.owner_id!=owner:raise ValueError('task_source_owner_changed')
            value=snapshot(db,binding,query_for(plan,task),datetime.now(timezone.utc))
            if digest(value)!=binding.snapshot_sha256:raise ValueError('task_source_changed')
            values.append(value)
        if part.action_proof is not None:
            from models import AgentAction
            row=db.get(AgentAction,UUID(part.action_proof['id']),populate_existing=True)
            if (row is None or row.user_id!=owner or row.mode!='record' or row.requires_confirmation
                    or row.status!='completed' or row.execution_order!=task.action_order
                    or action_proof(row)!=part.action_proof):raise ValueError('task_record_changed')
        if part.judgment is None and part.status=='completed' and task.kind=='read':
            if tuple(source_fact(b,v) for b,v in zip(part.sources,values))!=part.facts:raise ValueError('task_fact_changed')


def seal_parts(runtime,parts,factory):
    nodes={t.task_id:t for t in runtime.plan.tasks}
    with factory() as db,db.no_autoflush:
        for key in runtime.order:
            part=parts[key];task=nodes[key]
            if any(parts[d].status!='completed' for d in task.depends_on):
                part=Part(task_id=key,status='blocked')
            elif part.status=='completed':
                try:
                    validate_sources(db,runtime.owner,task,part,runtime.plan)
                    if part.judgment is not None:require_dependencies(runtime,task,part,parts)
                except (ValueError,PermissionError):part=Part(task_id=key,status='unavailable')
            parts[key]=part;runtime.tasks[key]=part.status
    return parts


def require_dependencies(runtime,task,part,parts):
    from agent.joint_judgment import Material as Judgment
    from agent.current_utterance_judgment import marked as current_marked
    if current_marked(part.judgment['decision']):used=set()
    else:
        material=Judgment.model_validate(part.judgment['decision']['joint_judgment'])
        used={ref for choice in material.plan.choices for ref in choice.refs()}
    supplied={(b.domain,b.record_id,b.message_ids) for b in part.sources if b.evidence_ref in used}
    for key in runtime.ancestors(task.task_id):
        previous=parts[key]
        if any((b.domain,b.record_id,b.message_ids) not in supplied for b in previous.sources):
            raise ValueError('task_required_result_omitted')


def compose(runtime,context,factory,memories):
    from resource_budget import model_budget_scope
    # HTTP 공통 한도가 비활성화돼도 각 판단이 재판단 예산을 새로 만들지 않습니다.
    with model_budget_scope():
        return _compose(runtime,context,factory,memories)


def _compose(runtime,context,factory,memories):
    if runtime is None or runtime.plan.version!='request-tasks-v2':return None
    nodes={t.task_id:t for t in runtime.plan.tasks};parts={};arguments=None
    if runtime.error:
        parts={t.task_id:Part(task_id=t.task_id,status='blocked') for t in runtime.plan.tasks}
    else:
        for key in runtime.order:
            task=nodes[key]
            if any(parts[d].status!='completed' for d in task.depends_on):part=Part(task_id=key,status='blocked')
            elif task.kind=='read':
                try:part=read_part(runtime,task,parts,factory,memories)
                except Exception:part=Part(task_id=key,status='failed')
            elif task.kind=='judge':
                if any(p.judgment is not None for p in parts.values()):
                    part=Part(task_id=key,status='needs_input')
                else:
                    from agent.task_plan import task_scope
                    from lv4_production_service import try_lv4_production_decision
                    runtime.active_task=key
                    try:
                        with task_scope(runtime):value=try_lv4_production_decision(context=context,text=runtime.question,memories=memories)
                    finally:runtime.active_task=None
                    from agent.joint_judgment import marked as joint_marked
                    from agent.current_utterance_judgment import marked as current_marked
                    from agent.activity_comparison import READINESS_QUESTION
                    if value.recommendation is not None and value.evidence_complete and (joint_marked(value.audit()) or current_marked(value.audit())):
                        bindings=tuple(_binding(l.domain,l.evidence_ref,runtime.owner,l.record_id,l.message_ids,l.snapshot,l.usage)
                            for l in value.evidence_links if l.validity=='VERIFIED_SOURCE')
                        part=Part(task_id=key,status='completed',sources=bindings,judgment=dict(reply=value.reply,
                            arguments=value.recommendation.model_dump(mode='json'),decision=value.audit(),source='lv4',
                            relationship_bound=any(l.domain=='relationship' for l in value.evidence_links)))
                        try:
                            if not bindings:
                                with factory() as db:validate_sources(db,runtime.owner,task,part,runtime.plan)
                            require_dependencies(runtime,task,part,parts)
                        except ValueError:part=Part(task_id=key,status='unavailable')
                    elif value.status=='NEEDS_INPUT' and value.reply==READINESS_QUESTION:
                        from agent.lv4.recommendation_specialist import current_only_request
                        known_time=current_only_request(query_for(runtime.plan,task),datetime.now(timezone.utc))
                        part=Part(task_id=key,status='duration_unavailable' if known_time else 'time_required')
                    else:part=Part(task_id=key,status='held')
            elif task.kind=='record' and runtime.tasks[key]=='completed':
                from models import AgentAction
                from sqlalchemy import select
                with factory() as db:
                    rows=list(db.scalars(select(AgentAction).where(AgentAction.user_id==runtime.owner,
                        AgentAction.message_id==runtime.message_id,AgentAction.execution_order==task.action_order,
                        AgentAction.status=='completed',AgentAction.mode=='record').limit(2)))
                    part=Part(task_id=key,status='completed',action_proof=action_proof(rows[0])) if len(rows)==1 else Part(task_id=key,status='failed')
            else:part=Part(task_id=key,status='approval_required' if task.kind=='change' else
                'failed' if task.kind=='record' else 'needs_input')
            parts[key]=part;runtime.tasks[key]=part.status
        parts=seal_parts(runtime,parts,factory)
    material=Material(plan=runtime.plan,input_sha256=sha256(runtime.question.encode()).hexdigest(),parts=tuple(parts.values()),
        expression_version='task-expression-v2')
    validate_expression(material)
    judgments=[p for p in material.parts if p.status=='completed' and p.judgment]
    if judgments:
        from agent.recommendation_schemas import RecommendationArguments
        arguments=RecommendationArguments.model_validate(judgments[0].judgment['arguments'])
    return material,render(material),arguments


def require_arguments(arguments,decision,reply=None):
    material=Material.model_validate(decision['task_response']);validate_expression(material)
    values=[p for p in material.parts if p.status=='completed' and p.judgment]
    if len(values)!=1 or arguments.model_dump(mode='json')!=values[0].judgment['arguments']:
        raise ValueError('task_recommendation_changed')
    if reply is not None and render(material)!=reply:raise ValueError('task_reply_changed')
    return material


def action_proof(row):
    return dict(id=str(row.id),message=str(row.message_id),conversation=str(row.conversation_id),
        arguments_sha256=digest(row.arguments),result_sha256=digest(row.result),updated_at=str(row.updated_at))


def bound_sources(decision):
    if not marked(decision):return ()
    material=Material.model_validate(decision['task_response']);validate_expression(material)
    return tuple({b.model_dump_json():b for p in material.parts for b in p.sources}.values())
