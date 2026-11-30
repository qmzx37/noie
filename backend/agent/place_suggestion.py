"""Bounded server-owned Place suggestions; model strings never become facts."""
import json
from typing import Literal,Annotated
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

PROFILE='place-suggestion-v1'
PURPOSES={'reading':'독서','study':'공부','rest':'휴식'}


class PlaceSuggestion(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True)
    version: Literal['place-suggestion-v1']
    purpose: Literal['reading','study','rest']
    preference_ref: str=Field(min_length=1,max_length=64)
    experience_refs: tuple[Annotated[str,Field(min_length=1,max_length=64)],...]=Field(default=(),max_length=2)

    def refs(self):return (self.preference_ref,*self.experience_refs)

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.refs()))!=len(self.refs()):raise ValueError('place_suggestion_duplicate_ref')
        return self

    def question(self,text):
        from agent.lv4.place_context import place_question
        if not place_question(text) or PURPOSES[self.purpose] not in text:
            raise ValueError('place_suggestion_purpose_unconfirmed')

    def arguments(self,summaries):
        from agent.lv4.place_context import PlaceContext
        from agent.recommendation_schemas import RecommendationArguments
        if set(summaries)!=set(self.refs()):raise ValueError('place_suggestion_reports_incomplete')
        values=[PlaceContext.model_validate({**json.loads(summaries[r]),'relevance':1}) for r in self.refs()]
        preference=values[0];purpose=PURPOSES[self.purpose]
        if (preference.kind!='preference' or preference.preference!='like' or preference.preference_status
                or not preference.confirmed_place_label or preference.report is None or preference.report.scope=='past'):
            raise ValueError('place_suggestion_preference_unconfirmed')
        for index,item in enumerate(values):
            if (item.report is None or item.report.purpose!=purpose or item.report.basis!='USER_REPORTED'
                    or item.preference_status or item.confirmed_place_label!=preference.confirmed_place_label
                    or (index>0 and (item.kind!='visit' or item.report.kind!='experience'))):
                raise ValueError('place_suggestion_report_unconfirmed')
        label=json.dumps(preference.confirmed_place_label,ensure_ascii=False)
        primary=f'{label}(사용자 지정 장소)에서 {purpose}해 보는 것을 제안해요.'
        reason='직접 보고하신 선호 '+json.dumps(preference.report.quote,ensure_ascii=False)
        for item in values[1:]:reason+='와 경험 '+json.dumps(item.report.quote,ensure_ascii=False)
        reason+='를 참고한 후보예요. '
        if len(values)>1:reason+='보고하신 경험의 평가도 함께 고려해 주세요. '
        reason+='현재 조건을 확인한 뒤 선택해 주세요. 현재 영업·혼잡도·거리·적합성을 확인한 뜻은 아니며 예약이나 실행은 하지 않았어요.'
        return RecommendationArguments(primary_action=primary,rationale=reason,confidence=.7,recommendation_kind='direct')


class PlaceSuggestionMaterial(BaseModel):
    """Server-produced material, re-derived from current evidence before every reuse."""
    model_config=ConfigDict(extra='forbid',frozen=True)
    candidate: PlaceSuggestion
    identity_id: UUID
    summaries: dict[str,str]=Field(min_length=1,max_length=3)
    sources: tuple[dict,...]=Field(min_length=1,max_length=3)

    def arguments(self):return self.candidate.arguments(self.summaries)
    def reply(self):
        args=self.arguments()
        return args.rationale+'\n- 선택 후보: '+args.primary_action


