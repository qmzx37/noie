"""Pure preview, followed by atomic binding to the existing approval Action."""
import hashlib
import hmac
import json
import re
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from uuid import UUID,uuid5
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from sqlalchemy import select
from agent.schedule_contract import SCHEDULE_ARGUMENTS
from agent.schedule_preview_schemas import ScheduleCandidate
from agent.schedule_schemas import CreateScheduleArguments
from agent.schedule_recurrence_schemas import SeriesSpec
from agent.schedule_service import _visible_schedules,find_schedule_conflicts,utc_time
from agent.schedule_recurrence import (Budget,base_occurrence,occurrence_id,segment_for,tombstoned,
    expand,load_state,visible_series,MAX_SEGMENTS,MAX_EXCEPTIONS)
from agent.schedule_executor import ScheduleOverlapConflict
from agent.schedule_series_executor import _check_window
from models import User,Conversation,Message,Schedule,ScheduleSeries,AgentAction

VERSION='schedule-preview-v1'
PREVIEW_CAPABILITY=object()
FLOW_MAX_AGE=timedelta(minutes=15)


class SchedulePreviewError(ValueError):
    pass


def require_fresh_schedule_flow(created_at):
    """사용자 기준 날짜가 아닌 서버 시각으로 후속 요청·미실행 승인의 수명을 제한합니다."""
    if (not isinstance(created_at,datetime) or created_at.utcoffset() is None
        or not timedelta(0)<=datetime.now(timezone.utc)-created_at<=FLOW_MAX_AGE):
        raise SchedulePreviewError('Schedule flow expired; review a new request')


def digest(value):
    def serialize(item):
        if isinstance(item,datetime):return item.isoformat()
        if isinstance(item,UUID):return str(item)
        raise TypeError('Unexpected preview value')
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,default=serialize).encode()).hexdigest()


def _message_guard(db,uid,message_id,conversation_id=None,expected_hash=None):
    if conversation_id is not None and db.scalar(select(Conversation.id).where(Conversation.id==conversation_id,
            Conversation.user_id==uid,Conversation.deleted_at.is_(None))) is None:
        raise SchedulePreviewError('Schedule context unavailable')
    if message_id is None:return {'conversation_id':conversation_id,'message_id':None}
    message=db.scalar(select(Message).join(Conversation).where(Message.id==message_id,Message.role=='user',
        Message.user_id==uid,Conversation.user_id==uid,Conversation.deleted_at.is_(None)))
    if message is None or (conversation_id is not None and message.conversation_id!=conversation_id):
        raise SchedulePreviewError('Schedule source unavailable')
    content_hash=hashlib.sha256(message.content.encode()).hexdigest()
    if expected_hash is not None and content_hash!=expected_hash:raise SchedulePreviewError('Schedule source changed')
    return {'message_id':message.id,'conversation_id':message.conversation_id,'sha256':content_hash}


def _single_view(row):
    return dict(schedule_id=row.id,title=row.title,start_at=utc_time(row.start_at),
        end_at=utc_time(row.end_at) if row.end_at else None,location=row.location,status=row.status,revision=row.revision)


def _origin_guard(db,uid,root):
    action=db.scalar(select(AgentAction).where(AgentAction.id==root.agent_action_id,AgentAction.user_id==uid))
    if (action is None or action.conversation_id!=root.conversation_id or action.message_id!=root.message_id
            or action.action_type!='schedule' or action.mode!='execute' or action.confirmation_status!='confirmed'):
        raise SchedulePreviewError('Schedule origin unavailable')
    return {'action_id':action.id,'arguments_sha256':digest(action.arguments),
            'source':_message_guard(db,uid,root.message_id,root.conversation_id)}


def _series_fingerprint(root,segments,exceptions):
    return digest({'id':root.id,'revision':root.revision,'status':root.status,'origin_action_id':root.agent_action_id,
        'segments':[{'id':s.id,'action_id':s.agent_action_id,'revision':s.revision,'first_index':s.first_index,'cancelled':s.cancelled,'spec':s.spec} for s in segments],
        'exceptions':[{'id':e.id,'index':e.occurrence_index,'revision':e.revision,'cancelled':e.cancelled,
            'action_id':e.agent_action_id,'replacement':e.replacement,'original_start_at':utc_time(e.original_start_at)} for e in exceptions]})


