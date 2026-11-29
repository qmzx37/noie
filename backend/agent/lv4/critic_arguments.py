"""기존 typed 근거와 모델의 논증 후보 대조. 자유문장 함의 판별기가 아닙니다."""
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from .schemas import AgentOpinion, ClaimIssue, SemanticFact


CODES = {
    'missing_premise','contradicted_claim','non_entailing_evidence','necessary_not_sufficient',
    'unsupported_generalization','unsupported_best','temporal_expansion','unverified_cause',
    'inconsistent_claims','report_as_objective','conditional_promotion','wrong_claim_subject',
    'unbound_argument','conflicting_premises',
}


def comparable(value, predicate, source_ref):
    """기존 State 숫자 축의 동치만 비교합니다. 일반 문자열을 숫자로 추측하지 않습니다."""
    from .state_specialist import AXES
    domain={'body_source':'body','emotion_source':'emotion','cognitive_source':'cognitive'}.get(source_ref)
    if domain and predicate in AXES[domain]:
        try:
            number=Decimal(value)
            if number.is_finite() and 0<=number<=1:return number
        except InvalidOperation:pass
    return value


def fact_catalog(context, evidence):
    """권한·관련성 선택을 통과한 DTO만 읽고, 원문에서 새 사실을 추출하지 않습니다."""
    rows=[]
    def add(ref, predicate, value, scope, *, suffix=None, relation='observation',basis='reported'):
        if value is None or len(rows)>=32:return
        rendered=str(value)
        if len(rendered)>500:return
        rows.append(SemanticFact(key=f'{ref}.{suffix or predicate}',source_ref=ref,subject_ref=ref,
            predicate=predicate,value=rendered,time_scope=scope,relation=relation,basis=basis))
    for e in evidence:
        ref=e.evidence_ref
        if not ref:continue
        if e.source_type=='state' and ref in {'body_source','emotion_source','cognitive_source'}:
            from .state_specialist import review_state_axes
            axes=review_state_axes(AgentOpinion(agent_name='state',conclusion='Selected source',confidence=None,evidence=[e]))
            scope='current' if e.observed_at is not None else 'unknown'
            for axis,value in axes.items():add(ref,axis,value,scope)
        elif e.source_type=='object':
            try:data=json.loads(e.summary)
            except (TypeError,ValueError):continue
            if not isinstance(data,dict) or not isinstance(data.get('current'),dict) or not isinstance(data.get('history',[]),list):continue
            for kind,value in data.get('current',{}).items():add(ref,kind,value,'current')
            for index,item in enumerate(data.get('history',[])[:8]):
                if not isinstance(item,dict):continue
                scope='current' if item.get('scope')=='current' else 'past'
                add(ref,item['kind'],item.get('value'),scope,suffix=f'history_{index}')
                add(ref,'reported_reason',item.get('reason'),scope,suffix=f'reason_{index}',relation='interpretation')
        elif e.source_type=='place':
            from .place_context import PlaceContext
            p=PlaceContext.model_validate({**json.loads(e.summary),'relevance':1})
            scope='past' if p.kind=='visit' else 'current' if p.kind=='context' else 'unknown'
            if p.report:scope={'past':'past','current':'current','enduring':'unknown'}[p.report.scope]
            add(ref,'report_kind',p.kind,scope)
            add(ref,'preference',p.preference,scope)
            if p.report:
                add(ref,'reported_reason',p.report.quote,scope,relation='interpretation')
                add(ref,'purpose',p.report.purpose,scope)
        elif e.source_type=='schedule':
            # 시간 창은 실행 결과나 수행 능력을 보장하는 충분조건이 아닙니다.
            add(ref,'time_window',e.summary,'current',relation='necessary')
        elif e.source_type=='goal':add(ref,'declaration',e.summary,'past')
        elif e.source_type in {'memory','relationship'}:
            # 유효한 출처라도 요약문 전체의 의미가 직접 보고 사실로 검증된 것은 아닙니다.
            add(ref,'source_text',e.summary,'past' if e.observed_at and e.observed_at<context.reference_time else 'unknown',basis='unknown')
    return tuple(rows)


