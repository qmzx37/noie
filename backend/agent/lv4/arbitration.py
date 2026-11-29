"""기존 후보와 정확히 결속된 검토의 조정. DB/후보 생성/재실행 권한 없음."""
import hashlib
import json

from .critic_claims import fingerprint
from .critic_arguments import CODES as ARGUMENT_CODES
from .schemas import CandidateDecision,ClaimIssue,DecisionRepair,DecisionResolution,DecisionConsideration

SOFT={'historical_risk','relationship_explanation_caution','generic_choice_advice','generic_primary_choice','partial_state','partial_context'}
SHARED_REPAIR=(ARGUMENT_CODES-{'unbound_argument'})|{
    'unverified_outcome_guarantee','unverified_completion','unsupported_inference','opinion_conflict',
    'unsupported_relationship_rationale','relationship_overinterpretation','memory_overapplication',
    'coercion','guilt_pressure','state_confidence_overstatement','confidence_overstatement',
    'place_preference_inference','place_cross_domain_inference','stale_place_overapplication'}
PUBLIC_REASONS={
    'comparison_conditional':'대안의 비교와 전제에는 아직 확인되지 않은 조건이 있어요. 어느 쪽이 더 낫다고 확정하지 않고 기존 선택지를 남겼습니다. 결과나 수행 가능성을 보장하지 않습니다.',
    'conditional':'확인되지 않은 조건은 남겨 두고 검토 가능한 기존 후보를 유지했습니다. 결과나 수행 가능성을 보장하지 않습니다.',
    'alternatives':'현재 근거로 우열을 확정하지 않고 유효한 대안을 함께 남겼습니다. 최종 선택은 사용자에게 있습니다.',
    'single':'검토 결과에 맞는 기존 후보를 선택지로 유지했습니다. 최종 선택은 사용자에게 있습니다.',
}
COMPARISON_REPAIR={'unknown_as_failure','unsupported_exclusion','unsupported_superiority','comparison_information_needed','material_constraint_omitted'}