def _series_proposal(db,candidate,args):
    create=candidate.tool_name=='create_schedule_series'
    cancel=candidate.tool_name=='cancel_schedule_series'
    uid=candidate.user_id
    if create:
        root=SimpleNamespace(id=uuid5(uid,str(candidate.request_id)),revision=0,status='active')
        segments,exceptions=[],[];source={};target_hash=digest(None)
    else:
        root=db.scalar(visible_series(uid).where(ScheduleSeries.id==args.series_id))
        if root is None or root.status!='active':raise SchedulePreviewError('Schedule target unavailable')
        if root.revision!=args.expected_revision:raise SchedulePreviewError('Schedule revision changed')
        segments,exceptions=load_state(db,root)
        source=_origin_guard(db,uid,root)
        target_hash=_series_fingerprint(root,segments,exceptions)
    new_root=SimpleNamespace(id=root.id,revision=root.revision+1,status=root.status)
    new_segments=list(segments)
    new_exceptions=[SimpleNamespace(**{name:getattr(e,name) for name in ('id','occurrence_index','revision','cancelled','replacement','original_start_at')}) for e in exceptions]
    scope='ENTIRE_SERIES' if create else args.scope
    index=None if create else args.occurrence_index
    if not create and index is not None:
        base=base_occurrence(segments,index,Budget())
        old=next((e for e in exceptions if e.occurrence_index==index),None)
        if tombstoned(root,segments,index) or (old and old.cancelled):raise SchedulePreviewError('Occurrence already cancelled')
        if scope=='THIS_OCCURRENCE' and (old.revision if old else 0)!=args.expected_exception_revision:
            raise SchedulePreviewError('Exception revision changed')
    if scope=='THIS_OCCURRENCE':
        old=next((e for e in new_exceptions if e.occurrence_index==index),None)
        if old is None:
            if len(exceptions)>=MAX_EXCEPTIONS:raise SchedulePreviewError('Exception capacity reached')
            old=SimpleNamespace(id=None,occurrence_index=index,revision=0,cancelled=False,replacement=None,original_start_at=base['start_at'])
            new_exceptions.append(old)
        old.revision+=1;old.cancelled=cancel
        old.replacement=None if cancel else args.replacement.model_dump(mode='json')
    else:
        if len(segments)>=MAX_SEGMENTS:raise SchedulePreviewError('Segment capacity reached')
        spec=None if cancel else SeriesSpec.model_validate(args.model_dump(exclude={'conflict_check_until'}) if create else args.replacement.model_dump()).model_dump(mode='json')
        if not cancel and index and index>1:
            previous=base_occurrence(segments,index-1,Budget())
            previous_override=next((e for e in exceptions if e.occurrence_index==index-1),None)
            start=CreateScheduleArguments.model_validate(previous_override.replacement).start_at if previous_override and previous_override.replacement else previous['start_at']
            if args.replacement.start_at<=start:raise SchedulePreviewError('Following range precedes its previous occurrence')
        new_segments.append(SimpleNamespace(first_index=index or 1,revision=new_root.revision,cancelled=cancel,spec=spec))
        if cancel and scope=='ENTIRE_SERIES':new_root.status='cancelled'
        if not cancel:
            budget=Budget()
            for old in exceptions:
                if not old.cancelled and not tombstoned(new_root,new_segments,old.occurrence_index):base_occurrence(new_segments,old.occurrence_index,budget)
    lower,upper=candidate.review_from,candidate.review_to
    if lower is None or upper is None or not timedelta(0)<upper-lower<=timedelta(days=366):
        raise SchedulePreviewError('Explicit finite preview window is required')
    lower,upper=utc_time(lower),utc_time(upper)
    before=expand(root,segments,exceptions,lower,upper,include_cancelled=True) if not create else []
    after=expand(new_root,new_segments,new_exceptions,lower,upper,include_cancelled=True)
    if not any((r['occurrence_index']==index if scope=='THIS_OCCURRENCE' else r['occurrence_index']>=(index or 1)) for r in before+after):
        raise SchedulePreviewError('Preview window does not contain the selected scope')
    from agent.schedule_recurrence import _entry
    def anchor(current_root,current_segments,current_exceptions):
        slot=index or 1
        exception=next((e for e in current_exceptions if e.occurrence_index==slot),None)
        value=_entry(current_root,slot,base_occurrence(current_segments,slot,Budget()),exception,current_segments)
        if create:value={k:v for k,v in value.items() if k not in {'series_id','occurrence_id'}}
        return value
    anchor_before=None if create else anchor(root,segments,exceptions)
    anchor_after=anchor(new_root,new_segments,new_exceptions)
    has_conflict=None
    conflict_lower=conflict_upper=None
    if not cancel:
        conflict_lower=args.start_at if create else args.replacement.start_at
        conflict_upper=args.conflict_check_until
        try:_check_window(db,uid,new_root,new_segments,new_exceptions,conflict_lower,conflict_upper);has_conflict=False
        except ScheduleOverlapConflict:has_conflict=True
    def rows(values):
        affected=[r for r in values if r['occurrence_index']>=(index or 1)]
        if scope=='THIS_OCCURRENCE':affected=[r for r in affected if r['occurrence_index']==index]
        if create:affected=[{k:v for k,v in row.items() if k not in {'series_id','occurrence_id'}} for row in affected]
        return affected
    return dict(target={'kind':'series','series_id':None if create else root.id,'original_occurrence_id':None if index is None else occurrence_id(root.id,index),
                        'occurrence_index':index,'expected_revision':None if create else root.revision},scope=scope,
        before=rows(before),after=rows(after),anchor_before=anchor_before,anchor_after=anchor_after,target_hash=target_hash,source=source,
        conflicts={'checked':not cancel,'has_conflict':has_conflict,'from_at':conflict_lower,'to_at':conflict_upper,
                   'coverage':'BOUNDED_WINDOW' if not cancel else 'NO_NEW_INTERVALS','outside_window':'NOT_VERIFIED'},
        recurrence=(args.recurrence.model_dump(mode='json') if create else
                    args.replacement.recurrence.model_dump(mode='json') if not cancel and scope!='THIS_OCCURRENCE' else
                    SeriesSpec.model_validate(segment_for(segments,index or 1).spec).recurrence.model_dump(mode='json')))


