"""State Agent v0.1: 관찰을 나란히 정리하며 원인/성격/행동을 추론하지 않습니다."""

import json
import re
from dataclasses import dataclass
from datetime import timedelta

from .schemas import AgentOpinion, OpinionEvidence, OpinionRisk, SpecialistInput
from .specialist import SpecialistAgent
from .state_context import StateContext


# 독립 축을 일관된 순서로 출력합니다. 합산 점수나 다른 domain 축 변환은 없습니다.
AXES = {
    "emotion": ("F", "A", "D", "J", "C", "G", "T", "R"),
    "body": ("fatigue", "sleepiness", "energy", "hunger", "physical_tension", "discomfort"),
    "cognitive": ("focus", "mental_load", "motivation", "uncertainty", "clarity"),
}
LABELS = {
    "F": "공포", "A": "분노", "D": "우울", "J": "기쁨", "C": "호기심", "G": "욕구", "T": "긴장", "R": "안정",
    "fatigue": "피로", "sleepiness": "졸림", "energy": "신체 에너지", "hunger": "허기",
    "physical_tension": "신체 긴장", "discomfort": "불편감", "focus": "집중", "mental_load": "인지 부담",
    "motivation": "동기", "uncertainty": "불확실성", "clarity": "명료함",
}


def review_state_axes(opinion):
    """기존 Critic의 명시적 축 읽기를 후보별 검토에서도 재사용합니다."""
    result={}
    if opinion is not None:
        for item in opinion.evidence:
            if item.source_type!='state' or '현재 상태 종합에서 제외' in item.summary:continue
            for axis,value in re.findall(r'\b(fatigue|energy|physical_tension|focus|motivation|D)=(0(?:\.\d+)?|1(?:\.0+)?)(?=,|;|\s|$)',item.summary):
                number=float(value)
                if axis not in result:result[axis]=number
                elif result[axis]!=number:result[axis]=None
    return result


def explicit_state_claim_issues(text,current_utterance,state):
    """기존 Critic의 동일한 bounded claim 계약입니다. 새 축/표현을 추출하지 않습니다."""
    claims=(
        ('fatigue',r'몸이피곤|몸이피로|피곤하니|피로하니',r'피곤|피로'),
        ('energy',r'에너지가높|몸상태가좋|활력이높',r'에너지가높|몸상태가좋|활력이높'),
        ('physical_tension',r'신체긴장이높|몸이긴장',r'몸이긴장|신체긴장'),
        ('D',r'우울하니|우울한상태',r'우울'),
        ('motivation',r'의욕이낮|동기가낮',r'의욕이낮|동기가낮'))
    axes=review_state_axes(state);compact=re.sub(r'\s+','',text);current=re.sub(r'\s+','',current_utterance)
    missing=[];contradictions=[]
    for axis,claim,support in claims:
        if not re.search(claim,compact) or re.search(support,current):continue
        value=axes.get(axis)
        if value is None:missing.append(axis)
        elif (axis=='motivation' and value>=.7) or (axis!='motivation' and value<.4):contradictions.append(axis)
    return missing,contradictions


