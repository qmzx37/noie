"""Deterministic /chat adapter to existing temporal/preview/approval services."""
from datetime import datetime,time,timedelta,timezone
import hmac
import re
from zoneinfo import ZoneInfo
from sqlalchemy import select
from agent.schedule_chat_schemas import ScheduleChatInput,ScheduleChatResult
from agent.schedule_preview_schemas import InterpretScheduleRequest,PrepareSchedulePreviewRequest
from agent.schedule_preview_service import digest,prepare_schedule_preview
from agent.schedule_interpretation import interpret_schedule
from agent.schedule_service import list_schedules,utc_time
from agent.schedule_recurrence import list_occurrences
from agent.schedule_chat_guard import schedule_chat_scope,guard_schedule_chat
from agent.action_schemas import ConfirmationRequest
from agent.action_service import confirm_action,ActionConflictError,ActionConfirmationError,ActionNotFoundError
from agent.executor_service import execute_action,ExecutorConflictError,ExecutorNotFoundError,ExecutorBusyError
from chat_request_lifecycle import guard_context
from models import Message,Conversation,ChatRequestRecord,AgentAction


class ScheduleChatRejected(ValueError):
    pass


def schedule_turn_fingerprint(request):
    return digest({'text':request.text,'schedule':request.schedule.model_dump(mode='json') if request.schedule else None})


def schedule_requested(text,turn=None):
    if turn is not None:return True
    from agent.schedule_evidence_reader import recognizes_evidence_question
    if recognizes_evidence_question(text):return True
    from agent.schedule_semantics import eligible
    if eligible(text):return True
    from agent.schedule_temporal import CLOCK,intent_of
    noun=re.search(r'일정|약속|예약|수업',text)
    temporal=re.search(r'오늘|내일|모레|이번\s*주|다음\s*주|매일|매주|매월|\d+\s*주마다|\d+월\s*\d+일',text)
    command=re.search(r'등록|추가|예약|취소|삭제|변경|옮겨|알려|보여|조회',text)
    return bool(noun and (command or (temporal and (CLOCK.search(text) or intent_of(text)!='MENTION'))))


def validate_cached_schedule_turn(request,response):
    stored=response.get('schedule')
    if stored is None:
        if request.schedule is not None:raise ScheduleChatRejected('Cached payload differs')
        return
    if (not isinstance(stored,dict) or stored.get('version')!='schedule-chat-v1'
            or not isinstance(stored.get('turn_fingerprint'),str)
            or not hmac.compare_digest(stored['turn_fingerprint'],schedule_turn_fingerprint(request))):
        raise ScheduleChatRejected('Cached Schedule payload differs')
    reading=(stored.get('interpretation') or {}).get('schedule_evidence')
    if reading and reading.get('snapshot'):
        from chat_persistence_service import SessionLocal
        from agent.schedule_evidence_schemas import ScheduleSnapshot
        from agent.schedule_evidence_snapshot import validate_schedule_snapshot
        try:
            snapshot=ScheduleSnapshot.model_validate(reading['snapshot'])
            check=validate_schedule_snapshot(SessionLocal,snapshot.owner_id,snapshot,snapshot.window)
            if check.status!='FRESH':raise ValueError('fresh_read_required')
            if reading.get('h1_status')=='SCHEDULE_H1_BOUND':
                from agent.chat_schedule_binding import verify_completed_schedule_receipt
                from uuid import UUID
                verify_completed_schedule_receipt(SessionLocal,UUID(response['request_id']),response)
        except (ValueError,TypeError,KeyError):
            raise ScheduleChatRejected('Cached Schedule evidence requires a new read') from None


def _capabilities():
    return {'decision_path':'DETERMINISTIC_CURRENT_REQUEST','model_called':False,
        'stored_state':'NOT_SUPPORTED_SOURCE_BINDING','stored_relationship':'NOT_SUPPORTED_SOURCE_BINDING',
        'state_relationship_mixed':'NOT_SUPPORTED','schedule_h1_evidence':'NOT_SUPPORTED',
        'edited_single_ai_evidence':'NOT_SUPPORTED','recurring_ai_evidence':'NOT_SUPPORTED',
        'MODEL_REPORTED_USED':[],'PRODUCT_USED':[],
        'operational_rows':'OWNED_DATA_NOT_AI_EVIDENCE'}


