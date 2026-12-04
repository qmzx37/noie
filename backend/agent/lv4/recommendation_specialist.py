"""현재 의사를 우선하는 미연결 Recommendation Specialist입니다. 저장/실행은 하지 않습니다."""

from collections.abc import Callable
from datetime import timedelta
import json
import re

from pydantic import Field, StrictBool, model_validator

from agent.recommendation_context import recommendation_needed, related_memories
from agent.recommendation_schemas import RecommendationArguments
from agent.future_work_suggest import FutureWork
from .place_question import PlaceQuestion
from .object_question import ObjectQuestion
from agent.place_suggestion import PlaceSuggestion
from agent.joint_judgment import JointPlan
from agent.activity_question import ActivityQuestion

from .recommendation_context import RecommendationContext, related_relationship, relationship_choice, relationship_evidence_summary, relationship_labels, selected_memories
from .state_specialist import state_review_issues, fuse_state, with_fusion_summary, StateFusion
from .schemas import AgentOpinion, ContractModel, OpinionEvidence, OpinionRisk, ShortText, SpecialistInput, SuggestedAction, ReasoningCheck
from .specialist import SpecialistAgent
from .place_context import place_question, related_place, place_summary, current_preference_report
from .behavior_adapter import behavior_fields, related_behavior
from .relationship_advice import SemanticCandidate, SEMANTIC_VERSION, semantic_kind


class RecommendationDecision(ContractModel):
    """기존 추천 계약과 실제 사용한 opaque 근거 참조만 반환하는 reasoning boundary입니다."""

    recommendation: RecommendationArguments | None
    used_evidence_refs: list[ShortText] = Field(default_factory=list, max_length=12)
    needs_user_input: StrictBool = False
    input_question: ShortText | None = None
    semantic_profile: str | None = None
    future_work: FutureWork | None = None
    place_question: PlaceQuestion | None = None
    object_question: ObjectQuestion | None = None
    place_suggestion: PlaceSuggestion | None = None
    joint: JointPlan | None = None
    activity_question: ActivityQuestion | None = None
    candidate_exclusions: tuple[ShortText,...] = Field(default=(),max_length=2)
    candidate_reviews: tuple[dict,...] = Field(default=(),max_length=2)
    semantic_candidates: tuple[SemanticCandidate, ...] = Field(default=(), max_length=2)
    reasoning_checks: tuple[ReasoningCheck, ...] = Field(default=(), max_length=6)

    @model_validator(mode="after")
    def validate_refs(self) -> "RecommendationDecision":
        """같은 근거를 부풀려 중복 출력하지 않습니다."""
        if len(set(self.used_evidence_refs)) != len(self.used_evidence_refs):
            raise ValueError("근거 참조는 중복될 수 없습니다.")
        if self.reasoning_checks and (self.recommendation is None or self.needs_user_input or
                any((self.joint,self.future_work,self.place_suggestion,self.place_question,self.object_question,self.semantic_profile,self.activity_question))):
            raise ValueError('Argument mappings are limited to ordinary recommendation review')
        if self.joint is not None and (self.needs_user_input or self.input_question is not None or any((self.place_question,self.object_question,self.place_suggestion,self.future_work,self.semantic_profile))):
            raise ValueError('joint_decision_invalid')
        if self.activity_question is not None and (not self.needs_user_input or self.recommendation is not None or self.input_question is not None
                or any((self.joint,self.future_work,self.place_suggestion,self.place_question,self.object_question,self.semantic_profile))
                or self.used_evidence_refs!=['current']):raise ValueError('activity_question_decision_invalid')
        if self.needs_user_input and (self.recommendation is not None or (self.input_question is None and self.place_question is None and self.object_question is None and self.activity_question is None)):
            raise ValueError("필수 정보 질문은 추천 없이 명확한 질문으로 반환해야 합니다.")
        if not self.needs_user_input and self.input_question is not None:
            raise ValueError("질문은 needs_user_input과 함께 반환해야 합니다.")
        if self.place_question is not None and (not self.needs_user_input or self.input_question is not None
                or self.future_work is not None or self.semantic_profile is not None
                or set(self.used_evidence_refs) != {'current', *self.place_question.refs()}):
            raise ValueError('place_question_decision_invalid')
        if self.semantic_profile not in (None, SEMANTIC_VERSION) or (self.semantic_candidates and self.semantic_profile is None):
            raise ValueError("semantic_profile_invalid")
        if self.object_question is not None and (not self.needs_user_input or self.recommendation is not None
                or self.input_question is not None or self.place_question is not None or self.place_suggestion is not None
                or self.future_work is not None or self.semantic_profile is not None
                or set(self.used_evidence_refs)!={'current',*self.object_question.refs()}):
            raise ValueError('object_question_decision_invalid')
        if self.future_work is not None and (self.semantic_profile is not None
                or self.needs_user_input or self.used_evidence_refs != ["current"]
                or self.recommendation != self.future_work.arguments()):
            raise ValueError("future_work_decision_invalid")
        if self.place_suggestion is not None and (self.recommendation is not None or self.needs_user_input
                or self.input_question is not None or self.place_question is not None or self.future_work is not None
                or self.semantic_profile is not None or set(self.used_evidence_refs)!={'current',*self.place_suggestion.refs()}):
            raise ValueError('place_suggestion_decision_invalid')
        return self