def preview_schedule(db,candidate):
    if db.new or db.dirty or db.deleted:raise SchedulePreviewError('Preview requires a clean read session')
    candidate=ScheduleCandidate.model_validate(candidate.model_dump())
    try:ZoneInfo(candidate.timezone_name)
    except (ZoneInfoNotFoundError,ValueError):raise SchedulePreviewError('Unknown timezone') from None
    if db.scalar(select(User.id).where(User.id==candidate.user_id,User.deleted_at.is_(None))) is None:
        raise SchedulePreviewError('Schedule owner unavailable')
    args=SCHEDULE_ARGUMENTS[candidate.tool_name].model_validate(candidate.arguments)
    candidate.arguments=args.model_dump(mode='json')
    current_source=_message_guard(db,candidate.user_id,candidate.message_id,candidate.conversation_id,
                                  candidate.input_sha256 if candidate.message_id else None)
    create=candidate.tool_name.startswith('create_')
    cancel=candidate.tool_name in {'delete_schedule','cancel_schedule_series'}
    if 'series' in candidate.tool_name:
        proposed=_series_proposal(db,candidate,args)
    else:
        root=None
        if not create:
            root=db.scalar(_visible_schedules(candidate.user_id).where(Schedule.id==args.schedule_id))
            if root is None:raise SchedulePreviewError('Schedule target unavailable')
            if root.revision!=args.expected_revision:raise SchedulePreviewError('Schedule revision changed')
        before=[_single_view(root)] if root else []
        after=[{**before[0],'status':'cancelled','revision':root.revision+1}] if cancel else [dict(
            schedule_id=root.id if root else None,title=args.title,start_at=utc_time(args.start_at),
            end_at=utc_time(args.end_at) if args.end_at else None,location=args.location,status='active',revision=root.revision+1 if root else 1)]
        has_conflict=bool(find_schedule_conflicts(db,candidate.user_id,args.start_at,args.end_at,exclude_id=root.id if root else None)) if not cancel else None
        proposed=dict(target={'kind':'single','schedule_id':root.id if root else None,'expected_revision':root.revision if root else None,
            'original_occurrence_id':None},scope='THIS_OCCURRENCE',before=before,after=after,
            target_hash=digest({'view':before,'updated_at':utc_time(root.updated_at)}) if root else digest(None),
            source=_origin_guard(db,candidate.user_id,root) if root else {},recurrence=None,
            anchor_before=before[0] if before else None,anchor_after=after[0],
            conflicts={'checked':not cancel,'has_conflict':has_conflict,'from_at':args.start_at if not cancel else None,
                'to_at':args.end_at if not cancel else None,'coverage':'PROPOSED_INTERVAL' if not cancel else 'NO_NEW_INTERVALS',
                'unknown_duration':not cancel and args.end_at is None})
    before,after=proposed['before'],proposed['after']
    public={'version':VERSION,'operation':'CREATE' if create else 'CANCEL' if cancel else 'UPDATE',
        'target':proposed['target'],'scope':proposed['scope'],'timezone_name':candidate.timezone_name,
        'before':before[:20],'after':after[:20],'recurrence':proposed['recurrence'],
        'change_anchor':{'before':proposed['anchor_before'],'after':proposed['anchor_after']},
        'affected_in_window':{'before':len(before),'after':len(after),
            'active_before':sum(not r.get('cancelled',False) and r.get('status','active')=='active' for r in before),
            'active_after':sum(not r.get('cancelled',False) and r.get('status','active')=='active' for r in after),
            'truncated':len(before)>20 or len(after)>20},
        'review_window':{'from_at':candidate.review_from,'to_at':candidate.review_to},
        'outside_window':'NOT_VERIFIED' if 'series' in candidate.tool_name else 'NOT_APPLICABLE',
        'conflicts':proposed['conflicts'],'requires_approval':True,'can_prepare':proposed['conflicts']['has_conflict'] is not True,
        'target_snapshot_sha256':proposed['target_hash'],'source_snapshot_sha256':digest([current_source,proposed['source']])}
    public['preview_digest']=digest({'candidate':candidate.model_dump(mode='json'),'preview':public})
    return public


