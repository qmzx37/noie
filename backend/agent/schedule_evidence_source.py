"""승인된 운영 행과 원문·변경 이력을 재조회하며, 기억 정책을 변경하지 않습니다."""
from datetime import timezone
from uuid import UUID
import hashlib,json
from sqlalchemy import select,or_
from agent.chat_recommendation_binding import digest
from agent.schedule_evidence_schemas import ScheduleOrigin,ScheduleSourceBinding,ScheduleEvidence
from agent.schedule_service import _visible_schedules,utc_time
from agent.schedule_schemas import SCHEDULE_ARGUMENTS,CreateScheduleArguments
from agent.schedule_recurrence_schemas import SERIES_ARGUMENTS
from agent.schedule_recurrence import (visible_series,load_state,expand,segment_for,base_occurrence,Budget,
    occurrence_id,MAX_SERIES)
from models import User,Conversation,Message,AgentAction,Schedule,ScheduleMutation
from models.schedule_series import ScheduleSeries,ScheduleSeriesMutation
from memory_use_policy_service import source_view,MemoryUseDenied

class ScheduleEvidenceError(ValueError):
    pass

class ScheduleEvidenceForbidden(PermissionError):
    pass

def row_data(row):
    return {c.name:getattr(row,row.__mapper__.get_property_by_column(c).key) for c in row.__table__.columns}

def _argument_hash(tool,args):
    payload=args.model_dump(mode='json') if tool in SCHEDULE_ARGUMENTS else {'tool':tool,'args':args.model_dump(mode='json')}
    return hashlib.sha256(json.dumps(payload,
        sort_keys=True,separators=(',',':')).encode()).hexdigest()

def _origin(db,uid,action,operation,scope,index,now,*,require_binding=False):
    if (action is None or action.user_id!=uid or action.tool_name!=operation or action.intent!=operation
        or action.action_type!='schedule' or action.mode!='execute' or action.status!='completed'
        or action.requires_confirmation is not True or action.confirmation_status!='confirmed'
        or action.confirmation_id is None or action.confirmed_at is None):
        raise ScheduleEvidenceError('action_unverified')
    message=db.get(Message,action.message_id,populate_existing=True) if action.message_id else None
    conversation=db.get(Conversation,message.conversation_id,populate_existing=True) if message else None
    if (message is None or conversation is None or message.user_id!=uid or message.role!='user'
        or conversation.user_id!=uid or conversation.deleted_at is not None
        or action.conversation_id not in {None,conversation.id}
        or any(utc_time(t)>now for t in (message.created_at,action.created_at,action.updated_at))):
        raise ScheduleEvidenceError('source_unverified')
    value,grant=source_view(db,uid,message,'RECOMMENDATION',track=False)
    if value!=message.content:raise ScheduleEvidenceForbidden('source_restricted')
    binding=action.metadata_.get('schedule_preview')
    if binding and binding.get('candidate',{}).get('input_sha256')!=grant['content_sha256']:
        raise ScheduleEvidenceError('source_hash_changed')
    original=action.metadata_.get('schedule_source_sha256')
    if original is not None and original!=grant['content_sha256']:raise ScheduleEvidenceError('source_hash_changed')
    if require_binding and original is None and not binding:raise ScheduleEvidenceError('legacy_schedule_source_unbound')
    return ScheduleOrigin(action_record_id=action.id,action_id=action.action_id,operation=operation,
        scope=scope,occurrence_index=index,message_id=message.id,conversation_id=conversation.id,
        source_sha256=grant['content_sha256'],policy_sha256=grant['policy_sha256'],
        action_sha256=digest((row_data(action),message.created_at,conversation.updated_at)),
        reported_at=utc_time(message.created_at),recorded_at=utc_time(action.created_at))

