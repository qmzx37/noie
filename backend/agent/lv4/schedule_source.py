"""승인된 단일 일정의 Lv4 출처. 일정 생성/추정/반복 일정 확장은 하지 않습니다."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from sqlalchemy import or_, select

from models import Schedule
from agent.place_read_scope import memo


@dataclass(frozen=True)
class ScheduleOrigin:
    owner_id: UUID
    record_id: UUID
    evidence_ref: str
    message_ids: tuple[UUID, ...]
    title: str
    start_at: datetime
    end_at: datetime | None
    snapshot: tuple

    def summary(self):
        return f'{self.title[:120]}; start_at={self.start_at.isoformat()}; end_at={self.end_at.isoformat() if self.end_at else "unknown"}'


@memo('lv4.schedule_sources',lambda db,owner,now,question:(owner,now,question))
def read_sources(db, owner, now, question):
    from agent.schedule_service import _visible_schedules, utc_time
    from agent.schedule_evidence_source import _single
    from agent.schedule_evidence_schemas import EvidenceWindow
    from memory_use_policy_service import schedule_source_predicate, authorized_schedules
    from .recommendation_specialist import schedule_context_requested
    if not schedule_context_requested(question):return ()
    now=utc_time(now)
    horizon=timedelta(hours=24 if '내일' in question or ('지금' not in question and any(w in question for w in ('오늘','하루'))) else 2)
    rows=list(db.scalars(_visible_schedules(owner).where(
        schedule_source_predicate(owner,now,'RECOMMENDATION',include_revisions=True),Schedule.start_at<=now+timedelta(hours=24),
        or_(Schedule.start_at>=now,Schedule.end_at>=now)).order_by(Schedule.start_at,Schedule.id)
        .limit(25).execution_options(populate_existing=True)))
    verified={}
    rows=authorized_schedules(db,owner,rows,now,'RECOMMENDATION',include_revisions=True,_verified=verified)
    rows=[r for r in rows if utc_time(r.start_at)<=now+horizon][:3]
    selection=tuple((str(r.id),r.revision,utc_time(r.updated_at).isoformat()) for r in rows)
    window=EvidenceWindow(from_at=now,to_at=now+timedelta(hours=24),timezone_name='UTC')
    result=[]
    for index,row in enumerate(rows):
        # 기존 Schedule reader가 승인, 최초 원문, 변경 이력, 정책을 검증합니다.
        # 같은 짧은 읽기에서 검증한 이력만 재사용하며 모델 호출을 넘어 보관하지 않습니다.
        item=verified.get(row.id) or _single(db,owner,row,window,now,require_binding=row.revision>1)
        if item.status!='active':raise ValueError('schedule_source_inactive')
        source=item.source
        result.append(ScheduleOrigin(owner,row.id,f'schedule_{index}',
            tuple(sorted({o.message_id for o in source.origins},key=str)),item.title,
            item.start_at,item.end_at,(dict(version='lv4-schedule-source-v1',source=source.model_dump(mode='json'),
                title=item.title,start_at=item.start_at.isoformat(),end_at=item.end_at.isoformat() if item.end_at else None,
                selection=selection),)))
    return tuple(result)


def read_source(db, owner, record_id, now, question):
    values=[o for o in read_sources(db,owner,now,question) if o.record_id==record_id]
    if len(values)!=1:raise ValueError('schedule_source_unavailable')
    return values[0]


def provider_rows(db,owner,now,question):
    return [dict(title=o.title,start_at=o.start_at,end_at=o.end_at,relevance=1.0,_schedule_origin=o)
        for o in read_sources(db,owner,now,question)]


def require_time_window(snapshots, arguments, now):
    """같은 봉인 응답도 제안 소요 시간만큼의 여유가 사라졌으면 재사용하지 않습니다."""
    from .recommendation_specialist import planned_duration_seconds
    values=[arguments.primary_action]+([arguments.alternative_action] if arguments.alternative_action else [])
    durations=[planned_duration_seconds(value) for value in values]
    if not durations or any(d<=0 for d in durations):raise ValueError('schedule_duration_unconfirmed')
    for snapshot in snapshots:
        start=datetime.fromisoformat(snapshot[0]['start_at'])
        if (start-now).total_seconds()<max(durations):raise ValueError('schedule_time_window_expired')
