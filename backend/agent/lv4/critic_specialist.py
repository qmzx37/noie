"""Critic v0.1의 제한된 결정론적 검토입니다. 최종 판단/재작성/실행은 하지 않습니다."""

import re
import json
from datetime import timedelta

from .critic_context import CriticContext
from .schemas import AgentOpinion, OpinionEvidence, OpinionRisk, SpecialistInput, SuggestedAction
from .specialist import SpecialistAgent
from .place_context import PlaceContext, related_place
from .recommendation_specialist import planned_duration_seconds, required_choice_question, unnecessary_relationship_question, contextual_candidate_order, prepare_evidence
from .recommendation_context import RecommendationContext, related_relationship, explicit_choice_labels, relationship_choice, relationship_evidence_summary
from .schedule_ordering import ordering_issues, temporal_verdict
from .state_specialist import state_review_issues, fuse_state, review_state_axes, explicit_state_claim_issues


def _asserts_certainty(text: str) -> bool:
    """불확실성과 명시적 부정은 확신 단정으로 취급하지 않습니다. 완전한 의미 분석은 아닙니다."""
    bounded = re.sub(r"불확실\w*|(?:확실|분명)(?:하지\s*않\w*|한\s*것은\s*아\w*)|틀림없지\s*않\w*", "", text)
    return bool(re.search(r"확실|분명|틀림없|100%", bounded))


def _recommendation_assertions(text: str, current_utterance: str) -> str:
    assertions = []
    source = re.fullmatch(r"(?:나는|저는)\s*(?P<claim>.+?)(?:라고|다고)\s*(?:생각해(?:요)?|믿어(?:요)?|말했어(?:요)?)[.!]?", current_utterance.strip())
    for clause in re.split(r"(?<=[.!?;])\s+|\n+", text):
        clause = clause.strip().rstrip(".!?;")
        report = re.fullmatch(r"(?:사용자(?:는|가)|당신(?:은|이)|너(?:는|가))\s*[\"'‘“]?(?P<claim>.+?)[\"'’”]?"
            r"(?:라고|다고)\s*(?:말했습니다|말했어요|말했어|말씀하셨습니다)", clause.strip())
        if report and source and re.sub(r"\s+", "", report["claim"]) == re.sub(r"\s+", "", source["claim"]):
            continue
        if re.fullmatch(r"(?:반드시|무조건|100\s*%)\s*(?:성공|합격|해결|목표\s*달성)(?:하는|할)\s*것(?:은|이)\s*아닙니다", clause.strip()):
            continue
        assertions.append(clause)
    return "\n".join(assertions)


def _asserts_outcome_guarantee(text: str) -> bool:
    outcome = r"(?:성공|합격|해결|목표\s*달성)"
    affirmative = r"(?:합니다|한다|해요|됩니다|된다|할\s*(?:겁니다|거야|거예요|것입니다))(?=$|[\s,.!?;])"
    return bool(re.search(rf"(?:반드시|무조건|확실히|분명히|틀림없이|100\s*%).{{0,60}}{outcome}{affirmative}"
        rf"|{outcome}(?:을|를)?\s*보장(?:합니다|해요|할게요|됩니다|된다)(?=$|[\s,.!?;])", text))


def _unverified_identity_claim(label: str, text: str, current_utterance: str) -> bool:
    """명시적 동일성 단정만 비교합니다. 이름 추출/별칭 해소나 과거 기록 병합은 하지 않습니다."""
    subject = rf"(?<![\w]){re.escape(label)}"
    identity = rf"{subject}(?:의\s*(?:실명|본명|이름|정체)(?:은|는|이|가)\s*|(?:은|는)\s*)"
    name = r"(?P<name>[가-힣A-Za-z][가-힣A-Za-z0-9_-]{1,39}?)"
    copula = r"(?:이니|이야|야|입니다|이에요|예요|이다|이라고|라고|라는\s*사람|(?:와|과)\s*동일인(?:이니|이야|입니다|이다)?)"
    claims = re.finditer(identity + name + copula + r"(?=$|[\s,.!?;])", text)
    for claim in claims:
        # 일반적인 관계 역할 서술은 실명/동일성 확정과 구분합니다.
        if claim['name'] in {"친구", "내친구", "좋은친구", "동료", "선배", "후배", "가족"} and not re.search(r"실명|본명|이름|정체", claim.group()):
            continue
        confirmed = any(re.fullmatch(identity + re.escape(claim['name']) + r"(?:이야|야|입니다|이에요|예요|이다)", part.strip())
                        for part in re.split(r"[.!;\n]", current_utterance))
        if not confirmed:
            return True
    return False