def state_claim_issues(text: str, current_utterance: str, state: AgentOpinion | None) -> set[str]:
    """Review bounded explicit claims, never extract new scores or rewrite recorded observations."""
    patterns = (
        ("fatigue", "low", r"안피곤(?:해|하|한)?|피곤하지않|피곤하진않"),
        ("fatigue", "high", r"(?:몸이)?피곤(?:해|하|한)|피로하"),
        ("focus", "low", r"집중(?:력)?(?:이|은|도)?(?:잘)?(?:안돼|안되|되지않|못해|못하|낮)"),
        ("focus", "high", r"집중(?:력)?(?:이|은|도)?(?:잘(?:돼|되)|높)"),
        ("R", "low", r"안정적이지않|안정되지않"),
        ("R", "high", r"안정(?:적|됐|돼|되어|된상태)"),
    )
    past = r"어제|그제|지난(?:주|달|해)|예전에|과거에|\d+(?:일|주|개월|년)전"
    def claims(value, *, source):
        for raw in re.split(r"(?<=[.!?;\n])|지만|는데", value):
            clause = re.sub(r"\s+", "", raw)
            own = {"나", "저", "내", "제", "오늘", "지금", "현재", "요즘", "이제", "몸", "마음", "집중", "집중력", "상태", "동기", "의욕", "감정", "신체"}
            positions = [match.start() for match in re.finditer(r"\S", raw)]
            if re.search(r"만약|가정", clause):
                continue
            found = []
            for axis, level, pattern in patterns:
                for match in re.finditer(pattern, clause):
                    # Inspect only subjects before this claim, not later explanatory nouns.
                    lead = raw[:positions[match.start()]]
                    subjects = re.findall(r"(?:^|\s)([가-힣A-Za-z0-9_]+?)(?:가|는|은|이)(?=\s)", lead + " ")
                    if any(subject not in own for subject in subjects) or re.search(r"(?:친구[A-Za-z0-9_]*|동료|엄마|아빠|그녀)(?:가|는|은|이)", re.sub(r"\s+", "", lead)):
                        continue
                    # A low/negative expression must not also count as its embedded positive.
                    if any(a == axis and start <= match.start() < end for start, end, a, _ in found):
                        continue
                    tail = clause[match.end():]
                    if re.match(r"[?？]|으?면|다면|라면|이면|일(?:수도|지도|경우)|지않|진않|하지않|다는(?:건아니|근거.{0,4}없)|다고.{0,8}(?:모르|가정)", tail):
                        continue
                    if source:
                        prefix = clause[:match.start()]
                        old = list(re.finditer(rf"{past}|내일|모레|다음(?:주|달|해)", prefix))
                        now = list(re.finditer(r"지금|현재|오늘|요즘|이제|아직", prefix))
                        continuous = re.search(rf"(?:{past})부터", prefix) and "까지" not in prefix
                        if old and not continuous and (not now or now[-1].start() < old[-1].start()):
                            continue
                    found.append((match.start(), match.end(), axis, level))
            for _, _, axis, level in sorted(found):
                yield axis, level
    current = dict(claims(current_utterance, source=True))
    observed = {}
    if state is not None:
        for item in state.evidence:
            if item.source_type != "state" or "현재 상태 종합에서 제외" in item.summary:
                continue
            for axis, value in re.findall(r"\b(fatigue|focus|R)=(0(?:\.\d+)?|1(?:\.0+)?)(?=,|;|\s|$)", item.summary):
                number = float(value)
                observed[axis] = number if axis not in observed or observed[axis] == number else None
    issues = set()
    for axis, level in claims(text, source=False):
        if axis in current:
            if current[axis] != level:
                issues.add("conflict")
        elif observed.get(axis) is None:
            issues.add("unsupported")
        else:
            value = observed[axis]
            if (level == "high" and value < .4) or (level == "low" and value >= .7):
                issues.add("conflict")
            if (state.confidence is None or state.confidence < .5) and re.search(r"확실히|분명히|틀림없이|100%", text):
                issues.add("confidence")
    return issues


@dataclass(frozen=True)
class StateTransition:
    """Qualitative report provenance; never a measurement, event time or persistent binding."""
    axis: str | None
    previous_evidence_ref: str | None
    new_evidence_ref: str
    scope: str
    previous_level: str | None
    current_level: str
    direction: str
    confidence: float | None
    temporal_uncertainty: bool = True


