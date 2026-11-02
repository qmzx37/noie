"""지원 문형의 사용자 귀속을 원문 명제로 비교합니다. 범용 의미/진실 판정기는 아닙니다."""

from dataclasses import dataclass
import os
import re


@dataclass(frozen=True)
class ClaimReview:
    text: str
    kind: str
    proposition: tuple | None = None
    supported: bool = False
    reason: str = ""


def semantic_grounding_enabled():
    return os.getenv('NOIE_SEMANTIC_GROUNDING_ENABLED', '').strip().lower() in {'1', 'true', 'yes', 'on'}


_SELF = r"(?:나는|저는|난|내가|제가)\s+"
_USER = r"(?:당신(?:은|이|의)|사용자(?:는|가|의)|너(?:는|가|의)|네가)\s+"
_END = r"(?:[.!?;\n]|$)"
_QUOTES = re.compile(r'''"[^"]*"|'[^']*'|“[^”]*”|‘[^’]*’|`[^`]*`''')


def _norm(text):
    return re.sub(r"\s+", "", text).strip(" .,!?;\"'‘’“”")


def _clauses(text):
    # 코드/인용 안의 문장을 화자의 확정 주장으로 승격하지 않습니다.
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    quotes = []
    def protect(match):
        quotes.append(match[0])
        return f"\x00{len(quotes)-1}\x00"
    text = _QUOTES.sub(protect, text)
    for clause in re.split(r"[.!;\n]+|(?<=[?？])\s*", text):
        clause = re.sub(r"\x00(\d+)\x00", lambda m: quotes[int(m[1])], clause)
        if clause.strip():
            yield clause.strip()


def _time(text):
    if re.search(r"어제|작년|예전|과거|당시|피곤했|우울했|좋아했|싫어했|생각했", text):
        return "past"
    if re.search(r"항상|평소|원래|언제나", text):
        return "enduring"
    return "current"


def _proposition(text, *, source=False):
    """서술어의 논항·부정·비교 순서·시간을 보존합니다. 단어 겹침으로 지지하지 않습니다."""
    if re.search(r"[?？]", text):
        return None
    text = text.strip().rstrip(".!")
    if re.search(r"[?？]|(?:라고|다고)\s*(?:말|했|전했)|만약|이라면|한다면", text):
        return None
    pattern = _SELF if source else _USER
    match = re.match(pattern, text)
    body = text[match.end():] if match else text
    if not match and not source:
        # 묵시적인 신체/감정 귀속만 지원합니다. 다른 일반 사실은 개인 사실이 아닙니다.
        if not re.match(r"(?:몸이\s*피곤|우울|마음이\s*지쳐|당신의\s*마음)", body) and not re.search(r"생각하는군요$|(?:하는|는)\s*것을\s*(?:좋아|싫어|선호)", body):
            return None
    if not match and source and re.search(r"친구|엄마|아빠|그녀|그는|누군가|당신|사용자", body):
        return None
    temporal = _time(body)
    value_body = re.sub(r"^(?:어제는|어제|작년에는|작년|예전에는|예전)\s*", "", body)
    # Value의 원래 적용 상황과 비교 방향은 기존 닫힌 파서가 소유합니다.
    if match or (not source and body.endswith("생각하는군요")):
        from memory_reconciler import _value_literal_claim
        normalized = re.sub(r"생각(?:하기\s*때문입니다|하는군요|하니|하시니|하기에|합니다|해요|해|한다)$", "생각해", value_body)
        normalized = re.sub(r"중시(?:하기\s*때문입니다|하니|하시니|합니다|해요|해|한다)$", "중시해", normalized)
        value = _value_literal_claim("나는 " + normalized + ".")
        if value is not None:
            return ("value", temporal, value)
    body = re.sub(r"^(?:지금은|지금|현재|오늘은|오늘|어제는|어제|작년에는|작년|예전에는|예전|항상|평소에|원래)\s*", "", body)
    preference = re.fullmatch(r"(.+?)(?:을|를|이|가)?\s*(좋아|싫어|선호)(?:하)?(지\s*않)?(?:니|시니|므로|는군요|는구나|는\s*사람이야|는\s*편이야|기\s*때문입니다|해|한다|합니다|해요|고\s*있어|아)?", body)
    if preference and (match or (not source and re.search(r"(?:하는|는)\s*것을\s*(?:좋아|싫어|선호)", body))):
        target = re.sub(r"(?:을|를|이|가)$", "", preference[1].strip())
        return ("preference", temporal, _norm(target), preference[2], bool(preference[3]))
    trait = re.fullmatch(r"(.+?)(?:인|적인)\s*사람(?:이니|이므로|이야|이다|입니다|이군요)", body)
    if match and trait:
        return ("trait", temporal, _norm(trait[1]))
    state = re.fullmatch(r"(?:몸이\s*)?(피곤|우울)(?:하니|하므로|해|하다|합니다|했어|했어요)|(?:당신의\s*)?마음(?:은|이)\s*(완전히\s*)?지쳐\s*있(?:으므로|어|다|습니다)", body)
    if state:
        return ("state", temporal, state[1] or "지침", bool(state[2]))
    experience = re.fullmatch(r"(.+?)(?:해\s*봤|해봤|경험했|겪었)(?:으니|으므로|어|다|습니다|어요)", body)
    if match and experience:
        return ("experience", temporal, _norm(experience[1]))
    relation = re.fullmatch(r"(.+?)(?:와|과|랑)\s*(친밀한\s*사이|좋은\s*관계|미해결\s*갈등)(?:이니|이므로|야|다|입니다|이야)", body)
    if match and relation:
        return ("relationship", temporal, _norm(relation[1]), _norm(relation[2]))
    return None


