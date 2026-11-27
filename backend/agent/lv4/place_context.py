"""기존 Place v0.1의 관찰/선호를 최소화합니다. 좌표/ID/metadata는 없습니다."""

import re
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, PrivateAttr, model_validator
from agent.recommendation_context import HOME_PATTERN, question_topics, recommendation_needed
from .schemas import ContractModel, Score


class ReportedPlaceMeaning(ContractModel):
    quote: Annotated[str, Field(strict=True, min_length=1, max_length=120)]
    purpose: Annotated[str, Field(strict=True, min_length=1, max_length=40)] | None = None
    scope: Literal['current','past','enduring']
    basis: Literal['USER_REPORTED'] = 'USER_REPORTED'
    kind: Literal['preference','experience']

class PlaceContext(ContractModel):
    """방문은 선호가 아니며 occurred_at 미상과 기록 생성 시각을 분리합니다."""

    place_name: Annotated[str, Field(strict=True, min_length=1, max_length=120, pattern=r"\S")]
    kind: Literal["visit", "context", "preference"]
    preference: Literal["like", "dislike"] | None = None
    occurred_at: AwareDatetime | None = None
    created_at: AwareDatetime
    confidence: Score | None = None
    relevance: Score
    report: ReportedPlaceMeaning | None = None
    preference_status: Literal['conflict'] | None = None
    confirmed_place_label: Annotated[str, Field(strict=True,min_length=1,max_length=500)] | None = None
    _source_origin: object | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def validate_preference(self) -> "PlaceContext":
        """기존 Place의 kind/preference 조합을 그대로 강제합니다."""
        if (self.kind == "preference") != (self.preference is not None):
            raise ValueError("preference 방향은 kind=preference에만 필요합니다.")
        return self


def place_question(question: str) -> bool:
    """기존 필요성/주제 helper와 작은 장소 표현 경계만 사용합니다. NLP router가 아닙니다."""
    return recommendation_needed(question) and (bool(re.search(r"어디|장소|갈까|카페|도서관|산책", question)) or bool(re.search(HOME_PATTERN, question)))


def related_place(item: PlaceContext, question: str) -> bool:
    """명시적 장소/기존 주제 일치 또는 일반 어디 질문만 인정합니다. 선호를 추측하지 않습니다."""
    if item.report is not None and item.report.purpose is not None:
        return place_question(question) and (item.place_name in question or item.report.purpose in question)
    return place_question(question) and (item.place_name in question or "어디" in question or any(
        bool(re.search(HOME_PATTERN, item.place_name)) if topic == "집" else topic in item.place_name.lower()
        for topic in question_topics(question)))


def place_summary(item):
    import json
    return json.dumps(item.model_dump(mode='json', exclude={'confidence','relevance'}, exclude_none=True), ensure_ascii=False)


def current_preference_report(item, question):
    """현재 직접 발화를 우선하되 과거 동명 기록과 같은 Identity라고 연결하지 않습니다."""
    from agent.semantic_grounding import _source_propositions, _norm
    # 부정 보고도 현재 발화입니다. 이를 반대 방향의 확정 선호로 바꾸지는 않습니다.
    return any(claim[0] == 'preference' and claim[1] != 'past'
        and claim[2] == _norm(item.place_name) for claim in _source_propositions(question))