def select_material(choice,question,summaries,origins,sources):
    from agent.lv4.place_context import PlaceContext,current_preference_report
    choice.question(question)
    selected={ref:summaries[ref] for ref in choice.refs()}
    identities={getattr(origins.get(ref),'identity_id',None) for ref in choice.refs()}
    if len(identities)!=1 or None in identities:raise ValueError('place_suggestion_identity_unconfirmed')
    identity=next(iter(identities))
    visits=set()
    for ref,summary in summaries.items():
        item=PlaceContext.model_validate({**json.loads(summary),'relevance':1})
        if current_preference_report(item,question):raise ValueError('place_suggestion_current_report_precedes_history')
        if getattr(origins.get(ref),'identity_id',None)!=identity:continue
        if item.preference_status or (item.kind=='preference' and item.preference!='like'):
            raise ValueError('place_suggestion_conflicting_report')
        if item.kind=='visit':visits.add(ref)
    if set(choice.experience_refs)!=visits:raise ValueError('place_suggestion_experience_omitted')
    value=PlaceSuggestionMaterial(candidate=choice,identity_id=identity,summaries=selected,
        sources=tuple(sources[ref] for ref in choice.refs()))
    value.arguments()
    return value


def marked(decision):return isinstance(decision,dict) and 'place_suggestion' in decision


def require_arguments(arguments,decision):
    material=PlaceSuggestionMaterial.model_validate(decision['place_suggestion'])
    if decision.get('status')!='ADOPTED' or decision.get('source')!='lv4' or arguments!=material.arguments():
        raise ValueError('place_suggestion_contract_changed')
    return material


def validate_saved(db,action):
    from agent.chat_recommendation_binding import _read_binding
    from models import Message
    decision=(action.metadata_ or {}).get('chat_delivery',{}).get('decision')
    if not marked(decision):return
    material=PlaceSuggestionMaterial.model_validate(decision['place_suggestion'])
    envelope=_read_binding(action)
    if not envelope.evidence_complete:raise ValueError('place_suggestion_proof_incomplete')
    source=db.get(Message,action.message_id,populate_existing=True)
    if source is None or source.user_id!=action.user_id or source.role!='user' or source.conversation_id!=action.conversation_id:
        raise ValueError('place_suggestion_request_changed')
    validate_material(db,action.user_id,source,material)
    material_refs={s['evidence_ref'] for s in material.sources}
    if material_refs!={s.evidence_ref for s in envelope.evidence if s.domain=='place' and s.usage=='MODEL_REPORTED_USED'}:
        raise ValueError('place_suggestion_receipt_sources_changed')
    from agent.chat_recommendation_binding import SourceBinding
    bound={s.evidence_ref:s for s in envelope.evidence if s.domain=='place'}
    if any(bound.get(raw['evidence_ref'])!=SourceBinding.model_validate(raw) for raw in material.sources):
        raise ValueError('place_suggestion_receipt_binding_changed')


def validate_material(db,owner,source,material):
    from agent.place_read_scope import read_scope
    with read_scope(db):return _validate_material(db,owner,source,material)


def _validate_material(db,owner,source,material):
    from agent.chat_recommendation_binding import SourceBinding,digest
    from agent.place_experience_service import read_place_sources
    from datetime import datetime,timezone
    summaries={};origins={};proofs={}
    now=datetime.now(timezone.utc)
    links=[SourceBinding.model_validate(raw) for raw in material.sources]
    if (any(link.domain!='place' or link.owner_id!=owner for link in links)
            or len({link.evidence_ref for link in links})!=len(links)):
        raise ValueError('place_suggestion_owner_changed')
    try:current=read_place_sources(db,owner,(link.record_id for link in links),now,source.content)
    except PermissionError:raise ValueError('place_suggestion_source_changed') from None
    for raw,link in zip(material.sources,links):
        origin=current[link.record_id]
        # 이 계약은 사용자 preference/visit 보고만 허용합니다. 현재 위치의 별도 snapshot과 혼합하지 않습니다.
        if (json.loads(origin.summary)['kind'] not in {'preference','visit'}
                or (origin.source_ids or (origin.message_id,))!=link.message_ids
                or digest(origin.snapshot)!=link.snapshot_sha256):
            raise ValueError('place_suggestion_source_changed')
        summaries[link.evidence_ref]=origin.summary;origins[link.evidence_ref]=origin;proofs[link.evidence_ref]=raw
    if select_material(material.candidate,source.content,summaries,origins,proofs)!=material:
        raise ValueError('place_suggestion_material_changed')
