"""모델은 근거를 선택하고 서버만 출처 귀속 확인 문구를 구성합니다."""
import json
from typing import Literal
from pydantic import model_validator
from .schemas import ContractModel, ShortText

PURPOSES = {'reading': '독서', 'study': '공부', 'rest': '휴식'}


class PlaceQuestion(ContractModel):
    purpose: Literal['reading', 'study', 'rest']
    preference_ref: ShortText
    experience_ref: ShortText | None = None

    @model_validator(mode='after')
    def distinct(self):
        if self.preference_ref == self.experience_ref:
            raise ValueError('place_question_duplicate')
        return self

    def refs(self):
        return [self.preference_ref] + ([self.experience_ref] if self.experience_ref else [])

    def render(self, question, summaries):
        from .place_context import PlaceContext, place_question, current_preference_report
        purpose = PURPOSES[self.purpose]
        if not place_question(question) or purpose not in question:
            raise ValueError('place_question_purpose_unconfirmed')
        reports = []
        for ref, expected in zip(self.refs(), ['preference', 'visit']):
            item = PlaceContext.model_validate({**json.loads(summaries[ref]), 'relevance': 1})
            if expected == 'preference' and current_preference_report(item,question):
                raise ValueError('place_question_current_report_precedes_history')
            if (item.kind != expected or item.report is None or item.preference_status is not None
                    or item.report.purpose != purpose or item.report.basis != 'USER_REPORTED'
                    or (expected == 'preference' and item.report.scope == 'past')
                    or (expected == 'visit' and item.report.kind != 'experience')
                    or '?' in item.report.quote or '？' in item.report.quote):
                raise ValueError('place_question_report_unconfirmed')
            reports.append(json.dumps(item.report.quote, ensure_ascii=False))
        # 보고의 원문을 인용할 뿐 특정 장소의 객관적 상태나 적합성을 확정하지 않습니다.
        text = f'{purpose} 장소를 고를 때, 직접 보고하신 선호 {reports[0]}'
        if len(reports) == 2:
            text += f'와 경험 {reports[1]}'
        return text + '를 참고했어요. 과거 보고가 현재 장소의 상태를 증명하지는 않아요. 지금도 이 선호를 적용하고 현재 조건을 확인한 뒤 고를까요?'