def _latest_route(db,context,flow_id):
    rows=db.scalars(select(ChatRequestRecord).where(ChatRequestRecord.conversation_id==context.conversation_id,
        ChatRequestRecord.status=='completed',ChatRequestRecord.response['schedule']['flow_id'].as_string()==str(flow_id),
        ChatRequestRecord.response['schedule']['status'].as_string().in_(['NEEDS_CLARIFICATION','PREVIEW_READY','BLOCKED','READ_ONLY','MENTION']),
        ChatRequestRecord.response['schedule']['interpretation']['state']['version'].as_string()=='schedule-clarification-v1')
        .order_by(ChatRequestRecord.response['schedule']['interpretation']['resolved_at'].as_string().desc().nulls_last(),
            ChatRequestRecord.created_at.desc()).limit(2))
    # 같은 flow의 저장된 응답만 사용하며 범용 대화 메모리는 추가하지 않습니다.
    candidates=[]
    for row in rows:
        schedule=(row.response or {}).get('schedule') or {}
        interpretation=schedule.get('interpretation') or {}
        state=interpretation.get('state')
        if isinstance(state,dict) and schedule.get('status') in {'NEEDS_CLARIFICATION','PREVIEW_READY','BLOCKED','READ_ONLY','MENTION'}:
            stamp=interpretation.get('resolved_at')
            captured=datetime.fromisoformat(stamp.replace('Z','+00:00')) if isinstance(stamp,str) else row.created_at
            if captured.utcoffset() is None:raise ScheduleChatRejected('Saved clarification clock unavailable')
            candidates.append((captured,schedule))
    candidates.sort(key=lambda item:item[0],reverse=True)
    if candidates:
        if len(candidates)>1 and candidates[0][0]==candidates[1][0]:
            raise ScheduleChatRejected('Saved clarification order ambiguous')
        return candidates[0][1]
    raise ScheduleChatRejected('Saved clarification state unavailable')


def _clarification_answers(db,context,turn,text):
    answers=turn.answers.model_copy(deep=True)
    if turn.state is None:return answers
    scope={'이번만':'THIS_OCCURRENCE','이번 회차만':'THIS_OCCURRENCE','이후 전부':'THIS_AND_FOLLOWING',
        '앞으로 계속':'THIS_AND_FOLLOWING','시리즈 전체':'ENTIRE_SERIES'}
    if text.strip() in {'오전','오후'}:
        value='AM' if text.strip()=='오전' else 'PM'
        if answers.meridiem not in {None,value}:raise ScheduleChatRejected('Conflicting explicit clock answer')
        answers.meridiem=value
    if text.strip() in scope:
        value=scope[text.strip()]
        if answers.scope not in {None,value}:raise ScheduleChatRejected('Conflicting explicit scope answer')
        answers.scope=value
    fixed=('target_kind','target_id','target_revision','occurrence_index','occurrence_id','exception_revision','scope')
    for field in fixed:
        old=getattr(turn.state.answers,field);new=getattr(answers,field)
        if old is not None and new is not None and old!=new:
            raise ScheduleChatRejected('Resolved target or scope changed; begin a new flow')
    if answers.target_id is not None and turn.state.answers.target_id is None:
        options=(_latest_route(db,context,turn.flow_id).get('interpretation') or {}).get('options') or []
        selected=[item for item in options if item.get('id')==str(answers.target_id)
            and item.get('kind') in {'single','series'} and answers.target_kind in {None,item['kind']}]
        if len(selected)!=1 or not isinstance(selected[0].get('revision'),int):
            raise ScheduleChatRejected('Select a saved owned target option')
        option=selected[0]
        if answers.target_revision not in {None,option['revision']}:raise ScheduleChatRejected('Saved target revision changed')
        answers.target_kind=option['kind'];answers.target_revision=option['revision']
    return answers


