"""Server-owned generic future operations; never evidence of an existing object or effect."""
from typing import Literal

from pydantic import ConfigDict, model_validator

from agent.lv4.schemas import ContractModel
from agent.recommendation_context import recommendation_needed
from agent.recommendation_schemas import RecommendationArguments

PROFILE = "future-work-v1"
REASON = "앞으로 시도할 수 있는 작업 제안입니다. 실제 수행이나 완료를 뜻하지 않습니다."
OPERATIONS = {
    ("visualize", "dependency_relations"): "작업 간 의존 관계를 그래프로 정리해 보세요.",
    ("align", "document_terminology"): "설계 문서를 작성하거나 검토할 때 용어를 일관되게 맞춰 보세요.",
    ("separate", "module_boundaries"): "모듈 경계를 역할과 책임에 따라 나눠 보세요.",
}


class FutureWork(ContractModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal["future-work-v1"]
    operation: Literal["visualize", "align", "separate"]
    target_category: Literal["dependency_relations", "document_terminology", "module_boundaries"]
    scope: Literal["generic"]

    @model_validator(mode="after")
    def supported_pair(self):
        if (self.operation, self.target_category) not in OPERATIONS:
            raise ValueError("future_work_pair_unsupported")
        return self

    def arguments(self):
        return RecommendationArguments(primary_action=OPERATIONS[self.operation, self.target_category],
            rationale=REASON, confidence=.7, recommendation_kind="direct")

    def reply(self):
        return REASON + "\n- 선택 후보: " + self.arguments().primary_action


def marked(decision):
    return isinstance(decision, dict) and "future_work" in decision


def require_arguments(value, decision):
    choice = FutureWork.model_validate(decision["future_work"])
    if (decision.get("status") != "ADOPTED" or decision.get("source") != "lv4"
            or value != choice.arguments()):
        raise ValueError("future_work_contract_invalid")
    return choice


def require_source(source, decision):
    if marked(decision):
        FutureWork.model_validate(decision["future_work"])
        if source is None or source.role != "user" or not recommendation_needed(source.content):
            raise ValueError("future_work_source_invalid")
