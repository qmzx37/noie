"""Ground model slots in current text; reuse the existing resolver and approval."""
import hashlib
import os
import re
from agent.schedule_semantic_schemas import ScheduleSemanticEnvelope
from agent.schedule_temporal import title_time_text,EXPLICIT_TITLE,parse_temporal,requested_zone

DIRECTIVES={
    'CREATE':r'(?:캘린더|일정)에\s*(?:남겨|기록해)\s*(?:줘|주세요)',
    'READ':r'(?:일정|캘린더)(?:을|를)\s*펼쳐\s*(?:줘|주세요)',
    'UPDATE':r'(?:시간을\s*)?조정해\s*(?:줘|주세요)',
    'CANCEL':r'(?:일정에서\s*)?빼\s*(?:줘|주세요)',
}
QUESTIONS={'target':'어떤 일정 또는 원래 회차인지 선택해 주세요.',
    'date':'정확한 날짜를 알려주세요.','clock':'정확한 시작 시각을 알려주세요.',
    'meridiem':'오전인지 오후인지 알려주세요.','scope':'이번 회차만·이후·시리즈 전체 중 범위를 선택해 주세요.',
    'title':'저장할 일정 제목을 확인해 주세요.','condition':'조건을 구체적인 날짜·시간·범위로 확인해 주세요.',
    'unsupported':'요청을 하나의 명확한 일정 작업으로 확인해 주세요.'}


def enabled():return os.getenv('NOIE_SCHEDULE_SEMANTIC_ENABLED','false').lower()=='true'


def eligible(text):
    masked=title_time_text(text)
    if (not re.search(r'일정|캘린더|수업|약속|예약',masked)
            or re.search(r'하지\s*마|않|말고|아니라|거절|실행하지',masked)):return False
    return any(re.search(pattern+r'\s*[.!?]*$',masked) for pattern in DIRECTIVES.values())