def review_arguments(request):
    rec=request.recommendation_opinion
    if rec is None or not rec.reasoning_checks:return {}
    facts={f.key:f for f in request.semantic_facts}
    result=defaultdict(list);seen=defaultdict(set)
    rationale=rec.rationale_for_review or ''
    for claim in rec.reasoning_checks:
        target=(claim.location,claim.candidate_index)
        text=(rec.suggested_actions[claim.candidate_index].summary
              if claim.location=='candidate' and claim.candidate_index<len(rec.suggested_actions)
              else rationale if claim.location=='rationale' else '')
        selected=[facts[k] for k in claim.premise_keys if k in facts]
        def flag(code,summary,condition,disposition='verify_evidence'):
            # 주장의 거짓을 단정하지 않고 해당 결론을 쓸 수 있는 조건을 남깁니다.
            result[target].append(ClaimIssue(code=code,summary=summary,
                evidence_refs=tuple(dict.fromkeys(f.source_ref for f in selected)),
                disposition='remove_claim' if claim.location=='rationale' else disposition,
                direction='이 주장을 확정 근거로 사용하지 말고, '+condition,
                claim_text=claim.text,required_condition=condition,impact='assertion'))
        if claim.text not in text:
            flag('unbound_argument','검토 주장과 실제 후보/이유가 일치하지 않습니다.','정확한 검토 대상 문구를 다시 연결하세요.','reconsider')
            continue
        if len(selected)!=len(claim.premise_keys):
            flag('missing_premise','서버가 제공한 근거를 찾지 못했습니다.','현재 사용 가능한 직접 근거를 확인하세요.')
            continue
        if any(f.subject_ref!=claim.subject_ref for f in selected):
            flag('wrong_claim_subject','다른 대상의 근거를 현재 주장에 사용했습니다.','같은 대상의 근거인지 확인하세요.')
            continue
        # 가설과 조건문은 사실 승격과 다릅니다. 의미 대응 자체는 여전히 모델 평가 대상입니다.
        if claim.basis in {'hypothesis','conditional'}:continue
        if claim.derivation=='causal':
            flag('unverified_cause','관찰·선후·사용자 해석만으로 원인은 검증되지 않습니다.',
                 '원인 단정은 제외하고 가설로 유지하거나 독립적인 원인 근거를 확인하세요.')
            continue
        if (claim.derivation=='sufficiency' and any(f.relation=='necessary' for f in selected)
                and not any(f.predicate==claim.predicate for f in selected)):
            flag('necessary_not_sufficient','필요한 조건 충족만으로 충분성이나 결과를 보장할 수 없습니다.',
                 '나머지 필수 조건과 수행 가능성을 확인하고 조건부로 표현하세요.')
            continue
        if claim.derivation=='exclusion':
            flag('unsupported_best','한 대안의 제외는 다른 대안이 최선이라는 증거가 아닙니다.',
                 '유효한 대안의 장단점을 독립적으로 비교하세요.','reconsider')
            continue
        if claim.quantifier=='universal':
            flag('unsupported_generalization','개별 보고만으로 전체 경우를 일반화할 수 없습니다.',
                 '보고된 대상과 경험 범위로 주장을 제한하세요.')
        same=[f for f in selected if f.predicate==claim.predicate]
        if not same:
            flag('non_entailing_evidence','근거는 존재하지만 해당 술어를 직접 뒷받침하지 않습니다.',
                 '해당 주장에 직접 대응하는 근거를 확인하세요.')
            continue
        temporal=[f for f in same if f.time_scope==claim.time_scope]
        if not temporal:
            flag('temporal_expansion','근거 시점과 주장 시점이 다릅니다.',
                 '보고 시점의 내용으로 한정하거나 현재 상태를 확인하세요.')
            continue
        values={comparable(f.value,f.predicate,f.source_ref) for f in temporal}
        value=comparable(claim.value,claim.predicate,claim.subject_ref)
        if len(values)>1:
            flag('conflicting_premises','현재 근거끼리 상충해 하나의 값으로 확정할 수 없습니다.',
                 '상충하는 보고 중 무엇이 현재 유효한지 확인하세요.','ask_user')
            continue
        if any(f.basis in {'conditional','proposed','unknown'} for f in temporal):
            flag('conditional_promotion','조건·제안·미확인을 확정 보고로 승격했습니다.',
                 '불확실성을 보존하고 사실 확인 전 확정하지 마세요.')
            continue
        if claim.basis=='objective':
            flag('report_as_objective','사용자 보고가 외부 객관적 사실의 검증을 대신하지 않습니다.',
                 '사용자 보고로 귀속하거나 독립적인 확인 근거를 확보하세요.')
        if value not in values:
            flag('contradicted_claim','같은 대상·술어·시점의 유효 보고와 값이 다릅니다.',
                 '현재 유효한 보고 값을 확인하고 잘못된 주장을 제외하세요.','reconsider')
        key=(target,claim.subject_ref,claim.predicate,claim.time_scope)
        seen[key].add(value)
        if len(seen[key])>1:
            flag('inconsistent_claims','같은 범위의 상충하는 값을 동시에 확정했습니다.',
                 '상충하는 주장 중 무엇이 유효한지 확인하세요.','reconsider')
    # 연결되지 않은 대상 지적은 기존 후보의 정상 판정을 가장하지 않도록 전체 보류합니다.
    valid={('candidate',i) for i in range(len(rec.suggested_actions))}|{('rationale',None)}
    invalid=[issue for key,issues in result.items() if key not in valid for issue in issues]
    if invalid:
        for i in range(len(rec.suggested_actions)):result[('candidate',i)].extend(invalid)
    return result