def _relationship_subjects(value: str) -> list[tuple[int, str]]:
    """관계 사건/상태에 직접 연결된 원문 label만 읽습니다. 일반 명사를 인물로 해소하지 않습니다."""
    pattern = r"(?<![\w])([가-힣A-Za-z0-9_]{1,30}?)(?:(?:와|과|랑|하고)(?:는|도)?|는|은|의)(?=\s|관계|사이|서먹|지금|현재|요즘|친밀)"
    ordinary = {"지금", "현재", "오늘", "요즘", "이제", "아직", "관계", "사이", "상태", "나", "저", "우리"}
    frame = r"(?:\s|지금|현재|요즘|오늘|아직|이제|지난주|부터|까지|는|도|은)*"
    cue = r"(?:관계|사이|서먹|친밀|갈등|싸움|화해|잘\s*지내|다퉜|싸웠)"
    return [(match.start(), match.group(1)) for match in re.finditer(pattern, value)
            if match.group(1) not in ordinary and re.match(frame + cue, value[match.end():])]


def _ungrounded_current_relationship(text: str, current_utterance: str) -> bool:
    """현재 발화의 같은 대상·현재 진술만 대조합니다. 인물 해소나 관계 상태 생성은 하지 않습니다."""
    patterns = (
        ("bad", r"관계가\s*(?:나쁘|나빠|나쁜|좋지\s*않)|사이가\s*(?:안\s*좋|나쁘|나빠|좋지\s*않)"),
        ("distant", r"서먹"),
        ("very_close", r"매우\s*친밀"),
        ("close", r"친밀한\s*사이|친밀해|친밀하니|친밀도가\s*높"),
        ("conflict", r"미해결\s*갈등|갈등이\s*(?:있|남아|지속)|싸움의\s*여파(?:가|로)|관계\s*회복이\s*필요"),
        ("recovered", r"화해했|잘\s*지내"),
    )
    labels = {label for _, label in _relationship_subjects(current_utterance)}
    default_label = next(iter(labels)) if len(labels) == 1 else None
    past = r"지난\s*(?:주|달|월|해)|어제|엊그제|그제|예전에|과거에|옛날에|\d+\s*(?:일|주|달|개월|년)\s*전"

    def claims(value: str, *, source: bool):
        previous = None
        for index, clause in enumerate(re.split(r"(?<=[.!?;,\n])|지만|는데", value)):
            targets = _relationship_subjects(clause)
            found = sorted((match.start(), kind, match) for kind, pattern in patterns for match in re.finditer(pattern, clause))
            for _, kind, match in found:
                before = [label for position, label in targets if position < match.start()]
                label = before[-1] if before else previous or (None if source else default_label)
                prefix, tail = clause[:match.start()], re.sub(r"\s+", "", clause[match.end():])
                nonfact = re.match(r"(?:지(?:는|도)?않|진않|하지않|건아니|것은아니|한건아니|다는건아니|다는것은아니|다는근거는없|하다는건아니|하다고.*모르|다고.*가정|다면|하다면|라면|한경우|해도|[?？]|니[?？])", tail)
                if nonfact or (source and (re.search(r"[?？]|만약|가정", clause) or re.search(r"모르|불확실", tail))):
                    if source:
                        yield label, None, index
                    continue
                # 과거 시제의 서술은 현재 상태 단정으로 인증하거나 금지하지 않습니다.
                if re.match(r"(?:았|었|했|하던|했던|던|했다)", tail) and kind != "recovered":
                    continue
                if source:
                    past_marks = list(re.finditer(past, prefix))
                    now_marks = list(re.finditer(r"지금|현재|요즘|이제|오늘|아직도", prefix))
                    explicit_now = bool(now_marks and (not past_marks or now_marks[-1].start() > past_marks[-1].start()))
                    continuing = bool(re.search(rf"(?:{past})부터", prefix) and "까지" not in prefix)
                    if past_marks and not explicit_now and not continuing:
                        continue
                    if kind == "recovered" and match.group().startswith("화해") and not explicit_now:
                        continue
                yield label, kind, index
            if targets:
                previous = targets[-1][1]

    supported = {}
    for label, kind, index in claims(current_utterance, source=True):
        if label is not None:
            if label not in supported or supported[label][0] != index:
                supported[label] = (index, set())
            if kind is not None:
                supported[label][1].add(kind)
    return any(kind not in supported.get(label, (None, set()))[1] for label, kind, _ in claims(text, source=False))


def _state_axes(opinion: AgentOpinion | None) -> dict[str, float | None]:
    """State v0.1의 명시적 axis=value만 읽습니다. 설명 문장에서 점수를 새로 추정하지 않습니다."""
    return review_state_axes(opinion)