def required_choice_question(text: str) -> str | None:
    """명백히 누락된 비교 대상만 확인합니다. 일반 상태 unknown은 질문 강제 사유가 아닙니다."""
    compact = re.sub(r"\s+", "", text)
    comparison = bool(re.search(r"둘중|두선택지|두곳|비교|다른선택지", compact))
    if not comparison:
        return None
    # 사용자가 대상 미제공을 직접 명시했으면 Memory로 선택지를 발명하지 않습니다.
    # '어느 쪽이 좋은지 모르겠다'는 대상 누락이 아닙니다. 직접 미제공/대상 unknown만 받습니다.
    missing = (re.search(r"(?:선택지|비교대상|다른선택지).{0,20}(?:말안|말하지않|안말|아직안)", compact)
               or re.search(r"(?:선택지|비교대상|다른선택지)(?:내용|이|가)?(?:아직)?(?:없어|모르)", compact))
    if missing:
        return "비교하고 있는 두 선택지가 무엇인가요?"
    # 단순 지시어 '둘'은 후보 이름이 아닙니다. 명시된 쌍이 있으면 추가 질문하지 않습니다.
    named_pair = re.search(r"\S+(?:할까|갈까|쉴까).+?(?:할까|갈까|쉴까)|\S+\s*(?:vs|또는|아니면|랑|하고|와|과)\s*\S+", text)
    if re.search(r"(?:이)?둘중(?:어디|어느|뭐|무엇|어떤)", compact) and not named_pair:
        return "비교하고 있는 두 선택지가 무엇인가요?"
    return None


def planned_duration_seconds(text: str) -> int:
    """기존 숫자 시간 guard에서 명백한 부정/과거/가정/시각 차이를 제외합니다. NLP parser는 아닙니다."""
    total = 0
    # 종료 시각의 '40분'을 소요 시간에 더하지 않습니다. 날짜/이동시간을 새로 계산하지 않습니다.
    # '2시간'의 '시'는 시각이 아니므로 분리하지 않습니다.
    text = re.sub(r"\d{1,2}\s*시(?!간)\s*(?:\d{1,2}\s*분)?(?:\s*[~\-]\s*(?:\d{1,2}\s*시(?!간)\s*)?\d{1,2}\s*분)?", "", text)
    # 절의 실제 위치를 보존해 같은 문장이 반복돼도 다른 절의 부정을 잘못 적용하지 않습니다.
    boundaries = list(re.finditer(r"[.!?;\n]|하지만|대신|말고|않고|아니라", text))
    start = 0
    for boundary in [*boundaries, None]:
        end = boundary.start() if boundary else len(text)
        clause = text[start:end]
        for match in re.finditer(r"(\d+)\s*(시간|분)", clause):
            before, after = clause[:match.start()], clause[match.end():]
            # 일정까지 남은 시간은 작업 duration이 아닙니다. 불명확한 가정은 충돌로 확정하지 않습니다.
            if re.match(r"\s*(?:뒤|후|전)", after):
                continue
            if re.search(r"어제|지난|과거", before) or re.search(r"했어|했었|했어요|했었어요|했습니다|하던", after):
                continue
            if re.search(r"않|안\s*(?:할|하|해)|(?:걸리|걸린|한다|한)다면|걸리면|대신|말고", after):
                continue
            # split으로 사라진 비교 접속사 바로 앞의 시간도 수행 후보로 세지 않습니다.
            if boundary and boundary.group() in {"대신", "말고", "않고", "아니라"}:
                continue
            total += int(match.group(1)) * (3600 if match.group(2) == "시간" else 60)
        start = boundary.end() if boundary else len(text)
    return total


def state_candidate_order(candidates: list[str], fusion: StateFusion, question: str) -> tuple[str, ...]:
    """Prioritize existing same-goal choices, without generating actions or judging goal importance."""
    original = tuple(candidates)
    compact = re.sub(r"\s+", "", question)
    committed = any(re.search(r"할거|하기로했|결정했|선택했|할래", clause)
        for clause in _context_clauses(question, factual=True))
    if (fusion.approach == "baseline" or committed
            or re.search(r"(?:정리|계획|분해|구현|개발|공부).{0,3}(?:말고|하지마|원치않)|할까.*쉴까|쉴까.*할까", compact)):
        return original
    goals = [word for word in ("NOIE", "코딩", "개발", "공부") if word in question]
    if not goals or not all(any(word in candidate for word in goals) for candidate in candidates):
        return original
    def profile(candidate):
        kind = ("organize" if re.search(r"정리|분해|나눠|나누|쪼개|목록|계획|우선순위", candidate) else
            "focus" if re.search(r"구현|수정|재현|복습|문제|풀어|읽어|학습|코딩|개발|공부", candidate) else "unknown")
        duration = planned_duration_seconds(candidate)
        bounded = bool(duration and duration <= 20 * 60) or bool(not duration and re.search(r"한\s*(?:개|가지|단계)|작은|짧게", candidate))
        return kind, duration, bounded
    profiles = {candidate: profile(candidate) for candidate in candidates}
    # A 20-minute short-start comparison heuristic, not a medical capability limit.
    # Explicit user duration/choices above remain outside this automatic ranking.
    selected = [candidate for candidate in candidates if not (
        fusion.constraints and profiles[candidate][1] > 20 * 60)]
    def rank(candidate):
        kind, duration, bounded = profiles[candidate]
        if fusion.approach == "reduce_load":
            return (kind != "organize", duration or float("inf"))
        if fusion.approach == "light_focus":
            return (not (kind == "focus" and bounded), duration or float("inf"))
        if fusion.approach == "gentle_start":
            return (duration or float("inf"), kind != "organize")
        return (kind != "focus",)
    return tuple(sorted(selected, key=rank))


def prioritize_state_candidates(recommendation: RecommendationArguments, fusion: StateFusion, question: str) -> RecommendationArguments | None:
    candidates = [recommendation.primary_action] + ([recommendation.alternative_action] if recommendation.alternative_action else [])
    ordered = state_candidate_order(candidates, fusion, question)
    if not ordered:
        return None
    if ordered == tuple(candidates):
        return recommendation
    # Retain the model rationale for Critic inspection; never hide an invalid reason.
    return RecommendationArguments(primary_action=ordered[0], alternative_action=ordered[1] if len(ordered) > 1 else None,
        rationale=recommendation.rationale, confidence=recommendation.confidence,
        recommendation_kind="tradeoff" if len(ordered) > 1 else "direct")