def _temporal_reports(text: str, *, source: bool = True):
    patterns = (
        ("body.fatigue", "low", r"안피곤(?:해|하|한)?|피곤하지않|피곤하진않|피로(?:가|는)?(?:풀렸|풀려|회복됐|없어졌)"),
        ("body.fatigue", "high", r"(?:몸이)?피곤(?:했|해|하|한|함)|피로(?:가|는)?(?:심|높)"),
        ("cognitive.focus", "low", r"집중(?:력)?(?:이|은|도)?(?:잘)?(?:안됐|안돼|안되|되지않|못해|못하|낮)"),
        ("cognitive.focus", "high", r"집중(?:력)?(?:이|은|도)?(?:잘(?:됐|돼|되)|높)"),
        ("cognitive.mental_load", "high", r"머리(?:가|는)?복잡|생각할게(?:너무)?많|인지(?:적)?부담(?:이|은)?(?:높|커)"),
        ("cognitive.mental_load", "low", r"머리(?:가|는)?(?:한결)?가벼워|인지(?:적)?부담(?:이|은)?(?:줄었|낮)"),
        ("emotion.T", "low", r"불안하지않|불안하진않|긴장(?:이|은)?풀렸"),
        ("emotion.T", "high", r"불안(?:했|해|하|한)|긴장(?:이|은)?(?:높|돼|됐)"),
        ("emotion.R", "low", r"안정적이지않|안정되지않"),
        ("emotion.R", "high", r"안정(?:적|됐|돼|되어|된상태)"),
    )
    past = r"어제|그제|지난(?:주|달|해)|예전에|과거에|아까|조금전|\d+(?:일|주|시간|분)전"
    own = {"나", "저", "내", "제", "오늘", "지금", "현재", "요즘", "이제", "어제", "그제", "지난주", "지난달", "아까", "몸", "마음", "머리", "피로", "집중", "집중력", "상태"}
    # 형용사 연결어미의 보고절은 뒤에 붙은 선택 질문과 별도로 검토합니다.
    for raw in re.split(r"(?<=[.!?;\n])|지만|는데|(?<=한)데(?=\s)", text):
        compact = re.sub(r"\s+", "", raw)
        if not compact or re.search(r"만약|가정|라고들었|다고들었", compact) or (source and re.search(r"[?？]", compact)):
            continue
        positions = [match.start() for match in re.finditer(r"\S", raw)]
        found = []
        for axis, level, pattern in patterns:
            for match in re.finditer(pattern, compact):
                lead = raw[:positions[match.start()]]
                subjects = re.findall(r"(?:^|\s)([가-힣A-Za-z0-9_]+?)(?:가|는|은|이)(?=\s)", lead + " ")
                if any(s not in own for s in subjects) or re.search(r"(?:친구[A-Za-z0-9_]*|동료|엄마|아빠|그녀)(?:가|는|은|이)", re.sub(r"\s+", "", lead)):
                    continue
                if any(a == axis and start <= match.start() < end for start, end, a, _ in found):
                    continue
                tail = compact[match.end():]
                if re.match(r"(?:[?？]|(?:나요|니)[?？]|으?면|다면|라면|이면|을(?:수도|지도)|는것같|일(?:수도|지도|경우)|지않|진않|하지않|는건아니|는것은아니|다는(?:건아니|근거.{0,4}없)|다고.{0,8}(?:모르|가정)|대(?:요)?(?:[.!]|$))", tail):
                    continue
                prefix = compact[:match.start()]
                old = list(re.finditer(past, prefix));now = list(re.finditer(r"지금|현재|오늘|요즘|이제", prefix))
                explicit_now = bool(now and (not old or now[-1].start() > old[-1].start()))
                continuing = bool(re.search(rf"(?:{past})부터", prefix) and not re.search(r"까지|끝났|종료", prefix)) or bool(re.search(r"아직(?:도)?|계속", prefix))
                ended = bool(re.search(r"했|됐|었|았|하던", match.group()))
                if ended and not re.search(r"지금|현재|이제", prefix):
                    explicit_now = False
                scope = ("unknown" if re.search(r"내일|모레|다음(?:주|달|해)", prefix) and not explicit_now else
                    "persistent" if continuing else "past" if (old and not explicit_now) or (ended and not explicit_now) else "current")
                found.append((match.start(), match.end(), axis, level))
                yield axis, level, scope


