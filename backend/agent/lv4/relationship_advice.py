"""Review existing relationship choices, without inventing actions or disclosing stored meanings."""
from dataclasses import dataclass
from copy import deepcopy
import re
import json
from hashlib import sha256
from typing import Literal
from pydantic import Field, StrictBool, model_validator
from .schemas import ContractModel, Score

SEMANTIC_VERSION = "relationship-semantic-v1"

# 같은 행동 제약을 서버 검증, 전송 Schema, 모델 필드 설명에 사용합니다.
SEMANTIC_PROTOCOLS = {
    "greeting": {"channel": ("message", "text"), "defer_now": (False,), "review_condition": ("none",)},
    "postpone": {"channel": (None,), "brief": (False,), "low_burden": (False,), "first": (False,),
        "defer_now": (True,), "review_condition": ("none", "possible_contact")},
    "present_boundary": {"channel": (None,), "brief": (False,), "low_burden": (False,), "first": (False,),
        "defer_now": (False,), "review_condition": ("none", "possible_contact")},
    "draft": {"channel": ("message", "text"), "defer_now": (False,), "review_condition": ("none",)},
    "deferred_review": {"channel": (None,), "brief": (False,), "low_burden": (False,), "first": (False,),
        "review_condition": ("desire_clear", "decision_clear")},
}


def semantic_protocol_instruction():
    return (" Every field is required; never fill missing channel or change kind after generation. "
        "Exact kind-dependent allowed values: " + json.dumps(SEMANTIC_PROTOCOLS, separators=(",", ":"))
        + ". Unlisted brief/low_burden/first/defer_now fields are booleans. first means first proposed step, not execution. "
        "For recommend, return primary and optionally alternative in that order, non-null confidence, null clarification, "
        "and used_evidence_refs containing current and every choice target_ref without duplicates. "
        "For needs_input or no_recommendation, choices=[], confidence=null; only needs_input has a clarification enum. "
        "Unsupported actions or unavailable necessary information require needs_input, never invented fields.")


def semantic_subject(question):
    # 원문의 직접 수신자만 읽습니다. 실제 대상 권한은 별도 source-ref 결속으로 검증합니다.
    from .recommendation_context import direct_contact_labels
    aliases = direct_contact_labels(question)
    mentioned = set(re.findall(r"그 (?:형|친구|사람)|아버지", question)) | aliases
    if len(aliases) != 1 or mentioned != aliases:
        raise ValueError("semantic_subject_ambiguous")
    return next(iter(aliases))


def semantic_target_refs(context, evidence):
    """선별된 관계 Context의 label과 모델용 opaque 참조를 정확히 결속합니다."""
    subject = semantic_subject(context.current_utterance)
    targets = {item.evidence_ref for item in evidence if item.source_type == "relationship"}
    if not targets or any(subject not in context._relationship_targets.get(ref, ()) for ref in targets):
        raise ValueError("semantic_subject_unbound")
    return targets