GOAL_WORDS = {"development": ("noie", "코딩", "개발", "프로그래밍"),
    "study": ("공부", "시험", "학습"), "assignment": ("과제",)}


def _context_clauses(text: str, *, factual: bool = False, nominal_subjects: tuple[str,...] = ()) -> list[str]:
    """Read bounded own current intent/constraints, not another person's or hypothetical context."""
    result = []
    own = {"나", "저", "내", "제", "오늘", "지금", "현재", "이번", "내일", "시간", "수업", "일정", "회의", "시험", "공부", "과제", "코딩", "개발", "정리", "목표",
        "오전", "아침", "저녁", "밤", "오전에", "아침에", "저녁에", "밤에", "구현", "재현"}
    own.update(nominal_subjects)
    for raw in re.split(r"(?<=[.!?;\n])|지만|는데", text):
        raw = re.sub(r"(?<![가-힣])한\s*시간(?=\s*(?:밖에|만|동안))", "1시간", raw)
        value = re.sub(r"\s+", "", raw).lower()
        subjects = [m.group(1) for m in re.finditer(r"(?:^|\s)([가-힣A-Za-z0-9_]+?)(?:가|는|은|이)(?=\s)", raw)
            if not (m.group(0).endswith('는') and any(raw[m.end():].lstrip().startswith(n) for n in nominal_subjects))]
        past_check = re.sub(r"하기로했|결정했|선택했", "", value)
        factual_check = re.sub(r"(?<!\d)\d{1,3}(?:분|시간)밖에없(?:어요|어|다|습니다)", "가용시간", value)
        if (any(s not in own for s in subjects) or re.search(r"친구|동료|그녀|만약|가정|어제|지난|예전에|했었|했어|있었", past_check)
                or (factual and re.search(r"[?？]|있다면|지도|수도|모르|것같|없어|없다|아니야|하지않|하진않", factual_check))):
            continue
        if value:
            result.append(value)
    return result


