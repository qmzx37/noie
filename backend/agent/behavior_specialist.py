"""명시적인 한국어 행동 문형만 해석하는 보수적인 Behavior Specialist v0.1입니다."""

import re
from dataclasses import dataclass

from memory_privacy import automatic_memory_allowed
from agent.behavior_schemas import BehaviorAnalysis, BehaviorContext, BehaviorObservation
from agent.lv4.schemas import AgentOpinion, OpinionEvidence, SpecialistInput
from agent.lv4.specialist import SpecialistAgent


# 문장 전체를 검사합니다. 단순 키워드 검색으로 타인/인용/조건문을 사실로 만들지 않습니다.
_PREFIX = (
    r"(?:(?:나는|내가|나|저는|제가)\s+)?"
    r"(?P<time_context>(?:(?:(?:오늘|어제|방금|지금|내일|모레)(?:은|는)?|저녁에|아침에|오전에|오후에|"
    r"(?:아침|점심|저녁)(?:\s+식사)?\s*(?:전|후)(?:에)?|"
    r"\d{1,2}시부터\s+\d{1,2}시까지)\s+)*)"
)
_ACTION_NAME = (
    r"(?:(?:[A-Za-z][A-Za-z0-9_-]{0,39}|파이썬|기타|피아노)\s+)?"
    r"(?:운동|개발|공부|독서|산책|요리|연습|게임|뜨개질|그림\s+그리기|사진\s+촬영)"
)
_ACTION = r"(?P<action>" + _ACTION_NAME + r")"
_FORMS = {
    "not_performed": r"(?:안\s*했어|안\s*했다|안\s*했어요|안\s*했습니다|하지\s*않았어|하지\s*않았다|못\s*했어)",
    "ongoing": r"(?:하고\s*있어|하고\s*있다|하고\s*있어요|하고\s*있습니다|하는\s*중이야)",
    "intended": r"(?:할\s*거야|할\s*거예요|할\s*예정이야|할\s*계획이야|하겠어|해야겠어|해야겠다)",
    "desired": r"(?:하고\s*싶어|하고\s*싶다|하고\s*싶어요)",
    "candidate": r"할까",
    "performed": r"(?:했어|했다|했어요|했습니다)",
}
_CLAUSE = re.compile(
    _PREFIX + _ACTION + r"(?:을|를|은|는)?\s*"
    + "(?:" + "|".join(f"(?P<{status}>{form})" for status, form in _FORMS.items())
    + r"|(?P<performed_link>했고))(?=$|[\s,])"
)
_SEPARATOR = re.compile(r"(?:\s*,\s*|\s+그리고\s+|\s+)")
_FORMATTED_QUOTE = re.compile(r"(?m)^[ \t]*(?:`{3,}|~{3,}|>)")