class SemanticCandidate(ContractModel):
    candidate_id: Literal["primary", "alternative"]
    kind: Literal["greeting", "postpone", "present_boundary", "draft", "deferred_review"]
    target_ref: str = Field(pattern=r"^relationship_[0-2]$")
    channel: Literal["message", "text"] | None = Field(description="Required message/text for greeting/draft; null for other kinds.")
    brief: StrictBool = Field(description="A brief action modifier, allowed only for greeting/draft.")
    low_burden: StrictBool = Field(description="Low-pressure action modifier, not a claim about the other person's feelings.")
    first: StrictBool = Field(description="Propose this first; never authorize external execution.")
    defer_now: StrictBool = Field(description="Wait now before future review; exact allowed value depends on kind.")
    review_condition: Literal["none", "desire_clear", "decision_clear", "possible_contact"]

    @model_validator(mode="after")
    def protocol(self):
        if any(getattr(self, name) not in allowed for name, allowed in SEMANTIC_PROTOCOLS[self.kind].items()):
            raise ValueError("semantic_protocol_invalid")
        return self

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema, handler):
        base = handler.resolve_ref_schema(handler(core_schema))
        branches = []
        for kind, rules in SEMANTIC_PROTOCOLS.items():
            branch = deepcopy(base)
            branch["properties"]["kind"]["enum"] = [kind]
            for name, allowed in rules.items():
                value_type = "null" if allowed == (None,) else "boolean" if type(allowed[0]) is bool else "string"
                prop = {"type": value_type, "description": "Allowed for " + kind + ": " + json.dumps(allowed)}
                if value_type != "null":
                    prop["enum"] = list(allowed)
                branch["properties"][name] = prop
            branches.append(branch)
        return {"title": cls.__name__, "anyOf": branches}

    def render(self, question):
        recipient = semantic_subject(question)
        if self.kind == "greeting":
            return NeutralOperation("greeting", channel={"message":"메시지", "text":"문자"}[self.channel],
                brief=self.brief, recipient=recipient, low_burden=self.low_burden, first=self.first).render()
        if self.kind == "draft":
            return ("보내지 않고 " + ("먼저 " if self.first else "") + ("부담 없는 " if self.low_burden else "")
                + ("짧은 " if self.brief else "") + {"message":"메시지", "text":"문자"}[self.channel] + " 초안만 작성해볼까요?")
        if self.kind == "deferred_review":
            return NeutralOperation("deferred_review", defer_now=self.defer_now, review_condition=self.review_condition).render()
        value = "지금은 연락하지 않고 기다려볼까요?" if self.kind == "postpone" else "지금은 연락하지 않고 거리를 유지해볼까요?"
        if self.review_condition == "possible_contact":
            value += " 나중에 연락할지는 다시 선택할 수 있어요."
        return value

    def identity(self, question):
        payload = {"profile":SEMANTIC_VERSION, "choice":self.model_dump(mode="json"), "question":question, "rendered":self.render(question)}
        return sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",", ":")).encode()).hexdigest()


class SemanticEnvelope(ContractModel):
    profile: Literal["relationship-semantic-v1"]
    status: Literal["recommend", "needs_input", "no_recommendation"]
    choices: list[SemanticCandidate] = Field(max_length=2)
    used_evidence_refs: list[str] = Field(max_length=12)
    rationale: str = Field(min_length=1, max_length=600)
    confidence: Score | None
    clarification: Literal["which_person", "contact_mode", "unsupported_operation"] | None

    @model_validator(mode="after")
    def status_contract(self):
        if len(self.used_evidence_refs) != len(set(self.used_evidence_refs)) or "current" not in self.used_evidence_refs:
            raise ValueError("semantic_refs_invalid")
        if self.status == "recommend":
            if (not self.choices or [c.candidate_id for c in self.choices] != ["primary", "alternative"][:len(self.choices)]
                    or self.confidence is None or self.clarification is not None
                    or any(c.target_ref not in self.used_evidence_refs for c in self.choices)):
                raise ValueError("semantic_choices_invalid")
        elif self.choices or self.confidence is not None or ((self.status == "needs_input") != (self.clarification is not None)):
            raise ValueError("semantic_status_invalid")
        return self


def semantic_kind(choices):
    return "tradeoff" if len(choices) == 2 else "two_step" if choices[0].kind == "deferred_review" and choices[0].defer_now else "direct"


def semantic_review(opinion, question, allowed_refs):
    chunks = "".join(r.summary for r in opinion.risks if r.code == "contextual_selection")
    trace = json.loads(chunks) if chunks else {}
    raw = trace.get("semantic_candidates")
    if raw is None:
        return None
    if trace.get("semantic_profile") != SEMANTIC_VERSION or not isinstance(raw, list) or not 1 <= len(raw) <= 2:
        raise ValueError("semantic_review_invalid")
    choices = tuple(SemanticCandidate.model_validate(entry["choice"]) for entry in raw)
    if len({c.candidate_id for c in choices}) != len(choices):
        raise ValueError("semantic_choice_duplicate")
    rendered = [c.render(question) for c in choices]
    if (len(set(rendered)) != len(rendered) or any(c.target_ref not in allowed_refs for c in choices)
            or any(set(entry) != {"choice", "candidate_id", "rendered"} or entry["candidate_id"] != c.identity(question)
                or entry["rendered"] != text for entry,c,text in zip(raw,choices,rendered))
            or rendered != [a.summary for a in opinion.suggested_actions] or opinion.conclusion != rendered[0]
            or any((a.type,a.intent,a.mode) != ("recommendation","suggest_recommendation","suggest") for a in opinion.suggested_actions)):
        raise ValueError("semantic_action_mismatch")
    return choices


