"""Server-owned, source-attributed Object clarification; never a mutation or Suggest."""
import json
from typing import Literal
from .schemas import ContractModel, ShortText


class ObjectQuestion(ContractModel):
    purpose: Literal['experience_followup','condition_check','replacement_check','ownership_check']
    object_ref: Literal['object_0']

    def refs(self):
        return [self.object_ref]

    def render(self,question,summaries,labels):
        from .object_context import requested_facets
        required={'experience_followup':{'evaluation'},'condition_check':{'condition','repair'},
            'replacement_check':{'evaluation'},'ownership_check':{'ownership','purchase','purchase_intent'}}[self.purpose]
        if not required & requested_facets(question):raise ValueError('object_question_purpose_unconfirmed')
        topics={'experience_followup':('사용','쓰','경험','평가','불편','만족','이유','목적'),
            'condition_check':('고장','수리','상태','작동'),'replacement_check':('구매','교체'),
            'ownership_check':('소유','구매','사고','살','가지고','내 것')}
        if not any(w in question for w in topics[self.purpose]):raise ValueError('object_question_purpose_unconfirmed')
        data=json.loads(summaries[self.object_ref]);label=labels[self.object_ref]
        if data.get('user_reported') is not True or not label:raise ValueError('object_question_source_unconfirmed')
        state=data['current'];history=data['history']
        facts=[f for f in history if f['kind'] in required]
        if self.purpose in {'experience_followup','replacement_check'}:
            facts=[f for f in facts if f.get('reason')]
            if state.get('evaluation') is not None:
                facts=[f for f in facts if f['scope']=='current' and f['value']==state['evaluation']]
            elif len({f['value'] for f in facts})>1:raise ValueError('object_question_evaluation_conflict')
        if not facts:raise ValueError('object_question_evidence_insufficient')
        quotes=' / '.join(dict.fromkeys(json.dumps(f['quote'],ensure_ascii=False) for f in facts))
        text=f'사물 {json.dumps(label,ensure_ascii=False)}에 대해 직접 보고하신 {quotes}를 참고했어요. '
        if state.get('condition')=='working':text+='현재 정상 작동한다는 사용자 보고와 과거 경험은 구분했어요. '
        elif state.get('condition')=='broken':text+='현재 고장 상태라는 사용자 보고가 있지만 원인은 확인하지 않았어요. '
        else:text+='이 경험만으로 현재 고장 여부나 원인을 확정하지 않아요. '
        if state.get('ownership')=='not_owns':text+='현재 본인 소유가 아니라는 보고를 함께 구분했어요. '
        elif state.get('ownership')=='owns':text+='본인 소유라는 현재 보고이며 외부 소유 인증은 아니에요. '
        if any(f['kind']=='purchase_intent' for f in history):text+='구매 희망·계획은 소유 사실과 구분했어요. '
        followup={'experience_followup':'보고한 불편이나 만족 이유가 지금의 사용 목적에서도 이어지는지 확인해볼까요?',
            'condition_check':'과거 경험과 구분해 지금의 사용·작동 상태를 확인해볼까요?',
            'replacement_check':'구매나 교체를 결정하기 전에 이 경험이 지금도 적용되는지 확인해볼까요?',
            'ownership_check':'구매 의사와 구분해 지금 소유·사용하는 대상이 맞는지 확인해볼까요?'}[self.purpose]
        reply=text+followup
        if len(reply)>500:raise ValueError('object_question_expression_budget')
        return reply