def contextual_candidate_order(candidates: list[str], fusion: StateFusion, context: RecommendationContext,
        evidence: list[OpinionEvidence]) -> tuple[tuple[str, ...], dict]:
    """Compose existing candidate rules with explicit context; no scores, new actions or DB reads."""
    question = context.current_utterance
    clauses = _context_clauses(question);facts = _context_clauses(question, factual=True)
    goals, priority = set(), []
    for clause in clauses:
        target = re.split(r"말고|대신", clause)[-1]
        if re.search(r"\d+(?:분|시간)(?:뒤|후).*(?:수업|일정|약속|회의|시험)", target) and not re.search(r"우선|목표|하고싶|추천|시작", target):
            continue
        for name, words in GOAL_WORDS.items():
            if any(word in target for word in words):
                goals.add(name)
                if any(re.search(re.escape(word) + r"(?:이|가|을|를)?(?:우선|목표|먼저|하고싶|진행하고싶)", target) for word in words):
                    priority.append(name)
    goal = priority[-1] if priority else next(iter(goals)) if len(goals) == 1 else None
    reported_goals=[]
    supplied_goal_refs={e.evidence_ref for e in evidence if e.source_type=='goal'}
    for index,item in enumerate(context.goals):
        if f'goal_{index}' not in supplied_goal_refs:continue
        names={name for name,words in GOAL_WORDS.items() if any(w in item.statement.lower() for w in words)}
        if len(names)==1 and (goal is None or goal in names):reported_goals.append((f'goal_{index}',next(iter(names))))
    if goal is None and len({name for _,name in reported_goals})==1:goal=reported_goals[0][1]
    budgets, constraint_refs = [], []
    budget_pattern = r"(?<!\d)(\d{1,3})(분|시간)(?:밖에없(?:어요|어|다|습니다)|(?:만|밖에).{0,16}(?:할수|가능|쓸수))"
    for clause in facts:
        for pattern in (r"(?<!\d)(\d{1,3})(분|시간)(?:뒤|후)(?:에)?(?:수업|일정|약속|회의|시험)(?:이|가)?(?:있|시작|예정)", budget_pattern):
            for match in re.finditer(pattern, clause):
                budgets.append(int(match[1]) * (60 if match[2] == "분" else 3600));constraint_refs.append("current")
    supplied = {e.evidence_ref: e for e in evidence}
    for index, item in enumerate(context.schedules):
        ref = f"schedule_{index}"
        if ref in supplied and item.start_at > context.reference_time:
            budgets.append(int((item.start_at-context.reference_time).total_seconds()));constraint_refs.append(ref)
        elif ref in supplied and item.start_at<=context.reference_time and item.end_at is not None and item.end_at>=context.reference_time:
            budgets.append(0);constraint_refs.append(ref)
    budget = min(budgets) if budgets else None
    ample = any(re.search(r"시간(?:이|은)?(?:넉넉|충분)", c) for c in facts)
    deadline = any(re.search(r"(?:오늘|내일)(?:까지|안에)?.*(?:제출|마감)|(?:제출|마감).*내일", c) for c in facts)
    period = next((match[1] for c in reversed(facts) if re.search(r"하고싶|선호|원해|할거", c)
        for match in [re.search(r"(오전|아침|저녁|밤)에", c)] if match), None)
    historical, preference_refs = [], []
    for index, item in enumerate(selected_memories(context.memories, question)):
        ref = f"memory_{index}";content = re.sub(r"\s+", "", item.content)
        if ref not in supplied or supplied[ref].summary != item.content or item.confidence is None or item.confidence < .5:
            continue
        match = re.fullmatch(r"(?:나는|저는)?(오전|아침|저녁|밤)에(공부|시험공부|NOIE개발|코딩)(?:하는것을|하기를)?선호(?:해|한다|합니다)[.!]?", content)
        if match and (goal is None or any(w in match[2].lower() for w in GOAL_WORDS[goal])):
            historical.append(match[1]);preference_refs.append(ref)
    conflicts = []
    if period is not None and any(p != period for p in historical):
        conflicts.append("current_over_history")
    preferred = period or (historical[0] if historical and len(set(historical)) == 1 else None)
    if len(set(historical)) > 1 and period is None:
        conflicts.append("preference_uncertain")
    selected_duration = next((planned_duration_seconds(re.sub(r"하기로했|결정했|선택했", "할거", c)) for c in facts
        if re.search(r"할거|하기로했|결정했|선택했|할래", c) and not re.search(budget_pattern, c)
        and planned_duration_seconds(re.sub(r"하기로했|결정했|선택했", "할거", c))), None)
    from agent.recommendation_intent import operation_attitudes
    attitudes=operation_attitudes(question,{word:(word,) for word in ("정리", "계획", "분해", "구현", "개발", "공부")})
    rejected=[(word,item.quote) for word,item in attitudes.items() if item.kind=='forbid'
        and not (word=='공부' and re.search(r'(?:오전|아침|저녁|밤)(?:에는|에)공부하지마',item.quote))]
    rejected_periods = [p for c in clauses for p in ("오전", "아침", "저녁", "밤")
        if re.search(p + r"(?:에는|은|는|에)?(?:말고|원치않|공부하지마)", c)]
    reasons = {str(i): [] for i in range(len(candidates))};eligible = []
    for index, candidate in enumerate(candidates):
        compact = re.sub(r"\s+", "", candidate).lower();duration = planned_duration_seconds(candidate)
        why = reasons[str(index)]
        if any(word in compact for word, _ in rejected):
            why.append("declined")
        if goal is not None and not any(word in compact for word in GOAL_WORDS[goal]):
            why.append("other_goal")
        if budget is not None and (not duration or duration > budget):
            why.append("duration_unknown" if not duration else "over_time")
        candidate_period = re.search(r"(오전|아침|저녁|밤)에", compact)
        if candidate_period and candidate_period[1] in rejected_periods:
            why.append("declined_period")
        if period is not None and candidate_period and candidate_period[1] != period:
            why.append("current_period_conflict")
        if not why:
            eligible.append(candidate)
    if selected_duration is not None and budget is not None and selected_duration > budget:
        conflicts.append("choice_time_conflict");eligible = []
    state_question = re.sub(r"\d+\s*(?:분|시간)", "", question) if budget is not None and selected_duration is None else question
    ordered = state_candidate_order(eligible, fusion, state_question)
    if ample and ordered:
        # Keep a longer existing option as an explicit tradeoff, never silently make it mandatory.
        ordered += tuple(c for c in eligible if c not in ordered)
    if selected_duration is not None:
        ordered = tuple(sorted(eligible, key=lambda c: planned_duration_seconds(c) != selected_duration))
        if fusion.constraints:
            conflicts.append("state_vs_choice")
    else:
        if deadline and goal == "assignment":
            ordered = tuple(sorted(ordered, key=lambda c: not re.search(r"제출|마무리|핵심", c)))
            if fusion.constraints:
                conflicts.append("state_vs_deadline")
        if preferred is not None:
            ordered = tuple(sorted(ordered, key=lambda c: preferred + "에" not in re.sub(r"\s+", "", c)))
    for i, candidate in enumerate(candidates):
        if candidate in ordered:
            reasons[str(i)].append("primary" if candidate == ordered[0] else "alternative")
        elif not reasons[str(i)]:
            reasons[str(i)].append("state_burden")
    unknown = ["value"]
    if preferred is None:unknown.append("preference")
    if goal is None:unknown.append("goal")
    if budget is None:unknown.append("available_time")
    if deadline:unknown.append("deadline_time")
    trace = dict(goal=goal,budget_seconds=budget,state=list(fusion.constraints),transitions=list(fusion.reassessed_axes),
        goal_refs=[ref for ref,name in reported_goals if name==goal],
        preference_refs=preference_refs,constraint_refs=list(dict.fromkeys(constraint_refs)),conflicts=conflicts,unknown=unknown,reasons=reasons)
    return ordered, trace


def single_clarification(text: str) -> str:
    """첫 질문만 보존합니다. 새 질문이나 인물 정보는 발명하지 않습니다."""
    match = re.search(r"[^?？]*[?？]", text)
    return match.group().strip() if match else text


def unnecessary_relationship_question(utterance: str, question: str) -> bool:
    """임시 표현으로 가능한 선택에 붙인 명백한 인물 탐색 질문만 검토합니다."""
    if required_choice_question(utterance) or re.search(r"기억해|구분해|누구인지", utterance):
        return False
    # '그 형'만 있는 지시어는 해결하지 않습니다. 필요한 경우 최소 질문을 허용합니다.
    described = re.search(r"(?:그날|헬스장|같은\s*과|카페|지나가다).{0,35}(?:형|선배|사람)", utterance)
    return bool(described and re.search(r"누구|어떤\s*관계|친한\s*사이|자주\s*만날", question))


