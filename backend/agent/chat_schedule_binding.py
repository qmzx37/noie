"""Schedule 단독/제한된 혼합 H1을 원문·Receipt 및 기존 H2 CAS에 결속합니다."""
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
import os
import hashlib
from typing import Literal
from uuid import UUID,uuid5
from pydantic import AwareDatetime,BaseModel,ConfigDict,Field,JsonValue
from sqlalchemy import select
from account_write_guard import require_active_account_for_write,bound_lifecycle_lock_wait
from agent.chat_recommendation_binding import digest,encoded,read_h1_material,SCHEDULE_BINDING_VERSION,SCHEDULE_CONTEXT_BINDING_VERSION
from agent.schedule_evidence_schemas import ScheduleSnapshot,ScheduleEvidenceRead
from agent.schedule_evidence_snapshot import _items,_payload
from agent.schedule_evidence_source import collect_schedule_evidence
from agent.schedule_evidence_reader import project_schedule_snapshot
from agent.schedule_personalization import ScheduleContext
from models import User,Conversation,Message,ChatRequestRecord,Schedule,ScheduleSeries,Memory,MemoryEvidence
from models import AgentAction,ScheduleMutation,ScheduleSegment,ScheduleException,ScheduleSeriesMutation

KEY='schedule_h1'

class ScheduleH1Rejected(ValueError):pass

