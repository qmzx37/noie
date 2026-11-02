"""OpenAI structured output으로 장기 기억 후보를 보수적으로 판단합니다."""

from __future__ import annotations

# 일반/중첩/후속 호출 모두 동일한 요청별 자원 예산을 통과합니다.
from resource_budget import create_model_response

import json
import os

from dotenv import load_dotenv
from openai import OpenAI

from memory_schemas import MemoryExtractionDecision
from openai_analyzer import extract_output_text
from memory_privacy import automatic_memory_allowed, blocked_memory_decision, validate_auto_decision
from private_model_access import require_private_model_access


load_dotenv()


EXTRACTOR_VERSION = "memory-v1"

MEMORY_EXTRACTION_PROMPT = """
너는 NOIE의 장기 기억 추출기다. 현재 사용자 메시지의 원문만 근거로 판단한다.

기억 후보:
- goal: 장기 목표
- preference: 지속적인 선호
- project: 장기 프로젝트
- experience: 장기적으로 의미 있는 경험
- person: 반복적으로 중요하게 다룰 사람
- place: 반복적으로 의미가 있는 장소
- routine: 지속적인 습관
- decision: 중요한 결정
- constraint: 본인이 명시한 행동 불가·일정 제약 또는 명시적 구매 예산 상한. 좋아함·싫어함인 preference, 중요하게 여기는 기준인 value와 구분한다.
- other: 위 범주 밖이지만 장기 대화에 유용한 정보
- value: 사용자가 직접 중요하게 생각한다고 밝힌 원칙이나 선택 기준. 좋아함·싫어함인 preference, 이루려는 goal, 현재 감정과 구분한다.

보수적 판단 원칙:
- constraint v1의 기존 지원은 명시적 본인 운전 불가 발언과 본인의 반복 약속 제약이다. 반복 약속 제약은 나는/저는으로 시작하며 평일·주말 또는 명시적 요일, 확정 시각 이후에는 또는 시작 시각부터 종료 시각까지는 약속을 잡지 않는다는 완결 진술이다. content는 양끝 공백을 제외한 원문 전체를 유지하고 요일·시각·포함 경계를 보존한다. 서로 다른 요일·시간 제약은 함께 유효할 수 있으며 기존 제약의 자동 정정으로 추론하지 않는다. 좋아함·싫어함은 preference이고 중요한 판단 기준은 value이다. 약속을 잡지 않음을 참석할 수 없음으로 바꾸지 않는다. 면허·건강 등의 원인이나 영구성을 추론하지 않는다. 제3자·인용·혼합 주체·질문·가정·일회성 일정·불명확한 시각은 저장 보류한다.
- 추가로 본인이 나는/저는으로 시작해 선물을 살 때 또는 선물은 정수 원/만원을 넘기지 않는다거나 여행 숙소는 1박에 또는 하룻밤에 정수 원/만원을 넘기지 않는다고 명시한 예산 상한은 constraint 후보이다. 원문 전체·대상·통화·1박 단위·이하 경계를 보존한다. 선물과 숙소 상한은 독립 제약이며 서로 교체하지 않는다. 단순 가격 취향·구매/예약 요청·제3자·인용·가정·불명확한 단위는 확정 제약으로 만들지 않는다.
- 확실하지 않으면 should_remember=false로 판단한다.
- 오늘 한 사소한 행동이나 순간적 감정은 저장하지 않는다.
- 사용자가 말하지 않은 성격, 정신 상태, 진단, 미래를 추론하지 않는다.
- 일시적 감정을 영구 성향으로 바꾸지 않는다.
- preference는 본인이 직접 밝힌 지속적 선호만 후보로 삼는다. 제3자·인용 발언 속 1인칭이나 모델 추론을 본인 선호로 바꾸지 않는다.
- 선호의 방향(좋아함·싫어함)과 적용 기간은 별도로 판단한다. 본인이 평소·일반적으로 지속됨을 직접 밝힌 긍정·부정 선호는 같은 기준의 preference 후보이며, 싫어한다는 이유만으로 순간적 감정으로 보류하지 않는다.
- 후보는 영구 불변의 사실이나 should_remember=true 강제가 아니다. 개인정보·주체·범위 보류 기준을 그대로 적용하고, 원문에 없는 기간·강도·확신도를 추가하지 않는다.
- 선호 주체나 지속적 적용 범위가 불명확하면 선호 저장을 보류한다. 오늘의 희망을 장기 선호로 바꾸지 않는다.
- "싫어하지 않는다"를 "좋아한다"로 바꾸지 않으며 사용자가 말한 부정의 의미를 유지한다.
- 혼합 메시지는 일시적인 내용이 있다는 이유만으로 전체를 버리지 않는다. 명확히 분리 가능한 장기 정보만 기존 단일 후보 계약으로 판단하고, 분리 근거가 부족하면 보류한다.
- value는 본인의 직접 발언만 후보로 삼고, 행동·성격·제3자·인용문으로 가치관을 추론하지 않는다. 여러 기준의 전체 순위나 영구성을 만들지 않는다.
- 사용자가 명시적으로 밝힌 선택 원칙·판단 기준 사이의 우선순위 또는 그 우선순위에 대한 부정은 value로 분류하고, 단순한 대상 간 좋아함·싫어함은 preference로 분류한다.
- 명시적인 비교 우선순위와 그 부정을 그대로 보존한다. 중요하지 않다는 말을 중요하다로 바꾸지 않는다. 좋아한다거나 원한다는 말만으로 선택 기준을 만들지 않는다.
- 상황에 한정된 선택 기준은 상황·시간 제한을 content에 남긴 value 후보가 될 수 있다. 지금 직장을 고르는 기준을 모든 선택의 영구 가치관으로 확대하지 않는다. 오늘의 피로·순간적 희망은 저장 보류한다.
- 혼합 문장의 독립적인 본인 원칙만 후보로 삼고, 주체·기준·비교 방향·범위가 불명확하면 보류한다. value 후보도 저장이나 의미 검증 완료를 보장하지 않는다.
- password/token/API key/private key/금융 credential은 요청해도 기억하지 않는다.
- 개인의 건강/성생활/종교/정치/노조/범죄/상세 재정/정확한 주소는 자동 장기 기억하지 않는다.
- 다른 사람의 민감정보도 기억하지 않으며 성격/성향으로 우회 추론하지 않는다.
- 병원 앱, 정치 뉴스 서비스, 비밀번호 관리 기능 개발 같은 일반 프로젝트는 민감 개인 진술과 구분한다.
- reason에도 credential이나 민감 원문을 복사하지 않는다.
- 한 번의 행동을 반복 습관으로 확대하지 않는다.
- content는 사용자의 표현보다 강하게 단정하지 않는 짧은 한국어 문장으로 쓴다.
- "오늘 공부하기 싫다"를 "사용자는 공부를 싫어한다"로 저장하면 안 된다.
- "요즘 매일 아침 러닝하고 있다"는 routine 후보가 될 수 있다.
- "오늘 라면 먹었다"는 일반적으로 기억하지 않는다.
- "나는 평소에 독서를 좋아한다"와 "나는 평소에 독서를 싫어한다"는 방향만 다른 지속적 preference 후보가 될 수 있다.
- "나는 NOIE를 꼭 완성하고 싶다"는 goal 또는 project 후보가 될 수 있다.

should_remember=false이면 content는 빈 문자열, kind는 other, importance와 confidence는 0으로 반환한다.
reason은 기억 여부의 판단 근거를 내부 검증용으로 간결하게 설명한다.
반드시 지정된 JSON 구조만 반환한다.
""".strip()


