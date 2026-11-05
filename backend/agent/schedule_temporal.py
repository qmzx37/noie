"""Conservative Korean Schedule lexing with real calendar/timezone arithmetic."""
import calendar
from dataclasses import dataclass,field
from datetime import date,datetime,time,timedelta,timezone
import re
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from dateutil.relativedelta import relativedelta
from agent.schedule_recurrence_schemas import RecurrenceRule

DAYS={'월':0,'화':1,'수':2,'목':3,'금':4,'토':5,'일':6}
CLOCK=re.compile(r'(?:(오전|오후|새벽|아침|저녁|밤|낮)\s*)?(\d{1,2})시(?!간)(?:\s*(?:(\d{1,2})분|반))?')
DURATION=re.compile(r'(\d+)\s*시간(?:\s*(\d+)\s*분)?(?:\s*(?:동안|짜리))?|(\d+)\s*분\s*(?:동안|짜리)')
ABSOLUTE=re.compile(r'(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일')
WEEKDAY_TOKEN=r'(?:[월화수목금토일]요일|[월화수목금토일](?=[·,/\s\d]|$))'
REPEATING=re.compile(r'(매주|\d+\s*주마다)\s*('+WEEKDAY_TOKEN+r'(?:\s*[·,/]\s*'+WEEKDAY_TOKEN+r')*)?')


@dataclass
class TemporalResult:
    timezone_name:str
    day:date|None=None
    period_from:date|None=None
    period_to:date|None=None
    start_at:datetime|None=None
    end_at:datetime|None=None
    hour:int|None=None
    minute:int=0
    recurrence:RecurrenceRule|None=None
    until_date:date|None=None
    scope:str|None=None
    questions:list=field(default_factory=list)
    spans:list=field(default_factory=list)


def intent_of(text):
    if re.search(r'(?:취소|변경|삭제).{0,5}(?:하지\s*마|안\s*해|않)',text):return 'MENTION'
    if re.search(r'취소|삭제|없애',text):return 'CANCEL'
    if re.search(r'변경|옮겨|미뤄|바꿔',text):return 'UPDATE'
    if re.search(r'조회|보여|목록|언제|일정.*(?:뭐|있어\?|알려)',text):return 'READ'
    if re.search(r'약속이?\s*있|갈\s*거|가야\s*해|다녀왔|했어',text):return 'MENTION'
    if re.search(r'예약|추가|등록|잡아|만들',text):return 'CREATE'
    if re.search(r'매일|매주|매월|\d+\s*주마다|반복',text):return 'CREATE'
    return 'MENTION'


def requested_zone(text,configured):
    matches=re.findall(r'\b(?:Africa|America|Antarctica|Asia|Atlantic|Australia|Europe|Indian|Pacific)/[A-Za-z_]+(?:/[A-Za-z_]+)?\b|\bUTC\b',text)
    if len(set(matches))>1 or (matches and configured and matches[0]!=configured):raise ValueError('Conflicting timezones')
    name=matches[0] if matches else configured or 'Asia/Seoul'
    try:ZoneInfo(name)
    except (ZoneInfoNotFoundError,ValueError):raise ValueError('Unknown timezone') from None
    return name


def local_datetime(day,hour,minute,zone_name):
    zone=ZoneInfo(zone_name)
    wall=datetime.combine(day,time(hour,minute))
    first=wall.replace(tzinfo=zone,fold=0)
    if first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)!=wall:
        raise ValueError('Nonexistent local time')
    if first.utcoffset()!=wall.replace(tzinfo=zone,fold=1).utcoffset():
        raise ValueError('Ambiguous local time requires an explicit offset')
    return first