def _selected_state(opinion, reference_time):
    values, refs, sources = {}, [], {}
    if opinion is not None and opinion.result_status not in {"ERROR", "NOT_RUN"} and reference_time is not None:
        for item in opinion.evidence:
            if item.source_type != "state" or "현재 상태 종합에서 제외" in item.summary:
                continue
            domain = item.summary.partition(": ")[0]
            if domain not in AXES:
                continue
            if item.observed_at is None:
                if item.evidence_ref != domain + "_source" or "time_basis=recorded_at; actual_observed_at=unknown" not in item.summary:
                    continue
            elif not reference_time - timedelta(minutes=120) <= item.observed_at <= reference_time:
                continue
            for axis, raw in re.findall(r"\b([A-Za-z_]+)=(0(?:\.\d+)?|1(?:\.0+)?)(?=,|;|\s|$)", item.summary):
                if axis in AXES[domain]:
                    key = domain + "." + axis;number = float(raw)
                    values[key] = number if key not in values or values[key] == number else None
                    sources[key] = item.evidence_ref
                    if item.evidence_ref is not None:
                        refs.append(item.evidence_ref)
    return values, refs, sources


def interpret_state_transitions(opinion: AgentOpinion | None, *, reference_time, current_utterance: str) -> tuple[StateTransition, ...]:
    """Relate bounded self-reports to selected evidence, without inventing observation chronology."""
    if reference_time is None:
        return ()
    values, _, sources = _selected_state(opinion, reference_time)
    confidence = opinion.confidence if opinion is not None else None
    reports = list(_temporal_reports(current_utterance))
    # Unquantified improvement needs an explicit target or exactly one supported adverse axis.
    for raw in re.split(r"(?<=[.!?;\n])|지만|는데", current_utterance):
        compact = re.sub(r"\s+", "", raw)
        if not re.search(r"괜찮|나아졌|회복", compact) or list(_temporal_reports(raw)):
            continue
        subjects = re.findall(r"(?:^|\s)([가-힣A-Za-z0-9_]+?)(?:가|는|은|이)(?=\s)", raw)
        if any(s not in {"나", "저", "내", "제", "오늘", "지금", "현재", "이제", "몸", "마음", "상태"} for s in subjects):
            continue
        if re.search(r"친구|동료|엄마|아빠|그녀|만약|가정|[?？]|지않|건아니|것은아니|졌대|괜찮대|모르|지도|수도|것같", compact):
            continue
        if not re.search(r"지금|현재|이제|아까보다", compact) or re.search(r"내일|모레", compact):
            continue
        adverse = [key for key, val in values.items() if val is not None and
            ((key in {"body.fatigue", "cognitive.mental_load", "emotion.T"} and val >= .7) or (key == "cognitive.focus" and val < .4))]
        if confidence is None or confidence < .5:
            adverse = []
        target = "body.fatigue" if re.search(r"쉬었더니|쉬고나니|쉬니까", compact) and "body.fatigue" in adverse else adverse[0] if len(adverse) == 1 else None
        reports.append((target, "unknown", "recovery" if target is not None else "unknown"))
    result = []
    positive = {"cognitive.focus", "emotion.R"}
    for axis, level, scope in reports:
        previous = values.get(axis)
        prior = next((item for item in opinion.evidence if item.source_type == "state"
            and item.evidence_ref == sources.get(axis)), None) if opinion is not None else None
        # 기록 시각만 있는 canonical 행은 현재 발화와 독립적인 이전 관찰로 증명되지 않습니다.
        independent = (prior is not None and prior.observed_at is not None and prior.observed_at < reference_time
            and confidence is not None and confidence >= .5)
        if not independent:
            previous = None
        before = None if previous is None else "high" if previous >= .7 else "low" if previous < .4 else "mid"
        direction = ("past_report" if scope == "past" else "unresolved" if scope == "unknown" else
            "unresolved" if not independent else
            "improvement_unquantified" if scope == "recovery" else "new_report" if before is None else
            "sustained" if before == level else "improved" if (level == "high") == (axis in positive) else "worsened")
        result.append(StateTransition(axis, sources.get(axis) if independent else None, "current", scope, before, level, direction, confidence))
    return tuple(result)


