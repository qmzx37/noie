"""A request-only binding for the existing bounded Suggest grammar, not Memory."""
from datetime import datetime,timedelta,timezone
from typing import Literal
from pydantic import AwareDatetime,Field
from agent.lv4.schemas import ContractModel

KEY='current_utterance_judgment'


class Material(ContractModel):
    version:Literal['current-utterance-judgment-v1']='current-utterance-judgment-v1'
    question:str=Field(min_length=1,max_length=500)
    captured_at:AwareDatetime


def now_utc():return datetime.now(timezone.utc)


def marked(decision):return isinstance(decision,dict) and KEY in decision


def check(arguments,reply,decision,question,*,now=None):
    from agent.lv4.recommendation_specialist import current_only_request,contextual_candidate_order,planned_duration_seconds,prepare_evidence
    from agent.lv4.recommendation_context import RecommendationContext
    from agent.lv4.state_specialist import fuse_state
    from agent.recommendation_schemas import RecommendationArguments
    from lv4_production_service import validate_suggest_reply
    allowed={'status','source','confidence','risk_codes','confidence_basis',KEY}
    if (set(decision)-allowed or decision.get('status')!='ADOPTED' or decision.get('source')!='lv4'):
        raise ValueError('current_judgment_authority_changed')
    material=Material.model_validate(decision[KEY]);now=now or now_utc()
    if (material.question!=question or material.captured_at>now
            or not current_only_request(question,material.captured_at)):
        raise ValueError('current_judgment_source_changed')
    args=RecommendationArguments.model_validate(arguments)
    # 원래의 짧은 Suggest Guard를 그대로 사용하며 새 자유문장 허용 권한을 만들지 않습니다.
    validate_suggest_reply(reply,args,'lv4',decision=decision)
    context=RecommendationContext(current_utterance=question,reference_time=material.captured_at)
    choices=[args.primary_action,*([args.alternative_action] if args.alternative_action else [])]
    ordered,selection=contextual_candidate_order(choices,fuse_state(None,reference_time=material.captured_at,
        current_utterance=question),context,prepare_evidence(context))
    durations=[planned_duration_seconds(choice) for choice in choices]
    budget=selection['budget_seconds']
    if (selection['goal'] is None or budget is None or set(choices)!=set(ordered) or not all(durations)
            or max(durations)>(budget-(now-material.captured_at).total_seconds())):
        raise ValueError('current_judgment_time_or_purpose_changed')
    return material.captured_at+timedelta(seconds=budget-max(durations))
