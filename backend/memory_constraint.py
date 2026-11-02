"""Conservative whole-source support for the first explicit Constraint slice."""

from __future__ import annotations

import re

from memory_schemas import MemoryExtractionDecision


# This is a bounded grammar, not a general classifier or a semantic verifier.
_DRIVING_INABILITY = re.compile(
    r"(?:나는|저는)[ \t]+자동차를[ \t]+운전할[ \t]+수[ \t]+없(?:어|어요|습니다|다)[.!]?"
)
def bind_budget_candidate_source(source: str, candidate: MemoryExtractionDecision) -> MemoryExtractionDecision:
    """Bind equivalent, fully supported budget assertions to the actual source."""

    original = source.strip()
    if candidate.kind != "constraint" or candidate.should_remember is not True or candidate.content == original:
        return candidate
    source_rule = budget_constraint_statement(original)
    if source_rule is not None and budget_constraint_statement(candidate.content) == source_rule:
        return candidate.model_copy(update={"content": original})
    return candidate


def constraint_candidate_supported(source: str, candidate: MemoryExtractionDecision) -> bool:
    """Preserve the complete assertion; never infer its cause or duration."""

    original = source.strip()
    supported_source = (_DRIVING_INABILITY.fullmatch(original) is not None
        or schedule_constraint_statement(original) is not None
        or budget_constraint_statement(original) is not None)
    if candidate.kind == "constraint":
        return candidate.should_remember is True and supported_source and candidate.content == original
    # A supported explicit constraint must not silently become a Preference or Value.
    return not supported_source


_DAYS = {"평일": (0, 1, 2, 3, 4), "주말": (5, 6),
    **{day + "요일": (index,) for index, day in enumerate("월화수목금토일")}}
_DAY = r"평일|주말|[월화수목금토일]요일"


def _clock_pattern(prefix):
    return (rf"(?P<{prefix}period>오전|오후|저녁|밤)?[ \t]*(?P<{prefix}hour>[0-9]{{1,2}})"
        rf"(?::(?P<{prefix}minute>[0-9]{{2}})|시(?:[ \t]*(?P<{prefix}kminute>[0-9]{{1,2}})분)?)")


def _clock_minutes(match, prefix, *, shared_period=None):
    hour = int(match[prefix + "hour"])
    minute = int(match[prefix + "minute"] or match[prefix + "kminute"] or 0)
    period = match[prefix + "period"]
    if not period and match[prefix + "minute"] is None and hour <= 12:
        period = shared_period
    if minute > 59:
        return None
    if period:
        if not 1 <= hour <= 12 or match[prefix + "minute"] is not None:
            return None
        if period == "오전":
            hour %= 12
        elif period == "오후":
            hour = hour % 12 + 12
        elif (period == "저녁" and 6 <= hour <= 11) or (period == "밤" and 8 <= hour <= 11):
            hour += 12
        else:
            return None
    elif not 0 <= hour <= 23 or (match[prefix + "minute"] is None and 1 <= hour <= 12):
        return None
    return hour * 60 + minute


def schedule_constraint_statement(source):
    """본인의 완결된 반복 약속 제약 두 형식만 읽습니다. 인용·추론은 허용하지 않습니다."""
    match = re.fullmatch(rf"(?:나는|저는)[ \t]+(?P<day>{_DAY})[ \t]+" + _clock_pattern("start")
        + r"(?:(?P<after>[ \t]*이후에는)|부터[ \t]*" + _clock_pattern("end")
        + r"까지는)[ \t]+약속을[ \t]+잡지[ \t]+않(?:아|아요|습니다|는다)[.!]?", source.strip())
    if match is None:
        return None
    start = _clock_minutes(match, "start")
    end = (None if match["after"] else _clock_minutes(match, "end", shared_period=match["startperiod"]))
    if start is None or (not match["after"] and (end is None or end <= start)):
        return None
    return dict(days=_DAYS[match["day"]], start_minute=start, end_minute=end, end_inclusive=True,
        action="avoid_booking")


def schedule_booking_question(text):
    """단일 약속 허용 질문만 지원합니다. 날짜 추론·정정·복수 시각은 기존 대화로 남깁니다."""
    match = re.fullmatch(rf"(?:(?P<day>{_DAY})[ \t]+)?(?:" + _clock_pattern("at")
        + r"(?:에)?[ \t]+)?약속을[ \t]+잡아도[ \t]+(?:될까|돼|되나요|될까요)\??", text.strip())
    if match is None:
        return None
    return dict(days=_DAYS.get(match["day"]), day_label=match["day"],
        minute=_clock_minutes(match, "at") if match["athour"] is not None else None)