def grounded_inputs(text,envelope):
    envelope=ScheduleSemanticEnvelope.model_validate(envelope)
    p=envelope.proposal
    if p.kind in {'MENTION','CLARIFY'}:return {'kind':p.kind}
    spans=[]
    def check(span):
        if span.end<=span.start or text[span.start:span.end]!=span.text:raise ValueError('schedule_source_span_invalid')
        spans.append(span)
    from agent.schedule_preview_schemas import ClarificationAnswers
    lexed=parse_temporal(title_time_text(text),None,'Asia/Seoul',ClarificationAnswers())
    verified_zone=requested_zone(text,None)
    zone_spans=[m.span() for m in re.finditer(re.escape(verified_zone),text)]
    def time_span(span):
        check(span)
        chars=list(span.text)
        for lower,upper in lexed.spans+zone_spans:
            left=max(span.start,lower);right=min(span.end,upper)
            if right>left:chars[left-span.start:right-span.start]=' '*(right-left)
        remainder=''.join(chars)
        remainder=re.sub(r'(?:에는|에|부터|까지|로|으로)|[\s.,·/]','',remainder)
        if remainder:raise ValueError('schedule_time_span_not_temporal')
    for span in p.times:time_span(span)
    check(p.directive)
    if not re.fullmatch(DIRECTIVES[p.kind],p.directive.text):raise ValueError('schedule_directive_unsupported')
    if not re.fullmatch(r'\s*[.!?]*',text[p.directive.end:]):raise ValueError('schedule_directive_not_final')
    if re.search(r'하지\s*마|않|말고|아니라|거절|실행하지',title_time_text(text)):
        raise ValueError('schedule_directive_negated')
    for span in p.conditions:check(span)
    # 해결되지 않은 조건을 버린 채 실행 후보를 만들지 않습니다.
    if p.conditions:raise ValueError('schedule_condition_requires_clarification')
    if hasattr(p,'target'):check(p.target)
    if hasattr(p,'title'):check(p.title)
    if getattr(p,'recurrence',None) is not None:
        time_span(p.recurrence)
        if not re.search(r'매일|매주|매월|주마다',p.recurrence.text):raise ValueError('schedule_recurrence_span_invalid')
    scope=getattr(p,'scope',None)
    if scope is not None:
        check(scope.source)
        accepted={'THIS_OCCURRENCE':r'이번만|하나만|이번\s*회차만|회차만|월요일만|수업만',
            'THIS_AND_FOLLOWING':r'다음\s*주부터|이후\s*전부|앞으로\s*계속|선택한\s*회차부터|이후',
            'ENTIRE_SERIES':r'전부|시리즈\s*전체|전체'}
        if not re.fullmatch(accepted[scope.value],scope.source.text):raise ValueError('schedule_scope_ungrounded')
        if lexed.scope is not None and lexed.scope!=scope.value:raise ValueError('schedule_scope_conflict')
    explicit_spans=[]
    if p.kind=='CREATE':
        explicit=list(EXPLICIT_TITLE.finditer(text))
        if explicit and (len(explicit)!=1 or (explicit[0].group(1) or explicit[0].group(2)).strip()!=p.title.text):
            raise ValueError('schedule_explicit_title_changed')
        if explicit:
            group=1 if explicit[0].group(1) is not None else 2
            if (p.title.start,p.title.end)!=explicit[0].span(group):raise ValueError('schedule_title_reference_changed')
            explicit_spans=[explicit[0].span()]
        from agent.schedule_temporal import title_from,TemporalResult
        if not explicit and title_from(p.title.text,TemporalResult('Asia/Seoul'))!=p.title.text:
            raise ValueError('schedule_title_requires_clarification')
        if any(p.title.start<upper and p.title.end>lower for lower,upper in lexed.spans+[(p.directive.start,p.directive.end)]):
            raise ValueError('schedule_title_overlaps_instruction')
    # Every meaningful token must be represented; omitted conditions/modifiers fail closed.
    chars=list(text)
    for span in spans:chars[span.start:span.end]=' '*(span.end-span.start)
    for lower,upper in explicit_spans:chars[lower:upper]=' '*(upper-lower)
    for lower,upper in zone_spans:chars[lower:upper]=' '*(upper-lower)
    residual=''.join(chars)
    residual=re.sub(r'(^|\s)(?:에|에는|을|를|로|으로|부터|까지|이번|주|하나만|만)(?=\s|$)',' ',residual)
    residual=re.sub(r'[\s.,!?"“”\'‘’]+','',residual)
    if residual:raise ValueError('schedule_unrepresented_source_tokens')
    return {'kind':p.kind,'title':p.title.text if hasattr(p,'title') else None,
        'target':p.target.text if hasattr(p,'target') else None,'scope':scope.value if scope else None}