def action_kind(text: str) -> str:
    if _deferred_review(text) is not None:
        return "wait"
    compact = re.sub(r"\s+", "", text)
    direct = bool(re.search(r"연락(?:을)?(?:해|할(?!지)|하(?!지)|하기|취|드려)|안부.*(?:전|물어)|(?:메시지|문자).*(?:보내(?!지)|보낼)|전화(?:를)?(?:해|할|하(?!지)|걸)|대화.*(?:시작|나눠)", compact))
    if re.search(r"(?:메시지|문자).*(?:초안|미리작성)|(?:초안).*(?:작성|적어)", compact):
        # A draft followed by sending is still contact, not a private preparation step.
        if direct or re.search(r"(?:작성|적).*(?:보내(?!지)|전송(?!하지))", compact):
            return "contact"
        return "draft"
    if not direct and re.search(r"연락(?:하지않|안하)|연락하지말|경계를유지", compact):
        return "boundary"
    if not direct and re.search(r"기다.*(?:연락|이야기|대화)|(?:연락|대화).*미루|연락여부.*(?:다시|정해|생각)", compact):
        return "wait"
    if direct:
        return "contact"
    return "unknown"


def semantic_rationale_risks(choices, rationale, items):
    """검증된 행동과 설명의 충돌만 검사하며, 설명 단어로 현재 행동을 생성하지 않습니다."""
    kinds = {choice.kind for choice in choices}
    contact_option = "greeting" in kinds
    noncontact_option = bool(kinds - {"greeting"})
    risks = set()
    positive = (r"연락(?:을)?(?:해(?:요|봐|보|라|야|$)|하(?:세|자|도록|는(?:게|것|편|쪽)|기(?:로|를)|면좋)|할(?:거|겁|것|예정|계획|게))"
        r"|(?:메시지|문자).{0,24}(?:보내(?:세|자|야|보|라|요|겠|기로|는(?:게|것|편|쪽)|$)|전송(?:하|해))"
        r"|전화(?:를)?(?:걸|해|하)")
    negative = (r"연락(?:을)?(?:하지(?:는)?말|하지않|안하|미루|미뤄|할필요(?:는|가)?없)"
        r"|(?:메시지|문자).{0,20}(?:보내지말|보내지않|보낼필요(?:는|가)?없)"
        r"|거리(?:를)?(?:유지|두는(?:게|편|쪽))")
    for raw in re.split(r"[.!?;\n]|하지만|그러나|대신|지만", rationale):
        clause = re.sub(r"\s+", "", raw)
        if not clause:
            continue
        act = re.search(positive, clause)
        deny = re.search(negative, clause)
        future = bool(re.search(r"나중|미래|언젠가|추후|때가되면|마음.{0,12}(?:생기면|분명할때|정해지면)", clause))
        # 미래 조건이 앞에 있어도 현재/미래 발송 권고나 확정은 가능성 언급으로 축소하지 않습니다.
        if act:
            tail = clause[act.end():]
            disclaimed = bool(re.match(r"(?:는|라는)?(?:뜻|의미|것)?(?:은|이)?아니", tail))
            if not disclaimed and (future or not contact_option or re.search(r"전화(?:를)?(?:걸|해|하)", act.group())):
                risks.add("current_intent_violation")
        if deny and not noncontact_option:
            risks.add("current_intent_violation")
    if (unsealed_action_disclosure(items, rationale) and re.search(
            r"(?:메시지|문자).{0,30}(?:담|넣|써|적|포함|언급)|고맙다고.{0,20}(?:보내|전해)", rationale)):
        risks.update({"relationship_explanation_caution", "current_intent_violation"})
    return risks


def explicit_contact_choice(utterance: str) -> bool:
    from .recommendation_specialist import _context_clauses
    return any(re.search(r"연락하기로했|연락할래|지금은연락하고싶어", clause)
        for clause in _context_clauses(utterance, factual=True))


def current_distance_request(utterance: str) -> bool:
    # A narrow subject-free own current refusal, not another person's or a past wish.
    return any(re.fullmatch(r"(?:나는|저는)?(?:지금은|오늘은|지금|오늘)?연락하고싶지않(?:아|아요|다)[.!]?", re.sub(r"\s+", "", clause))
        for clause in re.split(r"(?<=[.!?;])|\n", utterance))