def _hour(match,answer=None,inherited=None):
    marker=match.group(1)
    hour=int(match.group(2));minute=int(match.group(3) or (30 if match.group(0).endswith('반') else 0))
    if minute>59 or hour>23:raise ValueError('Invalid clock')
    if marker and marker not in {'오전','오후'}:
        if answer is None:return None,minute,None
        marker='오후' if answer=='PM' else '오전'
    if marker:
        if not 1<=hour<=12:raise ValueError('Invalid meridiem clock')
        return hour%12+(12 if marker in {'오후','저녁','밤','낮'} else 0),minute,marker
    if hour==0 or hour>12:return hour,minute,None
    choice=answer or inherited
    if choice is None:return None,minute,None
    return hour%12+(12 if choice in {'PM','오후','저녁','밤','낮'} else 0),minute,choice


def parse_temporal(text,reference_at,zone_name,answers):
    result=TemporalResult(zone_name)
    today=reference_at.astimezone(ZoneInfo(zone_name)).date() if reference_at else None
    if re.search(r'시리즈\s*전체|전부|전체',text) and not re.search(r'이후\s*전부',text):result.scope='ENTIRE_SERIES'
    elif re.search(r'다음\s*주부터|이후\s*전부|앞으로\s*계속',text):result.scope='THIS_AND_FOLLOWING'
    elif re.search(r'이번만|만\s*(?:취소|변경|삭제)',text):result.scope='THIS_OCCURRENCE'
    if answers.scope:result.scope=answers.scope
    absolute=list(ABSOLUTE.finditer(text))
    relative=list(re.finditer(r'모레|내일|오늘',text))
    if re.search(r'다다음|글피|사흘\s*뒤|내년|작년|지난\s*(?:주|달)',text) and answers.date is None and answers.start_at is None:
        result.questions.append('지원 범위 밖의 상대 표현이에요. 정확한 날짜를 지정해 주세요.')
    try:
        if len(absolute)+len(relative)>1 and answers.date is None and answers.start_at is None:
            result.questions.append('변경 전 날짜와 새 날짜를 각각 확인해 주세요.')
        elif absolute:
            match=absolute[0];year=int(match.group(1)) if match.group(1) else today.year if today else None
            if year is None:result.questions.append('몇 년 일정인지 알려주세요.')
            else:result.day=date(year,int(match.group(2)),int(match.group(3)))
            result.spans.append(match.span())
        elif relative:
            match=relative[0]
            if today is None:result.questions.append('상대 날짜를 계산할 기준 날짜와 시간대를 알려주세요.')
            else:result.day=today+timedelta(days={'오늘':0,'내일':1,'모레':2}[match.group()])
            result.spans.append(match.span())
        else:
            week=re.search(r'(이번|다음)\s*주(?:부터)?(?:\s*([월화수목금토일])요일)?',text)
            month=re.search(r'다음\s*달\s*첫째\s*주',text)
            if week or month:
                if today is None:result.questions.append('상대 날짜를 계산할 기준 날짜와 시간대를 알려주세요.')
                elif week:
                    lower=today-timedelta(days=today.weekday())+timedelta(days=7 if week.group(1)=='다음' else 0)
                    if week.group(2):result.day=lower+timedelta(days=DAYS[week.group(2)])
                    else:result.period_from,result.period_to=lower,lower+timedelta(days=7)
                else:
                    lower=today.replace(day=1)+relativedelta(months=1)
                    result.period_from,result.period_to=lower,lower+timedelta(days=7-lower.weekday())
                    if answers.date is None and answers.start_at is None:
                        result.questions.append('다음 달 첫째 주의 정확한 날짜를 선택해 주세요. 첫 주의 기준이 다를 수 있어요.')
                result.spans.append((week or month).span())
            elif not REPEATING.search(text):
                weekday=re.search(r'([월화수목금토일])요일',text)
                if weekday:
                    if today is None:result.questions.append('요일을 계산할 기준 날짜를 알려주세요.')
                    else:result.day=today+timedelta(days=(DAYS[weekday.group(1)]-today.weekday())%7)
                    result.spans.append(weekday.span())
        if answers.date:result.day=answers.date;result.questions=[q for q in result.questions if '날짜' not in q and '몇 년' not in q]
        if answers.start_at:result.day=answers.start_at.astimezone(ZoneInfo(zone_name)).date()
        repeating=REPEATING.search(text)
        monthly=re.search(r'매월\s*(\d{1,2})일',text)
        frequency='weekly' if repeating else 'monthly' if monthly else 'daily' if '매일' in text else None
        until=None
        ending=re.search(r'(?:(\d{4})년\s*)?(\d{1,2})월\s*말까지',text)
        if ending:
            year=int(ending.group(1)) if ending.group(1) else today.year if today else None
            if year is None:result.questions.append('반복 종료일의 연도를 알려주세요.')
            else:
                month=int(ending.group(2));until=date(year,month,calendar.monthrange(year,month)[1])
                result.until_date=until
            result.spans.append(ending.span())
        if (ending or '반복' in text) and not (frequency or answers.recurrence):
            result.questions.append('매일·매주·매월 중 어떤 주기로 반복할까요?')
        if frequency or answers.recurrence:
            interval=int(re.search(r'\d+',repeating.group(1)).group()) if repeating and repeating.group(1)!='매주' else 1
            weekdays=[DAYS[c] for c in re.findall(r'([월화수목금토일])(?:요일)?',repeating.group(2) or '')] if repeating else None
            weekdays=sorted(set(weekdays or [])) or None
            count=re.search(r'(\d+)회(?!차)',text)
            if answers.recurrence:
                confirmed=answers.recurrence.model_dump()
                if until and confirmed['until'] is None:confirmed['until']=until
                result.recurrence=RecurrenceRule.model_validate(confirmed)
            else:result.recurrence=RecurrenceRule(frequency=frequency,interval=interval,
                weekdays=weekdays,count=int(count.group(1)) if count else None,until=until)
            if result.day is None and today:
                if frequency=='monthly':
                    day=int(monthly.group(1));anchor=today.replace(day=1)
                    for _ in range(24):
                        if day<=calendar.monthrange(anchor.year,anchor.month)[1]:
                            candidate=anchor.replace(day=day)
                            if candidate>=today:result.day=candidate;break
                        anchor+=relativedelta(months=1)
                elif weekdays:result.day=today+timedelta(days=min((w-today.weekday())%7 for w in weekdays))
                elif frequency=='daily':result.day=today
            if repeating:result.spans.append(repeating.span())
            if monthly:result.spans.append(monthly.span())
        clocks=list(CLOCK.finditer(text))
        duration_match=DURATION.search(text)
        duration=answers.duration_minutes
        if duration_match:
            if duration is None:duration=int(duration_match.group(1) or 0)*60+int(duration_match.group(2) or duration_match.group(3) or 0)
            if not 1<=duration<=10080:raise ValueError('Duration exceeds the supported range')
            result.spans.append(duration_match.span())
        if len(clocks)>2:result.questions.append('시작과 종료 시각을 하나씩 지정해 주세요.')
        elif clocks:
            hour,minute,marker=_hour(clocks[0],answers.meridiem)
            result.hour,result.minute=hour,minute
            if hour is None and answers.start_at is None:result.questions.append('오전인지 오후인지 알려주세요.')
            if result.day and hour is not None and answers.start_at is None:
                result.start_at=local_datetime(result.day,hour,minute,zone_name)
            if len(clocks)==2:
                end_hour,end_minute,_=_hour(clocks[1],answers.meridiem,marker)
                if end_hour is None:result.questions.append('종료 시각의 오전·오후를 알려주세요.')
                elif result.day:
                    result.end_at=local_datetime(result.day,end_hour,end_minute,zone_name)
                    if result.start_at and result.end_at<=result.start_at:result.questions.append('종료 날짜와 오전·오후를 확인해 주세요.')
            result.spans.extend(m.span() for m in clocks)
            if len(clocks)==1 and re.match(r'\s*까지',text[clocks[0].end():]):
                result.end_at=local_datetime(result.day,hour,minute,zone_name) if result.day and hour is not None else None
                result.start_at=None;result.hour=None
                if answers.start_at is None:result.questions.append('종료 시각만 있어요. 시작 날짜·시각을 알려주세요.')
            elif len(clocks)==1 and re.match(r'\s*부터',text[clocks[0].end():]) and duration is None and answers.end_at is None:
                result.questions.append('언제 끝나는 일정인가요? 종료 시각이나 기간을 알려주세요.')
        if answers.start_at:
            result.start_at=answers.start_at;result.day=answers.start_at.astimezone(ZoneInfo(zone_name)).date()
            result.hour=answers.start_at.astimezone(ZoneInfo(zone_name)).hour
            result.questions=[q for q in result.questions if '오전' not in q]
        if answers.end_at:result.end_at=answers.end_at
        if duration and result.start_at:
            computed=result.start_at.astimezone(timezone.utc)+timedelta(minutes=duration)
            if result.end_at and result.end_at!=computed:result.questions.append('종료 시각과 기간이 달라요. 어느 쪽이 맞는지 확인해 주세요.')
            else:result.end_at=computed
    except (ValueError,OverflowError):
        result.questions.append('날짜·시각·시간대 또는 반복 조건을 정확히 확인해 주세요.')
        result.start_at=None
    return result