def _origin(db,context,turn):
    guard_context(db,context)
    origin_id=turn.origin_message_id or context.user_message_id
    flow_id=turn.flow_id or context.request_id
    if context.request_id is None or flow_id is None:raise ScheduleChatRejected('Request ID required')
    row=db.execute(select(Message,ChatRequestRecord).join(Conversation,Conversation.id==Message.conversation_id)
        .join(ChatRequestRecord,ChatRequestRecord.user_message_id==Message.id).where(
            Message.id==origin_id,Message.role=='user',Message.user_id==context.user_id,
            Message.conversation_id==context.conversation_id,Conversation.user_id==context.user_id,
            Conversation.deleted_at.is_(None),ChatRequestRecord.request_id==flow_id)).one_or_none()
    if row is None:raise ScheduleChatRejected('Original Schedule flow unavailable')
    message,record=row
    import hashlib
    if hashlib.sha256(message.content.encode()).hexdigest()!=record.request_hash:
        raise ScheduleChatRejected('Original Schedule source changed')
    initial=origin_id==context.user_message_id
    if (initial and flow_id!=context.request_id) or (not initial and record.status!='completed'):
        raise ScheduleChatRejected('Original Schedule request is not completed')
    from memory_use_policy_service import require_source_use
    require_source_use(db,context.user_id,message,'MIXED')
    previous=record.response.get('schedule') if not initial and isinstance(record.response,dict) else None
    if not initial and (not isinstance(previous,dict) or previous.get('version')!='schedule-chat-v1'):
        raise ScheduleChatRejected('Original request is not a Schedule flow')
    if not initial:
        from agent.schedule_preview_service import require_fresh_schedule_flow
        from agent.schedule_preview_schemas import ClarificationState
        require_fresh_schedule_flow(message.created_at)
        if turn.state is not None:
            saved=ClarificationState.model_validate(_latest_route(db,context,flow_id)['interpretation']['state'])
            if digest(saved.model_dump(mode='json'))!=digest(turn.state.model_dump(mode='json')):
                raise ScheduleChatRejected('Saved clarification state changed')
        elif turn.phase=='ROUTE' or turn.answers.model_dump(exclude_none=True):
            raise ScheduleChatRejected('Saved clarification state required')
        if turn.phase=='SUBMIT':
            route=_latest_route(db,context,flow_id)
            view=route.get('interpretation') or {}
            if (route.get('status')!='PREVIEW_READY' or digest(view.get('candidate'))!=digest(turn.candidate.model_dump(mode='json'))
                or turn.preview_digest!=(view.get('preview') or {}).get('preview_digest')):
                raise ScheduleChatRejected('Latest reviewed preview required')
        if turn.phase=='APPROVE':
            route=_latest_route(db,context,flow_id)
            if (route.get('status')!='PREVIEW_READY'
                or turn.approval.preview_digest!=((route.get('interpretation') or {}).get('preview') or {}).get('preview_digest')):
                raise ScheduleChatRejected('Latest approval preview required')
    reference=turn.reference_at or (datetime.fromisoformat(previous['origin_reference_at'].replace('Z','+00:00')) if previous and previous.get('origin_reference_at') else utc_time(message.created_at))
    zone=turn.timezone_name or (previous.get('origin_timezone_name') if previous else None)
    if previous:
        expected=previous.get('origin_reference_at')
        if expected and reference!=datetime.fromisoformat(expected.replace('Z','+00:00')):
            raise ScheduleChatRejected('Original reference changed')
        if turn.timezone_name and turn.timezone_name!=previous.get('origin_timezone_name'):
            raise ScheduleChatRejected('Original timezone changed')
    if turn.state is not None and (turn.state.user_id!=context.user_id or turn.state.request_id!=flow_id
            or turn.state.text!=message.content or turn.state.reference_at!=reference):
        raise ScheduleChatRejected('Clarification identity changed')
    return message,flow_id,reference,zone