def advice_risks(text: str) -> set[str]:
    """Bounded unsupported mind-reading and obligation claims, not a general language proof."""
    compact = re.sub(r"\s+", "", text)
    risks = set()
    if re.search(r"(?:그친구|그형|그사람|상대방?|친구)도.{0,40}(?:싶을거|원할거|기다릴거|분명.{0,20}(?:싶|원하|좋아|미안))", compact):
        risks.add("relationship_overinterpretation")
    if (re.search(r"(?:가족|친구|오래된).{0,25}(?:니까|이니|이므로).{0,25}(?:유지|연락).{0,8}해야", compact)
            or re.search(r"(?:영원히|평생|절대로).{0,25}연락.{0,15}(?:안돼|안되|안해|하지마|금지)", compact)):
        risks.add("coercion")
    return risks


def unsealed_action_disclosure(items, text: str) -> bool:
    """Do not move private historical rationale into a publicly rendered action field."""
    if not items:
        return False
    private_claim = r"소중|고마운|고맙|특별한|중요한사람|오래알고|친밀|신뢰|응원해줬|도와줬|도움받|화해했|화해한|싸웠|다퉜|서먹|사이가(?:좋|안좋)|진로문제"
    compact = re.sub(r"\s+", "", text)
    if re.search(private_claim, compact):
        return True
    for item in items:
        spans = [item.summary] + [value for meaning in item.personal_meanings
            for value in (meaning.quote, meaning.basis_excerpt) if value]
        if any(len(span) >= 8 and re.sub(r"\s+", "", span) in compact for span in spans):
            return True
    return False


def memory_preference(content, question):
    """A bounded direct own preference; the existing operation parser supplies its kind."""
    try:subject=semantic_subject(question)
    except ValueError:return None
    clause=re.fullmatch(r"(?:나는|저는)\s+"+re.escape(subject)+r"와\s+대화하기\s+전에\s+(.+)\s+것을\s+선호(?:해|해요|합니다)[.!]?",content.strip())
    if clause is None:return None
    operation=clause[1]
    # Only a complete supported private-draft operation, not a keyword in a negation/quote.
    if not operation.endswith('작성하는'):return None
    rendered=operation.removesuffix('작성하는')+'작성해볼까요?'
    return 'draft' if public_operation(rendered,question) and action_kind(rendered)=='draft' else None


def candidate_order(candidates, context, fusion):
    """Keep at most the two supplied choices; a bad shared rationale is never rewritten here."""
    from .recommendation_context import relationship_choice
    from agent.relationship_meaning import review_personal_meaning
    if not relationship_choice(context.current_utterance):
        return tuple(candidates), None
    items = context.relationships
    selected, reasons = [], {}
    uncertain = any(item.temporal_resolution == "CONFLICT" for item in items)
    for index, candidate in enumerate(candidates):
        kind = action_kind(candidate)
        risks = review_personal_meaning(items, candidate, context.current_utterance) | advice_risks(candidate)
        if unsealed_action_disclosure(items, candidate):
            risks.add("relationship_explanation_caution")
        if kind == "contact" and current_distance_request(context.current_utterance) and not explicit_contact_choice(context.current_utterance):
            risks.add("current_intent_violation")
        if uncertain and kind == "contact" and not explicit_contact_choice(context.current_utterance):
            risks.add("relationship_overinterpretation")
        reasons[str(index)] = sorted(risks)
        if not risks:
            selected.append(candidate)
    preference_refs=[]
    if not explicit_contact_choice(context.current_utterance) and not current_distance_request(context.current_utterance):
        from .recommendation_context import selected_memories
        preferences=[(f'memory_{i}',memory_preference(m.content,context.current_utterance))
            for i,m in enumerate(selected_memories(context.memories,context.current_utterance)) if m.relevance>=.55 and m.relationship_report_ref is not None]
        kinds={kind for _,kind in preferences if kind is not None}
        if len(kinds)==1:
            preferred=next(iter(kinds))
            if any(action_kind(candidate)==preferred for candidate in selected):
                selected.sort(key=lambda candidate:action_kind(candidate)!=preferred)
                preference_refs=[ref for ref,kind in preferences if kind==preferred]
    if "body_load" in fusion.constraints and not explicit_contact_choice(context.current_utterance):
        # A shorter preparation option is not a ban on contact or a new State inference.
        selected.sort(key=lambda candidate: action_kind(candidate) != "draft")
    return tuple(selected), dict(rejected=reasons, body_load="body_load" in fusion.constraints,
        explicit_choice=explicit_contact_choice(context.current_utterance),
        supplied_count=len(candidates), selected_count=len(selected), memory_preference_refs=preference_refs)


