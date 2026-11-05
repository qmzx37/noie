"""Resolve only verified owned targets; unresolved fields remain clarification state."""
from datetime import datetime,time,timedelta,timezone
import hashlib
import re
from uuid import uuid5
from zoneinfo import ZoneInfo
from sqlalchemy import select
from agent.schedule_preview_schemas import ClarificationAnswers,ClarificationState,ScheduleCandidate
from agent.schedule_temporal import parse_temporal,requested_zone,intent_of,title_from,title_time_text,local_datetime
from agent.schedule_recurrence import (visible_series,load_state,list_occurrences,base_occurrence,
    occurrence_id,Budget,_entry,generated)
from agent.schedule_recurrence_schemas import SeriesSpec,RecurrenceRule
from agent.schedule_service import _visible_schedules,utc_time
from models import Schedule,ScheduleSeries,User


def _initial(request):
    state=request.state
    if state:
        if (state.user_id!=request.user_id or state.request_id!=request.request_id or state.text!=request.text
                or (request.reference_at is not None and state.reference_at is not None and request.reference_at!=state.reference_at)
                or (request.timezone_name is not None and request.timezone_name!=state.timezone_name)):
            raise ValueError('Clarification context changed; begin a new request')
        answers=state.answers.model_dump()|request.answers.model_dump(exclude_none=True)
        reference=request.reference_at or state.reference_at
        zone=requested_zone(request.text,request.timezone_name or state.timezone_name)
    else:
        answers=request.answers.model_dump();reference=request.reference_at
        zone=requested_zone(request.text,request.timezone_name)
    return ClarificationState(user_id=request.user_id,request_id=request.request_id,text=request.text,
        reference_at=reference,timezone_name=zone,answers=ClarificationAnswers.model_validate(answers),
        review_from=request.review_from or (state.review_from if state else None),
        review_to=request.review_to or (state.review_to if state else None),
        conversation_id=request.conversation_id or (state.conversation_id if state else None),
        message_id=request.message_id or (state.message_id if state else None))


def _period(temporal):
    lower=temporal.day or temporal.period_from
    upper=(temporal.day+timedelta(days=1)) if temporal.day else temporal.period_to
    if not lower or not upper:return None,None
    zone=ZoneInfo(temporal.timezone_name)
    return datetime.combine(lower,time.min,zone),datetime.combine(upper,time.min,zone)


def _targets(db,uid,text,answers,temporal):
    single_query=_visible_schedules(uid)
    root_query=visible_series(uid).where(ScheduleSeries.status=='active')
    if answers.target_id is not None:
        single_query=single_query.where(Schedule.id==answers.target_id)
        root_query=root_query.where(ScheduleSeries.id==answers.target_id)
    singles=list(db.scalars(single_query.order_by(Schedule.id).limit(51)))
    roots=list(db.scalars(root_query.order_by(ScheduleSeries.id).limit(51)))
    if len(singles)>50 or len(roots)>50:raise ValueError('Select an exact target ID before searching more schedules')
    candidates=[]
    for row in singles:
        if answers.target_kind=='series':continue
        if answers.target_id is not None and row.id!=answers.target_id:continue
        if temporal.recurrence is not None:continue
        candidates.append(('single',row,row.title,None))
    for root in roots:
        if answers.target_kind=='single':continue
        if answers.target_id is not None and root.id!=answers.target_id:continue
        segments,exceptions=load_state(db,root)
        active=[s for s in segments if not s.cancelled]
        if not active:continue
        spec=SeriesSpec.model_validate(max(active,key=lambda s:s.revision).spec)
        actual_weekdays=spec.recurrence.weekdays or [spec.start_at.astimezone(ZoneInfo(spec.timezone_name)).weekday()]
        if temporal.recurrence is not None and (spec.recurrence.frequency!=temporal.recurrence.frequency or
                (temporal.recurrence.weekdays is not None and actual_weekdays!=temporal.recurrence.weekdays)):
            continue
        candidates.append(('series',root,spec.title,(segments,exceptions)))
    if answers.target_id is None:
        named=[item for item in candidates if item[2] in text]
        if named:candidates=named
        elif not (temporal.day or temporal.period_from):candidates=[]
        else:
            subject=title_from(text,temporal)
            subject=re.sub(r'취소|삭제|없애|변경|옮겨|미뤄|바꿔|이후\s*전부|앞으로\s*계속|시리즈\s*전체|전체|전부',' ',subject)
            subject=re.sub(r'(^|\s)(?:로|에|부터|이번만|만|일정)(?=\s|$)',' ',subject).strip(' .?!')
            if subject:candidates=[]
    lower,upper=_period(temporal)
    if lower and answers.target_id is None:
        candidates=[item for item in candidates if item[0]!='single' or
            (utc_time(item[1].start_at)<upper and (utc_time(item[1].end_at)>lower if item[1].end_at else utc_time(item[1].start_at)>=lower))]
    return candidates


