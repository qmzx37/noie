"""A source-bound composite display seal, never approval or a transferable execution Receipt."""
from hashlib import sha256
from agent.task_response import KEY,Material,marked,render,validate_expression,validate_sources
from agent.chat_recommendation_binding import digest


def check(db,context,response,raw):
    from models import Message
    material=Material.model_validate(raw)
    source=db.get(Message,context.user_message_id,populate_existing=True)
    if (source is None or source.user_id!=context.user_id or source.role!='user'
            or source.conversation_id!=context.conversation_id or material.input_sha256!=sha256(source.content.encode()).hexdigest()
            or response.get('user_message_id')!=str(source.id) or response.get('conversation_id')!=str(context.conversation_id)
            or response.get('request_id')!=str(context.request_id) or render(material)!=response.get('reply')):
        raise ValueError('task_response_source_changed')
    if response.get('task_response')!='task-response-v1':raise ValueError('task_response_marker_changed')
    tasks=material.plan.tasks
    ids={t.task_id for t in tasks}
    if len(ids)!=len(tasks) or any(source.content[t.start:t.end]!=t.text or t.end>len(source.content) for t in tasks):
        raise ValueError('task_response_plan_changed')
    parts={p.task_id:p for p in material.parts}
    if set(parts)!=ids:raise ValueError('task_response_parts_missing')
    validate_expression(material)
    from agent.task_plan import TaskRuntime
    runtime=TaskRuntime(material.plan,context.user_id,source.id,source.content)
    for task in tasks:
        part=parts[task.task_id]
        if part.status=='completed' and any(parts[d].status!='completed' for d in task.depends_on):
            raise ValueError('task_response_dependency_changed')
        if part.status=='completed':validate_sources(db,context.user_id,task,part,material.plan)
        if part.judgment is not None:
            from agent import current_utterance_judgment as current
            value=part.judgment['decision']
            if current.marked(value):captured=current.Material.model_validate(value[current.KEY]).captured_at
            elif not part.sources:
                from agent.joint_judgment import Material as Joint
                captured=Joint.model_validate(value['joint_judgment']).captured_at
            else:captured=None
            if captured is not None and captured!=source.created_at:raise ValueError('task_report_time_changed')
            from agent.task_response import require_dependencies
            require_dependencies(runtime,task,part,parts)
        if part.action_proof is not None and (part.action_proof.get('message')!=str(source.id)
                or part.action_proof.get('conversation')!=str(context.conversation_id)):
            raise ValueError('task_record_origin_changed')
    return source,digest(material.model_dump(mode='json'))


def bind(db,context,assistant,response,decision):
    if not marked(decision):return
    if decision.get('source')!='lv4':raise ValueError('task_response_origin_changed')
    source,stamp=check(db,context,response,decision['task_response'])
    source.metadata_={**source.metadata_,KEY:stamp}
    assistant.metadata_={**assistant.metadata_,KEY:stamp}


def require_marker(source_metadata,assistant_metadata):
    stamp=(source_metadata or {}).get(KEY)
    decision=(assistant_metadata or {}).get('recommendation_decision')
    if stamp is not None and ((assistant_metadata or {}).get(KEY)!=stamp or not marked(decision)):
        raise ValueError('task_response_marker_missing')


def verify(db,context,assistant,response):
    decision=(assistant.metadata_ or {}).get('recommendation_decision')
    if not marked(decision):
        if (assistant.metadata_ or {}).get(KEY) is not None or response.get('task_response') is not None:
            raise ValueError('task_response_material_missing')
        return
    source,stamp=check(db,context,response,decision['task_response'])
    if assistant.metadata_.get(KEY)!=stamp or source.metadata_.get(KEY)!=stamp or assistant.content!=response.get('reply'):
        raise ValueError('task_response_seal_changed')


def adoption_deadline(db,decision,now,*,for_recovery=False):
    if not marked(decision):return None
    from types import SimpleNamespace
    from datetime import timedelta
    from agent.task_response import bound_sources
    from agent.chat_recommendation_binding import body_adoption_deadline,emotion_adoption_deadline,cognitive_adoption_deadline
    sources=bound_sources(decision)
    envelope=SimpleNamespace(evidence=sources)
    deadlines=[reader(db,envelope,now) for reader in (body_adoption_deadline,emotion_adoption_deadline,cognitive_adoption_deadline)]
    from agent import current_utterance_judgment as current
    material=Material.model_validate(decision['task_response'])
    for part in material.parts:
        value=part.judgment
        if value is not None and current.marked(value['decision']):
            task=next(t for t in material.plan.tasks if t.task_id==part.task_id)
            from agent.task_response import query_for
            deadlines.append(current.check(value['arguments'],value['reply'],value['decision'],query_for(material.plan,task),now=now))
    from models import Message
    for source in sources:
        if for_recovery and source.domain=='place':
            for ident in source.message_ids:
                message=db.get(Message,ident,populate_existing=True)
                if message is None:raise ValueError('task_place_source_missing')
                deadlines.append(message.created_at+timedelta(minutes=120))
    return min((d for d in deadlines if d is not None),default=None)
