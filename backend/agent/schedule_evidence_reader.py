"""검증된 Schedule Snapshot의 결정적 읽기. 미지원 H1/모델 공급은 차단합니다."""
from datetime import datetime,time,timedelta
import re
from zoneinfo import ZoneInfo
from agent.chat_recommendation_binding import digest
from agent.schedule_evidence_schemas import EvidenceWindow,ScheduleEvidenceRead
from agent.schedule_evidence_snapshot import capture_schedule_snapshot,validate_schedule_snapshot,ScheduleReadUnavailable
from agent.schedule_evidence_source import ScheduleEvidenceForbidden
from agent.schedule_temporal import parse_temporal
from agent.schedule_preview_schemas import ClarificationAnswers

PATTERNS=(
    ('LIST',r'^(?:오늘|내일|모레)\s*일정이\s*뭐야[?.!]*$'),
    ('EXISTS',r'^(?:이번|다음)\s*주\s*[월화수목금토일]요일\s+(.{1,120}?)\s*있어[?.!]*$'),
    ('AVAILABILITY',r'^(?:오늘|내일|모레)\s*오후에\s*시간이\s*비어\s*있어[?.!]*$'),
    ('CANCELLATION',r'^취소한\s+(.{1,120}?)이\s*아직\s*남아\s*있어[?.!]*$'))

def question_kind(text):
    for kind,pattern in PATTERNS:
        match=re.fullmatch(pattern,text.strip())
        if match:return kind,match.group(1).strip() if match.lastindex else None
    return 'UNKNOWN',None

def recognizes_evidence_question(text):return question_kind(text)[0]!='UNKNOWN'

def _window(text,kind,reference,zone_name,provided):
    zone=ZoneInfo(zone_name)
    if reference.utcoffset() is None:raise ValueError('reference_required')
    if kind=='CANCELLATION':
        if provided is None:raise ValueError('finite_period_required')
        if provided.timezone_name!=zone_name:raise ValueError('timezone_changed')
        return provided
    temporal=parse_temporal(text,reference,zone_name,ClarificationAnswers())
    if temporal.day is None:raise ValueError('date_unresolved')
    lower=datetime.combine(temporal.day,time(12) if kind=='AVAILABILITY' else time.min,zone)
    upper=datetime.combine(temporal.day+timedelta(days=1),time.min,zone)
    window=EvidenceWindow(from_at=lower,to_at=upper,timezone_name=zone_name)
    if provided and digest(window)!=digest(provided):raise ValueError('window_changed')
    return window

def read_schedule_question(factory,owner_id,text,reference_at,timezone_name='Asia/Seoul',*,window=None):
    kind,target=question_kind(text)
    def result(status,reply,**kwargs):return ScheduleEvidenceRead(status=status,question_kind=kind,reply=reply,**kwargs)
    try:
        if kind=='UNKNOWN':return result('NEEDS_CLARIFICATION','조회할 날짜·기간과 일정 대상을 확인해 주세요.')
        window=EvidenceWindow.model_validate(window) if window is not None else None
        window=_window(text,kind,reference_at,timezone_name,window)
    except (ValueError,KeyError,AttributeError):
        return result('NEEDS_CLARIFICATION','조회할 날짜·기간과 시간대를 확인해 주세요.')
    try:
        snapshot=capture_schedule_snapshot(factory,owner_id,window)
        check=validate_schedule_snapshot(factory,owner_id,snapshot,window)
        if check.status=='FORBIDDEN':raise ScheduleEvidenceForbidden()
        if check.status!='FRESH':raise ScheduleReadUnavailable()
    except ScheduleEvidenceForbidden:
        return result('FORBIDDEN','일정 근거의 접근 권한을 확인할 수 없어 판단하지 않았어요.')
    except ScheduleReadUnavailable:
        return result('UNAVAILABLE','일정 근거를 검증하지 못했어요. 일정이 없는 것으로 판단하지 않았어요. 새로 조회해 주세요.')
    return project_schedule_snapshot(snapshot,text,reference_at,timezone_name)

def project_schedule_snapshot(snapshot,text,reference_at,timezone_name):
    """완료 transaction에서 Source 검증 후 같은 답변을 재현하는 순수 투영입니다."""
    kind,target=question_kind(text)
    window=_window(text,kind,reference_at,timezone_name,snapshot.window if kind=='CANCELLATION' else None)
    if kind=='UNKNOWN' or digest(window)!=digest(snapshot.window):raise ValueError('schedule_question_window_changed')
    def result(status,reply,**kwargs):return ScheduleEvidenceRead(status=status,question_kind=kind,reply=reply,**kwargs)
    active=[row for row in snapshot.items if row.status=='active' and (target is None or row.title==target)]
    cancelled=[row for row in snapshot.items if row.status=='cancelled' and (target is None or row.title==target)]
    zone=ZoneInfo(window.timezone_name)
    shown=window.from_at.astimezone(zone).strftime('%Y-%m-%d %H:%M')+' ~ '+window.to_at.astimezone(zone).strftime('%Y-%m-%d %H:%M')+' ('+zone.key+')'
    if kind=='CANCELLATION':
        conclusion='ACTIVE_AND_CANCELLED' if active and cancelled else 'FOUND' if active else 'CANCELLED_ONLY' if cancelled else 'NOT_FOUND_IN_WINDOW'
        answer='취소된 기록과 활성 일정이 함께 있어요.' if active and cancelled else '활성 일정이 남아 있어요.' if active else '취소된 기록만 있고 활성 일정은 없어요.' if cancelled else '이 범위에서 해당 기록을 찾지 못했어요.'
    elif kind=='AVAILABILITY':
        conclusion='UNKNOWN_DURATION' if any(row.end_at is None for row in active) else 'RECORDED_OVERLAP' if active else 'NO_RECORDED_OVERLAP'
        answer='종료 시각이 없는 일정이 있어 실제 빈 시간을 확정할 수 없어요.' if conclusion=='UNKNOWN_DURATION' else '등록된 일정과 겹치는 구간이 있어요.' if active else '조회 범위에 등록된 일정의 겹침은 없어요. 실제로 시간이 비어 있다는 보장은 아니에요.'
    elif kind=='EXISTS':
        conclusion='FOUND' if active else 'NOT_FOUND_IN_WINDOW'
        answer='해당 활성 일정이 있어요.' if active else '이 범위에 해당 활성 일정은 없어요.'
    else:
        conclusion='LISTED' if active else 'NOT_FOUND_IN_WINDOW'
        answer='\n'.join(row.start_at.astimezone(zone).strftime('%H:%M')+' '+row.title for row in active) if active else '이 범위에 등록된 활성 일정은 없어요.'
    return result('READ_ONLY',shown+'\n'+answer,snapshot=snapshot,conclusion=conclusion)

def prepare_schedule_model_context(factory,owner_id,snapshot,window):
    check=validate_schedule_snapshot(factory,owner_id,snapshot,window)
    if check.status!='FRESH':return {'status':check.status,'model_context':None,'evidence_refs':[]}
    # 기존 SourceBinding/EvidenceReadLink의 domain Literal에는 schedule이 없습니다.
    return {'status':'NOT_SUPPORTED_H1','model_context':None,'evidence_refs':[],
        'usage':'NOT_SUPPLIED','reason':'schedule_and_mixed_h1_profiles_require_a_separate_contract'}
