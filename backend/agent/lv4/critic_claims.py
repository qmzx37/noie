"""Bounded claim-local review. No DB/model calls, new facts or action rewriting."""
import hashlib
import json

from .schemas import ClaimIssue,ClaimReview,OpinionEvidence,OpinionRisk,ReviewedArgument
from .critic_arguments import CODES as ARGUMENT_CODES, review_arguments

ISOLATED_CODES={'unverified_outcome_guarantee','unverified_completion','missing_comparison_constraint','duplicate_alternative','unverifiable_candidate'} | (ARGUMENT_CODES-{'unbound_argument'})

def fingerprint(recommendation,question):
    value=dict(question=question,recommendation=recommendation.model_dump(mode='json'))
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def issue(risk,refs,location):
    if risk.code in {'unsupported_inference','insufficient_evidence','invalid_place_evidence','unverifiable_candidate'}:
        disposition,direction='verify_evidence','주장에 직접 대응하는 근거를 확인하고 없으면 단정을 제외하세요.'
    elif risk.code in {'upstream_needs_input','missing_choice_input','insufficient_temporal_info'}:
        disposition,direction='ask_user','해당 판단에 필요한 누락 정보만 확인하세요.'
    elif risk.code in {'confidence_overstatement','state_confidence_overstatement'}:
        disposition,direction='revise_expression','신뢰도를 사실 증명으로 쓰지 말고 표현의 불확실성을 보존하세요.'
    elif location=='rationale' and risk.code in ISOLATED_CODES:
        disposition,direction='remove_claim','지원되지 않는 이유를 사실 근거로 재사용하지 마세요. 독립 행동은 별도 검토하세요.'
    elif risk.code in ISOLATED_CODES:
        disposition,direction='reject','이 후보를 제외하고 독립적으로 유효한 기존 후보만 남기세요.'
    else:
        disposition,direction='reconsider','지적된 원문·대상·시점·제약을 재검토하세요. 새 사실이나 행동을 만들지 마세요.'
    return ClaimIssue(code=risk.code,summary=risk.summary,evidence_refs=tuple(refs),disposition=disposition,direction=direction)

def completion_issue(text,supported):
    from agent.behavior_specialist import BehaviorSpecialist
    from agent.behavior_schemas import BehaviorContext
    analyzer=BehaviorSpecialist()
    claims=analyzer.analyze(BehaviorContext(current_utterance=text)).behaviors
    if any(b.status=='performed' and b.action not in supported for b in claims):
        return OpinionRisk(code='unverified_completion',summary='현재 사용자 원문의 수행 근거 없이 완료를 주장했습니다.')

def comparison_issues(rec):
    chunks=''.join(r.summary for r in rec.risks if r.code=='candidate_comparison')
    if not chunks:return {}
    from agent.joint_judgment import reviewed_opinion
    if not reviewed_opinion(rec):return {}
    try:
        rows=json.loads(chunks);available={e.evidence_ref for e in rec.evidence if e.source_type!='opinion'}
        missing={}
        if not isinstance(rows,list) or len(rows)!=len(rec.suggested_actions):raise ValueError
        for index,row in enumerate(rows):
            refs=set(row['evidence_refs']);required=set(row['hard_constraint_refs'])
            if not refs<=available or not required<=refs:
                missing[index]=OpinionRisk(code='missing_comparison_constraint',summary='비교 전제의 필수 근거가 후보 의존성에 포함되지 않았습니다.')
        return missing
    except (ValueError,TypeError,KeyError):
        return {i:OpinionRisk(code='missing_comparison_constraint',summary='비교 전제와 후보별 근거 대응을 검증할 수 없습니다.') for i in range(len(rec.suggested_actions))}