def current_only_request(text: str, reference_time) -> bool:
    """호출 전 명시적 목표/가용시간만 쓰는 좁은 분기입니다. 실패/모델 참조로 선택하지 않습니다."""
    if not recommendation_needed(text) or reference_time is None:
        return False
    if re.search(r"피곤|피로|집중|의욕|동기|불안|긴장|졸|수면|잠|몸|신체|에너지|체력|머리|인지|혼란|스트레스|기분|감정|상태|회복|쉬었|쉬고|기억|기록|과거|지난|어제|예전|선호|취향|친구|관계|약속|일정|수업|회의", text):
        return False
    fusion = fuse_state(None, reference_time=reference_time, current_utterance=text)
    if fusion.constraints or fusion.strengths or fusion.transitions:
        return False
    context = RecommendationContext(current_utterance=text, reference_time=reference_time)
    _, selection = contextual_candidate_order([], fusion, context, prepare_evidence(context))
    return selection["budget_seconds"] is not None and any(word in text.lower()
        for words in GOAL_WORDS.values() for word in words)


def candidate_contract(decision,used,question):
    if decision.future_work is not None:return 'future_work'
    if decision.place_suggestion is not None:return 'place_suggestion'
    if decision.semantic_profile is not None:return 'relationship_semantic'
    if relationship_choice(question) or any(e.source_type in {'place','object','relationship'} for e in used):return None
    from agent.behavior_specialist import BehaviorSpecialist
    from agent.behavior_schemas import BehaviorContext
    # Attributed reports have a separate source-bound projection, not Suggest syntax.
    if any(b.status=='performed' for b in BehaviorSpecialist().analyze(BehaviorContext(current_utterance=question)).behaviors):return None
    return 'bounded_behavior'


def state_context_requested(question: str) -> bool:
    """Share the existing evidence consumer boundary with provider selection."""
    return place_question(question) or any(word in question for word in (
        "개발", "공부", "운동", "쉬", "피곤", "잠", "집중", "뭐부터", "뭘 해야", "할 일"))


def schedule_context_requested(question: str) -> bool:
    # 관계 선택의 신체 상태 참고가 곧 일정 조회 요청은 아닙니다.
    temporal=any(word in question for word in ('약속','일정','수업','회의','시간','시각')) or planned_duration_seconds(question)>0
    if relationship_choice(question):return temporal
    return state_context_requested(question) or "약속" in question or "일정" in question