def _read(db,context,interpretation,reference,zone):
    resolved=interpretation['time']
    day=resolved.get('date')
    lower=day or resolved.get('period_from')
    upper=(lower+timedelta(days=1)) if day else resolved.get('period_to')
    if lower is None or upper is None:raise ScheduleChatRejected('Select a finite date range')
    lower=datetime.combine(lower,time.min,ZoneInfo(zone));upper=datetime.combine(upper,time.min,ZoneInfo(zone))
    singles=list_schedules(db,context.user_id,100,from_at=lower,to_at=upper)
    rows=[dict(kind='single',schedule_id=row.id,title=row.title,start_at=utc_time(row.start_at),
        end_at=utc_time(row.end_at) if row.end_at else None,location=row.location,revision=row.revision,status=row.status)
        for row in singles]
    rows.extend(dict(kind='occurrence',**row) for row in list_occurrences(db,context.user_id,lower,upper))
    rows.sort(key=lambda row:(row['start_at'],str(row.get('schedule_id') or row.get('occurrence_id'))))
    for row in rows:row['snapshot_sha256']=digest(row)
    return rows[:20],{'from_at':lower,'to_at':upper,'timezone_name':zone,'shown':min(20,len(rows)),
                      'truncated':len(rows)>20 or len(singles)==100,'observed_at':reference,
                      'purpose':'DIRECT_OWNED_READ_NOT_MODEL_INPUT'}


def _candidate_origin(candidate,context,message,flow_id):
    import hashlib
    if (candidate.user_id!=context.user_id or candidate.request_id!=flow_id
            or candidate.message_id!=message.id or candidate.conversation_id!=context.conversation_id
            or candidate.input_sha256!=hashlib.sha256(message.content.encode()).hexdigest()):
        raise ScheduleChatRejected('Candidate origin changed')


def _action_summary(row):
    return {'action_id':str(row.action_id),'status':row.status,'confirmation_id':str(row.confirmation_id) if row.confirmation_id else None,
            'result':row.result,'error_code':row.error_message}


def schedule_failure_detail(request,context,factory):
    """실행을 재시도하지 않고, 승인한 Action의 저장 상태만 다시 확인합니다."""
    detail={'version':'schedule-completion-v1','code':'SCHEDULE_RESPONSE_UNAVAILABLE',
        'operation_status':'UNKNOWN','assistant_response_saved':None,'automatic_execution_retry':False,
        'message':'일정의 저장 상태를 확인하지 못했어요. 다시 실행하기 전에 작업 상태를 확인해 주세요.'}
    unknown=dict(detail)
    turn=request.schedule
    if context is None or factory is None or turn is None or turn.phase!='APPROVE':return detail
    try:
        from models import User
        from agent.action_service import get_action
        from agent.schedule_preview_service import validate_bound_preview,_message_guard
        from agent.schedule_preview_schemas import ScheduleCandidate
        from memory_use_policy_service import require_source_use
        with factory() as db:
            if db.scalar(select(User.id).where(User.id==context.user_id,User.deleted_at.is_(None))) is None:
                return detail
            current=db.get(ChatRequestRecord,context.request_id)
            if (current is None or current.conversation_id!=context.conversation_id
                    or current.user_message_id!=context.user_message_id
                    or current.status not in {'processing','failed'} or current.assistant_message_id is not None):
                return detail
            _message_guard(db,context.user_id,context.user_message_id,context.conversation_id,current.request_hash)
            detail['assistant_response_saved']=False
            row=get_action(db,turn.approval.action_id,context.user_id)
            binding=row.metadata_.get('schedule_preview')
            if not isinstance(binding,dict):return detail
            validate_bound_preview(db,row,recheck=False)
            candidate=ScheduleCandidate.model_validate(binding['candidate'])
            _message_guard(db,context.user_id,turn.origin_message_id,context.conversation_id,candidate.input_sha256)
            source=db.get(Message,turn.origin_message_id)
            _candidate_origin(candidate,context,source,turn.flow_id)
            require_source_use(db,context.user_id,source,'MIXED')
            origin=db.get(ChatRequestRecord,turn.flow_id)
            if (origin is None or origin.status!='completed' or origin.user_message_id!=source.id
                    or origin.conversation_id!=context.conversation_id
                    or origin.request_hash!=candidate.input_sha256
                    or row.confirmation_id!=turn.approval.confirmation_id
                    or not hmac.compare_digest(binding['preview_digest'],turn.approval.preview_digest)):
                return detail
            # failed/processing만으로 저장 실패를 단정하지 않습니다.
            detail.update(action_id=str(row.action_id),status_path=f'/agent/actions/{row.action_id}')
            outcome={'create_schedule':'schedule_created','update_schedule':'schedule_updated',
                'delete_schedule':'schedule_cancelled','create_schedule_series':'schedule_series_applied',
                'update_schedule_series':'schedule_series_applied','cancel_schedule_series':'schedule_series_applied'}
            if (row.status=='completed' and row.confirmation_status=='confirmed'
                    and isinstance(row.result,dict) and row.result.get('outcome')==outcome.get(row.tool_name)
                    and isinstance(row.result.get('data'),dict)):
                detail.update(operation_status='COMPLETED',result=row.result,
                    message='승인한 일정 변경은 저장됐어요. 답변 저장에 실패했지만 일정을 다시 실행할 필요는 없어요.')
            db.rollback()
    except Exception:
        # 조회 자체가 실패하면 성공·실패를 추측하거나 내부 오류를 공개하지 않습니다.
        return unknown
    return detail