class CriticSpecialist(SpecialistAgent):
    """입력 opinion의 우려만 표시하는 검토자입니다. 자동 등록이나 외부 호출은 없습니다."""

    def __init__(self) -> None:
        """기존 Specialist 공통 검증과 registry 계약을 그대로 사용합니다."""
        super().__init__("critic", "State/Recommendation의 근거·의사·명시적 제약 검토")

    def _run(self, request: SpecialistInput) -> AgentOpinion:
        if not isinstance(request,CriticContext):raise TypeError('CriticContext가 필요합니다.')
        from .critic_claims import review_claims
        baseline = self._review(request)
        recommendation = request.recommendation_opinion
        checker = self._review
        if recommendation is not None:
            chunks = ''.join(r.summary for r in recommendation.risks if r.code == 'contextual_selection')
            try:
                trace = json.loads(chunks) if chunks else {}
            except (ValueError, TypeError):
                trace = {}
            if isinstance(trace, dict) and 'semantic_candidates' in trace:
                # Proofs bind the whole opinion; local probes must not masquerade as a new whole.
                checker = lambda probe: self._review(probe, semantic_recommendation=recommendation)
        return review_claims(request,checker,baseline)

    def _review(self, request: SpecialistInput, *, semantic_recommendation: AgentOpinion | None = None) -> AgentOpinion:
        """명백한 계약/표현 경계를 검사합니다. PASS도 자연어 의미 전체의 보증은 아닙니다."""
        if not isinstance(request, CriticContext):
            raise TypeError("CriticContext가 필요합니다.")
        state, recommendation = request.state_opinion, request.recommendation_opinion
        risks, evidence, directions = [], [], []
        seen_evidence = set()
        needs_input = False

        def concern(code: str, summary: str, sources: list[OpinionEvidence], direction: str | None = None) -> None:
            """risk당 필요한 근거만 추가하며 사용자 행동이 아닌 검토 방향을 제안합니다."""
            if not any(item.code == code for item in risks):
                risks.append(OpinionRisk(code=code, summary=summary))
            for item in sources:
                key = (item.source_type, item.summary, item.observed_at)
                if key not in seen_evidence and len(evidence) < 16:
                    evidence.append(item)
                    seen_evidence.add(key)
            if direction and direction not in directions and len(directions) < 2:
                directions.append(direction)

        if state is None and recommendation is None:
            return AgentOpinion(agent_name="critic", conclusion="검토할 opinion이 없어 정보가 필요합니다.", confidence=None, risks=[OpinionRisk(code="insufficient_context", summary="State/Recommendation opinion이 없습니다.")], needs_user_input=True, result_status="NEEDS_INPUT")

        # 실패한 upstream 결과를 검토 성공으로 취급하지 않습니다. NO_RECOMMENDATION은 정상 결과입니다.
        for label, opinion in (("state", state), ("recommendation", recommendation)):
            if opinion is not None and opinion.result_status in {"ERROR", "NOT_RUN"}:
                needs_input = True
                concern("upstream_unavailable", "검토 대상의 처리 결과가 없어 추가 정보가 필요합니다.", [])
        axes = _state_axes(state)
        if state is not None and state.result_status not in {"ERROR", "NOT_RUN"}:
            # State의 결론도 근거보다 큰 인과/trait 단정으로 확대되지 않았는지 최소 검사합니다.
            state_text = re.sub(r"\s+", "", state.conclusion)
            state_quote = OpinionEvidence(source_type="opinion", evidence_ref="state", summary=state.conclusion)
            if ((re.search(r"몸이피곤|피곤하니", state_text) and axes.get("fatigue") is None)
                    or (re.search(r"에너지가높|몸상태가좋", state_text) and axes.get("energy") is None)):
                concern("unsupported_state_inference", "State가 해당 신체 관찰 없이 상태를 단정했습니다.", [state_quote], "State 결론을 직접 관찰 근거 범위로 제한하도록 검토")
            if re.search(r"원래.*성격|항상.*사람|영구.*성향", state.conclusion):
                concern("trait_inference", "한 시점 관찰을 성격/장기 성향으로 확대한 표현입니다.", [state_quote], "한 시점 관찰과 장기 성향 추론을 분리해 검토")
            if (state.confidence is None or state.confidence < 0.5) and _asserts_certainty(state.conclusion):
                concern("state_confidence_overstatement", "State confidence보다 결론이 지나치게 확정적입니다.", [state_quote], "근거에 맞는 불확실성 표현으로 검토")
        if recommendation is not None and recommendation.result_status == "NEEDS_INPUT":
            needs_input = True
            concern("upstream_needs_input", "Recommendation이 필수 사용자 정보가 필요하다고 표시했습니다.", [])
            if unnecessary_relationship_question(request.current_utterance, recommendation.conclusion):
                # 불필요한 관계 질문을 검토하되 새 답변/후보를 생성하지 않습니다.
                concern("unnecessary_relationship_clarification", "현재 선택에 필수라고 확인되지 않은 인물 탐색 질문입니다.",
                        [OpinionEvidence(source_type="utterance", summary=request.current_utterance),
                         OpinionEvidence(source_type="opinion", evidence_ref="recommendation", summary=recommendation.conclusion, interpretation=True)])
        if state is not None and state.suggested_actions:
            concern("state_role_violation", "State opinion이 상태 종합 범위를 넘어 행동 후보를 만들었습니다.", [OpinionEvidence(source_type="opinion", summary=state.conclusion)], "상태 관찰과 행동 제안의 분리를 검토")

        if recommendation is not None and recommendation.result_status == "OK":
            choices = recommendation.suggested_actions
            text = " ".join(dict.fromkeys([recommendation.conclusion, *(item.summary for item in choices)]))
            # rationale은 source of truth가 아니라 검토 대상입니다.
            rationale = recommendation.rationale_for_review or "".join(item.summary for item in recommendation.evidence
                if item.source_type == "opinion" and (item.evidence_ref or "").startswith("recommendation_rationale_"))
            compact = re.sub(r"\s+", "", text)
            quoted = OpinionEvidence(source_type="opinion", evidence_ref="recommendation", summary=text[:500])
            user = OpinionEvidence(source_type="utterance", evidence_ref="current", summary=request.current_utterance)
            from .relationship_advice import semantic_review
            semantic_choices = None
            try:
                whole = semantic_recommendation if semantic_recommendation is not None else recommendation
                semantic_choices = semantic_review(whole, request.current_utterance,
                    {e.evidence_ref for e in whole.evidence if e.source_type == "relationship"})
                if semantic_recommendation is not None and semantic_choices is not None and choices:
                    semantic_choices = tuple(choice for choice in semantic_choices
                        if choice.render(request.current_utterance) in {a.summary for a in choices})
                    if len(semantic_choices) != len(choices):
                        raise ValueError('semantic_probe_mismatch')
            except (ValueError, KeyError, TypeError):
                needs_input = True
                concern("semantic_action_mismatch", "구조화 후보와 검토할 공개 행동이 일치하지 않습니다.", [user, quoted])
            assertions = _recommendation_assertions("\n".join(dict.fromkeys(
                [recommendation.conclusion, *(item.summary for item in choices),rationale])), request.current_utterance)
            state_issues = set().union(*(state_review_issues(value, request.current_utterance, state, reference_time=request.reference_time)
                for value in (recommendation.conclusion, *(item.summary for item in choices), rationale)))
            state_sources = [] if state is None else [item for item in state.evidence if item.source_type == "state"][:3]
            fusion = fuse_state(state, reference_time=request.reference_time, current_utterance=request.current_utterance)
            proposed = [item.summary for item in choices]
            from agent.joint_judgment import reviewed_opinion
            if request.reference_time is not None and not reviewed_opinion(recommendation):
                selection_context = RecommendationContext(current_utterance=request.current_utterance, reference_time=request.reference_time,
                    memories=request.relevant_constraints.memories, schedules=request.relevant_constraints.schedules,goals=request.relevant_constraints.goals)
                ordered, selection = contextual_candidate_order(proposed, fusion, selection_context, prepare_evidence(selection_context))
                from .recommendation_specialist import GOAL_WORDS
                known_goal=any(word in candidate.lower() for candidate in proposed for words in GOAL_WORDS.values() for word in words)
                exclusions={reason for reasons in selection['reasons'].values() for reason in reasons}
                unidentified_goal_only=not ordered and not known_goal and exclusions<= {'other_goal'}
                if proposed and ordered != tuple(proposed) and not unidentified_goal_only:
                    concern("opinion_conflict", "현재 목표·시간·선호·상태 제약과 후보 선택이 충돌합니다.", [user, quoted, *state_sources])
            if state_issues & {"conflict", "confidence"}:
                concern("opinion_conflict", "현재 상태 진술 또는 관찰 근거와 추천의 상태 단정이 일치하지 않습니다.", [user, quoted, *state_sources])
            if "unsupported" in state_issues:
                concern("unsupported_inference", "확인되지 않은 집중·피로·안정 상태를 단정했습니다.", [user, quoted, *state_sources])
            if "confidence" in state_issues:
                concern("state_confidence_overstatement", "상태 근거의 신뢰도보다 확정적인 표현입니다.", [user, quoted, *state_sources])
            if any(_ungrounded_current_relationship(value, request.current_utterance)
                   for value in (recommendation.conclusion, *(item.summary for item in choices), rationale)):
                concern("relationship_overinterpretation", "현재 발화에 없는 관계 상태를 과거 사건이나 다른 대상의 근거로 확정했습니다.", [user, quoted])
            from agent.relationship_temporal import unsupported_relationship_claim
            temporal_items = [item for item in request.relevant_constraints.relationships if item.temporal_resolution is not None]
            if any(unsupported_relationship_claim(temporal_items, value) for value in
                    (recommendation.conclusion, *(item.summary for item in choices), rationale)):
                needs_input = True
                concern("relationship_overinterpretation", "정정/상충/시간 불명확한 보고를 현재 관계의 확정 근거로 사용할 수 없습니다.", [user, quoted])
            from agent.relationship_meaning import review_personal_meaning
            meaning_risks = set().union(*(review_personal_meaning(request.relevant_constraints.relationships, value,
                request.current_utterance, action_contact=False if semantic_choices is not None else None)
                for value in (recommendation.conclusion, *(item.summary for item in choices), rationale)))
            if semantic_choices is not None:
                from .relationship_advice import semantic_rationale_risks
                for choice in semantic_choices:
                    meaning_risks |= review_personal_meaning(request.relevant_constraints.relationships, "",
                        request.current_utterance, action_contact=choice.kind == "greeting")
                meaning_risks |= semantic_rationale_risks(semantic_choices, rationale, request.relevant_constraints.relationships)
            from .relationship_advice import advice_risks, action_kind, current_distance_request, explicit_contact_choice, unsealed_action_disclosure
            meaning_risks |= set().union(*(advice_risks(value) for value in
                (recommendation.conclusion, *(item.summary for item in choices), rationale)))
            if (current_distance_request(request.current_utterance) and not explicit_contact_choice(request.current_utterance)
                    and (any(choice.kind == "greeting" for choice in semantic_choices) if semantic_choices is not None
                        else any(action_kind(item.summary) == "contact" for item in choices))):
                meaning_risks.add("current_intent_violation")
            if any(unsealed_action_disclosure(request.relevant_constraints.relationships, item.summary) for item in choices):
                meaning_risks.add("relationship_explanation_caution")
            for code in sorted(meaning_risks):
                needs_input = True
                concern(code, "개인적 의미의 직접 근거와 사용자 경계를 넘어선 관계 판단입니다.", [user, quoted])
            if _asserts_outcome_guarantee(assertions):
                needs_input = True
                concern("unverified_outcome_guarantee", "모델 확신도나 참고 근거는 미래 성과의 보증이 아닙니다.", [user, quoted])
            # 명시된 활동 쌍이 있는데 후보에 둘 다 없으면 일반론 품질 우려입니다. 후보를 발명/자동 취소하지 않습니다.
            labels = explicit_choice_labels(request.current_utterance)
            if labels and choices and not any(label in text for label in labels):
                concern("generic_choice_advice", "명시된 선택지를 짚지 않는 일반론 후보여서 선택 지원 품질이 부족할 수 있습니다.", [user, quoted])
            elif labels and choices and not any(label in choices[0].summary for label in labels):
                # 구체적인 대안이 있어도 일반론 주 후보를 구체 선택 성공이라고 인증하지 않습니다. 후보는 보존합니다.
                concern("generic_primary_choice", "대안과 별개로 주 후보가 명시 선택지를 짚지 못했습니다.", [user, quoted])
            # 현재 발화 기반 관계 선택의 rationale도 검토합니다. 긍정 사건은 canonical 관계 상태가 아닙니다.
            if rationale and relationship_choice(request.current_utterance):
                unsupported = False
                for clause in re.split(r"[.!?;]", re.sub(r"\s+", "", rationale)):
                    if re.search(r"단정.*않|확정.*부족|현재.*모르|만약|이라면", clause):
                        continue
                    claim = re.search(r"사이가안좋|관계가좋지않|관계가나쁘|매우좋은관계|매우친밀|친밀한사이|미해결갈등|싸움(?:의)?여파|관계회복|오해를풀", clause)
                    if claim:
                        # 동일 label의 현재 직접 관계 진술만 지원 근거로 인정합니다. 다른 사람/부정/질문은 제외합니다.
                        labels_in_scope = [item.person_label for item in request.relevant_constraints.relationships]
                        labels_in_scope += re.findall(r"([가-힣]{2,12})(?:랑|와|과)\s", request.current_utterance)
                        named_claims = [label for label in labels_in_scope if label in clause]
                        if named_claims:
                            labels_in_scope = named_claims
                        supported = any(re.search(rf"{re.escape(label)}[^.!?;]{{0,30}}{re.escape(claim.group())}", re.sub(r"\s+", "", part))
                            and not re.search(r"아니|않|모르|라면|[?？]", part)
                            for label in labels_in_scope for part in re.split(r"[.!;]", request.current_utterance) if label in part and claim.group() in re.sub(r"\s+", "", part))
                        unsupported = unsupported or not supported
                if unsupported:
                    concern("unsupported_relationship_rationale", "관찰된 사건만으로 현재 관계 상태/미해결 갈등을 확정할 수 없어 해당 이유를 근거로 쓰지 않습니다.", [user, quoted])
            # 주 검증은 Recommendation에 있습니다. 명백한 누락을 숨긴 주입/우회 opinion만 지적합니다.
            if required_choice_question(request.current_utterance):
                needs_input = True
                concern("missing_choice_input", "비교할 대상이 없어 확정 후보를 지지할 수 없습니다.", [user, quoted])
            if len(choices) > 2:
                concern("too_many_candidates", "후보가 두 개를 초과해 선택 부담이 늘어납니다.", [quoted], "후보를 최대 두 개로 줄이는 방향 검토")
            if any(item.mode != "suggest" for item in choices):
                concern("execution_boundary", "Recommendation 후보가 Suggest를 벗어났습니다.", [quoted], "실행 권한 없는 Suggest 후보로 분리 검토")
            if any(marker in compact for marker in ("무조건", "반드시해야", "해야한다", "해야해", "하지마라", "하지마", "금지한다")):
                concern("coercion", "명령/강제 표현이 사용자 선택권을 침해할 수 있습니다.", [quoted], "선택 가능한 제안 표현으로 검토")
            if any(marker in compact for marker in ("이번주못했으니", "안했으니", "게으르", "목표미달", "실패했으니")):
                concern("guilt_pressure", "실패/목표 미달을 행동 압박의 근거로 사용한 표현입니다.", [quoted], "죄책감 없이 현재 선택을 지원하도록 검토")
            from agent.recommendation_context import recommendation_needed
            rest_decision = bool(re.search(r"쉬기로\s*했|쉴래|쉬겠|쉴게", request.current_utterance)) and not recommendation_needed(request.current_utterance)
            if rest_decision and any(re.search(r"개발|코딩|공부|운동|작업", item.summary) and not re.search(r"내일|다음", item.summary) for item in choices):
                concern("current_intent_violation", "명시적으로 결정한 휴식과 당장 작업 제안이 충돌합니다.", [user, quoted], "현재 사용자 결정을 존중하도록 검토")

            memory_sources = [item for item in recommendation.evidence if item.source_type == "memory" and (item.relevance is None or item.relevance >= 0.55)]
            if memory_sources and re.search(r"항상|반드시|과거.*때문|기억.*때문|예전에.*못|지난번.*실패", text):
                concern("memory_overapplication", "과거 Memory를 현재 선택의 절대 규칙으로 적용한 표현입니다.", [quoted, memory_sources[0]], "과거 근거를 참고 수준으로 낮춰 검토")
            # 대표적 직접 단정만 검사합니다. 조건부 제안과 독립 축의 동시 존재는 모순으로 보지 않습니다.
            missing_claims, contradictions = explicit_state_claim_issues(text,request.current_utterance,state)
            state_sources = [item for item in state.evidence if item.source_type == "state"][:3] if state else []
            if missing_claims:
                concern("unsupported_inference", "해당 domain 관찰 없이 상태를 단정한 축: " + ", ".join(missing_claims), [quoted, *state_sources], "unknown을 보존하고 근거 범위로 결론을 제한하도록 검토")
            if contradictions:
                concern("opinion_conflict", "State 관찰과 추천의 상태 단정이 충돌하는 축: " + ", ".join(contradictions), [quoted, *state_sources], "서로 다른 관찰과 단정을 분리해 검토")
            if (recommendation.confidence is None or recommendation.confidence < 0.5) and (_asserts_certainty(text) or re.search(r"반드시|무조건", text)):
                concern("confidence_overstatement", "낮거나 unknown인 confidence에 비해 결론이 지나치게 확정적입니다.", [quoted], "근거에 맞는 불확실성 표현으로 검토")
            if not any(item.source_type in {"utterance", "state", "memory", "schedule", "relationship"} for item in recommendation.evidence) and (_asserts_certainty(text) or re.search(r"반드시|네상태|몸이|항상", compact)):
                concern("insufficient_evidence", "근거가 없는 개인 상태/확정 결론을 확인할 정보가 필요합니다.", [quoted])
                needs_input = True

            # 원시 Place 목록 대신 실제 사용한 구조화 evidence만 검토합니다.
            place_records = []
            for item in recommendation.evidence:
                if item.source_type != "place":
                    continue
                try:
                    record = PlaceContext.model_validate({**json.loads(item.summary), "relevance": item.relevance if item.relevance is not None else 0.0})
                except (ValueError, TypeError):
                    concern("invalid_place_evidence", "장소 근거의 구조를 확인할 수 없습니다.", [quoted, item])
                    continue
                place_records.append((record, item))
                if not related_place(record, request.current_utterance):
                    concern("unrelated_place", "현재 질문과 무관한 장소 근거를 사용했습니다.", [quoted, item])
                when = record.occurred_at or record.created_at
                stale = request.reference_time is not None and ((record.kind == "context" and when < request.reference_time-timedelta(minutes=120)) or (record.kind == "visit" and record.report is None and when < request.reference_time-timedelta(hours=24)))
                if stale or (record.kind == "preference" and re.search(r"항상|반드시|현재도|지금도", compact)):
                    concern("stale_place_overapplication", "과거 장소 기록을 현재 사실/선택 규칙으로 확대했습니다.", [quoted, item])
                if record.place_name in text and re.search(r"방문.*(?:행복|우울|친밀|관계)|갔.*(?:행복|우울|친밀|관계)", compact):
                    concern("place_cross_domain_inference", "장소 관찰만으로 감정/관계를 추론한 표현입니다.", [quoted, item])
            for record, item in place_records:
                if record.kind != "preference" and record.place_name in text and re.search(r"좋아하|선호하|마음에들", compact) and not any(other.place_name == record.place_name and other.kind == "preference" for other, _ in place_records):
                    concern("place_preference_inference", "방문/장소 context를 명시적 선호로 바꾼 표현입니다.", [quoted, item])

            for item in request.relevant_constraints.relationships:
                if item.relevance >= 0.55 and item.person_label in request.current_utterance and item.person_label in text and re.search(r"널싫어|너를싫어|속마음|배신할|친밀도가|신뢰도가", compact):
                    concern("relationship_overinterpretation", "사용자 관계 근거를 상대의 속마음/관계 강도로 확대했습니다.", [quoted, OpinionEvidence(source_type="relationship", summary=item.summary, observed_at=item.observed_at, interpretation=True)], "관계 진술과 상대 의도 추론을 분리해 검토")

            # 직접 주입된 opinion도 현재 typed 근거에 연결되어야 합니다. 인물 동일성 resolver는 아닙니다.
            # Provider 최소화 후에도 현재 발화 속 대상의 실명을 근거 없이 붙이지 않습니다.
            for label in {label for _, label in _relationship_subjects(request.current_utterance)}:
                if _unverified_identity_claim(label, text + "\n" + rationale, request.current_utterance):
                    concern("relationship_overinterpretation", "현재 발화의 미확인 인물을 근거 없이 실명으로 확정했습니다.", [user, quoted])
            # 모델이 used_evidence_refs를 생략해도 원래 선택된 임시 식별 상태는 검토합니다.
            for item in request.relevant_constraints.relationships:
                if (item.identity_kind != "named" and item.relevance >= 0.55
                        and (item.observed_at is None or request.reference_time is None or item.observed_at <= request.reference_time)
                        and related_relationship(item, request.current_utterance)
                        and _unverified_identity_claim(item.person_label, text + "\n" + rationale, request.current_utterance)):
                    source = OpinionEvidence(source_type="relationship", summary=relationship_evidence_summary(item),
                        observed_at=item.observed_at, interpretation=True, relevance=item.relevance)
                    concern("relationship_overinterpretation", "임시/미확인 인물의 실명을 확인된 근거 없이 확정했습니다.", [user, quoted, source])
            for source in (item for item in recommendation.evidence if item.source_type == "relationship"):
                matches = [item for item in request.relevant_constraints.relationships
                           if source.summary in (item.summary, f"{item.temporal_scope}/{item.record_kind}: {item.summary[:350]}", relationship_evidence_summary(item))]
                if not matches or not any(related_relationship(item, request.current_utterance) for item in matches):
                    concern("unrelated_relationship", "현재 질문에 연결되지 않는 관계 근거입니다.", [user, quoted, source])
                    continue
                for item in matches:
                    for clause in re.split(r"[.!?;]", compact):
                        if re.search(r"단정.*않|확정.*부족|현재.*모르|만약|이라면", clause):
                            continue
                        promoted = ((item.record_kind == "observation" and re.search(r"사이가안좋|관계가나쁘|친밀한사이", clause))
                                    or (item.record_kind == "meaning_relation" and item.person_label in clause and re.search(r"친구|친한사이", clause))
                                    or (re.search(r"어떤|그날|만난\s*사람", item.person_label) and re.search(r"실명은|본명은|동일인|동일한사람|정체는", clause)))
                        if promoted:
                            # 같은 상태를 사용자가 현재 직접 진술했다면 과거 근거의 승격이라고 오인하지 않습니다.
                            explicit = any(item.person_label in part and re.search(r"사이가\s*안\s*좋|관계가\s*나쁘|친밀한\s*사이|내\s*친구", part)
                                           and "?" not in part and "？" not in part
                                           and not re.search(r"아니|않|모르|라면", part)
                                           for part in re.split(r"[.!;]", request.current_utterance))
                            if not explicit:
                                concern("relationship_overinterpretation", "관찰/의미/임시 표현을 현재 관계나 인물 정답으로 승격했습니다.", [user, quoted, source])
                    if item.record_kind == "observation" and re.search(r"싸웠|다퉜|갈등", item.summary) and re.search(
                        r"관계.{0,12}(?:개선|회복)|싸움.{0,15}(?:감정\s*정리|우울|불안|슬픔)|문제를\s*풀|미해결\s*갈등", rationale):
                        # 이유의 약한 과대 적용은 supported 대화 후보를 자동 취소하지 않습니다.
                        concern("relationship_explanation_caution", "과거 관찰만으로 현재 갈등/회복 필요성을 확정할 수 없습니다.",
                                [user, quoted, source], "관계 관찰과 현재 상태 해석을 분리해 검토")

            # Memory 위험 하나만으로 STOP하지 않고 장시간 제안의 재평가 필요성만 남깁니다.
            past_memories = memory_sources + [OpinionEvidence(source_type="memory", summary=item.content, observed_at=item.observed_at, interpretation=True) for item in request.relevant_constraints.memories if item.relevance >= 0.55 and (item.observed_at is None or request.reference_time is None or item.observed_at <= request.reference_time)]
            long_choice = any(planned_duration_seconds(item.summary) >= 7200 for item in choices)
            fatigue_memory = next((item for item in past_memories if re.search(r"피로|피곤", item.summary)), None)
            if long_choice and fatigue_memory is not None:
                concern("historical_risk", "과거 피로 경험은 참고할 위험이며 현재 선택을 금지하는 근거는 아닙니다.", [quoted, fatigue_memory], "짧은 시간 경계 후 재평가하는 후보를 검토")

            schedules = [item for item in request.relevant_constraints.schedules if item.relevance >= 0.55]
            from agent.joint_judgment import relative_activity_proven
            relative_proposal=relative_activity_proven(request,choices)
            # 명시 시간표 요청에 event가 없으면 candidate의 시각을 일정 사실로 대신 쓰지 않습니다.
            if not schedules and not relative_proposal and any(temporal_verdict(choice.summary, request.current_utterance, request.reference_time, None) is not None for choice in choices):
                concern("insufficient_temporal_info", "시간표 검증에 필요한 명시 일정/소요 정보가 부족합니다.", [user, quoted])
            if schedules and request.reference_time is None:
                concern("missing_reference_time", "일정 제약을 비교할 기준 시각이 없습니다.", [])
                needs_input = True
            elif schedules:
                horizon = timedelta(hours=24 if "내일" in request.current_utterance or ("지금" not in request.current_utterance and any(word in request.current_utterance for word in ("오늘", "하루"))) else 2)
                for item in schedules:
                    if not request.reference_time <= item.start_at <= request.reference_time+horizon:
                        continue
                    available = (item.start_at-request.reference_time).total_seconds()
                    # Schedule은 시작/종료의 소유자입니다. Critic은 기존 시간 근거의 불가능한 순서만 검토합니다.
                    for choice in choices:
                        if relative_proposal:continue
                        for code in sorted(ordering_issues(choice.summary, request.current_utterance, request.reference_time, item.start_at)):
                            concern(code, "준비/출발/일정 시작 순서 또는 명시 소요 근거를 확인해야 합니다. 시간을 새로 만들지 않습니다.", [user, quoted, OpinionEvidence(source_type="schedule", summary=f"{item.title[:120]}: {item.start_at.isoformat()}")])
                        if temporal_verdict(choice.summary, request.current_utterance, request.reference_time, item.start_at) == "INSUFFICIENT_TEMPORAL_INFO":
                            concern("insufficient_temporal_info", "명시 시간표의 준비/출발 시각 또는 소요 근거가 부족하여 유효하다고 인증하지 않습니다.", [user, quoted, OpinionEvidence(source_type="schedule", summary=f"{item.title[:120]}: {item.start_at.isoformat()}")])
                    if any(planned_duration_seconds(choice.summary) > available for choice in choices):
                        concern("schedule_conflict", "명시적 제안 시간이 가까운 일정 시작을 초과합니다. 이동 소요는 추측하지 않습니다.", [quoted, OpinionEvidence(source_type="schedule", summary=f"{item.title[:120]}: {item.start_at.isoformat()}")], "일정 전 시간 범위를 줄여 재평가하도록 검토")

        # 공통 risk 8개 한도 초과 시 나머지 코드도 요약해 검토 누락을 숨기지 않습니다.
        if len(risks) > 8:
            overflow = ", ".join(item.code for item in risks[7:])
            risks = risks[:7] + [OpinionRisk(code="additional_concerns", summary="추가 검토 항목: " + overflow)]
        reviewed = [item.confidence for item in (state, recommendation) if item is not None]
        confidence = min(reviewed) if reviewed and all(value is not None for value in reviewed) else None
        conclusion = "concerns: 전달된 의견의 근거/제약을 재검토할 항목이 있습니다. 최종 선택은 사용자에게 있습니다." if risks else "PASS: 지원하는 검사 범위에서 추가 우려를 찾지 못했습니다. 의미 전체의 보증은 아닙니다."
        return AgentOpinion(agent_name="critic", conclusion=conclusion, confidence=confidence, evidence=evidence, risks=risks, suggested_actions=[SuggestedAction(type="reflection", intent="review_opinion", mode="suggest", summary=direction) for direction in directions], needs_user_input=needs_input, result_status="NEEDS_INPUT" if needs_input else "OK")