class ScheduleH1Source(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    domain:Literal['schedule']='schedule'
    owner_id:UUID
    query_snapshot:ScheduleSnapshot
    snapshot_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    usage:Literal['PRODUCT_USED']='PRODUCT_USED'
    model_reported_used:tuple[()]=()

class ScheduleDeliverySeal(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    version:Literal['chat-recovery-schedule-v1']=SCHEDULE_BINDING_VERSION
    profile:Literal['schedule-read-only-v1']='schedule-read-only-v1'
    user_id:UUID
    conversation_id:UUID
    request_id:UUID
    message_id:UUID
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    reply_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    response_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    receipt_id:UUID
    initial_epoch:int=Field(strict=True,ge=1)
    initial_lease_owner:UUID
    captured_at:AwareDatetime
    recovery_policy:dict[str,JsonValue]|None
    evidence:tuple[ScheduleH1Source]=Field(min_length=1,max_length=1)
    response:dict[str,JsonValue]


class ScheduleContextDeliverySeal(ScheduleDeliverySeal):
    version:Literal['chat-recovery-schedule-context-v1']=SCHEDULE_CONTEXT_BINDING_VERSION
    profile:Literal['schedule-context-product-v1']='schedule-context-product-v1'
    context:ScheduleContext

@dataclass(frozen=True)
class ScheduleReceipt:
    request_id:UUID
    receipt_id:UUID
    seal_sha256:str

def enabled():return os.getenv('NOIE_SCHEDULE_H1_ENABLED','false').lower()=='true'

def require_backend(db):
    if not enabled():raise ScheduleH1Rejected('schedule_h1_disabled')
    dialect=db.get_bind().dialect.name
    if dialect=='postgresql' and os.getenv('NOIE_SCHEDULE_H1_NATIVE_ENABLED','false').lower()!='true':
        raise ScheduleH1Rejected('schedule_native_gate_not_accepted')
    if dialect not in {'sqlite','postgresql'}:raise ScheduleH1Rejected('unsupported_database')

def receipt_id(request_id):return uuid5(request_id,'schedule-h1-receipt-v1')

def _reading(response):
    return ScheduleEvidenceRead.model_validate(response['schedule']['interpretation']['schedule_evidence'])


def _context(response):
    raw=response['schedule']['interpretation'].get('personalization')
    if raw is None:return None
    from agent.schedule_personalization import ScheduleContext
    return ScheduleContext.model_validate(raw)


def _context_sources(response):
    context=_context(response)
    return context.sources if context else ()

def prepare_response(response):
    """결과는 Completion 성공 후에만 전송합니다. 추천/모델 사용으로 위장하지 않습니다."""
    from copy import deepcopy
    value=deepcopy(response);reading=_reading(value)
    if reading.status!='READ_ONLY' or reading.snapshot is None:raise ScheduleH1Rejected('verified_read_required')
    node=value['schedule']['interpretation']['schedule_evidence']
    node.update(h1_status='SCHEDULE_H1_BOUND',delivery_consistency='H1_SOURCE_RECEIPT_BOUND')
    value['schedule']['capabilities']['schedule_h1_evidence']='SCHEDULE_CONTEXT_VERSIONED' if _context(value) else 'SCHEDULE_ONLY_VERSIONED'
    return value

def _lock_rows(db,model,statement,limit):
    rows=list(db.scalars(statement.order_by(model.id).limit(limit+1).with_for_update().execution_options(populate_existing=True)))
    if len(rows)>limit:raise ScheduleH1Rejected('schedule_lock_budget')
    return rows

def lock_schedule_sources(db,owner,snapshot,original_id,context_sources=()):
    """User와 부모 행/FK 경계로 새 행 및 조회 범위 밖에서의 이동을 보호합니다."""
    require_backend(db);bound_lifecycle_lock_wait(db)
    if db.scalar(select(User.id).where(User.id==owner,User.deleted_at.is_(None)).with_for_update()) is None:
        raise ScheduleH1Rejected('owner_unavailable')
    _lock_rows(db,Conversation,select(Conversation).where(Conversation.user_id==owner),256)
    singles=_lock_rows(db,Schedule,select(Schedule).where(Schedule.user_id==owner),256)
    series=_lock_rows(db,ScheduleSeries,select(ScheduleSeries).where(ScheduleSeries.user_id==owner),50)
    single_ids={row.id for row in singles};series_ids={row.id for row in series}
    _lock_rows(db,ScheduleMutation,select(ScheduleMutation).where(ScheduleMutation.schedule_id.in_(single_ids)),1000)
    _lock_rows(db,ScheduleSegment,select(ScheduleSegment).where(ScheduleSegment.series_id.in_(series_ids)),1000)
    _lock_rows(db,ScheduleException,select(ScheduleException).where(ScheduleException.series_id.in_(series_ids)),1000)
    _lock_rows(db,ScheduleSeriesMutation,select(ScheduleSeriesMutation).where(ScheduleSeriesMutation.series_id.in_(series_ids)),1000)
    action_ids={origin.action_record_id for item in snapshot.items for origin in item.source.origins}
    context_messages=set()
    if context_sources:
        from agent.schedule_personalization import personalization_enabled,context_backend_supported
        if not personalization_enabled() or not context_backend_supported(db):
            raise ScheduleH1Rejected('schedule_context_native_gate_pending_or_disabled')
        from models import BodyStateEvent,EmotionEvent,CognitiveStateEvent,RelationshipEvent
        # 기존 User 잠금 이후 같은 owner의 선택 후보·의존 행을 잠급니다. 직접 SQL 쓰기 Fence가 아닙니다.
        for model in (BodyStateEvent,EmotionEvent,CognitiveStateEvent,RelationshipEvent):
            rows=_lock_rows(db,model,select(model).where(model.user_id==owner),256)
            action_ids.update(row.agent_action_id for row in rows)
            context_messages.update(row.message_id for row in rows)
    actions=_lock_rows(db,AgentAction,select(AgentAction).where(AgentAction.id.in_(action_ids),AgentAction.user_id==owner),1000)
    if {row.id for row in actions}!=action_ids:raise ScheduleH1Rejected('source_action_owner_changed')
    ids={original_id,*context_messages,*(origin.message_id for item in snapshot.items for origin in item.source.origins)}
    messages=_lock_rows(db,Message,select(Message).where(Message.id.in_(ids),Message.user_id==owner),1000)
    if {row.id for row in messages}!=ids:raise ScheduleH1Rejected('source_owner_changed')
    evidence=_lock_rows(db,MemoryEvidence,select(MemoryEvidence).where(MemoryEvidence.message_id.in_(ids)),1000)
    memory_ids={row.memory_id for row in evidence}
    memories=_lock_rows(db,Memory,select(Memory).where(Memory.id.in_(memory_ids),Memory.user_id==owner),1000)
    if {row.id for row in memories}!=memory_ids:raise ScheduleH1Rejected('source_memory_owner_changed')

def verify_snapshot_in_transaction(db,owner,snapshot,now):
    if (snapshot.owner_id!=owner or digest(_payload(snapshot))!=snapshot.sha256
        or snapshot.captured_at>now or now-snapshot.captured_at>timedelta(minutes=5)
        or any(item.source.owner_id!=owner or item.window!=snapshot.window or item.captured_at!=snapshot.captured_at for item in snapshot.items)):
        raise ScheduleH1Rejected('snapshot_invalid')
    from agent.schedule_evidence_source import ScheduleEvidenceForbidden
    from memory_use_policy_service import MemoryUseDenied
    try:fresh=collect_schedule_evidence(db,owner,snapshot.window,now)
    except ScheduleEvidenceForbidden:raise MemoryUseDenied('schedule_source_restricted') from None
    actual={item.source.source_ref:item.model_dump(mode='json',exclude={'captured_at'}) for item in fresh}
    if digest(_items(snapshot))!=digest(actual):raise ScheduleH1Rejected('snapshot_stale')

def _verify_answer(db,owner,original,response,snapshot,now):
    if original.role!='user' or original.user_id!=owner:raise ScheduleH1Rejected('original_owner_changed')
    from memory_use_policy_service import require_source_use
    require_source_use(db,owner,original,'MIXED')
    verify_snapshot_in_transaction(db,owner,snapshot,now)
    reading=_reading(response)
    schedule=response['schedule']
    from agent.schedule_chat_service import _capabilities
    capabilities=_capabilities()
    capabilities.update(schedule_snapshot_reader='VERIFIED_READ_TIME_ONLY',schedule_h1_evidence='SCHEDULE_ONLY_VERSIONED')
    context=_context(response)
    if context:
        from agent.schedule_personalization import verify_schedule_context,context_capabilities
        verify_schedule_context(db,owner,original,snapshot,context,now)
        capabilities=context_capabilities(context.profile,bound=True)
    if (response.get('analysis') is not None or response.get('analysis_status')!='NOT_RUN'
        or response.get('state_summary')!='일정 전용 처리: 상태 분석 미실행' or response.get('checkpoint_draft') is not None
        or response.get('source')!='rule_based' or schedule.get('status')!='READ_ONLY' or schedule.get('intent')!='READ'
        or schedule.get('action') is not None or schedule.get('schedules') or schedule.get('questions')
        or schedule.get('semantic') is not None or schedule.get('capabilities')!=capabilities
        or set(schedule.get('interpretation') or {})!=({'candidate','schedule_evidence','personalization'} if context else {'candidate','schedule_evidence'})
        or (schedule.get('interpretation') or {}).get('candidate') is not None
        or schedule.get('flow_id')!=response.get('request_id') or schedule.get('origin_message_id')!=str(original.id)
        or schedule.get('origin_timezone_name')!=snapshot.window.timezone_name
        or digest(schedule.get('read_window'))!=digest(snapshot.window.model_dump(mode='json'))):
        raise ScheduleH1Rejected('mixed_or_mutating_response_unsupported')
    reference=datetime.fromisoformat(response['schedule']['origin_reference_at'].replace('Z','+00:00'))
    from agent.schedule_personalization import context_question,context_reply
    projected=project_schedule_snapshot(snapshot,context_question(original.content) if context else original.content,reference,snapshot.window.timezone_name)
    expected=projected.model_dump(mode='json')
    expected.update(h1_status='SCHEDULE_H1_BOUND',delivery_consistency='H1_SOURCE_RECEIPT_BOUND')
    reply=context_reply(projected,context) if context else projected.reply
    if digest(reading.model_dump(mode='json'))!=digest(expected) or response['reply']!=reply:
        raise ScheduleH1Rejected('answer_or_source_changed')
    from schemas import ChatResponse
    if encoded(ChatResponse.model_validate(response).model_dump(mode='json'))!=encoded(response):
        raise ScheduleH1Rejected('response_shape_changed')

def _receipt_payload(seal,seal_hash,state='pending',assistant_id=None,completion_epoch=None):
    return dict(version='schedule-receipt-v1',receipt_id=str(seal.receipt_id),state=state,
        seal_sha256=seal_hash,request_id=str(seal.request_id),owner_id=str(seal.user_id),
        snapshot_sha256=seal.evidence[0].snapshot_sha256,response_sha256=seal.response_sha256,
        reply_sha256=seal.reply_sha256,assistant_id=str(assistant_id) if assistant_id else None,
        completion_epoch=completion_epoch)

def _store(original,seal,seal_hash,receipt):
    original.metadata_={**original.metadata_,KEY:{'seal':seal.model_dump(mode='json'),
        'seal_sha256':seal_hash,'receipt':receipt,'receipt_sha256':digest(receipt)}}

def read_schedule_seal(original):
    raw=original.metadata_[KEY]
    if set(raw)!={'seal','seal_sha256','receipt','receipt_sha256'}:raise ScheduleH1Rejected('schedule_material_shape')
    seal=read_h1_material(raw['seal'])
    if not isinstance(seal,ScheduleDeliverySeal) or digest(raw['seal'])!=raw['seal_sha256'] or digest(raw['receipt'])!=raw['receipt_sha256']:
        raise ScheduleH1Rejected('schedule_material_changed')
    if seal.receipt_id!=receipt_id(seal.request_id):raise ScheduleH1Rejected('receipt_id_changed')
    if (seal.evidence[0].owner_id!=seal.user_id or seal.evidence[0].snapshot_sha256!=seal.evidence[0].query_snapshot.sha256
        or seal.evidence[0].query_snapshot.owner_id!=seal.user_id):raise ScheduleH1Rejected('source_binding_changed')
    mixed=_context(seal.response) is not None
    if mixed!=isinstance(seal,ScheduleContextDeliverySeal):raise ScheduleH1Rejected('schedule_context_version_mismatch')
    if mixed and digest(seal.context.model_dump(mode='json'))!=digest(_context(seal.response).model_dump(mode='json')):
        raise ScheduleH1Rejected('schedule_context_seal_changed')
    return seal

def capture_schedule_seal(factory,context,response):
    from chat_request_lifecycle import database_now,guard_context,managed
    from chat_recovery_service import capture_recovery_policy
    if context is None or context.request_id is None or getattr(context,'chat_lease',None) is None:
        raise ScheduleH1Rejected('managed_request_required')
    reading=_reading(response);snapshot=reading.snapshot
    if snapshot is None:raise ScheduleH1Rejected('snapshot_required')
    with factory() as db:
        with db.no_autoflush:
            require_backend(db)
            if db.scalar(select(User.id).where(User.id==context.user_id,User.deleted_at.is_(None)).with_for_update()) is None:
                raise ScheduleH1Rejected('owner_unavailable')
            require_active_account_for_write(db,context.user_id)
            request=guard_context(db,context)
            if request.status!='processing' or not managed(request):raise ScheduleH1Rejected('request_not_processing')
            lock_schedule_sources(db,context.user_id,snapshot,context.user_message_id,_context_sources(response))
            original=db.get(Message,context.user_message_id,populate_existing=True)
            now,policy=capture_recovery_policy(db,context)
            _verify_answer(db,context.user_id,original,response,snapshot,now)
            if (response.get('request_id')!=str(context.request_id) or response.get('conversation_id')!=str(context.conversation_id)
                or original.conversation_id!=context.conversation_id):raise ScheduleH1Rejected('response_identity_changed')
            if KEY in original.metadata_:
                seal=read_schedule_seal(original)
                if seal.response_sha256!=digest(response) or seal.initial_epoch!=context.chat_lease.epoch:
                    raise ScheduleH1Rejected('immutable_seal_changed')
            else:
                seal_type=ScheduleContextDeliverySeal if _context(response) else ScheduleDeliverySeal
                seal=seal_type(user_id=context.user_id,conversation_id=context.conversation_id,
                    request_id=context.request_id,message_id=original.id,source_sha256=request.request_hash,
                    reply_sha256=digest(response['reply']),response_sha256=digest(response),receipt_id=receipt_id(context.request_id),
                    initial_epoch=context.chat_lease.epoch,initial_lease_owner=context.chat_lease.owner,
                    captured_at=now,recovery_policy=policy,evidence=(ScheduleH1Source(owner_id=context.user_id,
                        query_snapshot=snapshot,snapshot_sha256=snapshot.sha256),),response=response,
                    **({'context':_context(response)} if seal_type is ScheduleContextDeliverySeal else {}))
                material=seal.model_dump(mode='json');seal_hash=digest(material)
                _store(original,seal,seal_hash,_receipt_payload(seal,seal_hash))
            if len(encoded(original.metadata_))>1048576:raise ScheduleH1Rejected('schedule_material_budget')
            db.commit()
            return ScheduleReceipt(context.request_id,seal.receipt_id,digest(seal.model_dump(mode='json')))

def is_schedule_h1_response(response):
    return ((response.get('schedule') or {}).get('interpretation') or {}).get('schedule_evidence',{}).get('h1_status')=='SCHEDULE_H1_BOUND'

def verify_schedule_delivery(db,context,receipt,content,response,*,recovery=False):
    from chat_request_lifecycle import database_now,guard_context
    require_backend(db)
    if not isinstance(receipt,ScheduleReceipt):raise ScheduleH1Rejected('schedule_receipt_required')
    guard_context(db,context)
    original=db.get(Message,context.user_message_id,populate_existing=True)
    seal=read_schedule_seal(original)
    seal_hash=digest(seal.model_dump(mode='json'))
    if (receipt.request_id!=context.request_id or receipt.receipt_id!=seal.receipt_id or receipt.seal_sha256!=seal_hash
        or (seal.user_id,seal.conversation_id,seal.request_id,seal.message_id)!=(context.user_id,context.conversation_id,context.request_id,context.user_message_id)
        or original.conversation_id!=context.conversation_id
        or hashlib.sha256(original.content.encode('utf8')).hexdigest()!=seal.source_sha256
        or seal.response_sha256!=digest(response) or digest(seal.response)!=digest(response)
        or seal.reply_sha256!=digest(content) or content!=response.get('reply')):
        raise ScheduleH1Rejected('schedule_delivery_changed')
    lease=context.chat_lease
    if (lease is None or (not recovery and (lease.epoch!=seal.initial_epoch or lease.owner!=seal.initial_lease_owner))
        or (recovery and lease.epoch!=seal.initial_epoch+1)):
        raise ScheduleH1Rejected('schedule_epoch_changed')
    expected=_receipt_payload(seal,seal_hash)
    if original.metadata_[KEY]['receipt']!=expected:raise ScheduleH1Rejected('schedule_receipt_not_pending')
    snapshot=seal.evidence[0].query_snapshot
    lock_schedule_sources(db,context.user_id,snapshot,original.id,_context_sources(response))
    now=database_now(db)
    _verify_answer(db,context.user_id,original,response,snapshot,now)
    return original,seal,min(snapshot.captured_at+timedelta(minutes=5),lease_deadline(seal,now))

def lease_deadline(seal,now):
    if seal.recovery_policy is None:return seal.captured_at+timedelta(minutes=5)
    from chat_recovery_service import recovery_policy,POLICY_VERSION
    policy=seal.recovery_policy
    seconds=recovery_policy()
    if (set(policy)!={'version','max_age_seconds','eligible_until'} or policy['version']!=POLICY_VERSION
        or type(policy['max_age_seconds']) is not int or policy['max_age_seconds']!=seconds):
        raise ScheduleH1Rejected('schedule_recovery_policy_changed')
    deadline=datetime.fromisoformat(policy['eligible_until'])
    if deadline!=seal.captured_at+timedelta(seconds=seconds) or now>=deadline:
        raise ScheduleH1Rejected('schedule_recovery_expired')
    return deadline

def publish_schedule_receipt(db,context,assistant,original,seal):
    if assistant.content!=seal.response['reply'] or assistant.conversation_id!=seal.conversation_id:
        raise ScheduleH1Rejected('schedule_assistant_changed')
    material_hash=digest(seal.model_dump(mode='json'))
    receipt=_receipt_payload(seal,material_hash,'adopted',assistant.id,context.chat_lease.epoch)
    _store(original,seal,material_hash,receipt)
    assistant.metadata_={**assistant.metadata_,KEY:{'receipt':receipt,'receipt_sha256':digest(receipt)}}

def revalidate_schedule_before_commit(db,context,seal,response):
    from chat_request_lifecycle import database_now
    original=db.get(Message,context.user_message_id)
    _verify_answer(db,context.user_id,original,response,seal.evidence[0].query_snapshot,database_now(db))

def verify_completed_schedule_receipt(factory,request_id,response):
    """완료 캐시는 새 채택이 아니지만 실제 채택 Receipt와 Assistant를 대조합니다."""
    with factory() as db:
        record=db.get(ChatRequestRecord,request_id)
        original,seal=_verify_completed_schedule_receipt(db,record,response)
        if isinstance(seal,ScheduleContextDeliverySeal):
            from chat_request_lifecycle import database_now
            _verify_answer(db,seal.user_id,original,response,seal.evidence[0].query_snapshot,database_now(db))
        db.rollback()
        return True

def _verify_completed_schedule_receipt(db,record,response):
    if record is None or record.status!='completed':raise ScheduleH1Rejected('schedule_not_completed')
    original=db.get(Message,record.user_message_id,populate_existing=True)
    seal=read_schedule_seal(original)
    assistant=db.get(Message,record.assistant_message_id,populate_existing=True)
    expected=_receipt_payload(seal,digest(seal.model_dump(mode='json')),'adopted',record.assistant_message_id,record.fence_epoch)
    if (original.metadata_[KEY]['receipt']!=expected or seal.response_sha256!=digest(response)
        or digest(record.response)!=digest(response) or assistant is None or assistant.role!='assistant'
        or assistant.conversation_id!=seal.conversation_id or assistant.user_id not in {None,seal.user_id}
        or assistant.content!=response.get('reply') or seal.user_id!=original.user_id
        or seal.request_id!=record.request_id or seal.message_id!=original.id
        or seal.conversation_id!=record.conversation_id or original.conversation_id!=record.conversation_id
        or assistant.metadata_.get(KEY)!={'receipt':expected,'receipt_sha256':digest(expected)}):
        raise ScheduleH1Rejected('completed_schedule_receipt_changed')
    return original,seal

def validate_schedule_commit(db,request_id,*,required=False):
    """공유 Session의 일반 Completion도 검증되지 않은 Schedule 채택을 거부합니다."""
    from chat_request_lifecycle import database_now
    record=db.get(ChatRequestRecord,request_id,populate_existing=True)
    if record is None:
        if required:raise ScheduleH1Rejected('schedule_commit_request_removed')
        return
    original=db.get(Message,record.user_message_id,populate_existing=True) if record.user_message_id else None
    material=original is not None and KEY in (original.metadata_ or {})
    if not material:
        if required or record.response and is_schedule_h1_response(record.response):raise ScheduleH1Rejected('schedule_commit_missing_seal')
        return
    seal=read_schedule_seal(original)
    if ((seal.request_id,seal.message_id,seal.conversation_id)!=(record.request_id,record.user_message_id,record.conversation_id)
        or seal.user_id!=original.user_id or seal.conversation_id!=original.conversation_id
        or seal.source_sha256!=record.request_hash
        or hashlib.sha256(original.content.encode('utf8')).hexdigest()!=seal.source_sha256):
        raise ScheduleH1Rejected('schedule_commit_identity_changed')
    assistants=list(db.scalars(select(Message.id).where(Message.conversation_id==record.conversation_id,
        Message.role=='assistant',Message.metadata_['request_id'].as_string()==str(request_id)).limit(2)))
    if record.status!='completed':
        if (record.status not in {'processing','failed'} or record.response is not None or record.assistant_message_id is not None
            or assistants or original.metadata_[KEY]['receipt']!=_receipt_payload(seal,digest(seal.model_dump(mode='json')))):
            raise ScheduleH1Rejected('schedule_partial_adoption')
        return
    if assistants!=[record.assistant_message_id]:raise ScheduleH1Rejected('schedule_commit_assistant_count')
    original,seal=_verify_completed_schedule_receipt(db,record,record.response)
    if db.scalar(select(Conversation.id).where(Conversation.id==record.conversation_id,
        Conversation.user_id==seal.user_id,Conversation.deleted_at.is_(None))) is None:
        raise ScheduleH1Rejected('schedule_commit_conversation_changed')
    if (record.fence_epoch not in {seal.initial_epoch,seal.initial_epoch+1}
        or record.fence_epoch==seal.initial_epoch and record.lease_owner!=seal.initial_lease_owner):
        raise ScheduleH1Rejected('schedule_commit_epoch_changed')
    now=database_now(db)
    if record.expired_at is not None or record.lease_expires_at is None or record.lease_expires_at<=now:
        raise ScheduleH1Rejected('schedule_commit_lease_expired')
    lease_deadline(seal,now)
    lock_schedule_sources(db,seal.user_id,seal.evidence[0].query_snapshot,original.id,_context_sources(record.response))
    _verify_answer(db,seal.user_id,original,record.response,seal.evidence[0].query_snapshot,database_now(db))

def recover_schedule_locked(db,owner,record,original):
    """상위 Recovery의 User/request 잠금과 기존 CAS를 그대로 사용합니다."""
    from chat_recovery_service import RecoveryRejected
    from chat_request_lifecycle import database_now,managed,lease_settings,ChatLease
    from sqlalchemy import update
    from uuid import uuid4
    import chat_persistence_service as persistence
    require_backend(db)
    seal=read_schedule_seal(original)
    if (record.status!='failed' or record.expired_at is not None or not managed(record)
        or record.response is not None or record.assistant_message_id is not None
        or record.fence_epoch!=seal.initial_epoch or record.lease_owner!=seal.initial_lease_owner
        or seal.user_id!=owner or seal.request_id!=record.request_id or original.id!=record.user_message_id):
        raise RecoveryRejected('schedule_failed_only')
    if seal.recovery_policy is None:raise RecoveryRejected('schedule_recovery_not_captured')
    deadline=lease_deadline(seal,database_now(db))
    lock_schedule_sources(db,owner,seal.evidence[0].query_snapshot,original.id,_context_sources(seal.response))
    _verify_answer(db,owner,original,seal.response,seal.evidence[0].query_snapshot,database_now(db))
    if db.scalar(select(Message.id).where(Message.conversation_id==record.conversation_id,Message.role=='assistant',
        Message.metadata_['request_id'].as_string()==str(record.request_id)).limit(1)):
        raise RecoveryRejected('schedule_orphan_assistant')
    now=database_now(db);seconds,_=lease_settings();lease_owner=uuid4();epoch=record.fence_epoch+1
    table=ChatRequestRecord.__table__
    changed=db.execute(update(table).where(table.c.request_id==record.request_id,table.c.status=='failed',
        table.c.fence_epoch==seal.initial_epoch,table.c.lease_owner==seal.initial_lease_owner,table.c.expired_at.is_(None))
        .values(status='processing',lease_owner=lease_owner,fence_epoch=epoch,lease_expires_at=min(now+timedelta(seconds=seconds),deadline))
        .returning(table.c.request_id)).scalars().all()
    if changed!=[record.request_id]:raise RecoveryRejected('schedule_recovery_cas')
    request_id=record.request_id;conversation_id=record.conversation_id
    db.expire(record)
    context=persistence.ChatPersistenceContext(owner,conversation_id,request_id,original.id,
        ChatLease(owner,conversation_id,original.id,request_id,lease_owner,epoch))
    receipt=ScheduleReceipt(request_id,seal.receipt_id,digest(seal.model_dump(mode='json')))
    original,seal,deadline=verify_schedule_delivery(db,context,receipt,seal.response['reply'],seal.response,recovery=True)
    assistant=persistence._insert_chat_assistant(db,context,seal.response['reply'],'schedule',None)
    publish_schedule_receipt(db,context,assistant,original,seal)
    persistence._transition_managed_request(db,context,record,status='completed',assistant_id=assistant.id,
        response=seal.response,source_deadline=deadline)
    revalidate_schedule_before_commit(db,context,seal,seal.response)
    db.commit()
    return seal.response