# 수량 문법은 읽은 장/확인한 항목만 지원합니다. 불명확한 수량을 추정하지 않습니다.
_COUNTS = dict(zip(('한', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉', '열'), range(1, 11)))
_COUNT = r"(?:" + '|'.join(_COUNTS) + r"|[1-9][0-9]{0,3})"
_SCOPED_BODY = (
    r"(?:(?P<reading>(?:이번\s+)?독서는)\s+|(?P<checking>테스트\s+항목)\s+)?"
    r"(?P<scoped_action>(?:(?P<total>" + _COUNT + r")\s*(?P<total_unit>장|개)\s*(?:중|가운데)\s*)?"
    r"(?P<amount>" + _COUNT + r")\s*(?P<unit>장|개)(?P<only>만)?\s*(?P<verb>읽|확인))"
    r"(?:(?P<read_past>었)|(?P<check_past>했))"
)
_SCOPED_CLAUSE = re.compile(_PREFIX + _SCOPED_BODY + r"(?:어|다|어요|습니다)(?=$|[\s,])")
_REPORT_END = r"다고\s*(?:말씀하셨어요|보고하셨어요)"
_SCOPED_CLAIM = re.compile(_SCOPED_BODY + _REPORT_END)
# 단계 한정은 수량이 아닙니다. '아직'은 별도 수행/미수행 사실로 확정하지 않습니다.
_STAGES = r"(?:자료\s+조사|구현)"
_STAGE_BODY = r"(?P<stage_span>(?P<stage_action>" + _STAGES + r")(?:까지만|만))\s*"
_STAGED_CLAUSE = re.compile(
    _PREFIX + _STAGE_BODY + r"(?:" + _FORMS['performed']
    + r"|했고" + _SEPARATOR.pattern + r"(?P<pending_stage>" + _STAGES + r")(?:은|는)\s*아직이야)(?=$|[\s,])"
)
_STAGED_CLAIM = re.compile(_STAGE_BODY + r"했" + _REPORT_END)
# 명시적 정정 쌍만 해석합니다. 독립 시간량 보고나 과거 DB 기록을 자동 수정하지 않습니다.
_DURATION_BODY = (
    r"(?P<duration_span>(?P<amount>" + _COUNT + r")\s*(?P<unit>분|시간)\s*"
    r"(?P<duration_action>" + _ACTION_NAME + r"))"
)
_DURATION_CLAIM = re.compile(_DURATION_BODY + r"했" + _REPORT_END)
_CORRECTED_CLAUSE = re.compile(
    r"아까\s+(?P<old_amount>" + _COUNT + r")\s*(?P<old_unit>분|시간)\s*"
    r"(?P<old_action>" + _ACTION_NAME + r")했다고\s+한\s+건\s+정정할게[.!]\s*"
    r"(?P<current_clause>실제로는\s*" + _DURATION_BODY + _FORMS['performed'] + r")(?=$|[.!])"
)


@dataclass(frozen=True)
class ScopedReport:
    """기존 action/원문에서만 재구성하는 요청 내부 값입니다. 새 저장/공개 필드가 아닙니다."""

    action: str
    target: str
    amount: int | None
    unit: str | None
    total: int | None
    summary: str

    @property
    def key(self):
        return self.target, self.amount, self.unit, self.total


def _future_context(text):
    return any(token.removesuffix('은').removesuffix('는') in {'내일', '모레'} for token in text.split())


def _number(value):
    return _COUNTS[value] if value in _COUNTS else int(value)


def _scoped_match(match, *, attributed=False):
    if match is None:
        return None
    data = match.groupdict()
    if 'duration_action' in data:
        target = ' '.join(data['duration_action'].split())
        if data.get('old_action') is not None and ' '.join(data['old_action'].split()) != target:
            return None
        # 근거에는 정정 전후를 모두 남기지만 응답에는 현재 절만 사용합니다.
        return ScopedReport(data['duration_span'], target, _number(data['amount']), data['unit'], None,
            data.get('current_clause') or match.group())
    if 'stage_action' in data:
        target = ' '.join(data['stage_action'].split())
        pending = ' '.join((data.get('pending_stage') or '').split())
        if target == pending or _future_context(data.get('time_context', '')):
            return None
        return ScopedReport(data['stage_span'], target, None, None, None, match.group())
    reading = data['verb'] == '읽'
    if (reading != bool(data['read_past']) or reading != (data['unit'] == '장')
            or (data['reading'] and not reading) or (data['checking'] and reading)
            or (not attributed and not data['only'] and not data['total'])
            or _future_context(data.get('time_context', ''))):
        return None
    amount = _number(data['amount'])
    total = _number(data['total']) if data['total'] else None
    if total is not None and (data['total_unit'] != data['unit'] or amount > total):
        return None
    return ScopedReport(data['scoped_action'], '독서' if reading else '테스트 항목 확인',
        amount, data['unit'], total, match.group())


def scoped_report(text, *, attributed=False):
    """모델 귀속 문구는 수량 비교에만 사용하며, 응답은 소유 원문에서 구성합니다."""
    patterns = ((_SCOPED_CLAIM, _STAGED_CLAIM, _DURATION_CLAIM) if attributed
        else (_SCOPED_CLAUSE, _STAGED_CLAUSE, _CORRECTED_CLAUSE))
    for pattern in patterns:
        match = pattern.fullmatch(text.strip().rstrip('.!?'))
        if match is not None:
            return _scoped_match(match, attributed=attributed)
    return None


class BehaviorSpecialist(SpecialistAgent):
    """공통 run/registry 계약을 유지합니다. DB/OpenAI/Tool 실행 권한은 없습니다."""

    def __init__(self) -> None:
        """기존 registry에서 behavior 이름으로 등록할 수 있게 합니다."""
        super().__init__("behavior", "명시적인 사용자 행동의 수행·진행·의도·욕구·비수행·후보를 구분합니다.")

    def analyze(self, request: BehaviorContext) -> BehaviorAnalysis:
        """지원 문형이 아니면 추측하지 않습니다. 원문은 변경하거나 저장하지 않습니다."""
        context = BehaviorContext.model_validate(request.model_dump())
        if not automatic_memory_allowed(context.current_utterance):
            return BehaviorAnalysis(source_message_id=context.source_message_id, reason="privacy_restricted")
        # 여러 줄 인용의 내부 문장을 사용자 자신의 보고로 승격하지 않습니다.
        if (any(mark in context.current_utterance for mark in ('"', "'", "“", "”", "‘", "’"))
                or _FORMATTED_QUOTE.search(context.current_utterance)):
            return BehaviorAnalysis(source_message_id=context.source_message_id, reason="no_explicit_behavior")

        observations = []
        source = context.current_utterance
        correction = _CORRECTED_CLAUSE.match(source)
        if correction is not None:
            scope = _scoped_match(correction)
            if scope is None or len(correction.group()) > 500:
                return BehaviorAnalysis(source_message_id=context.source_message_id, reason='no_explicit_behavior')
            observations.append(BehaviorObservation(action=scope.action, status='performed', evidence=OpinionEvidence(
                source_type='utterance', summary=correction.group(),
                evidence_ref=str(context.source_message_id) if context.source_message_id else 'current_utterance',
                observed_at=context.observed_at, interpretation=True)))
            source = source[correction.end():]
        # 각 문장의 모든 절이 해석 가능할 때만 반환합니다. 일부 단어만 주워 담지 않습니다.
        for sentence in re.finditer(r"[^.!?\n]+[.!?]*", source):
            raw = sentence.group()
            text = raw.rstrip(".!?").strip()
            cursor, matches = 0, []
            while cursor < len(text):
                match = _SCOPED_CLAUSE.match(text, cursor) or _STAGED_CLAUSE.match(text, cursor)
                if match is not None and _scoped_match(match) is None:
                    matches = []
                    break
                scoped = match is not None
                if match is None:
                    match = _CLAUSE.match(text, cursor)
                if match is None:
                    matches = []
                    break
                linked = match.groupdict().get('performed_link') is not None
                # 연결형은 뒤 절까지 해석될 때만 인정합니다. 끝난 진술로 바꾸지 않습니다.
                if linked and match.end() == len(text):
                    matches = []
                    break
                status = 'performed' if scoped or linked else next(key for key in _FORMS if match.group(key) is not None)
                # 상대 시점은 원문에만 보존하며, 미래 날짜를 이미 수행한 사실로 해석하지 않습니다.
                if (_future_context(match.group('time_context'))
                        and status in {'performed', 'ongoing', 'not_performed'}):
                    matches = []
                    break
                matches.append((match, status))
                cursor = match.end()
                if cursor < len(text):
                    separator = _SEPARATOR.match(text, cursor)
                    if separator is None or separator.end() == len(text):
                        matches = []
                        break
                    cursor = separator.end()
            # 수행 여부 질문은 수행 사실이 아닙니다. 명시적 선택 후보 질문만 허용합니다.
            if "?" in raw and any(status != "candidate" for _, status in matches):
                continue
            # 기존 OpinionEvidence 길이 계약을 넘으면 원문을 잘라 다른 의미로 만들지 않습니다.
            if any(len(match.group()) > 500 for match, _ in matches):
                continue
            if len(observations) + len(matches) > 16:
                break
            for match, status in matches:
                quote = match.group()
                evidence = OpinionEvidence(
                    source_type="utterance", summary=quote,
                    evidence_ref=str(context.source_message_id) if context.source_message_id else "current_utterance",
                    observed_at=context.observed_at, interpretation=True,
                )
                if 'stage_span' in match.groupdict():
                    action = match.group('stage_span')
                else:
                    action = match.group('scoped_action') if 'scoped_action' in match.groupdict() else match.group('action')
                observations.append(BehaviorObservation(action=action, status=status, evidence=evidence))
        return BehaviorAnalysis(
            source_message_id=context.source_message_id, behaviors=observations,
            reason="recognized" if observations else "no_explicit_behavior",
        )

    def _run(self, request: SpecialistInput) -> AgentOpinion:
        """기존 Lv4 공통 의견으로 투영하되 실행/저장 후보는 생성하지 않습니다."""
        context = request if isinstance(request, BehaviorContext) else BehaviorContext(current_utterance=request.current_utterance)
        result = self.analyze(context)
        return AgentOpinion(
            agent_name=self.name, confidence=None,
            conclusion="명시적 행동 상태를 해석했습니다." if result.behaviors else "해석 가능한 명시적 행동이 없습니다.",
            evidence=[item.evidence for item in result.behaviors],
            result_status="OK" if result.behaviors else "NO_RECOMMENDATION",
        )