def state_review_issues(text: str, current_utterance: str, state: AgentOpinion | None, *, reference_time) -> set[str]:
    """Retain Phase13 guards while rejecting temporally invalid/currently superseded claims."""
    transitions = interpret_state_transitions(state, reference_time=reference_time, current_utterance=current_utterance)
    active = {t.axis: t for t in transitions if t.axis is not None and t.scope in {"current", "persistent", "recovery"}}
    projected = state
    if state is not None and active:
        evidence = []
        for item in state.evidence:
            summary = item.summary
            for key in active:
                domain, _, axis = key.partition(".")
                if item.source_type == "state" and summary.startswith(domain + ": "):
                    summary = re.sub(rf"\b{axis}=(?:0(?:\.\d+)?|1(?:\.0+)?)", axis + "=unknown", summary)
            evidence.append(item.model_copy(update={"summary": summary}))
        projected = state.model_copy(update={"evidence": evidence})
    normalized = current_utterance
    aliases = {("body.fatigue", "low"): "지금 안 피곤해.", ("body.fatigue", "high"): "지금 피곤해.",
        ("cognitive.focus", "low"): "지금 집중이 안 돼.", ("cognitive.focus", "high"): "지금 집중이 잘돼.",
        ("emotion.R", "low"): "지금 안정적이지 않아.", ("emotion.R", "high"): "지금 안정적이야."}
    normalized += " " + " ".join(aliases.get((key, t.current_level), "") for key, t in active.items())
    issues = state_claim_issues(text, normalized, projected)
    values, _, _ = _selected_state(state, reference_time)
    for axis, level, scope in _temporal_reports(text, source=False):
        if scope not in {"current", "persistent"}:
            continue
        if axis in active:
            known = active[axis].current_level
        else:
            value = values.get(axis)
            known = None if value is None else "high" if value >= .7 else "low" if value < .4 else "mid"
        if known in {None, "unknown"}:
            issues.add("unsupported")
        elif known != "mid" and known != level:
            issues.add("conflict")
    return issues


@dataclass(frozen=True)
class StateFusion:
    """Internal choice considerations, not new state measurements or sealed facts."""
    approach: str
    constraints: tuple[str, ...]
    strengths: tuple[str, ...]
    unknown_axes: tuple[str, ...]
    confidence: float | None
    evidence_refs: tuple[str, ...]
    reassessed_axes: tuple[str, ...] = ()
    transitions: tuple[StateTransition, ...] = ()


def fuse_state(opinion: AgentOpinion | None, *, reference_time, current_utterance: str = "") -> StateFusion:
    """Derive bounded tactical considerations only from selected, time-eligible State evidence."""
    values, refs, _ = _selected_state(opinion, reference_time)
    if reference_time is None:
        return StateFusion("baseline", (), (), tuple(domain + "." + axis for domain, axes in AXES.items() for axis in axes),
            opinion.confidence if opinion is not None else None, ())
    transitions = interpret_state_transitions(opinion, reference_time=reference_time, current_utterance=current_utterance)
    active = {t.axis: t for t in transitions if t.axis is not None and t.scope in {"current", "persistent", "recovery"}}
    reassessed = list(active)
    confidence = opinion.confidence if opinion is not None else None
    unknown = tuple(domain + "." + axis for domain, axes in AXES.items() for axis in axes
        if domain + "." + axis in active or values.get(domain + "." + axis) is None)
    levels = {key: "high" if value >= .7 else "low" if value < .4 else "mid" for key, value in values.items()
        if value is not None and confidence is not None and confidence >= .5}
    # Direct current reports are qualitative evidence, not invented numeric confidence or scores.
    levels.update({key: t.current_level for key, t in active.items()})
    constraints, strengths = [], []
    if any(levels.get("body." + key) == "high" for key in ("fatigue", "physical_tension", "discomfort")):
        constraints.append("body_load")
    if levels.get("cognitive.mental_load") == "high":
        constraints.append("cognitive_load")
    if levels.get("cognitive.focus") == "low":
        constraints.append("low_focus")
    if any(levels.get("emotion." + axis) == "high" for axis in ("F", "T", "D")):
        constraints.append("emotional_load")
    strengths = [name for key, name in (("cognitive.focus", "focus"), ("body.energy", "energy"),
        ("cognitive.motivation", "motivation"), ("cognitive.clarity", "clarity")) if levels.get(key) == "high"]
    approach = ("reduce_load" if any(key in constraints for key in ("cognitive_load", "low_focus")) else
        "light_focus" if "body_load" in constraints and "focus" in strengths else
        "gentle_start" if any(key in constraints for key in ("body_load", "emotional_load")) else
        "focused_work" if {"energy", "focus"} <= set(strengths) else "baseline")
    return StateFusion(approach, tuple(constraints), tuple(strengths), unknown, confidence,
        tuple(dict.fromkeys([*refs, *(["current"] if reassessed else [])])), tuple(reassessed), transitions)