def _direct_source_text(source):
    source = _QUOTES.sub(' ', source)
    # A block header is not speaker identity. Unknown reported tails cannot prove self facts.
    return re.split(r'(?:^|\n)[^.!?;\n:：]{1,100}[:：]', source, maxsplit=1)[0]


def _source_propositions(source):
    # 혼합 발화의 직접 본인 절만 사용합니다. 인용/가정/질문과 제3자 절은 제외합니다.
    source = _direct_source_text(source)
    if re.search(r'''["'‘’“”`]''', source):
        return
    for clause in _clauses(source):
        if _QUOTES.search(clause):
            continue
        for part in re.split(r"\s*(?:하지만|지만)\s*", clause):
            value = _proposition(part, source=True)
            if value is not None:
                yield value


def _claims(text):
    for clause in _clauses(text):
        # 발언의 정확한 인용은 별도로 검증하며 인용 뒤의 해석은 여전히 검사합니다.
        quotes = list(_QUOTES.finditer(clause))
        if quotes and re.search(r"말했|말씀했|말했습니다|말씀하셨", clause):
            for quote in quotes:
                speaker = clause[:quote.start()].strip()
                yield quote[0][1:-1], 'quote:' + speaker
            clause = _QUOTES.sub("", clause)
        else:
            clause = _QUOTES.sub(lambda m: m[0][1:-1], clause)
        # 한 절의 두 사용자 주장을 첫 주장으로 덮지 않습니다.
        condition = re.match(r"(?:만약\s+)?[^,.!?;:]{1,100}?(?:이라면|한다면|하다면|가능하다면)(?=\s|,|$)", clause)
        if condition:
            yield condition[0], "condition"
            yield from _claims(clause[condition.end():].lstrip(" ,"))
            continue
        for part in re.split(r"[,：:]\s*|\s+(?:그리고|또한|하지만|그러나|그런데)\s+|(?=" + _USER + r")", clause):
            part = part.strip(" ,")
            if not part:
                continue
            # 사실을 전제하는 인과절과 제안 꼬리를 분리합니다.
            causal = re.match(r"(.+?(?:생각하니|생각하시니|중시하니|좋아하니|싫어하니|선호하니|이므로|사람이니|경험했으니|겪었으니|있으므로|피곤하니|우울하니))(?=\s|,)", part)
            if causal:
                yield causal[1], "assertion"
                remainder = part[causal.end():].lstrip(" ,")
                if remainder:
                    yield from _claims(remainder)
                continue
            yield part, "assertion"


def _quote_witness(quote, sources, speaker=''):
    self_report = not speaker or re.fullmatch(_USER, speaker + ' ')
    # Explicit speaker labels must match literally; resolving aliases is outside this grammar.
    for source in sources:
        if self_report and quote.strip().rstrip('.!') == source.strip().rstrip('.!'):
            return True
        if not self_report:
            for span in _QUOTES.finditer(source):
                if (source[:span.start()].strip() == speaker
                        and span[0][1:-1].strip().rstrip('.!') == quote.strip().rstrip('.!')):
                    return True
            continue
        # 출처 안의 인용을 다시 본인의 발언으로 취급하지 않습니다.
        for clause in _clauses(_direct_source_text(source)):
            if _norm(clause) == _norm(quote) and _proposition(clause, source=True) is not None:
                return True
    return False


