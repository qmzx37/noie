"""원문 기반의 닫힌 Memory 계약입니다. 세계 사실이나 범용 의미를 인증하지 않습니다."""

import json
import re

from agent.semantic_grounding import _source_propositions, _proposition, _clauses, _direct_source_text

PERSONAL_PLACE_TARGETS = ('카페', '도서관', '독서실', '공원', '집')
_COMPLETION_TOPIC = re.compile(
    r'(운동|공부)(?:을|를|은|는|도)?\s*(?:완료|끝내|끝냈|마치|마쳤|안\s*했|못\s*했|하지|했|할|하려|하겠)')


def source_contract(source):
    """Message 작성자와 명제 주체를 구분하며 원문/ID를 로그나 모델에 복제하지 않습니다."""
    propositions = tuple(_source_propositions(source))
    quoted = bool(re.search(r'["“”‘’`]|(?:라고|다고)\s*(?:말|했|전했)', source))
    third_party = bool(re.search(r'친구|제3자|그녀|그는|엄마|아빠', source))
    hypothetical = bool(re.search(r'[?？]|만약|이라면|한다면', source))
    markers=list(re.finditer(r'예전에는|작년에는|과거에는|요즘은|지금은|현재는',source))
    segments=tuple(dict(scope='past' if m[0] in {'예전에는','작년에는','과거에는'} else 'current',
        start=m.start(),end=markers[i+1].start() if i+1<len(markers) else len(source)) for i,m in enumerate(markers))
    return dict(interpretation='INFERENCE', semantic_status='UNVERIFIED',
        source_kind=('USER_STATEMENT' if propositions else 'HYPOTHESIS' if hypothetical
                     else 'THIRD_PARTY_STATEMENT' if quoted or third_party else 'UNKNOWN'),
        speaker='SELF' if propositions else 'THIRD_PARTY' if third_party else 'UNKNOWN',
        applies_to='parsed_propositions_only',
        temporal_scope=propositions[0][1] if len(propositions)==1 else 'UNKNOWN',
        occurred_at=None, propositions=propositions,temporal_segments=segments)


def personal_place_question(question):
    """후보 우선순위/관련성 목적만 반환합니다. 출처 권한이나 의미 검증은 아닙니다."""
    if not isinstance(question,str):
        return False
    if re.search(r'친구|제3자|그녀|그는|["“”]|이라면|가정',question):
        return False
    return re.search(r'(?:내가|제가)\s*말(?:한|했던)\s*(?:공부\s*)?장소\s*선호|'
                     r'(?:내|나의|저의)\s*(?:공부\s*)?장소\s*(?:선호|취향)|'
                     r'(?:내|나의|저의|나한테|저한테)\s*(?:선호|취향).{0,20}(?:공부|장소|카페|도서관)',question) is not None


def self_place_preference(source, question):
    """명시적 자기 선호 참조와 원문 명제만 연결합니다. 선택 점수는 의미 검증이 아닙니다."""
    if not isinstance(source,str) or len(source)>500 or not personal_place_question(question):
        return False
    if re.search(r'어제|작년|예전|과거|당시|그때|오늘만|이번|동안|까지|지금만',source):
        return False
    contract=source_contract(source)
    claims=contract['propositions']
    return bool(contract['speaker']=='SELF' and contract['source_kind']=='USER_STATEMENT' and len(claims)==1
        and claims[0][0]=='preference' and claims[0][1] in {'current','enduring'}
        and re.search(r'(?:카페|도서관|독서실|공원|집)$',claims[0][2]))


def experience_source_supported(source, candidate):
    """지원 문형의 완료 경험을 원문과 비교합니다. 그 밖의 해석을 FACT로 승격하지 않습니다."""
    if not candidate.should_remember or candidate.kind!='experience':
        return True
    if _COMPLETION_TOPIC.search(candidate.content):
        completed = _reported_completion(candidate.content, candidate=True)
        reports = _reported_completion(source)
        return bool(completed) and all(any(activity == original and (when is None or when == reported)
            and (not finished or source_finished) for original, reported, source_finished in reports)
            for activity, when, finished in completed)
    claim=_proposition(candidate.content)
    if claim is None:
        claim=_proposition(candidate.content,source=True)
    if claim is None or claim[0]!='experience':
        return True  # 해석/미지원 문형은 여전히 INFERENCE이며 의미 검증 완료가 아닙니다.
    contract=source_contract(source)
    return bool(contract['source_kind']=='USER_STATEMENT' and contract['speaker']=='SELF'
        and claim in contract['propositions'])


def _reported_completion(text, *, candidate=False):
    """자기 수행/완료 절과 정정을 비교하며 수행을 완료나 실제 관찰로 강화하지 않습니다."""
    prefix = r'(?:(?:나는|내가|저는|제가|난)\s+)?(?:(오늘|방금|어제)(?:은|는)?\s+)?'
    activity = r'(운동|공부)(?:을|를|은|는|도)?\s*'
    reports = set()
    for clause in _clauses(_direct_source_text(text)):
        correction = bool(re.match(r'^(?:아니(?:요)?|정정할게|정정하면|잘못\s*말했어|착각했어)(?=[,，\s]|$)', clause))
        part = re.sub(r'^(?:(?:아니(?:요)?|사실|정정할게|정정하면)(?:[,，]\s*|\s+|$))+', '', clause).strip()
        positive = re.fullmatch(prefix + activity + r'(?:(완료했|끝냈|마쳤)|했)(?:어|어요|습니다|다)', part)
        if positive:
            reports.add((positive[2], positive[1], positive[3] is not None))
            continue
        negative = re.fullmatch(prefix + r'(?:' + activity + r')?'
            r'(?:(?:아직\s*)?(?:안\s*(?:했|끝냈|마쳤)|못\s*(?:했|끝냈|마쳤)|하지\s*않았|'
            r'완료하지\s*않았|(?:끝내|마치)지\s*(?:못했|않았)|완료\s*안\s*했)(?:어|어요|습니다|다)|'
            r'(?:안|못)\s*한\s*(?:것|거)\s*같(?:아|아요))', part)
        uncertain = bool(re.fullmatch(r'(?:기억이?\s*안\s*나|잘\s*모르겠어|확실하지\s*않아|가정이야|농담이야)', part))
        if negative or correction or uncertain:
            if candidate:
                return set()
            # 명시된 활동만 철회합니다. 대상 없는 정정은 임의로 한 활동을 고르지 않습니다.
            target = negative[2] if negative else None
            if target is None and correction:
                named = set(re.findall(r'(운동|공부)(?=을|를|은|는|도|\s|$)', part))
                target = next(iter(named)) if len(named) == 1 else None
            reports = {report for report in reports if target is not None and report[0] != target}
        elif candidate and _COMPLETION_TOPIC.search(part):
            # 질문/계획/인용/제3자 후보가 기존 미지원 문형 fallback으로 통과하지 않습니다.
            return set()
    return reports


def trace_memory_path(stage, **counts):
    """고정 단계와 개수만 서버에 남깁니다. 원문·UUID·모델 reason은 받지 않습니다."""
    if stage not in {'candidates','selection','projection','experience_write','evidence'}:
        raise ValueError('invalid_memory_trace_stage')
    allowed={'offered','kept','filtered','below_threshold','duplicates','candidate_cap_hit','rejected','priority_applied'}
    if set(counts)-allowed or any(type(v) is not int or v<0 for v in counts.values()):
        raise ValueError('invalid_memory_trace_count')
    try:
        print('[noie] memory_path '+json.dumps(dict(stage=stage,counts=counts)),flush=True)
    except Exception:
        pass