def evaluate_schedule_constraints(question, constraints, *, complete=True):
    """근거 ID를 유지하며 포함 경계를 비교합니다. 비충돌은 확인한 제약에만 한정됩니다."""
    results = []
    for item in constraints:
        rule = item["rule"]
        status = "UNKNOWN"
        if question and question["days"] is not None and question["minute"] is not None and rule:
            overlap = set(question["days"]) & set(rule["days"])
            within = question["minute"] >= rule["start_minute"] and (
                rule["end_minute"] is None or question["minute"] <= rule["end_minute"])
            if not overlap or not within:
                status = "NO_CONFLICT"
            elif set(question["days"]).issubset(rule["days"]):
                status = "CONFLICT"
        results.append(dict(memory_id=item["memory_id"], evidence_message_ids=item["evidence_message_ids"], status=status))
    conflicts = [row for row in results if row["status"] == "CONFLICT"]
    status = ("CONFLICT" if conflicts else "UNKNOWN" if not results or not complete
        or any(row["status"] == "UNKNOWN" for row in results) else "NO_CONFLICT")
    return dict(status=status, results=results, conflicts=conflicts, complete=complete)


def _krw_amount(text):
    """정수 원/만원만 지원합니다. 소수·환율·불명확한 통화는 추론하지 않습니다."""
    match = re.fullmatch(r"(?P<number>[0-9]{1,9})(?P<scale>만)?원", text)
    if match is None:
        return None
    return int(match["number"]) * (10000 if match["scale"] else 1)


def budget_constraint_statement(source):
    """완전한 본인 발언의 두 금액 상한만 읽고 원문을 변경하지 않습니다."""
    match = re.fullmatch(r"(?:나는|저는)[ \t]+(?P<context>선물을[ \t]+살[ \t]+때|선물은|여행[ \t]+숙소는[ \t]+(?:1박에|하룻밤에))"
        r"[ \t]+(?P<amount>[0-9]{1,9}(?:만)?원)을[ \t]+넘기지[ \t]+않(?:아|아요|습니다|는다)[.!]?", source.strip())
    if match is None:
        return None
    accommodation = match["context"].startswith("여행")
    return dict(category="constraint", context="accommodation" if accommodation else "gift_purchase",
        limit=_krw_amount(match["amount"]), currency="KRW", comparator="<=",
        unit="per_night" if accommodation else "per_item")


def budget_purchase_question(text):
    """금액 문의만 인식합니다. 구매·예약 명령은 이 경로로 처리하지 않습니다."""
    match = re.fullmatch(r"(?P<amount>[^ \t\r\n]{1,24})짜리[ \t]+선물을[ \t]+사도[ \t]+될까\??", text.strip())
    if match:
        return dict(context="gift_purchase", amount=_krw_amount(match["amount"]), currency="KRW"
            if _krw_amount(match["amount"]) is not None else None, unit="per_item")
    match = re.fullmatch(r"(?:(?P<unit>1박에|하룻밤에)[ \t]+)?(?P<amount>[^ \t\r\n]{1,24})(?:인|짜리)"
        r"[ \t]+숙소는[ \t]+어떨까\??", text.strip())
    if match:
        return dict(context="accommodation", amount=_krw_amount(match["amount"]), currency="KRW"
            if _krw_amount(match["amount"]) is not None else None, unit="per_night" if match["unit"] else None)
    return None


def evaluate_budget_constraints(question, constraints, *, complete=True):
    """대상·통화·단위가 같은 상한만 비교하고 근거 연결은 그대로 유지합니다."""
    results = []
    for item in constraints:
        rule = item["rule"]
        if rule and question and rule["context"] != question["context"]:
            continue
        status = "UNKNOWN"
        if (rule and question and question["amount"] is not None and rule["comparator"] == "<="
                and rule["currency"] == question["currency"] == "KRW" and rule["unit"] == question["unit"]):
            status = "CONFLICT" if question["amount"] > rule["limit"] else "NO_CONFLICT"
        results.append(dict(memory_id=item["memory_id"], evidence_message_ids=item["evidence_message_ids"], status=status))
    conflicts = [row for row in results if row["status"] == "CONFLICT"]
    status = ("CONFLICT" if conflicts else "UNKNOWN" if not results or not complete
        or any(row["status"] == "UNKNOWN" for row in results) else "NO_CONFLICT")
    return dict(status=status, results=results, conflicts=conflicts, complete=complete)