def review_user_claims(text, current_utterance, sources=()):
    """근거는 서버가 검증한 원문뿐입니다. 모델 ref/confidence/Memory 요약은 받지 않습니다."""
    current = tuple(_source_propositions(current_utterance))
    historical = tuple(p for source in sources for p in _source_propositions(source)
                       if p[0] in {"value", "preference", "trait", "relationship", "experience"}
                       and not (p[1] == 'current' and re.search(r"오늘|지금|현재|요즘|이제", source)))
    inference_premise = any(q[0][1:-1].strip().rstrip('.!') == source.strip().rstrip('.!')
        for q in _QUOTES.finditer(text) for source in (current_utterance, *sources))
    reviews = []
    for clause, form in _claims(text):
        if form == 'condition':
            reviews.append(ClaimReview(clause, 'HYPOTHESIS', supported=False, reason='condition_scope_only'))
            continue
        if form.startswith('quote:'):
            supported = _quote_witness(clause, (current_utterance, *sources), form.removeprefix('quote:'))
            speaker = form.removeprefix('quote:')
            kind = ('USER_STATED' if not speaker or re.fullmatch(_USER, speaker + ' ') else 'THIRD_PARTY_STATED')
            reviews.append(ClaimReview(clause, kind if supported else "UNKNOWN", supported=supported,
                                       reason="literal_quote" if supported else "unbound_quote"))
            continue
        if re.search(r"[?？]$", clause):
            continue
        if re.fullmatch(_USER + r"[^,.!?;]{1,100}?(?:좋아할|싫어할|선호할|중시할)\s*수도\s*있(?:어요|습니다)", clause):
            reviews.append(ClaimReview(clause, "HYPOTHESIS", supported=False, reason="explicit_unverified_possibility"))
            continue
        proposition = _proposition(clause)
        if proposition is None:
            # 가설/제안은 사용자 속성의 확정이 아닙니다. 모르는 문형은 의미 검증 완료가 아닙니다.
            if re.match(_USER, clause) and re.search(r"좋아|싫어|선호|중시|중요|경험|성격|관계|가치|피곤|우울|지쳐|사람이", clause):
                reviews.append(ClaimReview(clause, "UNKNOWN", reason="unsupported_attribution_form"))
            elif inference_premise and re.search(r"추론|추정|수도\s*있|가능성이", clause):
                reviews.append(ClaimReview(clause, "INFERENCE", supported=False, reason="bound_premise_not_verified_conclusion"))
            elif re.search(r"해\s*보|살펴보|고려해|선택해|적어보|확인해|할\s*수\s*있", clause):
                reviews.append(ClaimReview(clause, "SUGGESTION", supported=True, reason="non_attributive_suggestion"))
            continue
        # 현재의 같은 명제 축이 과거 자료보다 우선합니다. 과거 원문을 현재로 승격하지 않습니다.
        current_axis = [p for p in current if p[0] == proposition[0]
                        and (p[2][1] == proposition[2][1] and bool(set(p[2][3]) & set(proposition[2][3]))
                             if p[0] == 'value' else p[2] == proposition[2])]
        pool = current_axis if current_axis else historical
        supported = proposition in pool
        if proposition[0] == 'preference':
            supported = supported and not any(p[0] == 'preference' and p[2] == proposition[2]
                and p[1] == proposition[1] and p[3:] != proposition[3:] for p in pool)
        reviews.append(ClaimReview(clause, "USER_STATED" if supported else "UNKNOWN", proposition, supported,
                                   "literal_proposition" if supported else "no_matching_self_statement"))
    return tuple(reviews)


def unsupported_user_claims(text, current_utterance, sources=(), *, state_owner=False):
    return tuple(item for item in review_user_claims(text, current_utterance, sources) if item.kind == "UNKNOWN"
        and not (state_owner and item.proposition is not None and item.proposition[0] == "state"
                 and item.proposition[2] in {'피곤', '우울'}))


SEMANTIC_HOLD = "사용자에 관한 확인되지 않은 해석이 포함되어 이번 답변은 보류할게. 확인된 내용과 가정을 구분해서 다시 살펴볼 수 있어."