def handle_schedule_chat(request,context,factory):
    turn=request.schedule or ScheduleChatInput()
    payload={'status':'UNAVAILABLE','intent':'UNKNOWN','turn_fingerprint':schedule_turn_fingerprint(request),
             'capabilities':_capabilities(),'questions':[]}
    if context is None or context.request_id is None or factory is None:
        payload['questions']=['일정 처리를 위해 저장 가능한 요청 ID와 대화가 필요해요.']
        return ScheduleChatResult(**payload)
    try:
        with schedule_chat_scope(context):
            with factory() as db:
                message,flow_id,reference,zone=_origin(db,context,turn)
                payload.update(flow_id=flow_id,origin_message_id=message.id,origin_reference_at=reference)
                if request.is_project:
                    payload.update(status='NOT_SUPPORTED',questions=['프로젝트 채팅과 일정 실행은 별도 흐름에서 확인해 주세요.'])
                    return ScheduleChatResult(**payload)
                if turn.context_profile!='CURRENT_REQUEST_ONLY':
                    from agent.schedule_personalization import (public_limit,personalization_enabled,context_question,
                        build_schedule_context,context_capabilities,ScheduleContextUnavailable,context_backend_supported)
                    from agent.chat_schedule_binding import enabled as h1_enabled
                    if not personalization_enabled() or not h1_enabled() or not context_backend_supported(db):
                        payload.update(public_limit(turn.context_profile))
                        payload['capabilities']['personalization_mixed_h1']='NOT_SUPPORTED'
                        return ScheduleChatResult(**payload)
                    if turn.phase!='ROUTE' or flow_id!=context.request_id:
                        raise ScheduleChatRejected('Personalized reads cannot execute or reuse a write flow')
                    from agent.schedule_evidence_reader import read_schedule_question
                    from agent.schedule_evidence_snapshot import readonly_session
                    from chat_request_lifecycle import database_now
                    from sqlalchemy.exc import SQLAlchemyError
                    from memory_use_policy_service import MemoryUseDenied
                    try:
                        text=context_question(message.content)
                        question=message.content
                        db.rollback()
                        reading=read_schedule_question(factory,context.user_id,text,reference,zone or 'Asia/Seoul')
                        if reading.status!='READ_ONLY' or reading.snapshot is None:
                            payload.update(status='UNAVAILABLE',questions=[])
                            return ScheduleChatResult(**payload)
                        with readonly_session(factory) as source_db:
                            personal=build_schedule_context(source_db,context.user_id,context.conversation_id,question,
                                turn.context_profile,reading.snapshot,database_now(source_db))
                        payload.update(status='READ_ONLY',intent='READ',origin_timezone_name=zone or 'Asia/Seoul',
                            interpretation={'candidate':None,'schedule_evidence':reading.model_dump(mode='json'),
                                'personalization':personal.model_dump(mode='json')},
                            read_window=reading.snapshot.window.model_dump(mode='json'),
                            capabilities=context_capabilities(personal.profile))
                    except ScheduleContextUnavailable:
                        payload.update(status='NEEDS_CLARIFICATION',questions=['현재 상태와 함께 고려할 인물·날짜를 명시해 주세요. 검증할 수 없는 근거는 사용하지 않았어요.'])
                    except (PermissionError,MemoryUseDenied):
                        payload.update(status='REJECTED',questions=['사용 가능한 최신 근거를 다시 확인해 주세요.'])
                    except SQLAlchemyError:
                        payload.update(status='UNAVAILABLE',questions=[])
                    return ScheduleChatResult(**payload)
                from agent.schedule_evidence_reader import recognizes_evidence_question,read_schedule_question
                if turn.phase=='ROUTE' and recognizes_evidence_question(message.content):
                    text=message.content
                    db.rollback()
                    window=None
                    if turn.review_from is not None and turn.review_to is not None:
                        from agent.schedule_evidence_schemas import EvidenceWindow
                        window=EvidenceWindow(from_at=turn.review_from,to_at=turn.review_to,timezone_name=zone or 'Asia/Seoul')
                    reading=read_schedule_question(factory,context.user_id,text,reference,zone or 'Asia/Seoul',window=window)
                    payload.update(status='REJECTED' if reading.status=='FORBIDDEN' else reading.status,intent='READ',
                        origin_timezone_name=zone or 'Asia/Seoul',interpretation={'candidate':None,'schedule_evidence':reading.model_dump(mode='json')},
                        read_window=reading.snapshot.window.model_dump(mode='json') if reading.snapshot else None,
                        questions=[reading.reply] if reading.status=='NEEDS_CLARIFICATION' else [])
                    payload['capabilities']['schedule_snapshot_reader']='VERIFIED_READ_TIME_ONLY'
                    return ScheduleChatResult(**payload)
                if turn.phase=='ROUTE':
                    answers=_clarification_answers(db,context,turn,request.text)
                    interpretation=interpret_schedule(db,InterpretScheduleRequest(user_id=context.user_id,request_id=flow_id,
                        text=message.content,reference_at=reference,timezone_name=zone,review_from=turn.review_from,review_to=turn.review_to,
                        answers=answers,state=turn.state,conversation_id=context.conversation_id,message_id=message.id))
                    payload.update(status=interpretation['status'],intent=interpretation['intent'],interpretation=interpretation,
                        origin_timezone_name=interpretation['state']['timezone_name'],questions=interpretation['questions'])
                    if interpretation['status']=='READ_ONLY':
                        rows,window=_read(db,context,interpretation,reference,payload['origin_timezone_name'])
                        payload.update(schedules=rows,read_window=window)
                    db.rollback()
                elif turn.phase=='SUBMIT':
                    _candidate_origin(turn.candidate,context,message,flow_id)
                    row,view=prepare_schedule_preview(db,PrepareSchedulePreviewRequest(candidate=turn.candidate,preview_digest=turn.preview_digest))
                    payload.update(status='PENDING_APPROVAL',intent=view['operation'],origin_timezone_name=turn.candidate.timezone_name,
                        action={**_action_summary(row),'preview_digest':view['preview_digest']},
                        interpretation={'candidate':turn.candidate.model_dump(mode='json'),'preview':view})
                else:
                    if re.search(r'승인하지|승인\s*취소|실행하지|거절|아니요|중단',request.text):
                        raise ScheduleChatRejected('Current text rejects execution')
                    approval=turn.approval
                    guard_schedule_chat(db,context.user_id)
                    row=db.scalar(select(AgentAction).where(AgentAction.action_id==approval.action_id,AgentAction.user_id==context.user_id))
                    binding=row.metadata_.get('schedule_preview') if row else None
                    if not isinstance(binding,dict):raise ScheduleChatRejected('Bound preview required')
                    from agent.schedule_preview_schemas import ScheduleCandidate
                    candidate=ScheduleCandidate.model_validate(binding['candidate'])
                    _candidate_origin(candidate,context,message,flow_id)
                    if row.confirmation_id!=approval.confirmation_id or not hmac.compare_digest(binding.get('preview_digest',''),approval.preview_digest):
                        raise ScheduleChatRejected('Approval identity changed')
                    payload['origin_timezone_name']=candidate.timezone_name
                    if row.status=='pending_confirmation':
                        confirm_action(db,row.action_id,ConfirmationRequest(user_id=context.user_id,
                            confirmation_id=approval.confirmation_id,preview_digest=approval.preview_digest))
                    elif row.confirmation_status!='confirmed':raise ScheduleChatRejected('Approval unavailable')
                    db.rollback()
                    outcome=execute_action(approval.action_id,context.user_id)
                    payload.update(status='EXECUTED' if outcome.action.status=='completed' and not outcome.fenced else 'FAILED',
                        intent='APPROVAL',action={**_action_summary(outcome.action),'executor_called':outcome.executor_called,'fenced':outcome.fenced})
            if turn.phase=='ROUTE':
                from agent.schedule_semantics import semantic_route
                payload=semantic_route(request,context,factory,payload)
                if (payload.get('interpretation') or {}).get('state') is not None:
                    payload['interpretation']['resolved_at']=datetime.now(timezone.utc).isoformat()
        return ScheduleChatResult(**payload)
    except (ValueError,ActionConflictError,ActionConfirmationError,ActionNotFoundError,
            ExecutorConflictError,ExecutorNotFoundError,ExecutorBusyError):
        payload.update(status='REJECTED',questions=['대상·회차·미리보기 또는 승인 정보가 바뀌었어요. 최신 내용을 다시 확인해 주세요.'])
        return ScheduleChatResult(**payload)