EXPLICIT_TITLE=re.compile(r'제목(?:은|을|:)?\s*["“\'‘]([^"”\'’]+)["”\'’]|["“\'‘]([^"”\'’]+)["”\'’]\s*(?:이라는\s*)?제목으로')


def title_time_text(text):
    """명시적 제목 안의 시간·명령 단어는 일정 지시로 해석하지 않습니다."""
    return EXPLICIT_TITLE.sub(lambda match:' '*len(match.group()),text)


def title_from(text,temporal):
    explicit=list(EXPLICIT_TITLE.finditer(text))
    if explicit:
        if len(explicit)!=1:return ''
        value=(explicit[0].group(1) or explicit[0].group(2)).strip()
        return value if 0<len(value)<=120 else ''
    if re.search(r'["“”\'‘’]|그리고|하고\s|한\s*뒤|다음에|말고|아니라',text):return ''
    clocks=list(CLOCK.finditer(text))
    if len(clocks)>1 and not (re.match(r'\s*부터',text[clocks[0].end():])
            and re.match(r'\s*까지',text[clocks[1].end():])):return ''
    for clock in clocks:
        tail=text[clock.end():]
        if re.match(r'[가-힣A-Za-z]',tail) and not re.match(r'(?:에는|에|부터|까지)(?=\s|$)',tail):return ''
    chars=list(text)
    for start,end in temporal.spans:
        particle=re.match(r'(?:에는|에|부터|까지)(?=\s|$)',text[end:])
        if particle:end+=particle.end()
        chars[start:end]=' '*(end-start)
    value=''.join(chars)
    value=re.sub(r'^\s*앞으로\s*','',value)
    value=re.sub(r'\b(?:Asia|America|Europe|Australia)/[A-Za-z_/]+\b|\bUTC\b',' ',value)
    value=value.strip(' .,?!')
    value=re.sub(r'\s+(?:일정(?:으로)?\s*)?(?:추가|등록)(?:해\s*(?:줘|주세요)|해주세요|해)?$','',value)
    value=re.sub(r'\s+(?:일정\s*)?(?:만들어|잡아)\s*(?:줘|주세요)?$','',value)
    value=re.sub(r'예약해\s*(?:줘|주세요)$','예약',value)
    value=re.sub(r'^(?:매일\s*)','',value)
    value=re.sub(r'^\s*(?:에|에는|부터)\s*','',value)
    value=re.sub(r'\s*일정으로\s*[.?!]*$','',value)
    value=re.sub(r'\s+',' ',value).strip(' .,?!')
    if re.search(r'해\s*(?:줘|주세요)|부탁(?:해|드)|만들|등록해|\d+\s*회\b',value):return ''
    return value if len(value)<=120 else ''