def _single(db,uid,row,window,now,*,require_binding=False):
    creator=db.get(AgentAction,row.agent_action_id,populate_existing=True)
    origins=[_origin(db,uid,creator,'create_schedule','CREATE',None,now,require_binding=require_binding)]
    if row.message_id!=creator.message_id or row.conversation_id not in {None,creator.conversation_id}:
        raise ScheduleEvidenceError('single_origin_changed')
    current=CreateScheduleArguments.model_validate(creator.arguments).model_dump()
    status='active'
    mutations=list(db.scalars(select(ScheduleMutation).where(ScheduleMutation.schedule_id==row.id)
        .order_by(ScheduleMutation.resulting_revision).limit(65)))
    if len(mutations)>63 or row.revision!=len(mutations)+1:raise ScheduleEvidenceError('single_revision_history')
    for revision,mutation in enumerate(mutations,2):
        action=db.get(AgentAction,mutation.agent_action_id,populate_existing=True)
        origins.append(_origin(db,uid,action,mutation.operation,'SINGLE',None,now,require_binding=require_binding))
        args=SCHEDULE_ARGUMENTS[mutation.operation].model_validate(action.arguments)
        expected_hash=_argument_hash(action.tool_name,args)
        if (mutation.user_id!=uid or mutation.expected_revision!=revision-1 or mutation.resulting_revision!=revision
            or args.schedule_id!=row.id or args.expected_revision!=revision-1 or mutation.arguments_sha256!=expected_hash):
            raise ScheduleEvidenceError('single_mutation_changed')
        if mutation.operation=='update_schedule':current=CreateScheduleArguments.model_validate(args.model_dump(exclude={'schedule_id','expected_revision'})).model_dump()
        else:status='cancelled'
    actual={k:getattr(row,k) for k in current}
    if digest(actual)!=digest(current) or row.status!=status or ((row.cancelled_at is None)!=(status=='active')):
        raise ScheduleEvidenceError('single_payload_changed')
    source=ScheduleSourceBinding(owner_id=uid,source_ref='schedule:'+str(row.id),kind='single',schedule_id=row.id,
        revision=row.revision,record_created_at=utc_time(row.created_at),record_updated_at=utc_time(row.updated_at),
        record_sha256=digest((row_data(row),[row_data(m) for m in mutations])),origins=tuple(origins))
    return ScheduleEvidence(source=source,**current,status=status,window=window,captured_at=now)

