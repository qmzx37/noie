"""Bounded dateutil recurrence expansion with stable ordinal occurrence identity."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid5
from zoneinfo import ZoneInfo
from dateutil.rrule import rrule, DAILY, WEEKLY, MONTHLY
from sqlalchemy import select
from agent.schedule_recurrence_schemas import SeriesSpec
from agent.schedule_schemas import CreateScheduleArguments
from agent.schedule_service import utc_time
from models.schedule_series import ScheduleSeries, ScheduleSegment, ScheduleException
from models.user import User
from models.conversation import Conversation

MAX_RESULTS=512
MAX_SERIES=50
MAX_SEGMENTS=64
MAX_EXCEPTIONS=1000


class RecurrenceLimitError(ValueError):
    pass


@dataclass
class Budget:
    remaining: int = 20000
    def take(self):
        self.remaining-=1
        if self.remaining<0:raise RecurrenceLimitError('Recurrence expansion limit exceeded; narrow the request')


def occurrence_id(series_id,index):
    return uuid5(series_id,f'schedule-occurrence-v1:{index}')


def visible_series(uid):
    own_conversation=select(Conversation.id).where(Conversation.id==ScheduleSeries.conversation_id,
        Conversation.user_id==uid,Conversation.deleted_at.is_(None)).exists()
    return select(ScheduleSeries).join(User,User.id==ScheduleSeries.user_id).where(
        ScheduleSeries.user_id==uid,User.deleted_at.is_(None),
        (ScheduleSeries.conversation_id.is_(None)) | own_conversation)


def load_state(db,root):
    segments=list(db.scalars(select(ScheduleSegment).where(ScheduleSegment.series_id==root.id)
        .order_by(ScheduleSegment.revision).limit(MAX_SEGMENTS+1)))
    exceptions=list(db.scalars(select(ScheduleException).where(ScheduleException.series_id==root.id)
        .order_by(ScheduleException.occurrence_index).limit(MAX_EXCEPTIONS+1)))
    if len(segments)>MAX_SEGMENTS or len(exceptions)>MAX_EXCEPTIONS:
        raise RecurrenceLimitError('Series history limit reached')
    return segments,exceptions


def generated(segment,budget):
    spec=SeriesSpec.model_validate(segment.spec)
    zone=ZoneInfo(spec.timezone_name)
    wall=spec.start_at.replace(tzinfo=None)
    rule=spec.recurrence
    until=datetime.combine(rule.until,datetime.max.time()) if rule.until else None
    engine=rrule({'daily':DAILY,'weekly':WEEKLY,'monthly':MONTHLY}[rule.frequency],
        dtstart=wall,interval=rule.interval,byweekday=rule.weekdays,until=until,wkst=0,cache=False)
    duration=utc_time(spec.end_at)-utc_time(spec.start_at) if spec.end_at else None
    valid=0
    for candidate in engine:
        budget.take()
        local=candidate.replace(tzinfo=zone,fold=0)
        start=local.astimezone(timezone.utc)
        if start.astimezone(zone).replace(tzinfo=None)!=candidate:
            continue  # Nonexistent DST local times neither appear nor consume COUNT.
        valid+=1
        if rule.count is not None and valid>rule.count:return
        index=segment.first_index+valid-1
        yield index,dict(title=spec.title,start_at=start,end_at=start+duration if duration else None,
                        location=spec.location,timezone_name=spec.timezone_name)


def segment_for(segments,index):
    candidates=[s for s in segments if not s.cancelled and s.first_index<=index]
    return max(candidates,key=lambda s:s.revision) if candidates else None


def tombstoned(root,segments,index):
    return root.status=='cancelled' or any(s.cancelled and s.first_index<=index for s in segments)


def base_occurrence(segments,index,budget):
    segment=segment_for(segments,index)
    if segment:
        for current,value in generated(segment,budget):
            if current==index:return value
            if current>index:break
    raise ValueError('Occurrence does not exist in the current series grid')


def _entry(root,index,value,exception,segments):
    cancelled=tombstoned(root,segments,index) or bool(exception and exception.cancelled)
    if exception and exception.replacement is not None:
        replacement=CreateScheduleArguments.model_validate(exception.replacement)
        value={**value,**replacement.model_dump(), 'start_at':utc_time(replacement.start_at),
               'end_at':utc_time(replacement.end_at) if replacement.end_at else None}
    return dict(series_id=root.id,series_revision=root.revision,occurrence_index=index,
                occurrence_id=occurrence_id(root.id,index),exception_revision=exception.revision if exception else 0,
                cancelled=cancelled,**value)


def overlaps(start,end,other_start,other_end):
    if end is None:
        return start==other_start if other_end is None else other_start<=start<other_end
    if other_end is None:return start<=other_start<end
    return start<other_end and other_start<end


def expand(root,segments,exceptions,from_at,to_at,*,include_cancelled=False,budget=None):
    budget=budget or Budget()
    exception_map={e.occurrence_index:e for e in exceptions}
    output={}
    boundaries=sorted({s.first_index for s in segments if not s.cancelled})
    intervals=[]
    for pos,lower in enumerate(boundaries):
        selected=segment_for(segments,lower)
        upper=boundaries[pos+1] if pos+1<len(boundaries) else None
        if selected:intervals.append((lower,upper,selected))
    for lower,upper,segment in intervals:
        if not include_cancelled and tombstoned(root,segments,lower):continue
        for index,value in generated(segment,budget):
            if upper is not None and index>=upper:break
            if index<lower:continue
            if value['start_at']>=to_at:break
            row=_entry(root,index,value,exception_map.get(index),segments)
            if (include_cancelled or not row['cancelled']) and overlaps(row['start_at'],row['end_at'],from_at,to_at):
                output[index]=row
                if len(output)>MAX_RESULTS:raise RecurrenceLimitError('Too many occurrences; narrow the range')
    # Moved exceptions must be considered even when their original grid time is outside the query.
    for exception in exceptions:
        if exception.replacement is None:continue
        start=utc_time(CreateScheduleArguments.model_validate(exception.replacement).start_at)
        if not from_at-timedelta(days=7)<=start<to_at:continue
        value=base_occurrence(segments,exception.occurrence_index,budget)
        row=_entry(root,exception.occurrence_index,value,exception,segments)
        if (include_cancelled or not row['cancelled']) and overlaps(row['start_at'],row['end_at'],from_at,to_at):
            output[exception.occurrence_index]=row
    if len(output)>MAX_RESULTS:raise RecurrenceLimitError('Too many occurrences; narrow the range')
    return sorted(output.values(),key=lambda r:(r['start_at'],r['occurrence_index']))


def list_occurrences(db,uid,from_at,to_at,*,series_id=None,include_cancelled=False,exclude_id=None):
    if from_at.tzinfo is None or to_at.tzinfo is None or not timedelta(0)<to_at-from_at<=timedelta(days=366):
        raise ValueError('Explicit aware range must be positive and at most 366 days')
    query=visible_series(uid)
    if series_id is not None:query=query.where(ScheduleSeries.id==series_id)
    if exclude_id is not None:query=query.where(ScheduleSeries.id!=exclude_id)
    roots=list(db.scalars(query.order_by(ScheduleSeries.id).limit(MAX_SERIES+1)))
    if len(roots)>MAX_SERIES:raise RecurrenceLimitError('Too many series; query a specific series')
    result=[];budget=Budget()
    for root in roots:
        segments,exceptions=load_state(db,root)
        result.extend(expand(root,segments,exceptions,utc_time(from_at),utc_time(to_at),
                             include_cancelled=include_cancelled,budget=budget))
        if len(result)>MAX_RESULTS:raise RecurrenceLimitError('Too many occurrences; narrow the range')
    return sorted(result,key=lambda r:(r['start_at'],str(r['series_id']),r['occurrence_index']))


def recurrence_conflicts(db,uid,start,end,*,exclude_id=None):
    # Query is bounded to the proposed interval; a point needs one second of lookup.
    rows=list_occurrences(db,uid,start,end or start+timedelta(seconds=1),exclude_id=exclude_id)
    return [r for r in rows if overlaps(start,end,r['start_at'],r['end_at'])]