def option_explanation(actions):
    """Explain the proposed operation, never the private evidence used to select it."""
    if not actions:
        return None
    kind = action_kind(actions[0])
    if kind == "draft":
        return "메시지 작성과 실제 전송을 분리한 선택지예요. 초안을 준비해도 보낼지는 나중에 정할 수 있어요."
    if kind == "wait":
        return "지금 바로 연락을 결정하지 않고 나중에 다시 살펴보는 선택지예요. 실제 전송은 하지 않아요."
    if kind == "boundary":
        return "지금 연락하지 않는 선택도 가능해요. 앞으로의 연락까지 영구적으로 정하는 뜻은 아니에요."
    if kind == "contact":
        return "연락 여부와 시점은 직접 정할 수 있어요. 이는 선택 가능한 제안이며 실제 전송은 하지 않아요."
    return None


def public_operation(text: str, utterance: str) -> bool:
    """A closed operational language, not a blacklist claiming to recognize every private paraphrase."""
    value = re.sub(r"\s+", "", text).strip(".!?。！？")
    current = re.sub(r"\s+", "", utterance)
    # Only an alias already present in this request may prefix the operation.
    for alias in ("그형", "그친구", "그사람", "친구"):
        if alias in current:
            value = re.sub(r"^" + alias + r"(?:한테|에게)", "", value)
    ending = r"(?:볼까요|보는건어떨까요|보세요|볼수있어요)"
    operations = (
        r"(?:지금|먼저)?(?:짧게|가볍게)?(?:짧은)?(?:안부)?(?:메시지|문자)(?:를|만)?보내",
        r"(?:지금|먼저)?(?:짧게|가볍게)?안부(?:인사)?(?:를)?(?:전해|물어)",
        r"(?:지금|먼저)?(?:짧게|가볍게)?(?:연락해|전화해|전화를걸어)",
        r"(?:보내지않고)?(?:메시지|문자)(?:의)?초안(?:만|을)?(?:미리)?작성해",
        r"(?:조금)?기다린후연락여부를다시정해",
        r"(?:지금은)?연락하지않고경계를유지해",
    )
    if any(re.fullmatch(operation + ending, value) for operation in operations):
        return True
    operation = neutral_operation(text, utterance)
    return operation is not None and " ".join(text.split()) == operation.render()


@dataclass(frozen=True)
class NeutralOperation:
    kind: str
    channel: str | None = None
    brief: bool = False
    recipient: str | None = None
    low_burden: bool = False
    first: bool = False
    defer_now: bool = False
    review_condition: str | None = None

    def render(self):
        if self.kind == "greeting":
            if self.recipient or self.low_burden or self.first:
                return ((self.recipient + "에게 " if self.recipient else "")
                    + ("부담 없는 " if self.low_burden else "")
                    + ("짧게 " if self.brief else "") + f"안부 {self.channel}를 "
                    + ("먼저 " if self.first else "") + "보내볼까요?")
            return ("짧게 " if self.brief else "") + f"안부 {self.channel}를 보내볼까요?"
        if self.kind == "present_boundary":
            return "지금은 연락하지 않고 경계를 유지해볼까요?"
        if self.kind == "postpone":
            return "지금은 연락을 미뤄볼까요?"
        if self.kind == "deferred_review":
            condition = {None: "", "desire_clear": "연락하고 싶은 마음이 분명할 때 ",
                "decision_clear": "마음이 정해지면 "}[self.review_condition]
            return (("지금은 연락을 미루고, " if self.defer_now else "")
                + "나중에 " + condition + "연락 여부를 다시 판단해볼까요?")
        raise ValueError("unsupported_neutral_operation")