MEMORY_EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "should_remember": {"type": "boolean"},
        "reason": {"type": "string"},
        "content": {"type": "string"},
        "kind": {
            "type": "string",
            "enum": [
                "goal",
                "preference",
                "project",
                "experience",
                "person",
                "place",
                "routine",
                "decision",
                "other",
                "value",
                "constraint",
            ],
        },
        "importance": {"type": "integer", "minimum": 0, "maximum": 100},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": [
        "should_remember",
        "reason",
        "content",
        "kind",
        "importance",
        "confidence",
    ],
    "additionalProperties": False,
}


def extract_memory_with_openai(text: str) -> MemoryExtractionDecision:
    """원문 한 건을 분석하고 schema 검증을 통과한 판단만 반환합니다."""

    # 직접 helper 호출도 명백한 secret/sensitive 원문을 extraction 모델로 재전송하지 않습니다.
    if not automatic_memory_allowed(text):
        return blocked_memory_decision()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY가 설정되지 않았습니다.")

    model = os.getenv(
        "OPENAI_MEMORY_MODEL",
        os.getenv("OPENAI_MODEL", "gpt-6-luna"),
    )
    try:
        extraction_model = os.getenv("OPENAI_MEMORY_EXTRACTION_MODEL", "").strip()
        request_options = {}
        if extraction_model:
            if extraction_model != "gpt-6-luna":
                raise ValueError("Unsupported memory extraction model setting.")
            effort = os.getenv("OPENAI_MEMORY_EXTRACTION_REASONING_EFFORT", "medium").strip() or "medium"
            if effort != "medium":
                raise ValueError("Unsupported memory extraction reasoning setting.")
            model = extraction_model
            request_options["reasoning"] = {"effort": effort}
        client = OpenAI(api_key=api_key)
        # 원래 요청의 계정 검사를 SDK 전송 직전에 끝내며 DB 세션을 통신 중 유지하지 않습니다.
        require_private_model_access()
        response = create_model_response(client,
            model=model,
            input=[
                {"role": "system", "content": MEMORY_EXTRACTION_PROMPT},
                {"role": "user", "content": text},
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "memory_extraction",
                    "description": "Conservative long-term memory extraction result.",
                    "schema": MEMORY_EXTRACTION_SCHEMA,
                    "strict": True,
                }
            },
            **request_options,
        )
        # 모델을 기다리는 동안 비활성화되었다면 개인 결과를 다음 단계에 넘기지 않습니다.
        require_private_model_access()
        decision = MemoryExtractionDecision.model_validate(
            json.loads(extract_output_text(response))
        )
        if decision.should_remember:
            if not decision.content.strip():
                raise ValueError("기억 생성 판단에 content 또는 kind가 없습니다.")
        return validate_auto_decision(decision)
    except Exception as error:
        # SDK/validation 예외에는 입력이 포함될 수 있어 Memory 경로는 오류 종류만 출력합니다.
        print(f"[noie] memory extraction failed: {type(error).__name__}")
        raise