def with_fusion_summary(opinion: AgentOpinion, fusion: StateFusion) -> AgentOpinion:
    marker = "; 행동 고려(상태 수치 아님): "
    base = opinion.conclusion.split(marker, 1)[0]
    labels = {"body_load": "신체 부담 제한", "cognitive_load": "인지 부담 완화", "low_focus": "작업 분해",
        "emotional_load": "진입 부담 완화", "focus": "집중 활용", "energy": "에너지 활용",
        "motivation": "의욕 존중", "clarity": "명료한 다음 단계 활용"}
    parts = [labels[key] for key in (*fusion.constraints, *fusion.strengths)]
    if fusion.reassessed_axes:
        parts.append("현재 발화로 이전 제약 재평가(원본 관찰 유지)")
        parts.extend(f"현재 보고 {t.axis}: {t.current_level}/{t.scope}(수치·발생 시각 미확정)"
            for t in fusion.transitions if t.scope in {"current", "persistent", "recovery"} and t.axis is not None)
    if not parts:
        return opinion.model_copy(update={"conclusion": base})
    text = base + marker + ", ".join(parts)
    return opinion.model_copy(update={"conclusion": text}) if len(text) <= 500 else opinion


class StateSpecialist(SpecialistAgent):
    """외부에서 선택한 typed state만 읽습니다. registry 자동 등록은 하지 않습니다."""

    def __init__(self) -> None:
        """기존 Specialist 계약에 고정된 state 이름으로 참여합니다."""
        super().__init__("state", "전달된 Emotion/Body/Cognitive 관찰을 독립적으로 종합")

    def _run(self, request: SpecialistInput) -> AgentOpinion:
        """신선도 불명/오래된/미래 관찰을 구분하고 사용 가능한 근거만 confidence에 반영합니다."""
        if not isinstance(request, StateContext):
            raise TypeError("StateSpecialist는 StateContext가 필요합니다.")
        evidence, risks, parts, confidences, times = [], [], [], [], []
        unavailable, stale, future, undated = [], [], [], []
        for domain, axes in AXES.items():
            observation = getattr(request, domain)
            values = {} if observation is None else {
                axis: getattr(observation, axis) for axis in axes if getattr(observation, axis) is not None
            }
            if not values:
                unavailable.append(domain)
                continue
            when = observation.observed_at
            body_record = domain == "body" and observation.source_ref == "body_source"
            emotion_record = domain == "emotion" and observation.source_ref == "emotion_source"
            cognitive_record = domain == "cognitive" and observation.source_ref == "cognitive_source"
            record = body_record or emotion_record or cognitive_record
            basis = observation.recorded_at if record else when
            age = None if basis is None else (request.as_of - basis).total_seconds()
            excluded = False
            if age is not None and age < 0:
                future.append(domain)
                excluded = True
            elif age is not None and request.max_age_seconds is not None and age > request.max_age_seconds:
                stale.append(domain)
                excluded = True
            elif when is None:
                undated.append(domain)
            if when is not None:
                times.append(when)
            # 숫자와 unknown은 다른 축으로 옮기지 않으며 기존 관찰의 정확한 값은 evidence에 남깁니다.
            summary = f"{domain}: " + ", ".join(f"{axis}={value}" for axis, value in values.items())
            if domain == "emotion" and observation.dominant_emotion is not None:
                summary += f"; dominant_emotion={observation.dominant_emotion}"
            if record:
                summary += "; time_basis=recorded_at; actual_observed_at=unknown"
            if excluded:
                summary += "; 현재 상태 종합에서 제외"
            evidence.append(OpinionEvidence(source_type="state", evidence_ref=observation.source_ref if record else domain, summary=summary, observed_at=when, interpretation=True))
            if excluded:
                continue
            # Low/Mid/High의 기존 경계를 설명용으로만 사용합니다. 상태 간 원인/활동 능력을 확정하지 않습니다.
            parts.append(", ".join(f"{LABELS[axis]} {'높음' if value >= 0.7 else '중간' if value >= 0.4 else '낮음'}" for axis, value in values.items()))
            confidences.append(observation.confidence)

        usable_behaviors = 0
        for index, observation in enumerate(request.behaviors):
            # 원문 provenance는 내부에 보존하고 추천 모델에는 별도의 최소 의미만 전달합니다.
            source = observation.evidence
            when = source.observed_at
            age = None if when is None else (request.as_of - when).total_seconds()
            excluded = False
            if age is not None and age < 0:
                future.append(f"behavior_{index}")
                excluded = True
            elif age is not None and request.max_age_seconds is not None and age > request.max_age_seconds:
                stale.append(f"behavior_{index}")
                excluded = True
            elif when is None:
                undated.append(f"behavior_{index}")
            if when is not None:
                times.append(when)
            fields = {"action": observation.action, "status": observation.status}
            if observation.confidence is not None:
                fields["confidence"] = observation.confidence
            summary = "behavior: " + json.dumps(fields, ensure_ascii=False)
            if excluded:
                summary += "; 현재 상태 종합에서 제외"
            evidence.extend([source, OpinionEvidence(
                source_type="state", evidence_ref=f"behavior_{index}", summary=summary,
                observed_at=when, interpretation=True,
            )])
            if not excluded:
                usable_behaviors += 1
                confidences.append(observation.confidence)
        if usable_behaviors:
            parts.append(f"사용자 보고 행동 {usable_behaviors}개(현실 수행 검증 아님)")

        if unavailable:
            risks.append(OpinionRisk(code="partial_context", summary="관찰 정보 없음: " + ", ".join(unavailable)))
        if stale:
            risks.append(OpinionRisk(code="stale_observation", summary="호출자가 지정한 유효 창 초과: " + ", ".join(stale)))
        if future:
            risks.append(OpinionRisk(code="future_observation", summary="기준 시각 이후 관찰 제외: " + ", ".join(future)))
        if undated:
            risks.append(OpinionRisk(code="unknown_observation_time", summary="관찰 시각 미상: " + ", ".join(undated)))
        if len(set(times)) > 1:
            span = (max(times) - min(times)).total_seconds()
            risks.append(OpinionRisk(code="different_observation_times", summary=f"관찰 시점 차이 {span:g}초. 같은 순간의 상태로 확정하지 않음."))
        if parts and request.max_age_seconds is None:
            risks.append(OpinionRisk(code="freshness_unverified", summary="유효 시간 기준이 없어 최신성을 보장하지 않음."))
        if not parts:
            risks.append(OpinionRisk(code="insufficient_context", summary="종합에 사용할 상태 관찰이 없습니다."))
        # 사용된 confidence의 최솟값. 하나라도 unknown이면 전체 confidence도 unknown을 유지합니다.
        confidence = min(confidences) if confidences and all(value is not None for value in confidences) else None
        partial = bool(unavailable or stale or future or undated) or not parts
        opinion = AgentOpinion(
            agent_name="state", conclusion="전달된 관찰(현재성 보장 아님): " + "; ".join(parts) if parts else "상태 정보가 부족해 종합할 수 없습니다.",
            confidence=confidence, evidence=evidence, risks=risks, suggested_actions=[],
            needs_user_input=partial, result_status="NEEDS_INPUT" if partial else "OK",
        )
        return with_fusion_summary(opinion, fuse_state(opinion, reference_time=request.as_of))
