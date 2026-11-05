"""기존 검사 전용 API와, 별도 H1으로 결속하는 제한된 읽기 전용 제안."""
from datetime import timedelta
from typing import Literal
from uuid import UUID
from pydantic import AwareDatetime,BaseModel,ConfigDict,Field,model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from auth_context import AuthPrincipal
from agent.chat_recommendation_binding import SourceBinding,_source_snapshot,digest,encoded
from agent.schedule_evidence_schemas import EvidenceWindow,ScheduleSnapshot
from agent.schedule_evidence_snapshot import readonly_session,_payload,_items,ScheduleReadUnavailable
from agent.schedule_evidence_source import collect_schedule_evidence,ScheduleEvidenceError
from models import Conversation,Message,User
from resource_budget import ResourceBudgetExceeded,MAX_MODEL_INPUT_BYTES
from memory_use_policy_service import MemoryUseDenied

PROFILE=Literal['STATE','RELATIONSHIP','STATE_RELATIONSHIP']

class InspectionRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    version:Literal['schedule-personalization-inspection-v1']='schedule-personalization-inspection-v1'
    profile:PROFILE
    conversation_id:UUID
    question_message_id:UUID
    window:EvidenceWindow
    schedule:ScheduleSnapshot
    sources:tuple[SourceBinding,...]=Field(min_length=1,max_length=4)

    @model_validator(mode='after')
    def isolated_sources(self):
        if len(self.schedule.items)!=len({item.source.source_ref for item in self.schedule.items}):
            raise ValueError('duplicate_schedule_sources')
        domains=[source.domain for source in self.sources]
        if (len(domains)!=len(set(domains)) or not set(domains)<={'body','emotion','cognitive','relationship'}
            or any(source.usage!='NOT_SUPPLIED' for source in self.sources)):
            raise ValueError('isolated_unsupplied_sources_required')
        states=bool(set(domains)&{'body','emotion','cognitive'});relation='relationship' in domains
        if (states,relation)!={'STATE':(True,False),'RELATIONSHIP':(False,True),'STATE_RELATIONSHIP':(True,True)}[self.profile]:
            raise ValueError('profile_sources_mismatch')
        return self