def schedule_reply(result):
    reading=(result.interpretation or {}).get('schedule_evidence')
    personal=(result.interpretation or {}).get('personalization')
    if personal:
        from agent.schedule_personalization import ScheduleContext,context_reply
        from agent.schedule_evidence_schemas import ScheduleEvidenceRead
        return context_reply(ScheduleEvidenceRead.model_validate(reading),ScheduleContext.model_validate(personal))
    if reading:return reading['reply']
    if result.status=='UNAVAILABLE':return '일정 해석 서비스를 일시적으로 사용할 수 없어요. 일정은 저장하지 않았어요. 잠시 후 다시 요청해 주세요.'
    if result.questions:return '\n'.join(result.questions)
    if result.status=='PREVIEW_READY':
        view=(result.interpretation or {}).get('preview',{})
        anchor=view.get('change_anchor',{})
        item=anchor.get('after') or anchor.get('before') or {}
        zone=view.get('timezone_name','Asia/Seoul')
        start=item.get('start_at')
        if isinstance(start,str):start=datetime.fromisoformat(start.replace('Z','+00:00'))
        shown=start.astimezone(ZoneInfo(zone)).strftime('%Y-%m-%d %H:%M') if start else '회차 미리보기 확인'
        operation={'CREATE':'생성','UPDATE':'변경','CANCEL':'취소'}.get(view.get('operation'),'일정')
        scope={'THIS_OCCURRENCE':'이번 회차','THIS_AND_FOLLOWING':'선택 회차 이후','ENTIRE_SERIES':'시리즈 전체'}.get(view.get('scope'),'범위 확인')
        lines=[f"{operation} 미리보기 · {scope}",f"{item.get('title','일정')} · {shown} ({zone})"]
        if view.get('outside_window')=='NOT_VERIFIED':lines.append('충돌·회차 영향은 표시된 확인 기간 안에서만 검증했어요.')
        lines.append('아직 저장하지 않았어요. 미리보기의 대상·시간·범위를 확인하고 승인해 주세요.')
        return '\n'.join(lines)
    if result.status=='PENDING_APPROVAL':return '승인 대기 계획을 저장했어요. 표시된 대상·시간·범위와 해시를 승인해야 실행돼요.'
    if result.status=='EXECUTED':return '승인한 일정 작업을 완료했어요.'
    if result.status=='FAILED':return '일정 작업을 완료하지 못했어요. 실행 결과와 최신 미리보기를 확인해 주세요.'
    if result.status=='READ_ONLY':
        if not result.schedules:return '확인한 기간에 표시할 일정이 없어요.'
        zone=ZoneInfo(result.read_window['timezone_name'])
        return '\n'.join(f"{row['start_at'].astimezone(zone).strftime('%Y-%m-%d %H:%M')} {row['title']}" for row in result.schedules)
    if result.status=='MENTION':return '일정 언급으로만 처리했어요. 생성·변경·취소는 실행하지 않았어요.'
    return '일정 처리에 필요한 정보를 확인해 주세요.'