def prepare_evidence(context: RecommendationContext) -> list[OpinionEvidence]:
    """현재 질문과 관련된 소량 입력만 사용하며 전체 자료로 fallback하지 않습니다."""
    result = [OpinionEvidence(source_type="utterance", evidence_ref="current", summary=context.current_utterance)]
    now, question = context.reference_time, context.current_utterance
    from .goal_context import related,requested
    for index,item in enumerate(context.goals):
        if requested(question) and related(item.statement,question) and item.reported_at<=now:
            result.append(OpinionEvidence(source_type='goal',evidence_ref=f'goal_{index}',summary=item.summary(),
                observed_at=item.reported_at,interpretation=True,relevance=1.0))
    for index,item in enumerate(context.objects):
        from .object_context import named,question_reference
        if named(item.label,question) or question_reference(item,question) is not None:
            result.append(OpinionEvidence(source_type='object',evidence_ref=f'object_{index}',summary=item.summary,interpretation=True,relevance=1.0))
    # 장소 선택에서도 신선한 상태 관찰을 참고하되 장소에서 상태를 역으로 추론하지 않습니다.
    if state_context_requested(question) and context.state_opinion is not None and context.state_opinion.result_status not in {"ERROR", "NOT_RUN"}:
        for index, item in enumerate(context.state_opinion.evidence[:3]):
            # 원문 Behavior evidence는 내부 provenance이며 모델에 재전송하지 않습니다.
            if item.source_type != "state" or (item.evidence_ref or "").startswith("behavior_"):
                continue
            if ((item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"} and item.observed_at is None)
                    or (item.observed_at is not None and now-timedelta(minutes=120) <= item.observed_at <= now)) and "현재 상태 종합에서 제외" not in item.summary:
                result.append(item.model_copy(update={"evidence_ref": item.evidence_ref if item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"} else f"state_{index}"}))
    if context.state_opinion is not None and context.state_opinion.result_status not in {"ERROR", "NOT_RUN"}:
        for item in context.state_opinion.evidence:
            fields = behavior_fields(item)
            if fields is None or not related_behavior(fields["action"], question):
                continue
            if item.observed_at is not None and not now-timedelta(minutes=120) <= item.observed_at <= now:
                continue
            result.append(item)
    for index, item in enumerate(selected_memories(context.memories, question)):
        # 기존 retrieval의 .55 / Top-K 4는 변경하지 않습니다. 질문 주제가 없으면 개인 Memory는 제외합니다.
        if item.relevance >= 0.55 and (item.observed_at is None or item.observed_at <= now):
            result.append(OpinionEvidence(source_type="memory", evidence_ref=f"memory_{index}", summary=item.content, observed_at=item.observed_at, interpretation=True, relevance=item.relevance))
    horizon = timedelta(hours=24 if "내일" in question or ("지금" not in question and any(word in question for word in ("오늘", "하루"))) else 2)
    for index, item in enumerate(context.schedules):
        if item.relevance >= 0.55 and schedule_context_requested(question) and item.start_at <= now+horizon and (item.start_at >= now or (item.end_at is not None and item.end_at >= now)):
            summary = f"{item.title[:120]}; start_at={item.start_at.isoformat()}; end_at={item.end_at.isoformat() if item.end_at else 'unknown'}"
            result.append(OpinionEvidence(source_type="schedule", evidence_ref=f"schedule_{index}", summary=summary, relevance=item.relevance))
    for index, item in enumerate(context.relationships):
        # Bridge도 이 경계를 재사용하므로 무관한 과거 관계는 LLM 전송 전에 제외됩니다.
        if item.relevance >= 0.55 and related_relationship(item, question) and (item.observed_at is None or item.observed_at <= now):
            result.append(OpinionEvidence(source_type="relationship", evidence_ref=f"relationship_{index}", summary=relationship_evidence_summary(item), observed_at=item.observed_at, interpretation=True, relevance=item.relevance))
    # 장소는 질문 관련 관찰만 전달합니다. 방문을 선호/감정/관계로 바꾸지 않습니다.
    for index, item in enumerate(context.places):
        if item.preference_status == 'conflict' and current_preference_report(item, question):
            continue
        if item.relevance < 0.55 or not related_place(item, question) or item.created_at > now or (item.occurred_at is not None and item.occurred_at > now):
            continue
        when = item.occurred_at or item.created_at
        if item.kind == "context" and when < now-timedelta(minutes=120):
            continue
        if item.kind == "visit" and item.report is None and when < now-timedelta(hours=24):
            continue
        summary = place_summary(item)
        result.append(OpinionEvidence(source_type="place", evidence_ref=f"place_{index}", summary=summary, observed_at=when, interpretation=True, relevance=item.relevance))
    return result


class RecommendationSpecialist(SpecialistAgent):
    """판단 함수를 주입받습니다. 생성/import/등록만으로 OpenAI를 호출하지 않습니다."""

    def __init__(self, reasoner: Callable[[RecommendationContext, list[OpinionEvidence]], RecommendationDecision], *, product_state_evaluation: bool = False) -> None:
        """테스트 fake 또는 명시적인 OpenAI adapter를 사용하며 새 prompt 판단 규칙을 복제하지 않습니다."""
        super().__init__("recommendation", "최소 관련 근거를 참고해 사용자 선택 후보를 제안")
        if not callable(reasoner):
            raise TypeError("명시적인 recommendation reasoner가 필요합니다.")
        self._reasoner = reasoner
        if type(product_state_evaluation) is not bool:
            raise TypeError("product_state_evaluation은 bool이어야 합니다.")
        self._product_state_evaluation = product_state_evaluation

    def _run(self, request: SpecialistInput) -> AgentOpinion:
        """불필요한 추천은 reasoning 전에 중단하고 실제 참조 근거만 opinion에 남깁니다."""
        if not isinstance(request, RecommendationContext):
            raise TypeError("RecommendationContext가 필요합니다.")
        if not recommendation_needed(request.current_utterance):
            return AgentOpinion(agent_name="recommendation", conclusion="현재 결정과 발화를 존중하며 추가 추천하지 않습니다.", confidence=None, result_status="NO_RECOMMENDATION")
        evidence = prepare_evidence(request)
        conflicts = [item for item in request.places if item.preference_status == 'conflict'
            and related_place(item, request.current_utterance) and not current_preference_report(item, request.current_utterance)]
        if conflicts:
            return AgentOpinion(agent_name='recommendation',
                conclusion='충돌한 근거를 확인한 뒤 기존 후보를 다시 비교해볼까요?',
                confidence=None, evidence=[item for item in evidence if item.source_type in {'utterance','place'}],
                risks=[OpinionRisk(code='place_report_conflict', summary='동명 장소와 선호 변화를 임의로 구분하지 않습니다.')],
                needs_user_input=True, result_status='NEEDS_INPUT')
        # reasoner에게도 필터링에서 제외한 원래 개인 context를 넘기지 않습니다.
        state_evidence = [item for item in evidence if item.source_type == "state"]
        state = request.state_opinion
        projected_state = None
        if state is not None and state_evidence:
            # 결론에 제외된 과거 상태가 섞였다면 원래 결론도 전송하지 않습니다.
            conclusion = state.conclusion if len(state_evidence) == len(state.evidence) else "선택된 상태 관찰만 참고하며 제외된 관찰로 현재 상태를 단정하지 않습니다."
            projected_state = AgentOpinion(agent_name="state", conclusion=conclusion, confidence=state.confidence, evidence=state_evidence, needs_user_input=state.needs_user_input, result_status=state.result_status)
        minimized = RecommendationContext(current_utterance=request.current_utterance, reference_time=request.reference_time, state_opinion=projected_state)
        fusion = fuse_state(projected_state, reference_time=request.reference_time, current_utterance=request.current_utterance)
        if projected_state is not None:
            minimized = minimized.model_copy(update={"state_opinion": with_fusion_summary(projected_state, fusion)})
        available = {item.evidence_ref: item for item in evidence}
        minimized._relationship_targets = {
            f"relationship_{index}": tuple(relationship_labels(item, request.current_utterance))
            for index, item in enumerate(request.relationships[:3]) if f"relationship_{index}" in available
        }
        decision = self._reasoner(minimized, list(evidence))
        if not isinstance(decision, RecommendationDecision):
            raise TypeError("RecommendationDecision이 필요합니다.")
        decision = RecommendationDecision.model_validate(decision.model_dump())
        if any(ref not in available for ref in decision.used_evidence_refs):
            raise ValueError("전달하지 않은 근거를 사용할 수 없습니다.")
        if decision.joint is not None:
            from agent.joint_judgment import opinion_stamp
            selected={'current',*(ref for choice in decision.joint.choices for ref in choice.refs())}
            if decision.recommendation is None or not selected<=set(decision.used_evidence_refs):raise ValueError('joint_source_coverage')
            args=decision.recommendation
            opinion=AgentOpinion(agent_name='recommendation',conclusion=args.primary_action,confidence=args.confidence,
                candidate_contract='joint',
                evidence=list(available.values()),suggested_actions=[dict(type='recommendation',intent='suggest_recommendation',mode='suggest',summary=s)
                    for s in (args.primary_action,args.alternative_action) if s],result_status='OK')
            if decision.joint.comparison or decision.candidate_reviews:
                from agent.joint_judgment import assessments
                reviews=decision.candidate_reviews or assessments(decision.joint,{ref:{'domain':e.source_type} for ref,e in available.items()})
                trace=json.dumps(reviews,
                    ensure_ascii=False,separators=(',',':'))
                opinion=opinion.model_copy(update={'evidence':[*opinion.evidence,*[
                    OpinionEvidence(source_type='opinion',evidence_ref=f'recommendation_rationale_{i//500}',
                        summary=args.rationale[i:i+500],interpretation=True) for i in range(0,len(args.rationale),500)]],
                    'risks':[OpinionRisk(code='candidate_comparison',summary=trace[i:i+500]) for i in range(0,len(trace),500)]})
            if decision.candidate_exclusions:
                opinion=opinion.model_copy(update={'risks':[*opinion.risks,OpinionRisk(code='candidate_exclusion',
                    summary=json.dumps(decision.candidate_exclusions,ensure_ascii=False))]})
            return opinion.model_copy(update={'risks':[*opinion.risks,OpinionRisk(code='joint_source_contract',summary=opinion_stamp(opinion))]})
        if self._product_state_evaluation and any(available[ref].source_type == "state" for ref in decision.used_evidence_refs):
            raise ValueError("candidate_model_state_ref_not_supplied")
        # adapter 밖에서 주입된 일반 조언도 명백한 대상 누락을 숨길 수 없게 계약을 검사합니다.
        if required_choice_question(request.current_utterance) and not decision.needs_user_input:
            raise ValueError("누락된 비교 대상에는 행동 추천 대신 필수 질문이 필요합니다.")
        if decision.needs_user_input:
            if "current" not in decision.used_evidence_refs:
                raise ValueError("필수 정보 질문도 현재 발화에 근거해야 합니다.")
            question = (decision.place_question.render(request.current_utterance,{ref:available[ref].summary for ref in decision.place_question.refs()})
                if decision.place_question is not None else decision.input_question)
            if decision.object_question is not None:
                question=decision.object_question.render(request.current_utterance,{ref:available[ref].summary for ref in decision.object_question.refs()},
                    {f'object_{i}':item.label for i,item in enumerate(request.objects)})
            if decision.activity_question is not None:question=decision.activity_question.render(request.current_utterance)
            if any(marker in question for marker in ("무조건", "너는 항상", "반드시 해야", "이번 주 못 했으니", "그래도 개발해")):
                raise ValueError("강제 질문은 반환하지 않습니다.")
            return AgentOpinion(agent_name="recommendation", conclusion=single_clarification(question), confidence=None, evidence=[available[ref] for ref in decision.used_evidence_refs], risks=[OpinionRisk(code="insufficient_context", summary="선택 제안 전에 필수 정보가 필요합니다.")], needs_user_input=True, result_status="NEEDS_INPUT")
        if decision.place_suggestion is not None:
            recommendation=decision.place_suggestion.arguments({ref:available[ref].summary for ref in decision.place_suggestion.refs()})
        elif decision.recommendation is None:
            return AgentOpinion(agent_name="recommendation", conclusion="현재 입력에는 추가 추천을 제시하지 않습니다.", confidence=None, result_status="NO_RECOMMENDATION")
        else:recommendation = decision.recommendation
        semantic = decision.semantic_candidates
        if decision.semantic_profile is not None:
            from .relationship_advice import semantic_target_refs
            targets = semantic_target_refs(minimized, evidence)
            texts = [c.render(request.current_utterance) for c in semantic]
            if (not texts or texts != [recommendation.primary_action] + ([recommendation.alternative_action] if recommendation.alternative_action else [])
                    or any(c.target_ref not in decision.used_evidence_refs or c.target_ref not in targets for c in semantic)
                    or recommendation.recommendation_kind != semantic_kind(semantic) or recommendation.reassess_after_minutes is not None):
                raise ValueError("semantic_recommendation_mismatch")
        # 명백한 회피 문장만으로 된 후보는 성공으로 위장하지 않습니다. 새 후보/재호출 fallback은 없습니다.
        generic = re.sub(r"[\s.!?。！？]", "", recommendation.primary_action)
        if generic in {"상황에따라다릅니다", "장단점을생각해보세요", "본인이원하는걸선택하세요"}:
            raise ValueError("선택 지원 없는 일반론만 후보로 반환할 수 없습니다.")
        if "current" not in decision.used_evidence_refs:
            raise ValueError("추천은 현재 발화를 근거로 삼아야 합니다.")
        if not self._product_state_evaluation and "body_source" in available and "body_source" not in decision.used_evidence_refs:
            raise ValueError("body_source_reference_missing")
        if not self._product_state_evaluation and "emotion_source" in available and "emotion_source" not in decision.used_evidence_refs:
            raise ValueError("emotion_source_reference_missing")
        if not self._product_state_evaluation and "cognitive_source" in available and "cognitive_source" not in decision.used_evidence_refs:
            raise ValueError("cognitive_source_reference_missing")
        if any(item.source_type == "schedule" for item in evidence) and not any(available[ref].source_type == "schedule" for ref in decision.used_evidence_refs):
            raise ValueError("명확한 관련 일정 제약을 누락한 추천입니다.")
        candidates = [recommendation.primary_action] + ([recommendation.alternative_action] if recommendation.alternative_action else [])
        if self._product_state_evaluation and state_review_issues(" ".join([*candidates, recommendation.rationale]),
                request.current_utterance, None, reference_time=request.reference_time):
            raise ValueError("candidate_state_claim_not_current_grounded")
        ordered, selection = contextual_candidate_order(candidates, fusion, request, evidence)
        from .relationship_advice import candidate_order
        ordered, relationship_selection = candidate_order(ordered, request, fusion)
        if relationship_selection is not None:
            if not set(relationship_selection['memory_preference_refs'])<=set(decision.used_evidence_refs):
                raise ValueError('relationship_preference_reference_missing')
            selection["relationship_options"] = relationship_selection
        if semantic and ordered:
            by_text = {c.render(request.current_utterance): c for c in semantic}
            selection["semantic_profile"] = SEMANTIC_VERSION
            selection["semantic_candidates"] = [{"choice":by_text[text].model_dump(mode="json"),
                "candidate_id":by_text[text].identity(request.current_utterance),"rendered":text} for text in ordered]
        product_refs = [item.evidence_ref for item in state_evidence if item.evidence_ref in fusion.evidence_refs] if self._product_state_evaluation else []
        if self._product_state_evaluation:
            selection["product_state_refs"] = product_refs
            selection["model_evidence_refs"] = list(decision.used_evidence_refs)
        refs = list(dict.fromkeys([*decision.used_evidence_refs, *selection["preference_refs"], *selection["constraint_refs"]]))
        decision = RecommendationDecision.model_validate({**decision.model_dump(), "used_evidence_refs": refs})
        selection_text = json.dumps(selection, ensure_ascii=False, separators=(",", ":"))
        selection_notes = [OpinionRisk(code="contextual_selection", summary=selection_text[i:i+500]) for i in range(0, len(selection_text), 500)]
        if not ordered:
            question = ("보내지 않고 초안만 준비하거나 기다리는 쪽을 원하시나요?" if relationship_selection is not None
                else "현재 목표와 시간·상태 제약에 맞는 기존 후보나 소요 시간을 확인해볼까요?")
            return AgentOpinion(agent_name="recommendation", conclusion=question,
                confidence=None, evidence=[available[ref] for ref in dict.fromkeys([*decision.used_evidence_refs, *product_refs])],
                risks=selection_notes, needs_user_input=True, result_status="NEEDS_INPUT")
        if ordered != tuple(candidates):
            recommendation = RecommendationArguments.model_validate({**recommendation.model_dump(),
                "primary_action": ordered[0], "alternative_action": ordered[1] if len(ordered)>1 else None,
                "recommendation_kind": "tradeoff" if len(ordered)>1 else "direct"})
        text = " ".join(value for value in (recommendation.primary_action, recommendation.alternative_action, recommendation.rationale) if value)
        # 명백한 강제 표현의 보수적 방어선일 뿐 모든 자연어 의미를 검증하는 Critic은 아닙니다.
        if any(marker in text for marker in ("무조건", "너는 항상", "반드시 해야", "이번 주 못 했으니", "그래도 개발해")):
            raise ValueError("강제/죄책감 기반 추천은 반환하지 않습니다.")
        choices = [recommendation.primary_action] + ([recommendation.alternative_action] if recommendation.alternative_action else [])
        # 명시적 숫자 시간만 보수적으로 검증합니다. 이동시간이나 언급되지 않은 작업 소요는 추론하지 않습니다.
        upcoming = [item for item in request.schedules if item.start_at > request.reference_time and any(e.summary.startswith(item.title[:120] + ";") for e in evidence if e.source_type == "schedule")]
        if upcoming:
            available_seconds = min((item.start_at-request.reference_time).total_seconds() for item in upcoming)
            for choice in choices:
                stated_seconds = planned_duration_seconds(choice)
                if stated_seconds > available_seconds:
                    raise ValueError("명시된 제안 시간이 가까운 일정 시작을 초과합니다.")
        used = [available[ref] for ref in dict.fromkeys([*decision.used_evidence_refs, *product_refs])]
        # 현재 발화만 사용한 관계 선택도 이유를 검토합니다. 개인 context를 새로 조회/전송하지 않습니다.
        if (state_review_issues(recommendation.rationale, request.current_utterance, request.state_opinion, reference_time=request.reference_time)
                or any(item.source_type == "relationship" for item in evidence) or relationship_choice(request.current_utterance)
                or re.search(r"관계|사이|서먹|친밀|갈등|화해|신뢰|실명|본명|동일인|정체", recommendation.rationale)):
            # 이유는 검토 대상 해석입니다. 600자 계약을 두 조각으로 보존하고 사실로 승격하지 않습니다.
            used.extend(OpinionEvidence(source_type="opinion", evidence_ref=f"recommendation_rationale_{index//500}",
                summary=recommendation.rationale[index:index+500], interpretation=True)
                for index in range(0, len(recommendation.rationale), 500))
        risks = list(selection_notes)
        if any(item.source_type in {"memory", "relationship"} for item in used):
            risks.append(OpinionRisk(code="historical_evidence", summary="과거 해석/사용자 진술은 참고 근거이며 현재 사실이나 상대 의도의 확정이 아닙니다."))
        if request.state_opinion is not None and request.state_opinion.result_status == "NEEDS_INPUT":
            risks.append(OpinionRisk(code="partial_state", summary="상태 관찰이 일부 부족합니다. 누락된 상태를 추론하지 않습니다."))
        if len(used) == 1:
            risks.append(OpinionRisk(code="limited_context", summary="개인 근거 없이 현재 발화만 참고한 제안입니다."))
        from .critic_arguments import bind_checks
        return AgentOpinion(
            agent_name="recommendation", conclusion=recommendation.primary_action, confidence=recommendation.confidence,
            rationale_for_review=recommendation.rationale,
            reasoning_checks=bind_checks(decision.reasoning_checks,candidates,ordered),
            candidate_contract=candidate_contract(decision,used,request.current_utterance),
            evidence=used, risks=risks, suggested_actions=[SuggestedAction(type="recommendation", intent="suggest_recommendation", mode="suggest", summary=choice) for choice in choices],
        )