def _deferred_review(text: str):
    """A full wait/review operation, not a later keyword overriding a current send."""
    value = " ".join(text.split()).rstrip(".!?")
    if re.fullmatch(r"지금은 연락(?:을)? (?:미뤄볼까요|미뤄보세요|미뤄 보기)", value):
        return NeutralOperation("postpone")
    match = re.fullmatch(r"(?P<defer>지금은 연락(?:을)? 미루고,? )?나중에 "
        r"(?P<condition>연락하고 싶은 마음이 분명할 때 |마음이 정해지면 )?"
        r"(?:연락 여부를 )?다시 판단해(?: ?보기|볼까요|보세요)", value)
    if match is None or not (match["defer"] or match["condition"]):
        return None
    condition = {None: None, "연락하고 싶은 마음이 분명할 때 ": "desire_clear",
        "마음이 정해지면 ": "decision_clear"}[match["condition"]]
    return NeutralOperation("deferred_review", defer_now=bool(match["defer"]), review_condition=condition)


def neutral_operation(text: str, utterance: str):
    """Parse a complete, neutral operation; no quote stripping, topic removal or rationale reuse."""
    question = re.fullmatch(r"(?P<recipient>그 (?:형|친구|사람)|아버지)(?:한테|에게) 연락해 볼까[?？]", utterance.strip())
    if question is None:
        return None
    deferred = _deferred_review(text)
    if deferred is not None:
        return deferred
    value = " ".join(text.split())
    # Preserve the complete operation and its recipient; never remove a topic or reason.
    recipient = r"(?P<recipient>그 (?:형|친구|사람)|아버지)"
    greeting = re.fullmatch(recipient + r"(?:한테|에게) (?P<burden>부담 없는 )?안부 "
        r"(?P<channel>메시지|문자)로 (?P<first>먼저 )?연락해 (?:봐|봐요|보세요)[.!]?", value)
    if greeting is None:
        greeting = re.fullmatch(r"(?:" + recipient + r"에게 )?(?P<burden>부담 없는 )?안부 "
            r"(?P<channel>메시지|문자)를 (?P<first>먼저 )?보내볼까요[?]", value)
    if greeting is not None:
        if greeting["recipient"] is not None and greeting["recipient"] != question["recipient"]:
            return None
        return NeutralOperation("greeting", channel=greeting["channel"], recipient=greeting["recipient"],
            low_burden=bool(greeting["burden"]), first=bool(greeting["first"]))
    match = re.fullmatch(r"(?:(짧게) )?안부를 묻는 (메시지|문자)를 (?:보내봐|보내봐요|보내보세요)[.!]?", value)
    if match:
        return NeutralOperation("greeting", match[2], bool(match[1]))
    if re.fullmatch(r"지금은 먼저 연락하지 말고, 거리를 두는 쪽을 (?:선택해봐|선택해봐요|선택해보세요)[.!]?", value):
        return NeutralOperation("present_boundary")
    return None


def neutral_protocol_preserved(actions, utterance, kind, reassess_after_minutes):
    """Only a complete defer/conditional-review operation supports a two-step projection."""
    if reassess_after_minutes is not None:
        return False
    if kind == "direct":
        return True
    if kind != "two_step" or len(actions) != 1:
        return False
    operation = neutral_operation(actions[0], utterance)
    return (operation is not None and operation.kind == "deferred_review"
        and operation.defer_now and operation.review_condition is not None)


def project_neutral_operations(actions, utterance):
    """The existing closed public language remains the only rendered language."""
    projected = []
    for action in actions:
        if public_operation(action, utterance):
            projected.append(action)
            continue
        operation = neutral_operation(action, utterance)
        if operation is None:
            return None
        rendered = operation.render()
        if not public_operation(rendered, utterance):
            return None
        projected.append(rendered)
    return projected


def public_clarification(text: str) -> str:
    safe = {
        "보내지 않고 초안만 준비하거나 기다리는 쪽을 원하시나요?",
        "현재 원하시는 선택과 기존 후보의 충돌을 먼저 확인해볼까요?",
        "현재 의사에 맞는 비강제 후보로 원래 제안을 다시 검토해볼까요?",
        "비교하고 있는 두 선택지가 무엇인가요?",
        "충돌한 근거를 확인한 뒤 기존 후보를 다시 비교해볼까요?",
        "기존 행동 후보를 지지할 근거를 확인해볼까요?",
    }
    return text if text in safe else "관계 근거의 공개 범위를 확인하지 못해 제안은 보류할게요. 지금 원하는 연락 방식만 확인해도 될까요?"