def resolve_semantic(db,request,envelope):
    """No model identity, revision or timestamp is accepted as an authoritative value."""
    from agent.schedule_interpretation import interpret_schedule
    from agent.schedule_preview_schemas import ClarificationAnswers
    from agent.schedule_temporal import parse_temporal,requested_zone
    from agent.schedule_interpretation import _targets
    slots=grounded_inputs(request.text,envelope)
    p=envelope.proposal
    if p.kind=='CLARIFY':
        result=interpret_schedule(db,request)
        answers=ClarificationAnswers.model_validate((request.state.answers.model_dump() if request.state else {})|
            request.answers.model_dump(exclude_none=True))
        supplied={'clock':answers.start_at is not None,'date':answers.date is not None or answers.start_at is not None,
            'meridiem':answers.meridiem is not None or answers.start_at is not None,'target':answers.target_id is not None,
            'scope':answers.scope is not None,'title':answers.title is not None,'condition':False,'unsupported':False}
        # CLARIFY를 임의의 실행 지시로 바꾸지 않고 명시적 후속 답변만 기존 Preview로 보냅니다.
        if (request.state is not None and p.operation in {'CREATE','READ','UPDATE','CANCEL'}
            and all(supplied[key] for key in p.missing) and result['intent']==p.operation
            and result['status'] in {'PREVIEW_READY','READ_ONLY'}):return result
        if (request.state is not None and p.operation=='CREATE' and answers.title
            and all(supplied[key] for key in p.missing)):
            # 의미 전용 CREATE도 제목을 명시적으로 답한 경우에만 원문 span 계약으로 재검증합니다.
            directive=re.search('('+DIRECTIVES['CREATE']+r')\s*[.!?]*$',request.text)
            titles=list(re.finditer(re.escape(answers.title),request.text))
            temporal=parse_temporal(title_time_text(request.text),request.reference_at,
                requested_zone(request.text,request.timezone_name),answers)
            if directive and len(titles)==1 and temporal.recurrence is None:
                def span(bounds):
                    lower,upper=bounds
                    return {'start':lower,'end':upper,'text':request.text[lower:upper]}
                try:
                    derived=ScheduleSemanticEnvelope.model_validate({'profile':'schedule-semantic-v1','source':'current',
                        'proposal':{'kind':'CREATE','title':span(titles[0].span()),
                            'times':[span(bounds) for bounds in temporal.spans],'recurrence':None,
                            'directive':span(directive.span(1)),'conditions':[]}})
                    grounded_inputs(request.text,derived)
                    return resolve_semantic(db,request,derived)
                except ValueError:
                    pass
        result.pop('preview',None)
        result.update(status='NEEDS_CLARIFICATION',intent=p.operation or 'UNKNOWN',candidate=None,questions=[QUESTIONS[k] for k in p.missing][:3])
        return result
    if p.kind=='MENTION':
        result=interpret_schedule(db,request);result.pop('preview',None)
        result.update(status='MENTION',intent='MENTION',candidate=None,questions=[])
        return result
    answers=ClarificationAnswers.model_validate((request.state.answers.model_dump() if request.state else {})|
        request.answers.model_dump(exclude_none=True))
    if answers.scope and slots['scope'] and answers.scope!=slots['scope']:raise ValueError('schedule_scope_answer_conflict')
    if slots['scope']:answers.scope=slots['scope']
    if p.kind=='CREATE' and answers.title is None:answers.title=slots['title']
    if slots['target'] and answers.target_id is None:
        zone=requested_zone(request.text,request.timezone_name)
        temporal=parse_temporal(title_time_text(request.text),request.reference_at,zone,answers)
        candidates=_targets(db,request.user_id,request.text,answers,temporal)
        exact=[entry for entry in candidates if entry[2]==slots['target']]
        if len(exact)==1:answers.target_kind,answers.target_id,answers.target_revision=exact[0][0],exact[0][1].id,exact[0][1].revision
        else:
            result=interpret_schedule(db,request)
            result.pop('preview',None)
            result.update(status='NEEDS_CLARIFICATION',intent=p.kind,candidate=None,questions=[QUESTIONS['target']])
            return result
    verified=request.model_copy(update={'answers':answers})
    return interpret_schedule(db,verified,_semantic=envelope)