def validate_bound_preview(db,action,*,recheck=True):
    binding=action.metadata_.get('schedule_preview')
    if binding is None:return
    if (not isinstance(binding,dict) or set(binding)!={'version','candidate','preview_digest','arguments_sha256'}
            or binding['version']!=VERSION
            or any(not isinstance(binding[key],str) or not re.fullmatch(r'[0-9a-f]{64}',binding[key])
                   for key in ('preview_digest','arguments_sha256'))):
        raise SchedulePreviewError('Unsupported schedule preview binding')
    candidate=ScheduleCandidate.model_validate(binding['candidate'])
    if (candidate.user_id!=action.user_id or candidate.tool_name!=action.tool_name or action.intent!=action.tool_name
            or action.action_type!='schedule' or action.mode!='execute' or not action.requires_confirmation
            or candidate.conversation_id!=action.conversation_id or candidate.message_id!=action.message_id
            or action.action_id!=uuid5(candidate.user_id,'schedule-preview-v1:'+str(candidate.request_id))
            or digest(action.arguments)!=binding['arguments_sha256'] or digest(candidate.arguments)!=binding['arguments_sha256']):
        raise SchedulePreviewError('Approved schedule payload changed')
    if recheck:
        # 이미 저장된 실행 결과의 조회/멱등 재사용은 만료로 숨기지 않습니다.
        if action.status!='completed':
            source=db.get(Message,candidate.message_id) if candidate.message_id else None
            require_fresh_schedule_flow(source.created_at if source is not None else action.created_at)
        preview=preview_schedule(db,candidate)
        if not preview['can_prepare'] or not hmac.compare_digest(preview['preview_digest'],binding['preview_digest']):
            raise SchedulePreviewError('Schedule preview became stale')


def prepare_schedule_preview(db,data):
    from account_write_guard import require_active_account_for_write
    from agent.tool_gateway import create_tool_plan
    from agent.tool_schemas import GatewayAction,ToolPlanRequest
    from agent.action_schemas import PersistActionPlanRequest
    from agent.action_service import persist_action_plan
    candidate=data.candidate
    if db.scalar(select(User.id).where(User.id==candidate.user_id).with_for_update()) is None:raise SchedulePreviewError('Schedule owner unavailable')
    require_active_account_for_write(db,candidate.user_id)
    preview=preview_schedule(db,candidate)
    if not preview['can_prepare'] or not hmac.compare_digest(data.preview_digest,preview['preview_digest']):
        raise SchedulePreviewError('Preview mismatch; review the latest preview')
    args=SCHEDULE_ARGUMENTS[candidate.tool_name].model_validate(candidate.arguments)
    action_id=uuid5(candidate.user_id,'schedule-preview-v1:'+str(candidate.request_id))
    plan=create_tool_plan(ToolPlanRequest(actions=[GatewayAction(action_id=action_id,type='schedule',intent=candidate.tool_name,
        mode='execute',reason='Reviewed deterministic schedule preview',confidence=1.0,requires_confirmation=True,
        execution_order=1,arguments=args)])).plans[0]
    if plan.status!='pending_confirmation' or not plan.implemented:raise SchedulePreviewError('Schedule policy rejected')
    canonical=candidate.model_copy(update={'arguments':args.model_dump(mode='json')})
    binding={'version':VERSION,'candidate':canonical.model_dump(mode='json'),'preview_digest':preview['preview_digest'],
             'arguments_sha256':digest(canonical.arguments)}
    rows=persist_action_plan(db,PersistActionPlanRequest(user_id=candidate.user_id,conversation_id=candidate.conversation_id,
        message_id=candidate.message_id,plans=[plan]),_schedule_preview=binding,_schedule_preview_capability=PREVIEW_CAPABILITY)
    return rows[0],preview