def _series(db,uid,root,window,now,budget):
    segments,exceptions=load_state(db,root)
    entries=expand(root,segments,exceptions,window.from_at,window.to_at,include_cancelled=True,budget=budget)
    if not entries:return []
    mutations=list(db.scalars(select(ScheduleSeriesMutation).where(ScheduleSeriesMutation.series_id==root.id)
        .order_by(ScheduleSeriesMutation.created_at,ScheduleSeriesMutation.id).limit(65)))
    if len(mutations)>64 or len(mutations)!=root.revision:raise ScheduleEvidenceError('series_revision_history')
    if any(type(m.result.get('revision')) is not int for m in mutations):raise ScheduleEvidenceError('series_revision_invalid')
    # 동일 기록 시각에도 시리즈 Revision이 계보 순서의 권위입니다.
    mutations.sort(key=lambda mutation:mutation.result['revision'])
    origins=[];actions={};versions=set()
    for mutation in mutations:
        action=db.get(AgentAction,mutation.agent_action_id,populate_existing=True)
        operation='create_schedule_series' if mutation.scope=='CREATE' else action.tool_name if action else ''
        if operation not in SERIES_ARGUMENTS:raise ScheduleEvidenceError('series_operation_invalid')
        args=SERIES_ARGUMENTS[operation].model_validate(action.arguments)
        if (mutation.arguments_sha256!=_argument_hash(operation,args)
            or mutation.result.get('series_id')!=str(root.id) or mutation.result.get('scope')!=mutation.scope):
            raise ScheduleEvidenceError('series_mutation_changed')
        revision=mutation.result.get('revision')
        if revision in versions:raise ScheduleEvidenceError('series_duplicate_revision')
        versions.add(revision)
        if mutation.scope!='CREATE' and (args.series_id!=root.id or args.expected_revision!=revision-1
            or args.scope!=mutation.scope or args.occurrence_index!=mutation.occurrence_index):
            raise ScheduleEvidenceError('series_scope_changed')
        origins.append(_origin(db,uid,action,operation,mutation.scope,mutation.occurrence_index,now))
        actions[action.id]=(action,args,mutation)
    if versions!=set(range(1,root.revision+1)) or root.agent_action_id not in actions:
        raise ScheduleEvidenceError('series_lineage_missing')
    cancelled=any(origin.operation=='cancel_schedule_series' and origin.scope=='ENTIRE_SERIES' for origin in origins)
    if root.status!=('cancelled' if cancelled else 'active'):raise ScheduleEvidenceError('series_status_changed')
    creator=actions[root.agent_action_id][0]
    if root.message_id!=creator.message_id or root.conversation_id not in {None,creator.conversation_id}:
        raise ScheduleEvidenceError('series_origin_changed')
    for segment in segments:
        if segment.agent_action_id not in actions:raise ScheduleEvidenceError('segment_action_missing')
        action,args,mutation=actions[segment.agent_action_id]
        expected=None if segment.cancelled else args.model_dump(mode='json',exclude={'conflict_check_until'}) if mutation.scope=='CREATE' else args.replacement.model_dump(mode='json')
        if (segment.revision!=mutation.result['revision'] or segment.first_index!=(mutation.occurrence_index or 1)
            or segment.cancelled!=(action.tool_name=='cancel_schedule_series') or digest(segment.spec)!=digest(expected)):
            raise ScheduleEvidenceError('segment_payload_changed')
    for exception in exceptions:
        if exception.agent_action_id not in actions:raise ScheduleEvidenceError('exception_action_missing')
        action,args,mutation=actions[exception.agent_action_id]
        expected=None if exception.cancelled else args.replacement.model_dump(mode='json')
        if (mutation.scope!='THIS_OCCURRENCE' or exception.occurrence_index!=mutation.occurrence_index
            or exception.revision!=mutation.result['exception_revision'] or digest(exception.replacement)!=digest(expected)
            or exception.cancelled!=(action.tool_name=='cancel_schedule_series')):
            raise ScheduleEvidenceError('exception_payload_changed')
    fingerprint=digest((row_data(root),[row_data(s) for s in segments],[row_data(e) for e in exceptions],
        [row_data(m) for m in mutations]))
    output=[]
    for entry in entries:
        index=entry['occurrence_index'];segment=segment_for(segments,index)
        exception=next((e for e in exceptions if e.occurrence_index==index),None)
        original=base_occurrence(segments,index,budget)['start_at']
        source=ScheduleSourceBinding(owner_id=uid,source_ref='schedule-occurrence:'+str(occurrence_id(root.id,index)),
            kind='occurrence',series_id=root.id,occurrence_id=occurrence_id(root.id,index),occurrence_index=index,
            revision=root.revision,segment_id=segment.id,segment_revision=segment.revision,
            record_created_at=utc_time(root.created_at),record_updated_at=utc_time(root.updated_at),
            exception_id=exception.id if exception else None,exception_revision=exception.revision if exception else 0,
            original_start_at=utc_time(exception.original_start_at) if exception else original,
            original_start_basis='EXCEPTION_ANCHOR' if exception else 'CURRENT_SEGMENT_GRID',
            record_sha256=fingerprint,origins=tuple(origins))
        output.append(ScheduleEvidence(source=source,title=entry['title'],start_at=entry['start_at'],end_at=entry['end_at'],
            location=entry['location'],status='cancelled' if entry['cancelled'] else 'active',
            source_timezone_name=entry['timezone_name'],window=window,captured_at=now))
    return output

def collect_schedule_evidence(db,uid,window,now):
    """새로운/위조된 Source를 받지 않고 인증된 서버 owner와 유한 범위로 재구성합니다."""
    now=utc_time(now)
    if db.scalar(select(User.id).where(User.id==uid,User.deleted_at.is_(None))) is None:
        raise ScheduleEvidenceForbidden('owner_unavailable')
    singles=list(db.scalars(_visible_schedules(uid,include_cancelled=True).where(Schedule.start_at<window.to_at,
        or_(Schedule.start_at>=window.from_at,Schedule.end_at>window.from_at))
        .order_by(Schedule.start_at,Schedule.id).limit(65).execution_options(populate_existing=True)))
    if len(singles)>64:raise ScheduleEvidenceError('evidence_budget')
    output=[_single(db,uid,row,window,now) for row in singles]
    roots=list(db.scalars(visible_series(uid).order_by(ScheduleSeries.id).limit(MAX_SERIES+1)
        .execution_options(populate_existing=True)))
    if len(roots)>MAX_SERIES:raise ScheduleEvidenceError('series_budget')
    budget=Budget()
    for root in roots:
        output.extend(_series(db,uid,root,window,now,budget))
        if len(output)>64:raise ScheduleEvidenceError('evidence_budget')
    return tuple(sorted(output,key=lambda item:(item.start_at,item.source.source_ref)))