def semantic_route(request,context,factory,payload):
    """Close source/lease reads before SDK; reacquire and revalidate after it returns."""
    from agent.schedule_chat_service import _origin,_read,_clarification_answers
    from agent.schedule_chat_schemas import ScheduleChatInput
    from agent.schedule_preview_schemas import InterpretScheduleRequest
    from agent.schedule_preview_service import digest
    from agent.orchestrator import orchestrate_schedule_preview,ScheduleModelUnavailable
    from private_model_access import private_model_access_scope
    from models import ChatRequestRecord
    turn=request.schedule or ScheduleChatInput()
    if (turn.flow_id is None or turn.flow_id==context.request_id) and (not enabled() or not eligible(request.text)):
        if eligible(request.text) and payload['status']=='PREVIEW_READY':
            payload.update(status='NEEDS_CLARIFICATION',questions=[QUESTIONS['unsupported']])
            payload['interpretation']={**payload['interpretation'],'status':'NEEDS_CLARIFICATION','candidate':None}
            payload['interpretation'].pop('preview',None)
        return payload
    with factory() as db:
        message,flow_id,reference,zone=_origin(db,context,turn)
        text=message.content
        original=db.get(ChatRequestRecord,flow_id)
        previous=(original.response or {}).get('schedule',{}).get('semantic') if flow_id!=context.request_id else None
        zone=payload['origin_timezone_name']
        db.rollback()
    called=False
    if previous is None and (not enabled() or not eligible(text)):return payload
    try:
        if previous is not None:
            if (previous.get('status')!='VERIFIED' or previous.get('source_sha256')!=hashlib.sha256(text.encode()).hexdigest()
                    or digest(previous.get('envelope'))!=previous.get('envelope_sha256')):
                raise ValueError('schedule_previous_proposal_unavailable')
            envelope=ScheduleSemanticEnvelope.model_validate(previous['envelope'])
        else:
            called=True
            def access_check():
                with factory() as fresh_db:
                    source,checked_flow,checked_reference,_=_origin(fresh_db,context,turn)
                    if source.content!=text or checked_flow!=flow_id or checked_reference!=reference:
                        raise ValueError('schedule_source_changed_before_model')
                    fresh_db.rollback()
            with private_model_access_scope(access_check):
                envelope=orchestrate_schedule_preview(text,reference_time=reference,timezone_name=zone)
        grounded_inputs(text,envelope)
        with factory() as db:
            fresh,fresh_flow,fresh_reference,fresh_zone=_origin(db,context,turn)
            if fresh.content!=text or fresh_flow!=flow_id or fresh_reference!=reference:raise ValueError('schedule_source_changed')
            args=InterpretScheduleRequest(user_id=context.user_id,request_id=flow_id,text=text,reference_at=reference,
                timezone_name=zone,review_from=turn.review_from,review_to=turn.review_to,
                answers=_clarification_answers(db,context,turn,request.text),state=turn.state,
                conversation_id=context.conversation_id,message_id=fresh.id)
            interpretation=resolve_semantic(db,args,envelope)
            payload.update(status=interpretation['status'],intent=interpretation['intent'],interpretation=interpretation,
                questions=interpretation['questions'],semantic={'status':'VERIFIED','source_sha256':hashlib.sha256(text.encode()).hexdigest(),
                    'envelope':envelope.model_dump(mode='json'),'envelope_sha256':digest(envelope.model_dump(mode='json'))})
            if interpretation['status']=='READ_ONLY':payload['schedules'],payload['read_window']=_read(db,context,interpretation,reference,zone)
            db.rollback()
    except ScheduleModelUnavailable:
        payload.update(status='UNAVAILABLE',intent='UNKNOWN',questions=[],action=None,semantic={'status':'UNAVAILABLE'})
        if payload.get('interpretation'):
            payload['interpretation']={**payload['interpretation'],'candidate':None,
                'status':'UNAVAILABLE','intent':'UNKNOWN','questions':[]}
            payload['interpretation'].pop('preview',None)
            payload['interpretation'].pop('state',None)
    except ValueError:
        payload.update(status='NEEDS_CLARIFICATION',intent='UNKNOWN',questions=[QUESTIONS['unsupported']],semantic={'status':'UNAVAILABLE'})
        if payload.get('interpretation'):payload['interpretation']={**payload['interpretation'],'candidate':None,
            'status':'NEEDS_CLARIFICATION','intent':'UNKNOWN','questions':payload['questions']}
        if payload.get('interpretation'):payload['interpretation'].pop('preview',None)
    payload['capabilities'].update(decision_path='CURRENT_SOURCE_SEMANTIC_PREVIEW',model_called=called,
        semantic_contract='schedule-semantic-v1',reused_proposal=previous is not None)
    return payload