def interpret_schedule(db,request,*,_semantic=None):
    state=_initial(request);answers=state.answers
    if db.scalar(select(User.id).where(User.id==state.user_id,User.deleted_at.is_(None))) is None:
        raise ValueError('Schedule owner unavailable')
    temporal_text=title_time_text(state.text)
    temporal=parse_temporal(temporal_text,state.reference_at,state.timezone_name,answers)
    intent=intent_of(temporal_text)
    if _semantic is not None:
        from agent.schedule_semantics import grounded_inputs
        slots=grounded_inputs(state.text,_semantic)
        if slots['kind'] not in {'CREATE','READ','UPDATE','CANCEL'}:raise ValueError('Unsupported semantic resolution')
        intent=slots['kind']
    questions=list(temporal.questions)
    response={'status':'NEEDS_CLARIFICATION','intent':intent,'questions':questions,'candidate':None,
              'time':{'date':temporal.day,'period_from':temporal.period_from,'period_to':temporal.period_to,
                      'start_at':temporal.start_at,'end_at':temporal.end_at,'timezone_name':state.timezone_name,
                      'repeat_until':temporal.until_date,
                      'recurrence':temporal.recurrence.model_dump(mode='json') if temporal.recurrence else None},
              'options':[],'state':state.model_dump(mode='json')}
    def finish():
        response['questions']=list(dict.fromkeys(questions))[:3]
        response['state']=state.model_dump(mode='json')
        return response
    if intent=='MENTION':response['status']='MENTION';return finish()
    if intent=='READ':
        response['status']='READ_ONLY' if not questions else 'NEEDS_CLARIFICATION'
        return finish()
    chosen=None;occurrence=None
    if intent in {'UPDATE','CANCEL'}:
        targets=_targets(db,state.user_id,state.text,answers,temporal)
        response['options']=[{'kind':kind,'id':row.id,'title':title,'revision':row.revision} for kind,row,title,_ in targets[:10]]
        if not targets:questions.append('해당 일정을 찾을 수 없어요. 내 일정의 대상을 다시 선택해 주세요.');return finish()
        if len(targets)!=1:questions.append('어떤 일정인지 선택해 주세요.');return finish()
        kind,row,title,history=chosen=targets[0]
        if answers.target_revision is not None and answers.target_revision!=row.revision:
            questions.append('일정이 변경됐어요. 최신 내용을 확인하고 다시 선택해 주세요.');return finish()
        answers.target_kind,answers.target_id,answers.target_revision=kind,row.id,row.revision
        if kind=='series':
            if temporal.scope is None:questions.append('이번 회차만, 선택한 회차 이후, 시리즈 전체 중 어느 범위인가요?');return finish()
            answers.scope=temporal.scope
            if temporal.scope!='ENTIRE_SERIES':
                segments,exceptions=history
                if answers.occurrence_index is not None:
                    index=answers.occurrence_index
                    if answers.occurrence_id!=occurrence_id(row.id,index):
                        questions.append('원래 회차 ID를 다시 선택해 주세요.');return finish()
                    exception=next((e for e in exceptions if e.occurrence_index==index),None)
                    occurrence=_entry(row,index,base_occurrence(segments,index,Budget()),exception,segments)
                    if occurrence['cancelled']:questions.append('이미 취소된 회차예요. 다른 회차를 선택해 주세요.');return finish()
                else:
                    lower,upper=_period(temporal)
                    if not lower:questions.append('변경을 시작할 원래 회차를 선택해 주세요.');return finish()
                    options=list_occurrences(db,state.user_id,lower,upper,series_id=row.id)
                    response['options']=[{'kind':'occurrence',**o} for o in options[:10]]
                    if len(options)!=1:questions.append('해당 기간의 어느 회차인지 선택해 주세요.');return finish()
                    occurrence=options[0]
                    answers.occurrence_index,answers.occurrence_id=occurrence['occurrence_index'],occurrence['occurrence_id']
                if answers.exception_revision is not None and answers.exception_revision!=occurrence['exception_revision']:
                    questions.append('회차가 변경됐어요. 최신 예외 Revision을 확인해 주세요.');return finish()
                answers.exception_revision=occurrence['exception_revision']
        else:answers.scope='THIS_OCCURRENCE'
    if intent in {'CREATE','UPDATE'}:
        if temporal.start_at is None and temporal.hour is not None:
            selected_day=temporal.day or (occurrence['start_at'].astimezone(ZoneInfo(state.timezone_name)).date() if occurrence else None)
            if selected_day:
                try:temporal.start_at=local_datetime(selected_day,temporal.hour,temporal.minute,state.timezone_name)
                except ValueError:questions.append('존재하지 않거나 두 번 발생하는 현지 시각이에요. UTC offset을 포함해 지정해 주세요.')
        if temporal.start_at is None:
            if temporal.day is None and occurrence is None:questions.append('어느 날짜의 일정인가요?')
            if temporal.hour is None and not any('오전' in q for q in questions):questions.append('시작 시각을 알려주세요.')
        if intent=='CREATE':
            title=answers.title or title_from(state.text,temporal)
            if not title:questions.append('일정 제목을 알려주세요.')
        else:title=answers.title or chosen[2]
        if questions:return finish()
    if questions:return finish()
    uid=state.user_id
    if intent=='CREATE':
        start=temporal.start_at;end=temporal.end_at
        if state.reference_at and start<=state.reference_at:
            implicit_recurrence=temporal.recurrence and not re.search(r'오늘|내일|모레|이번|다음|\d+월\s*\d+일|\d+년',state.text)
            if implicit_recurrence:
                from types import SimpleNamespace
                rule=temporal.recurrence.model_copy(update={'count':None,'interval':1})
                spec=SeriesSpec(title=title,start_at=start,end_at=end,timezone_name=state.timezone_name,recurrence=rule)
                next_start=next((value['start_at'] for _,value in generated(SimpleNamespace(first_index=1,spec=spec.model_dump(mode='json')),Budget()) if value['start_at']>state.reference_at),None)
                if next_start:
                    duration=utc_time(end)-utc_time(start) if end else None
                    start=next_start.astimezone(ZoneInfo(state.timezone_name));end=next_start+duration if duration else None
            if start<=state.reference_at:questions.append('지정한 시각이 기준 시각보다 이전이에요. 날짜를 다시 확인해 주세요.');return finish()
        payload={'title':title,'start_at':start,'end_at':end,'location':None}
        tool='create_schedule'
        if temporal.recurrence:
            rule=temporal.recurrence
            if rule.frequency=='weekly' and rule.weekdays is None:
                rule=rule.model_copy(update={'weekdays':[start.astimezone(ZoneInfo(state.timezone_name)).weekday()]})
            if answers.conflict_check_until is None:questions.append('반복 일정의 충돌을 확인할 종료 날짜·시각을 정해 주세요.');return finish()
            payload|={'timezone_name':state.timezone_name,'recurrence':rule.model_dump(mode='json'),
                      'conflict_check_until':answers.conflict_check_until}
            tool='create_schedule_series'
    else:
        kind,row,title,history=chosen
        if kind=='single':
            payload={'schedule_id':row.id,'expected_revision':row.revision};tool='delete_schedule'
            if intent=='UPDATE':
                duration=utc_time(row.end_at)-utc_time(row.start_at) if row.end_at else None
                payload|={'title':answers.title or row.title,'start_at':temporal.start_at,
                          'end_at':temporal.end_at or (temporal.start_at+duration if duration else None),'location':row.location}
                tool='update_schedule'
        else:
            payload={'series_id':row.id,'expected_revision':row.revision,'scope':answers.scope,
                'occurrence_index':answers.occurrence_index if answers.scope!='ENTIRE_SERIES' else None,
                'occurrence_id':answers.occurrence_id if answers.scope!='ENTIRE_SERIES' else None,
                'expected_exception_revision':answers.exception_revision if answers.scope=='THIS_OCCURRENCE' else None}
            tool='cancel_schedule_series'
            if intent=='UPDATE':
                segments,exceptions=history
                index=answers.occurrence_index or 1
                from agent.schedule_recurrence import segment_for
                current_spec=SeriesSpec.model_validate(segment_for(segments,index).spec)
                current=occurrence or base_occurrence(segments,index,Budget())
                duration=utc_time(current['end_at'])-utc_time(current['start_at']) if current['end_at'] else None
                replacement={'title':answers.title or current['title'],'start_at':temporal.start_at,
                    'end_at':temporal.end_at or (temporal.start_at+duration if duration else None),'location':current['location']}
                if answers.scope!='THIS_OCCURRENCE':
                    rule=answers.recurrence or current_spec.recurrence
                    if answers.scope=='THIS_AND_FOLLOWING' and not answers.recurrence and rule.count is not None:
                        rule=rule.model_copy(update={'count':rule.count-(index-segment_for(segments,index).first_index)})
                    replacement|={'timezone_name':state.timezone_name,'recurrence':rule.model_dump(mode='json')}
                if answers.conflict_check_until is None:questions.append('변경 후 충돌을 확인할 종료 날짜·시각을 정해 주세요.');return finish()
                payload|={'replacement':replacement,'conflict_check_until':answers.conflict_check_until}
                tool='update_schedule_series'
    from agent.schedule_contract import SCHEDULE_ARGUMENTS
    try:validated=SCHEDULE_ARGUMENTS[tool].model_validate(payload)
    except ValueError:
        questions.append('날짜·종료 시각·시간대·반복 범위를 다시 확인해 주세요.');return finish()
    candidate=ScheduleCandidate(user_id=uid,request_id=state.request_id,tool_name=tool,arguments=validated.model_dump(mode='json'),
        timezone_name=state.timezone_name,reference_at=state.reference_at,input_sha256=hashlib.sha256(state.text.encode()).hexdigest(),
        review_from=state.review_from,review_to=state.review_to,conversation_id=state.conversation_id,message_id=state.message_id)
    if 'series' in tool and (candidate.review_from is None or candidate.review_to is None):
        if tool!='cancel_schedule_series':
            candidate.review_from=(validated.start_at if tool=='create_schedule_series' else validated.replacement.start_at)
            candidate.review_to=validated.conflict_check_until
        else:questions.append('영향을 미리 볼 시작·종료 날짜를 정해 주세요.');return finish()
    from agent.schedule_preview_service import preview_schedule
    preview=preview_schedule(db,candidate)
    response.update(status='PREVIEW_READY' if preview['can_prepare'] else 'BLOCKED',candidate=candidate.model_dump(mode='json'),preview=preview)
    return finish()