def review_claims(request,checker,baseline):
    rec=request.recommendation_opinion
    if rec is None or rec.result_status!='OK' or not 1<=len(rec.suggested_actions)<=2:return baseline
    stamp=fingerprint(rec,request.current_utterance);rows=[];added=[];seen=set();comparison=comparison_issues(rec)
    from agent.behavior_specialist import BehaviorSpecialist
    from agent.behavior_schemas import BehaviorContext
    supported={b.action for b in BehaviorSpecialist().analyze(BehaviorContext(current_utterance=request.current_utterance)).behaviors if b.status=='performed'}
    # Each probe uses the same typed constraints, without unrelated candidate assertions.
    for index,candidate in enumerate(rec.suggested_actions):
        evidence=[e for e in rec.evidence if not (e.source_type=='opinion' and (e.evidence_ref or '').startswith('recommendation_rationale_'))]
        probe=rec.model_copy(update=dict(conclusion=candidate.summary,suggested_actions=[candidate],evidence=evidence,rationale_for_review=None))
        result=checker(request.model_copy(update={'recommendation_opinion':probe}))
        risks=list(result.risks)
        for extra in (completion_issue(candidate.summary,supported),comparison.get(index)):
            if extra is not None:risks.append(extra);added.append(extra)
        if rec.candidate_contract=='bounded_behavior':
            from agent.behavior_proposal import short_behavior_proposal
            if not short_behavior_proposal(candidate.summary):
                risk=OpinionRisk(code='unverifiable_candidate',summary='일반 행동 제안 계약에서 원자적인 행동과 미검증 주장을 분리할 수 없습니다. 구조화 근거 검토가 필요합니다.')
                risks.append(risk);added.append(risk)
        normalized=' '.join(candidate.summary.split()).casefold()
        if normalized in seen:
            risk=OpinionRisk(code='duplicate_alternative',summary='동일한 행동 문구를 독립적인 대안처럼 반복했습니다.')
            risks.append(risk);added.append(risk)
        seen.add(normalized)
        risks=list({r.code:r for r in risks}.values())[:8]
        refs=list(dict.fromkeys(e.evidence_ref for e in result.evidence if e.source_type!='opinion' and e.evidence_ref))
        rows.append(ClaimReview(input_sha256=stamp,location='candidate',candidate_index=index,reviewed_text=candidate.summary,
            issues=tuple(issue(r,refs,'candidate') for r in risks)))
    rationale=rec.rationale_for_review or ''.join(e.summary for e in rec.evidence
        if e.source_type=='opinion' and (e.evidence_ref or '').startswith('recommendation_rationale_'))
    if rationale:
        probe=rec.model_copy(update=dict(conclusion='추천 이유 검토',suggested_actions=[],rationale_for_review=rationale))
        result=checker(request.model_copy(update={'recommendation_opinion':probe}))
        # Generic-choice quality checks apply to actions, not a rationale-only probe.
        risks=[r for r in result.risks if r.code not in {'generic_choice_advice','generic_primary_choice'}]
        rows.append(ClaimReview(input_sha256=stamp,location='rationale',reviewed_text=rationale,
            issues=tuple(issue(r,('current',),'rationale') for r in risks[:8])))
    arguments=review_arguments(request,rows)
    for key,issues in arguments.items():
        if issues and key[0]=='rationale' and not rationale:
            for index in range(len(rec.suggested_actions)):
                arguments.setdefault(('candidate',index),[]).extend(issues)
            break
    facts={f.key:f for f in request.semantic_facts}
    available={e.evidence_ref for e in rec.evidence if e.source_type!='opinion'}
    bound=[]
    for row in rows:
        reviewed=[]
        for check in rec.reasoning_checks:
            if ((check.location,check.candidate_index)!=(row.location,row.candidate_index)
                    or check.text not in row.reviewed_text or any(k not in facts for k in check.premise_keys)):
                continue
            refs=tuple(dict.fromkeys(facts[k].source_ref for k in check.premise_keys))
            if set(refs)<=available:reviewed.append(ReviewedArgument(check=check,evidence_refs=refs))
        bound.append(row.model_copy(update={'issues':tuple([*row.issues,*arguments.get((row.location,row.candidate_index),[])][:8]),
            'reviewed_arguments':tuple(reviewed)}))
    rows=bound
    added.extend(OpinionRisk(code=i.code,summary=i.summary) for issues in arguments.values() for i in issues)
    risks=list({r.code:r for r in [*baseline.risks,*added]}.values())
    if len(risks)>8:risks=risks[:7]+[OpinionRisk(code='additional_concerns',summary='추가 검토 항목은 claim_reviews에서 확인하세요.')]
    evidence=list(baseline.evidence)
    if added and not any(e.source_type=='utterance' and e.summary==request.current_utterance for e in evidence):
        evidence=[OpinionEvidence(source_type='utterance',evidence_ref='current',summary=request.current_utterance),*evidence][:16]
    return baseline.model_copy(update=dict(claim_reviews=tuple(rows),risks=risks,evidence=evidence,
        conclusion='concerns: 후보별 주장과 근거의 보완 지점을 확인하세요.' if risks else baseline.conclusion))

def independent_candidates(rec,critic,question,review_codes):
    """Narrow consumer: remove reviewed unsafe claims, never invent/rephrase actions."""
    if not critic or not critic.claim_reviews or not review_codes or not review_codes<=ISOLATED_CODES:return None
    rows=critic.claim_reviews;stamp=fingerprint(rec,question)
    candidates={r.candidate_index:r for r in rows if r.location=='candidate'}
    if set(candidates)!=set(range(len(rec.suggested_actions))) or any(r.input_sha256!=stamp for r in rows):return None
    rationale=rec.rationale_for_review or ''.join(e.summary for e in rec.evidence
        if e.source_type=='opinion' and (e.evidence_ref or '').startswith('recommendation_rationale_'))
    shared=[r for r in rows if r.location=='rationale']
    if len(shared)!=bool(rationale) or (shared and shared[0].reviewed_text!=rationale):return None
    covered={i.code for r in rows for i in r.issues}
    if not review_codes<=covered:return None
    keep=[]
    for index,candidate in enumerate(rec.suggested_actions):
        row=candidates[index]
        if row.reviewed_text!=candidate.summary:return None
        if not row.issues:keep.append(candidate)
    # A shared unresolved issue must not be treated as an independent candidate fix.
    if any(i.disposition!='remove_claim' for r in rows if r.location=='rationale' for i in r.issues):return None
    return keep