def candidate_id(action):
    # 표시 순서와 내부 번호는 판단의 동일성이나 우열이 아닙니다.
    return hashlib.sha256(json.dumps(action.model_dump(mode='json'),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def resolve(request):
    rec,critic=request.recommendation_opinion,request.critic_opinion
    # Typed specialist profiles validate the whole rendered candidate set, not isolated probes.
    # Keep their existing source/profile checks; this decision contract owns atomic Behavior choices.
    if rec is None or rec.candidate_contract!='bounded_behavior':return None
    stamp=fingerprint(rec,request.current_utterance)
    def unverified():
        issue=ClaimIssue(code='review_binding_unverified',summary='현재 후보와 검토의 결속을 확인하지 못했습니다.',
            disposition='reconsider',direction='현재 원문과 후보에 대한 검토를 다시 확인하세요.',impact='comparison')
        return DecisionResolution(input_sha256=stamp,outcome='hold',
            candidates=tuple(CandidateDecision(candidate_id=candidate_id(a),candidate_index=i,status='unverified',issue_codes=(issue.code,))
                for i,a in enumerate(rec.suggested_actions)),repairs=(DecisionRepair(scope='review',issue=issue),))
    if critic is None or not critic.claim_reviews or critic.result_status in {'ERROR','NOT_RUN'}:return unverified()
    rows=critic.claim_reviews
    candidates={r.candidate_index:r for r in rows if r.location=='candidate'}
    rationale=rec.rationale_for_review or ''.join(e.summary for e in rec.evidence
        if e.source_type=='opinion' and (e.evidence_ref or '').startswith('recommendation_rationale_'))
    shared=[r for r in rows if r.location=='rationale']
    if (len(rows)!=len(candidates)+len(shared) or len(candidates)!=len(rec.suggested_actions)
            or set(candidates)!=set(range(len(rec.suggested_actions))) or any(r.input_sha256!=stamp for r in rows)
            or any(candidates[i].reviewed_text!=a.summary for i,a in enumerate(rec.suggested_actions))
            or len(shared)!=bool(rationale) or (shared and shared[0].reviewed_text!=rationale)):
        return unverified()
    root={r.code for r in critic.risks};covered={i.code for r in rows for i in r.issues}
    if (root-covered-SOFT or covered-root-SOFT or 'unbound_argument' in covered):return unverified()
    available={e.evidence_ref for e in rec.evidence if e.source_type!='opinion'}
    if any(a.check not in rec.reasoning_checks or not set(a.evidence_refs)<=available
           for r in rows for a in r.reviewed_arguments):return unverified()
    from agent.behavior_proposal import short_behavior_proposal
    def repairable(issue,row):
        return (issue.code in COMPARISON_REPAIR and issue.impact=='comparison'
            and any(a.check.predicate in {'ranking','eligibility'} and a.check.text==issue.claim_text for a in row.reviewed_arguments))
    def claim_checks(issue,location,index=None):
        # 실패한 전제도 '모델이 주장한 참조'로만 보존합니다. 검증된 출처나 재실행 권한이 아닙니다.
        return tuple(c for c in rec.reasoning_checks if (c.location,c.candidate_index)==(location,index)
            and (issue.claim_text is None or c.text==issue.claim_text))
    repairs=[];decisions=[];selected=[];seen=set();considerations=[]
    targets={f'candidate_{i}':candidate_id(a) for i,a in enumerate(rec.suggested_actions)}
    for row in rows:
        for argument in row.reviewed_arguments:
            check=argument.check
            uncertain=check.basis in {'conditional','hypothesis'} or (check.predicate=='eligibility' and check.value=='unknown')
            disputed=any(repairable(i,row) and i.claim_text==check.text for i in row.issues)
            if not (uncertain or disputed):continue
            key=(targets.get(check.subject_ref) if check.predicate in {'ranking','eligibility'} else
                candidate_id(rec.suggested_actions[row.candidate_index]) if row.location=='candidate' else None)
            if check.predicate in {'ranking','eligibility'} and key is None:return unverified()
            considerations.append(DecisionConsideration(check=check,evidence_refs=argument.evidence_refs,
                candidate_id=key,status='unverified_comparison' if disputed else 'conditional'))
    shared_issues=[i for r in shared for i in r.issues]
    shared_block=any(i.code not in SHARED_REPAIR|SOFT for i in shared_issues)
    for issue in shared_issues[:8]:repairs.append(DecisionRepair(scope='shared',issue=issue,claim_checks=claim_checks(issue,'rationale')))
    partial_state=(request.state_opinion is not None and request.state_opinion.result_status=='NEEDS_INPUT'
                   and any(e.source_type=='state' for e in rec.evidence))
    for index,action in enumerate(rec.suggested_actions):
        row=candidates[index];issues=row.issues;original_hard=[i for i in issues if i.code not in SOFT]
        # A failed comparison assertion is not proof that its independent atomic action failed.
        repaired=any(repairable(i,row) for i in original_hard) and short_behavior_proposal(action.summary)
        hard=[i for i in original_hard if not (repaired and repairable(i,row))]
        key=candidate_id(action)
        conditional=any(a.candidate_id in {None,key} for a in considerations)
        if (action.type,action.intent,action.mode)!=('recommendation','suggest_recommendation','suggest'):
            status='excluded'
        elif shared_block:status='needs_evidence'
        elif not hard:status='conditional' if issues or shared_issues or partial_state or conditional else 'usable'
        elif any(i.disposition=='ask_user' for i in hard):status='needs_input'
        elif all(i.disposition in {'revise_expression','remove_claim'} for i in hard):status='revision'
        elif any(i.disposition=='verify_evidence' for i in hard):status='needs_evidence'
        else:status='excluded'
        conditions=tuple(dict.fromkeys([*(i.required_condition or i.direction for i in issues),
            *(f'{a.check.predicate}: {a.check.value} (미확인)' for a in considerations if a.candidate_id in {None,key})]))[:4]
        decisions.append(CandidateDecision(candidate_id=key,candidate_index=index,status=status,
            issue_codes=tuple(dict.fromkeys(i.code for i in issues))[:8],conditions=conditions))
        for issue in original_hard:
            if len(repairs)<8:repairs.append(DecisionRepair(candidate_id=key,scope='candidate',issue=issue,
                claim_checks=claim_checks(issue,'candidate',index)))
        if status in {'usable','conditional'} and key not in seen:
            selected.append(key);seen.add(key)
    if selected:
        outcome=('conditional' if any(d.status=='conditional' and d.candidate_id in selected for d in decisions)
                 else 'alternatives' if len(selected)>1 else 'single')
    else:
        statuses={d.status for d in decisions}
        if root and root<={'missing_premise','invalid_place_evidence','temporal_expansion'}:outcome='hold'
        elif 'needs_input' in statuses:outcome='needs_input'
        elif statuses=={'revision'}:outcome='revise'
        else:outcome='reconsider'
    return DecisionResolution(input_sha256=stamp,outcome=outcome,selected_candidate_ids=tuple(selected),
                              candidates=tuple(decisions),repairs=tuple(repairs),considerations=tuple(considerations))


def selected_actions(rec,resolution):
    seen=set();result=[]
    for decision in resolution.candidates:
        if (decision.status in {'usable','conditional'} and decision.candidate_id in resolution.selected_candidate_ids
                and decision.candidate_id not in seen):
            seen.add(decision.candidate_id);result.append(rec.suggested_actions[decision.candidate_index])
    return result


def public_reason(resolution):
    if resolution.outcome=='conditional' and resolution.considerations:return PUBLIC_REASONS['comparison_conditional']
    return PUBLIC_REASONS.get(resolution.outcome,'기존 행동 후보를 지지할 근거를 확인해볼까요?')