class InspectionResult(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    version:Literal['schedule-personalization-check-v1']='schedule-personalization-check-v1'
    status:Literal['VERIFIED_READ_ONLY','INVALID','REJECTED','FORBIDDEN','UNAVAILABLE','EXPIRED']
    reason:Literal['canonical_inputs_rechecked_mixed_h1_blocked','invalid_contract','owner_or_question_unavailable',
        'source_revalidation_failed','read_failed','fresh_read_required','active_usage_context_unsupported']
    request_sha256:str|None=None
    captured_at:AwareDatetime|None=None
    expires_at:AwareDatetime|None=None
    checked_domains:tuple[Literal['schedule','body','emotion','cognitive','relationship'],...]=()
    h1_profile:Literal['NOT_SUPPORTED_MIXED_H1']='NOT_SUPPORTED_MIXED_H1'
    model_allowed:Literal[False]=False
    execution_allowed:Literal[False]=False
    current_relationship_fact_allowed:Literal[False]=False

class MixedScheduleH1Unsupported(ValueError):pass

def require_personalization_model_context(*args,**kwargs):
    """검사 결과도 모델 공급 capability가 아닙니다. 환경변수나 caller bool로 해제하지 않습니다."""
    raise MixedScheduleH1Unsupported('schedule_state_relationship_h1_unsupported')

def public_limit(profile):
    if profile not in {'STATE','RELATIONSHIP','STATE_RELATIONSHIP'}:raise ValueError('unsupported_profile')
    return {'status':'NOT_SUPPORTED','questions':['저장된 상태·관계와 일정을 함께 사용하는 근거 계약은 아직 지원하지 않아요.']}

def inspect_personalization(factory,principal,request,*,previous=None):
    """서버 내부 검사만 허용. 본문/인물/수치/Source ID를 결과에 반환하지 않습니다."""
    try:
        request=InspectionRequest.model_validate(request)
        if len(encoded(request.model_dump(mode='json')))>MAX_MODEL_INPUT_BYTES:
            return InspectionResult(status='INVALID',reason='invalid_contract')
    except (ValueError,TypeError):return InspectionResult(status='INVALID',reason='invalid_contract')
    if not isinstance(principal,AuthPrincipal):return InspectionResult(status='FORBIDDEN',reason='owner_or_question_unavailable')
    if factory is None:return InspectionResult(status='UNAVAILABLE',reason='read_failed')
    from memory_use_policy_service import _usage
    # 기존 중첩 usage_scope는 grant dict를 공유합니다. 검사-only 조회를 모델 사용으로 결속하지 않습니다.
    if _usage.get() is not None:return InspectionResult(status='REJECTED',reason='active_usage_context_unsupported')
    owner=principal.user_id
    if request.schedule.owner_id!=owner or any(source.owner_id!=owner for source in request.sources):
        return InspectionResult(status='FORBIDDEN',reason='owner_or_question_unavailable')
    try:
        with readonly_session(factory) as db:
            from chat_request_lifecycle import database_now
            now=database_now(db)
            if previous is not None:
                previous=InspectionResult.model_validate(previous)
                if (previous.status!='VERIFIED_READ_ONLY'
                    or previous.captured_at is None or previous.expires_at is None or previous.captured_at>now
                    or previous.expires_at!=previous.captured_at+timedelta(minutes=5)):
                    return InspectionResult(status='INVALID',reason='invalid_contract')
                if now>=previous.expires_at:return InspectionResult(status='EXPIRED',reason='fresh_read_required')
            question=db.scalar(select(Message).join(Conversation,Conversation.id==Message.conversation_id)
                .join(User,User.id==Conversation.user_id).where(Message.id==request.question_message_id,
                    Message.conversation_id==request.conversation_id,Message.user_id==owner,Message.role=='user',
                    Message.created_at<=now,Conversation.user_id==owner,Conversation.deleted_at.is_(None),User.deleted_at.is_(None)))
            if question is None:return InspectionResult(status='FORBIDDEN',reason='owner_or_question_unavailable')
            expected=digest({'owner':owner,'request':request.model_dump(mode='json'),'question_sha256':digest(question.content)})
            if previous is not None and previous.request_sha256!=expected:
                return InspectionResult(status='INVALID',reason='invalid_contract')
            snapshot=request.schedule
            if (digest(snapshot.window)!=digest(request.window) or digest(_payload(snapshot))!=snapshot.sha256
                or snapshot.captured_at>now or any(item.source.owner_id!=owner or item.window!=request.window
                    or item.captured_at!=snapshot.captured_at for item in snapshot.items)):
                return InspectionResult(status='INVALID',reason='invalid_contract')
            if now-snapshot.captured_at>timedelta(minutes=5):return InspectionResult(status='EXPIRED',reason='fresh_read_required')
            actual=collect_schedule_evidence(db,owner,request.window,now)
            actual={item.source.source_ref:item.model_dump(mode='json',exclude={'captured_at'}) for item in actual}
            if digest(actual)!=digest(_items(snapshot)):
                return InspectionResult(status='REJECTED',reason='source_revalidation_failed')
            for source in request.sources:
                current=_source_snapshot(db,source,now,question=question.content)
                if digest(current)!=source.snapshot_sha256:raise ValueError('source_changed')
                if source.domain=='relationship':
                    # 개인과 일정의 연결을 새로 추정하지 않습니다. 다른 대화의 인물도 결합하지 않습니다.
                    messages=list(db.scalars(select(Message.id).where(Message.id.in_(source.message_ids),
                        Message.user_id==owner,Message.conversation_id==request.conversation_id,Message.role=='user')))
                    if set(messages)!=set(source.message_ids):raise PermissionError('relationship_scope_changed')
            return InspectionResult(status='VERIFIED_READ_ONLY',reason='canonical_inputs_rechecked_mixed_h1_blocked',
                request_sha256=expected,captured_at=now,expires_at=now+timedelta(minutes=5),
                checked_domains=('schedule',*(source.domain for source in request.sources)))
    except (PermissionError,ValueError,TypeError,KeyError,ResourceBudgetExceeded,ScheduleEvidenceError,MemoryUseDenied):
        return InspectionResult(status='REJECTED',reason='source_revalidation_failed')
    except (SQLAlchemyError,ScheduleReadUnavailable):
        return InspectionResult(status='UNAVAILABLE',reason='read_failed')


class ScheduleContext(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    version:Literal['schedule-context-product-v1']='schedule-context-product-v1'
    profile:PROFILE
    captured_at:AwareDatetime
    sources:tuple[SourceBinding,...]=Field(min_length=1,max_length=4)
    suggestions:tuple[str,...]=Field(min_length=1,max_length=6)
    model_allowed:Literal[False]=False
    execution_allowed:Literal[False]=False
    person_schedule_link:Literal['NOT_INFERRED']='NOT_INFERRED'

    @model_validator(mode='after')
    def product_sources(self):
        domains=[source.domain for source in self.sources]
        if (len(domains)!=len(set(domains)) or not set(domains)<={'body','emotion','cognitive','relationship'}
            or any(source.usage!='PRODUCT_USED' for source in self.sources)):
            raise ValueError('schedule_context_sources_invalid')
        states=bool(set(domains)&{'body','emotion','cognitive'})
        if (states,'relationship' in domains)!={'STATE':(True,False),'RELATIONSHIP':(False,True),'STATE_RELATIONSHIP':(True,True)}[self.profile]:
            raise ValueError('schedule_context_profile_mismatch')
        return self


class ScheduleContextUnavailable(ValueError):pass


def personalization_enabled():
    import os
    return os.getenv('NOIE_SCHEDULE_PERSONALIZATION_ENABLED','false').lower()=='true'


def context_backend_supported(db):
    import os
    dialect=db.get_bind().dialect.name
    return dialect=='sqlite' or (dialect=='postgresql'
        and os.getenv('NOIE_SCHEDULE_CONTEXT_NATIVE_ENABLED','false').lower()=='true')


def context_question(question):
    """인물 접두어는 조회 문형만 분리합니다. 인물 권위는 기존 Reader에서 검사합니다."""
    import re
    from agent.schedule_evidence_reader import recognizes_evidence_question
    if recognizes_evidence_question(question):return question
    match=re.fullmatch(r'.{1,40}?(?:와|과)\s*((?:오늘|내일|모레) 일정이 뭐야[?.]?)',question.strip())
    if match and recognizes_evidence_question(match[1]):return match[1]
    match=re.fullmatch(r'.{1,40}?(?:와|과)\s*(오늘|내일|모레) 일정에 관해 생각해 볼까[?？]',question.strip())
    if match:return f'{match[1]} 일정이 뭐야?'
    raise ScheduleContextUnavailable('finite_read_question_required')


def _context_inputs(db,owner,conversation_id,question,profile,now):
    from agent.lv4.read_providers import read_body_source,read_emotion_source,read_cognitive_source
    from agent.lv4.state_specialist import AXES
    from agent.body_state_event_service import list_body_state_events
    from agent.emotion_event_service import list_emotion_events
    from agent.cognitive_state_event_service import list_cognitive_state_events
    from agent.relationship_event_service import list_relationship_events
    from agent.lv4.relationship_source import read_relationship_source
    sources=[];values={}
    if profile not in {'STATE','RELATIONSHIP','STATE_RELATIONSHIP'}:
        raise ScheduleContextUnavailable('unsupported_context_profile')
    if profile!='RELATIONSHIP':
        for domain,service,reader in (
            ('body',list_body_state_events,read_body_source),
            ('emotion',list_emotion_events,read_emotion_source),
            ('cognitive',list_cognitive_state_events,read_cognitive_source)):
            rows=service(db,owner,25,use_purpose='RECOMMENDATION',reference_time=now)
            if not rows:continue
            row=max(rows,key=lambda item:(item.created_at,str(item.id)))
            # 오래된 기록으로 대체하거나 권한 오류를 빈 결과로 바꾸지 않습니다.
            origin=reader(db,owner,row.id,now)
            values[domain]=dict(zip((*AXES[domain],'confidence'),origin.values))
            if values[domain].get('confidence') is None or values[domain]['confidence']<.5:
                raise ScheduleContextUnavailable('uncertain_state_requires_confirmation')
            sources.append(SourceBinding(domain=domain,evidence_ref=f'{domain}_source',owner_id=owner,
                record_id=row.id,message_ids=(origin.message_id,),snapshot_sha256=digest(origin.snapshot),usage='PRODUCT_USED'))
        if not sources:raise ScheduleContextUnavailable('fresh_state_required')
    if profile!='STATE':
        rows=list_relationship_events(db,owner,25,use_purpose='RECOMMENDATION',reference_time=now)
        if not rows:raise ScheduleContextUnavailable('explicit_relationship_required')
        # 기존 Reader가 유일한 인물 anchor와 전체 의존 이력을 검증합니다.
        from agent.relationship_event_service import relationship_identity_view
        from agent.lv4.relationship_source import relationship_anchor_ids
        views={row.id:relationship_identity_view(db,owner,row,now) for row in rows}
        anchors=relationship_anchor_ids(db,owner,rows,views,question,now)
        if len(anchors)!=1:raise ScheduleContextUnavailable('explicit_relationship_required')
        relevant=[row for row in rows if views[row.id] is not None and views[row.id]['anchor_id'] in anchors]
        row=max(relevant,key=lambda item:(item.created_at,str(item.id)))
        origin=read_relationship_source(db,owner,row.id,now,question)
        selected=dict(origin.snapshot[-1])[row.id]
        if (row.conversation_id!=conversation_id or row.temporal_scope!='current' or row.confidence<.5
            or now-row.created_at>timedelta(days=30) or selected['historical_report']
            or selected['superseded_by_correction']
            or selected['temporal_resolution'] in {'CONFLICT','CORRECTED','HISTORY_ONLY'}):
            raise ScheduleContextUnavailable('fresh_unambiguous_relationship_required')
        messages=set(db.scalars(select(Message.id).where(Message.id.in_(origin.message_ids),Message.user_id==owner,
            Message.conversation_id==conversation_id,Message.role=='user')))
        if messages!=set(origin.message_ids):raise PermissionError('relationship_scope_changed')
        sources.append(SourceBinding(domain='relationship',evidence_ref=origin.evidence_ref,owner_id=owner,
            record_id=row.id,message_ids=origin.message_ids,snapshot_sha256=digest(origin.snapshot),usage='PRODUCT_USED'))
        # 인물-일정 동일성을 추정하지 않습니다. 사용자 진술의 현재성도 단정하지 않습니다.
        values['relationship']=True
    return tuple(sources),values


def build_schedule_context(db,owner,conversation_id,question,profile,snapshot,now,*,captured_at=None):
    context_question(question)
    if snapshot.owner_id!=owner:raise PermissionError('schedule_context_owner_changed')
    captured_at=captured_at or now
    if captured_at>now or now-captured_at>timedelta(minutes=5):
        raise ScheduleContextUnavailable('schedule_context_expired')
    sources,values=_context_inputs(db,owner,conversation_id,question,profile,now)
    active=sum(item.status=='active' for item in snapshot.items)
    notes=[f'검증한 조회 기간의 활성 일정 {active}건만 고려한 읽기 전용 제안이에요.']
    body=values.get('body',{});cognitive=values.get('cognitive',{})
    if body:
        if body.get('energy') is not None and body['energy']<=.3:
            notes.append('최근 기록된 낮은 에너지를 고려해, 기존 일정 중 우선순위와 쉬는 간격을 먼저 확인해 보세요. 현재 상태로 단정하지는 않아요.')
        else:notes.append('최근 신체 상태 기록은 참고만 했어요. 지금도 같은 상태인지 확인한 뒤 일정 부담을 판단해 주세요.')
    if cognitive:
        if cognitive.get('mental_load') is not None and cognitive['mental_load']>=.7:
            notes.append('최근 기록된 높은 인지 부담을 고려해, 확인한 일정에서 한 번에 처리할 일을 줄일지 검토해 보세요.')
        else:notes.append('최근 인지 상태 기록을 참고했지만 현재 집중력이나 일정 수행 가능성을 단정하지 않아요.')
    if 'emotion' in values:notes.append('최근 감정 기록은 현재 감정의 확정 근거가 아니에요. 일정의 정서적 부담은 본인이 다시 확인해 주세요.')
    if 'relationship' in values:notes.append('사용자가 확인한 관계 기록을 참고했어요. 그 인물이 어느 일정과 연결되는지는 추정하지 않았으니, 함께 조율할 일정인지 먼저 확인해 주세요.')
    return ScheduleContext(profile=profile,captured_at=captured_at,sources=sources,suggestions=tuple(notes))


def verify_schedule_context(db,owner,original,snapshot,raw,now):
    context=ScheduleContext.model_validate(raw)
    if not personalization_enabled():raise ScheduleContextUnavailable('schedule_context_disabled')
    if not context_backend_supported(db):
        # 기존 Schedule 단독 Native PASS는 새로운 혼합 잠금 계약을 검증하지 않았습니다.
        raise ScheduleContextUnavailable('schedule_context_native_gate_pending')
    if any(source.owner_id!=owner for source in context.sources):raise PermissionError('schedule_context_owner_changed')
    expected=build_schedule_context(db,owner,original.conversation_id,original.content,context.profile,snapshot,now,
        captured_at=context.captured_at)
    if digest(context.model_dump(mode='json'))!=digest(expected.model_dump(mode='json')):
        raise ScheduleContextUnavailable('schedule_context_changed')
    return context


def context_reply(reading,context):return reading.reply+'\n\n'+'\n'.join(context.suggestions)


def context_capabilities(profile,*,bound=False):
    from agent.schedule_chat_service import _capabilities
    result=_capabilities()
    result.update(decision_path='VERIFIED_CONTEXT_PRODUCT_SUGGESTION',
        stored_state='VERIFIED_PRODUCT_READ' if profile!='RELATIONSHIP' else 'NOT_REQUESTED',
        stored_relationship='VERIFIED_PRODUCT_READ' if profile!='STATE' else 'NOT_REQUESTED',
        state_relationship_mixed='SCHEDULE_CONTEXT_PRODUCT_ONLY',
        schedule_snapshot_reader='VERIFIED_READ_TIME_ONLY',
        schedule_h1_evidence='SCHEDULE_CONTEXT_VERSIONED' if bound else 'PENDING_H1_BINDING',
        PRODUCT_USED=['schedule',profile],personalization_model_supply='NOT_SUPPORTED')
    return result
