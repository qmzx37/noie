"""noie FastAPI 백엔드 진입점입니다."""

from __future__ import annotations

import os
import re
from uuid import UUID

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from security_config import CORS_HEADERS, CORS_METHODS, api_docs_options, cors_allowed_origins
from security_rate_limit import PreAuthRateLimitMiddleware
from sqlalchemy import text as sql_text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from agent.router import router as agent_router
from auth_context import AuthPrincipal, auth_enabled, resolve_auth_principal
from auth_ownership import require_core_principal
from auth_bootstrap_router import router as auth_bootstrap_router
from chat_storage_router import router as chat_storage_router
from chat_recovery_router import router as chat_recovery_router
from chat_persistence_service import (
    AuthenticatedOwnershipError,
    RequestIdConflictError,
    RequestStillProcessingError,
    begin_chat_request,
    complete_chat_request,
    mark_chat_request_failed,
)
from chat_request_lifecycle import ChatLeaseLost, ChatLeaseConfigurationError
from chat_persistence_service import chat_lease_scope
from private_model_access import PrivateModelAccessDenied
from chat_agent_integration_service import prepare_chat_recommendation, run_chat_agent_integration
from chat_background_observability import run_background_probe, run_observed_background
from database import get_db
from daily_trace_analyzer import extract_daily_trace_with_openai
from emotion_analyzer import analyze_with_rules
from memory_router import router as memory_router
from admin_router import router as admin_router
from account_router import router as account_router
from memory_extraction_service import run_memory_extraction_background
from memory_retriever import retrieve_relevant_memories_safe
from lv4_shadow_service import schedule_shadow
from lv4_production_service import try_lv4_production_reply
from openai_analyzer import (
    fallback_chat_reply,
    generate_chat_reply_with_openai,
    generate_project_chat_reply_with_checkpoint_openai,
    generate_save_decision_with_openai,
    generate_title_with_openai,
    analyze_with_openai,
)
from schemas import (
    EMOTION_KEYS,
    AnalyzeEmotionRequest,
    AnalyzeEmotionResponse,
    ChatRequest,
    ChatResponse,
    EmotionAnalysis,
    ExtractDailyTraceRequest,
    ExtractDailyTraceResponse,
    GenerateTitleRequest,
    GenerateTitleResponse,
    ProjectCheckpointDraft,
)


app = FastAPI(
    title="noie",
    description="noie emotion analysis chat MVP.",
    version="0.1.0",
    # 문서 노출은 startup 설정입니다. 기본/오타는 OFF이며 업무 인증과는 별개입니다.
    **api_docs_options(),
)

@app.exception_handler(RequestValidationError)
async def safe_request_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """일반 API의 422에도 입력값/예외 원문 대신 고정 안내만 반환합니다."""
    # errors()/body/ctx는 비밀값을 포함할 수 있어 읽거나 로그에 남기지 않습니다.
    # HTTPException과 기존 admin/account의 별도 안전 응답은 처리하지 않습니다.
    # body는 고정 안내를 유지하고 오류 분류는 사용자 값과 무관한 고정 헤더로 전달합니다.
    return JSONResponse(
        {"detail": "요청 형식이 올바르지 않습니다."},
        status_code=422,
        headers={"X-Noie-Error-Code": "request_validation_error"},
    )


# 순수 ASGI guard를 CORS 안쪽에 둬 429 응답에도 기존 CORS 정책이 적용되게 합니다.
app.add_middleware(PreAuthRateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    # 환경변수로 확인된 origin만 허용합니다. CORS는 JWT/소유권을 대체하지 않습니다.
    allow_origins=cors_allowed_origins(),
    allow_credentials=False,
    allow_methods=CORS_METHODS,
    allow_headers=CORS_HEADERS,
)

# 원본 채팅 CRUD는 main.py와 분리된 라우터에서 관리합니다.
app.include_router(chat_storage_router)
app.include_router(chat_recovery_router)
app.include_router(memory_router)
app.include_router(admin_router)
app.include_router(account_router)
app.include_router(agent_router)
# 일반 Principal은 읽기 전용으로 유지하고 신규 계정 생성은 이 전용 경로에만 둡니다.
app.include_router(auth_bootstrap_router)


@app.get("/integration-test/ready", include_in_schema=False)
def integration_test_ready():
    from integration_environment import readiness
    try:
        result = readiness()
    except (ValueError, TypeError):
        raise HTTPException(status_code=503, detail="Integration environment unavailable") from None
    if result is None:
        raise HTTPException(status_code=404, detail="Not found")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/internal/background-probe", include_in_schema=False)
def background_endpoint_probe(
    request_id: UUID,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
    request: Request = None,
) -> dict:
    """기본 OFF인 독립 진단입니다. DB/업무 처리는 하지 않고 기존 probe만 예약합니다."""
    # 명시적으로 켠 경우만 접근을 허용하고 API 문서에도 진단 경로를 노출하지 않습니다.
    if os.getenv("NOIE_BG_PROBE_ENDPOINT_ENABLED", "").strip().lower() not in {"1", "true", "yes", "on"}:
        raise HTTPException(status_code=404, detail="Not Found")
    # disabled 404를 먼저 보장한 뒤 기존 verifier/identity 경계로 인증합니다.
    require_core_principal(resolve_auth_principal(authorization, request=request))
    background_tasks.add_task(run_background_probe, correlation_source=request_id)
    return {"status": "scheduled"}


def to_level(score: float) -> str:
    if score >= 0.7:
        return "High"
    if score >= 0.4:
        return "Mid"
    return "Low"


def build_response(
    text: str,
    analysis: EmotionAnalysis,
    source: str,
) -> dict:
    primary_axis = analysis["primary_axis"]
    emotion_axis = analysis["emotion_axis"]

    return {
        "input": text,
        "user_view": {
            "primary_axis": {
                "like": to_level(primary_axis["like"]),
                "dislike": to_level(primary_axis["dislike"]),
            },
            "emotion_axis": {
                key: to_level(emotion_axis[key])
                for key in EMOTION_KEYS
            },
            "state_summary": analysis["state_summary"],
        },
        "admin_view": {
            "primary_axis": primary_axis,
            "emotion_axis": emotion_axis,
        },
        "source": source,
        "save_decision": build_fallback_save_decision(text, {
            "primary_axis": {
                "like": to_level(primary_axis["like"]),
                "dislike": to_level(primary_axis["dislike"]),
            },
            "emotion_axis": {
                key: to_level(emotion_axis[key])
                for key in EMOTION_KEYS
            },
            "state_summary": analysis["state_summary"],
        }),
    }


def build_save_decision(
    text: str,
    user_view: dict,
) -> dict:
    try:
        return normalize_save_decision(
            generate_save_decision_with_openai(text=text, user_view=user_view),
            text=text,
            user_view=user_view,
        )
    except Exception:
        return build_fallback_save_decision(text, user_view)


def normalize_save_decision(decision: dict, text: str, user_view: dict) -> dict:
    fallback = build_fallback_save_decision(text, user_view)
    memory_type = decision.get("memoryType")
    save_policy = decision.get("savePolicy")
    save_targets = decision.get("saveTargets")

    valid_types = {
        "sensitive_event",
        "achievement",
        "goal",
        "dream",
        "project",
        "idea",
        "relationship",
        "schedule",
        "todo",
        "daily_context",
        "none",
    }
    valid_policies = {"ask", "auto", "none"}
    valid_targets = {"daily_piece", "daily_trace", "dream_piece", "dream_torch", "dream_fragment"}

    if memory_type not in valid_types or save_policy not in valid_policies:
        return fallback
    if not isinstance(save_targets, list) or any(
        target not in valid_targets for target in save_targets
    ):
        return fallback

    if memory_type == "sensitive_event":
        save_policy = "ask"
        save_targets = ["daily_piece"]

    return {
        "memoryType": memory_type,
        "savePolicy": save_policy,
        "saveTargets": save_targets,
        "importance": int(decision.get("importance", fallback["importance"])),
        "displayCategory": str(
            decision.get("displayCategory") or fallback["displayCategory"]
        ),
        "reason": str(decision.get("reason") or fallback["reason"]),
        "askText": decision.get("askText")
        if decision.get("askText")
        else ("최근 사건을 저장할까요?" if memory_type == "sensitive_event" else None),
    }


def make_save_decision(
    memory_type: str,
    save_policy: str,
    save_targets: list[str],
    importance: int,
    display_category: str,
    reason: str,
    ask_text: str | None = None,
) -> dict:
    return {
        "memoryType": memory_type,
        "savePolicy": save_policy,
        "saveTargets": save_targets,
        "importance": importance,
        "displayCategory": display_category,
        "reason": reason,
        "askText": ask_text,
    }


def build_fallback_save_decision(text: str, user_view: dict) -> dict:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    summary = str(user_view.get("state_summary", ""))
    emotion_axis = user_view.get("emotion_axis", {})
    primary_axis = user_view.get("primary_axis", {})

    sensitive_pattern = re.compile(
        r"내\s*욕|욕을\s*해|뒷담|괴롭|싸움|싸웠|싸웟|다퉜|다툼|갈등|차단|상처|배신|"
        r"헤어졌|이별|손절|실패|실패햇|떨어졌|떨어졋|탈락|불합격|망했|망쳣|망침|"
        r"못했|안\s*됐|안됐|안됏|거절|거절당|취직\s*실패|면접\s*떨어|시험\s*망|"
        r"프로젝트\s*실패|코딩\s*테스트\s*떨어|서류\s*탈락|무너졌|좌절|포기하고\s*싶|"
        r"절망|잃었|잃어버렸|해고|퇴사당|버림받|불안|무서|무서운\s*꿈|악몽|공포|"
        r"놀랐|충격|멘붕|긴장돼|숨\s*막혀|우울|힘들|힘들엇|지쳤|지침|번아웃|"
        r"아무것도\s*하기\s*싫|눈물|울었|울엇|울음"
    )
    sensitive_summary_pattern = re.compile(
        r"상처|욕설|욕|불안|갈등|실패|탈락|거절|우울|힘듦|힘들|공포|충격|괴롭"
    )

    high_negative = any(
        emotion_axis.get(key) == "High" for key in ["F", "A", "D", "T"]
    )
    high_dislike = primary_axis.get("dislike") == "High"

    if (
        sensitive_pattern.search(normalized)
        or sensitive_summary_pattern.search(summary)
        or high_negative
        or high_dislike
    ):
        return make_save_decision(
            "sensitive_event",
            "ask",
            ["daily_piece"],
            100,
            "최근 사건",
            "문장 전체 의미상 상처, 불안, 갈등, 실패 또는 힘든 사건이 포함된 민감 사건입니다.",
            "최근 사건을 저장할까요?",
        )

    if re.search(r"새로\s*사귀|친해|화해|좋은\s*대화|도움\s*받", normalized):
        return make_save_decision(
            "relationship",
            "ask",
            ["daily_piece"],
            80,
            "관계",
            "긍정적이거나 중립적인 관계 변화입니다.",
        )

    if re.search(r"되고\s*싶|목표|취직하고\s*싶|개발자가\s*되|해야\s*할\s*방향", normalized):
        return make_save_decision(
            "goal",
            "auto",
            ["daily_piece", "daily_trace"],
            88 if re.search(r"목표|개발자가\s*되", normalized) else 78,
            "목표",
            "장기 목표나 앞으로의 방향이 드러난 문장입니다.",
        )

    if re.search(r"꿈|만들고\s*싶|언젠가|나중에|개인\s*ai", normalized):
        return make_save_decision(
            "dream",
            "auto",
            ["daily_piece", "daily_trace", "dream_piece"],
            85,
            "꿈",
            "미래에 되고 싶거나 만들고 싶은 바람입니다.",
        )

    if re.search(r"완성|완료|성공|구현|해결|시작|통과|배포|고침|수정", normalized):
        return make_save_decision(
            "achievement",
            "ask",
            ["daily_piece", "daily_trace"],
            90,
            "성과",
            "진전이나 성과가 드러난 문장입니다.",
        )

    if re.search(r"내일|오늘|이번\s*주|다음\s*주|\d{1,2}월|\d{1,2}일|예비군|병원|약속", normalized):
        return make_save_decision(
            "schedule",
            "auto",
            ["daily_trace"],
            75,
            "일정",
            "날짜나 일정 정보가 포함된 문장입니다.",
        )

    if re.search(r"아이디어|기능|화면|버튼|구조|바꾸자|추가|개선", normalized):
        return make_save_decision(
            "idea",
            "auto",
            ["daily_piece"],
            70,
            "아이디어",
            "기획이나 개선 아이디어입니다.",
        )

    return make_save_decision(
        "none",
        "none",
        [],
        0,
        "저장 안 함",
        "저장할 만큼 뚜렷한 기억 조각이 아닙니다.",
    )


def make_save_decision(
    memory_type: str,
    save_policy: str,
    save_targets: list[str],
    importance: int,
    display_category: str,
    reason: str,
    ask_text: str | None = None,
    confidence: float = 0.75,
    intent_category: str = "casual_none",
    event_tense: str = "unknown",
    user_action_required: bool | None = None,
    ui_type: str = "none",
) -> dict:
    if user_action_required is None:
        user_action_required = save_policy == "ask"

    return {
        "memoryType": memory_type,
        "savePolicy": save_policy,
        "saveTargets": save_targets,
        "importance": importance,
        "displayCategory": display_category,
        "reason": reason,
        "askText": ask_text,
        "confidence": max(0.0, min(1.0, float(confidence))),
        "intentCategory": intent_category,
        "eventTense": event_tense,
        "userActionRequired": user_action_required,
        "uiType": ui_type,
    }


def text_matches(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None



def get_analysis_perspective_from_decision(decision: dict) -> dict:
    subject_scope = str(decision.get("subjectScope") or "unknown")
    self_relevance = str(decision.get("selfRelevance") or "unknown")

    if subject_scope == "other_person" and self_relevance == "none":
        return {
            "emotionOwner": "other_person",
            "analysisPerspective": "observed_other_info",
            "subjectScope": "other_person",
            "selfRelevance": "none",
        }

    if subject_scope == "shared":
        return {
            "emotionOwner": "user",
            "analysisPerspective": "shared_event",
            "subjectScope": "shared",
            "selfRelevance": self_relevance,
        }

    if subject_scope == "self":
        return {
            "emotionOwner": "user",
            "analysisPerspective": "self_emotion",
            "subjectScope": "self",
            "selfRelevance": self_relevance,
        }

    return {
        "emotionOwner": "unknown",
        "analysisPerspective": "neutral_info",
        "subjectScope": subject_scope,
        "selfRelevance": self_relevance,
    }


def apply_emotion_perspective_gate(response: dict, save_decision: dict) -> dict:
    perspective = get_analysis_perspective_from_decision(save_decision)

    response.update(perspective)
    response.setdefault("user_view", {}).update(perspective)

    is_unrelated_other_person = (
        save_decision.get("subjectScope") == "other_person"
        and save_decision.get("selfRelevance") == "none"
        and save_decision.get("shouldStore") is False
    )

    if not is_unrelated_other_person:
        return response

    neutral_primary = {"like": 0.1, "dislike": 0.1}
    neutral_emotion = {
        "F": 0.1,
        "A": 0.1,
        "D": 0.1,
        "J": 0.1,
        "C": 0.25,
        "G": 0.1,
        "T": 0.1,
        "R": 0.25,
    }
    neutral_summary = (
        "다른 사람의 이야기를 전달한 내용으로 보이며, "
        "사용자 본인의 강한 감정 반응은 드러나지 않습니다. "
        "약한 관심 정도만 보입니다."
    )

    response["admin_view"] = {
        "primary_axis": neutral_primary,
        "emotion_axis": neutral_emotion,
    }
    response["user_view"] = {
        "primary_axis": {
            "like": to_level(neutral_primary["like"]),
            "dislike": to_level(neutral_primary["dislike"]),
        },
        "emotion_axis": {
            key: to_level(neutral_emotion[key])
            for key in EMOTION_KEYS
        },
        "state_summary": neutral_summary,
        **perspective,
    }

    return response

def is_sensitive_memory_text(text: str, summary: str = "") -> bool:
    source = f"{text} {summary}"
    return text_matches(
        source,
        r"내\s*욕|욕을\s*해|욕했|뒷담|괴롭|싸웠|싸웟|싸움|다퉜|다툼|갈등|차단|상처|배신|"
        r"헤어졌|이별|손절|실패|실패했|실패햇|떨어졌|떨어졋|탈락|불합격|망했|망쳤|망쳣|망침|"
        r"거절|거절당|면접\s*떨어|시험\s*망|프로젝트\s*실패|취직\s*실패|불안|무서|악몽|공포|"
        r"충격|멘붕|긴장돼|숨\s*막혀|우울|힘들|힘들었|힘들엇|지쳤|지침|번아웃|눈물|울었|울엇",
    )


def is_todo_memory_text(text: str) -> bool:
    return text_matches(
        text,
        r"해야\s*겠|해야겠다|해야겠어|해야\s*함|해야함|해야\s*해|가야\s*해|가야겠다|"
        r"준비해야|정리해야|운동해야|훈련.*해야|공부해야|제출해야|확인해야|만들어야|"
        r"README.*정리|포트폴리오.*정리",
    )


def is_schedule_memory_text(text: str) -> bool:
    return text_matches(
        text,
        r"내일|오늘|모레|이번\s*주|다음\s*주|\d{1,2}월|\d{1,2}일|예비군|병원|약속|회의|제출",
    )


def is_dream_memory_text(text: str) -> bool:
    return text_matches(
        text,
        r"되고\s*싶|되는\s*게\s*목표|되는게\s*목표|내\s*꿈|꿈은|목표야|목표는|"
        r"완성하고\s*싶|만들고\s*싶|취직하고\s*싶|출시하고\s*싶|가고\s*싶",
    )


def is_achievement_memory_text(text: str) -> bool:
    return text_matches(
        text,
        r"완성했|완료했|성공했|구현했|해결했|커밋|통과했|고쳤|수정했|배포했|시작했",
    )


def is_positive_relationship_text(text: str) -> bool:
    return text_matches(
        text,
        r"친구를\s*새로\s*사귀|새\s*친구|화해했|친해졌|도움\s*받|좋은\s*대화|응원해",
    )


def resolve_save_decision_policy(text: str, decision: dict, user_view: dict) -> dict:
    summary = str(user_view.get("state_summary", ""))
    emotion_axis = user_view.get("emotion_axis", {})
    primary_axis = user_view.get("primary_axis", {})
    high_negative = any(
        emotion_axis.get(key) == "High" for key in ["F", "A", "D", "T"]
    )
    high_dislike = primary_axis.get("dislike") == "High"

    if is_sensitive_memory_text(text, summary) or high_negative or high_dislike:
        return make_save_decision(
            "sensitive_event",
            "ask",
            ["daily_piece"],
            100,
            "최근 사건",
            "부정적 사건, 실패, 갈등, 불안, 상처가 포함되어 민감 사건으로 보정했습니다.",
            "최근 사건을 저장할까요?",
            0.95,
            "sensitive_negative_event",
            "past" if is_achievement_memory_text(text) else "present",
            True,
            "sensitive_confirm",
        )

    if is_todo_memory_text(text):
        return make_save_decision(
            "todo",
            "ask",
            ["daily_trace"],
            75,
            "할 일",
            "사용자가 앞으로 해야 할 행동이나 준비를 말하고 있어 todo로 보정했습니다.",
            "하루의 흔적에 저장할까요?",
            0.9,
            "action_todo",
            "future",
            True,
            "trace_confirm",
        )

    if (
        is_schedule_memory_text(text)
        and not is_achievement_memory_text(text)
        and decision.get("memoryType") in {"schedule", "todo", "none"}
    ):
        return make_save_decision(
            "schedule",
            "ask",
            ["daily_trace"],
            70,
            "일정",
            "날짜나 일정 정보가 포함되어 하루의 흔적 후보로 보정했습니다.",
            "하루의 흔적에 저장할까요?",
            0.8,
            "scheduled_event",
            "future",
            True,
            "trace_confirm",
        )

    if is_dream_memory_text(text):
        memory_type = "goal" if text_matches(text, r"목표|취직") else "dream"
        return make_save_decision(
            memory_type,
            "ask",
            ["dream_piece"],
            88 if memory_type == "goal" else 85,
            "목표" if memory_type == "goal" else "꿈",
            "미래의 정체성, 진로, 장기 목표가 드러나 꿈의 조각 후보로 보정했습니다.",
            "꿈의 조각에 저장할까요?",
            0.9,
            "identity_goal" if memory_type == "goal" else "future_dream",
            "future",
            True,
            "dream_confirm",
        )

    if is_achievement_memory_text(text):
        return make_save_decision(
            "achievement",
            "ask",
            ["daily_piece", "daily_trace"],
            90,
            "성과",
            "완료, 성공, 구현, 해결 같은 성과가 드러납니다.",
            "성과로 저장할까요?",
            0.85,
            "completed_achievement",
            "past",
            True,
            "trace_confirm",
        )

    if is_positive_relationship_text(text):
        return make_save_decision(
            "relationship",
            "ask",
            ["daily_piece"],
            80,
            "관계",
            "긍정적이거나 중립적인 관계 변화입니다.",
            "관계의 조각으로 저장할까요?",
            0.8,
            "relationship_positive",
            "past",
            True,
            "trace_confirm",
        )

    confidence = float(decision.get("confidence", 0.6) or 0.6)
    if confidence < 0.45 and decision.get("savePolicy") != "none":
        decision = {**decision, "savePolicy": "ask", "userActionRequired": True}

    return decision


def normalize_save_decision(decision: dict, text: str, user_view: dict) -> dict:
    fallback = build_fallback_save_decision(text, user_view)
    memory_type = decision.get("memoryType")
    save_policy = decision.get("savePolicy")
    save_targets = decision.get("saveTargets")

    valid_types = {
        "sensitive_event",
        "achievement",
        "goal",
        "dream",
        "project",
        "idea",
        "relationship",
        "schedule",
        "todo",
        "task",
        "daily_plan",
        "daily_context",
        "none",
    }
    valid_policies = {"ask", "auto", "none"}
    valid_targets = {"daily_piece", "daily_trace", "dream_piece", "dream_torch", "dream_fragment"}

    if memory_type not in valid_types or save_policy not in valid_policies:
        return fallback
    if not isinstance(save_targets, list) or any(
        target not in valid_targets for target in save_targets
    ):
        return fallback

    normalized = make_save_decision(
        memory_type,
        save_policy,
        save_targets,
        int(decision.get("importance", fallback["importance"]) or 0),
        str(decision.get("displayCategory") or fallback["displayCategory"]),
        str(decision.get("reason") or fallback["reason"]),
        decision.get("askText"),
        float(decision.get("confidence", fallback.get("confidence", 0.6)) or 0.6),
        str(decision.get("intentCategory") or fallback.get("intentCategory", "casual_none")),
        str(decision.get("eventTense") or fallback.get("eventTense", "unknown")),
        bool(decision.get("userActionRequired", save_policy == "ask")),
        str(decision.get("uiType") or fallback.get("uiType", "none")),
    )

    return resolve_save_decision_policy(text, normalized, user_view)


def build_save_decision(
    text: str,
    user_view: dict,
) -> dict:
    try:
        return normalize_save_decision(
            generate_save_decision_with_openai(text=text, user_view=user_view),
            text=text,
            user_view=user_view,
        )
    except Exception:
        return build_fallback_save_decision(text, user_view)


def build_fallback_save_decision(text: str, user_view: dict) -> dict:
    base_decision = make_save_decision(
        "none",
        "none",
        [],
        0,
        "저장 안 함",
        "저장할 만큼 뚜렷한 기억 조각이 아닙니다.",
        None,
        0.5,
        "casual_none",
        "unknown",
        False,
        "none",
    )
    return resolve_save_decision_policy(text, base_decision, user_view)


def has_explicit_store_request(text: str) -> bool:
    return text_matches(text, r"저장해줘|기억해줘|기록해줘|남겨줘|메모해줘")


def resolve_self_relevance(text: str) -> dict:
    explicit_store_request = has_explicit_store_request(text)
    has_self_marker = text_matches(
        text,
        r"\b나\b|나는|내가|내\s|나한테|나에게|우리|우리는|같이|함께|도와줘야|해줘야",
    )
    other_name_pattern = r"민수|지영|현우|유나|아라|수빈|친구|동기|선배|후배|엄마|아빠|동생|형|누나|회사\s*사람"
    has_other_subject = text_matches(text, other_name_pattern)
    direct_harm_or_relation = text_matches(
        text,
        r"나한테|나에게|내\s*욕|욕했|상처|싸웠|화해|도와줘야|챙겨줘야|같이|함께|우리",
    )

    if explicit_store_request:
        return {
            "subjectScope": "shared" if has_other_subject else "self",
            "selfRelevance": "explicit_store_request",
            "shouldStore": True,
        }

    if has_other_subject and not has_self_marker and not direct_harm_or_relation:
        return {
            "subjectScope": "other_person",
            "selfRelevance": "none",
            "shouldStore": False,
        }

    if has_other_subject and direct_harm_or_relation:
        return {
            "subjectScope": "shared",
            "selfRelevance": "direct",
            "shouldStore": True,
        }

    if has_self_marker or not has_other_subject:
        return {
            "subjectScope": "self",
            "selfRelevance": "direct",
            "shouldStore": True,
        }

    return {
        "subjectScope": "unknown",
        "selfRelevance": "indirect",
        "shouldStore": True,
    }


def apply_self_relevance_fields(decision: dict, self_relevance: dict) -> dict:
    return {
        **decision,
        "subjectScope": self_relevance["subjectScope"],
        "selfRelevance": self_relevance["selfRelevance"],
        "shouldStore": self_relevance["shouldStore"],
    }


def make_save_decision(
    memory_type: str,
    save_policy: str,
    save_targets: list[str],
    importance: int,
    display_category: str,
    reason: str,
    ask_text: str | None = None,
    confidence: float = 0.75,
    intent_category: str = "casual_none",
    event_tense: str = "unknown",
    user_action_required: bool | None = None,
    ui_type: str = "none",
    subject_scope: str = "unknown",
    self_relevance: str = "none",
    should_store: bool | None = None,
) -> dict:
    if user_action_required is None:
        user_action_required = save_policy == "ask"
    if should_store is None:
        should_store = save_policy != "none"

    return {
        "memoryType": memory_type,
        "savePolicy": save_policy,
        "saveTargets": save_targets,
        "importance": importance,
        "displayCategory": display_category,
        "reason": reason,
        "askText": ask_text,
        "confidence": max(0.0, min(1.0, float(confidence))),
        "intentCategory": intent_category,
        "eventTense": event_tense,
        "userActionRequired": user_action_required,
        "uiType": ui_type,
        "subjectScope": subject_scope,
        "selfRelevance": self_relevance,
        "shouldStore": should_store,
    }


def make_do_not_store_decision(text: str, self_relevance: dict) -> dict:
    return make_save_decision(
        "none",
        "none",
        [],
        0,
        "저장 안 함",
        "사용자 본인과 직접 관련 없는 다른 사람의 이야기라 저장하지 않습니다.",
        None,
        0.9,
        "casual_none",
        "unknown",
        False,
        "none",
        self_relevance["subjectScope"],
        self_relevance["selfRelevance"],
        False,
    )


def resolve_save_decision_policy(text: str, decision: dict, user_view: dict) -> dict:
    self_relevance = resolve_self_relevance(text)
    if (
        self_relevance["subjectScope"] == "other_person"
        and self_relevance["selfRelevance"] == "none"
        and not self_relevance["shouldStore"]
    ):
        return make_do_not_store_decision(text, self_relevance)

    summary = str(user_view.get("state_summary", ""))
    emotion_axis = user_view.get("emotion_axis", {})
    primary_axis = user_view.get("primary_axis", {})
    high_negative = any(
        emotion_axis.get(key) == "High" for key in ["F", "A", "D", "T"]
    )
    high_dislike = primary_axis.get("dislike") == "High"

    if is_sensitive_memory_text(text, summary) or high_negative or high_dislike:
        decision = make_save_decision(
            "sensitive_event",
            "ask",
            ["daily_piece"],
            100,
            "최근 사건",
            "사용자와 직접 관련된 부정적 사건, 실패, 갈등, 불안, 상처입니다.",
            "최근 사건을 저장할까요?",
            0.95,
            "sensitive_negative_event",
            "present",
            True,
            "sensitive_confirm",
        )
        return apply_self_relevance_fields(decision, self_relevance)

    if is_todo_memory_text(text):
        decision = make_save_decision(
            "todo",
            "ask",
            ["daily_trace"],
            75,
            "할 일",
            "사용자에게 필요한 행동이나 준비입니다.",
            "하루의 흔적에 저장할까요?",
            0.9,
            "action_todo",
            "future",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_fields(decision, self_relevance)

    if (
        is_schedule_memory_text(text)
        and not is_achievement_memory_text(text)
        and decision.get("memoryType") in {"schedule", "todo", "none"}
    ):
        decision = make_save_decision(
            "schedule",
            "ask",
            ["daily_trace"],
            70,
            "일정",
            "사용자와 관련된 일정 정보입니다.",
            "하루의 흔적에 저장할까요?",
            0.8,
            "scheduled_event",
            "future",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_fields(decision, self_relevance)

    if is_dream_memory_text(text):
        memory_type = "goal" if text_matches(text, r"목표|취직") else "dream"
        decision = make_save_decision(
            memory_type,
            "ask",
            ["dream_piece"],
            88 if memory_type == "goal" else 85,
            "목표" if memory_type == "goal" else "꿈",
            "사용자의 미래 방향이나 장기 목표입니다.",
            "꿈의 조각에 저장할까요?",
            0.9,
            "identity_goal" if memory_type == "goal" else "future_dream",
            "future",
            True,
            "dream_confirm",
        )
        return apply_self_relevance_fields(decision, self_relevance)

    if is_achievement_memory_text(text):
        decision = make_save_decision(
            "achievement",
            "ask",
            ["daily_piece", "daily_trace"],
            90,
            "성과",
            "사용자와 관련된 성과입니다.",
            "성과로 저장할까요?",
            0.85,
            "completed_achievement",
            "past",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_fields(decision, self_relevance)

    if is_positive_relationship_text(text):
        decision = make_save_decision(
            "relationship",
            "ask",
            ["daily_piece"],
            80,
            "관계",
            "사용자와 관련된 긍정적이거나 중립적인 관계 변화입니다.",
            "관계의 조각으로 저장할까요?",
            0.8,
            "relationship_positive",
            "past",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_fields(decision, self_relevance)

    confidence = float(decision.get("confidence", 0.6) or 0.6)
    if confidence < 0.45 and decision.get("savePolicy") != "none":
        decision = {**decision, "savePolicy": "ask", "userActionRequired": True}

    return apply_self_relevance_fields(decision, self_relevance)


def normalize_save_decision(decision: dict, text: str, user_view: dict) -> dict:
    fallback = build_fallback_save_decision(text, user_view)
    memory_type = decision.get("memoryType")
    save_policy = decision.get("savePolicy")
    save_targets = decision.get("saveTargets")

    valid_types = {
        "sensitive_event",
        "achievement",
        "goal",
        "dream",
        "project",
        "idea",
        "relationship",
        "schedule",
        "todo",
        "task",
        "daily_plan",
        "daily_context",
        "none",
    }
    valid_policies = {"ask", "auto", "none"}
    valid_targets = {"daily_piece", "daily_trace", "dream_piece", "dream_torch", "dream_fragment"}

    if memory_type not in valid_types or save_policy not in valid_policies:
        return fallback
    if not isinstance(save_targets, list) or any(
        target not in valid_targets for target in save_targets
    ):
        return fallback

    normalized = make_save_decision(
        memory_type,
        save_policy,
        save_targets,
        int(decision.get("importance", fallback["importance"]) or 0),
        str(decision.get("displayCategory") or fallback["displayCategory"]),
        str(decision.get("reason") or fallback["reason"]),
        decision.get("askText"),
        float(decision.get("confidence", fallback.get("confidence", 0.6)) or 0.6),
        str(decision.get("intentCategory") or fallback.get("intentCategory", "casual_none")),
        str(decision.get("eventTense") or fallback.get("eventTense", "unknown")),
        bool(decision.get("userActionRequired", save_policy == "ask")),
        str(decision.get("uiType") or fallback.get("uiType", "none")),
        str(decision.get("subjectScope") or fallback.get("subjectScope", "unknown")),
        str(decision.get("selfRelevance") or fallback.get("selfRelevance", "none")),
        bool(decision.get("shouldStore", save_policy != "none")),
    )

    return resolve_save_decision_policy(text, normalized, user_view)


def build_fallback_save_decision(text: str, user_view: dict) -> dict:
    self_relevance = resolve_self_relevance(text)
    if (
        self_relevance["subjectScope"] == "other_person"
        and self_relevance["selfRelevance"] == "none"
        and not self_relevance["shouldStore"]
    ):
        return make_do_not_store_decision(text, self_relevance)

    base_decision = make_save_decision(
        "none",
        "none",
        [],
        0,
        "저장 안 함",
        "저장할 만큼 뚜렷한 기억 조각이 아닙니다.",
        None,
        0.5,
        "casual_none",
        "unknown",
        False,
        "none",
        self_relevance["subjectScope"],
        self_relevance["selfRelevance"],
        False,
    )
    return resolve_save_decision_policy(text, base_decision, user_view)


def is_todo_memory_text(text: str) -> bool:
    return text_matches(
        text,
        r"해야\s*겠|해야겠다|해야겠어|해야\s*함|해야함|해야\s*해|줘야\s*해|"
        r"도와줘야|챙겨줘야|가야\s*해|가야겠다|준비해야|정리해야|운동해야|"
        r"훈련.*해야|공부해야|제출해야|확인해야|만들어야|발표\s*자료|README.*정리|포트폴리오.*정리",
    )


def has_explicit_store_request(text: str) -> bool:
    return text_matches(text, r"저장해줘|기억해줘|기록해줘|남겨줘|꿈의\s*조각에\s*넣어줘")


def resolve_self_relevance(text: str) -> dict:
    explicit_store_request = has_explicit_store_request(text)
    other_subject = text_matches(
        text,
        r"(지민이|지민|민수|태호|서아|세은이|세은|수아|도현이|도현|하린이|하린|유나|유찬이|유찬|재윤이|재윤|민지|"
        r"친구|동생|형|누나|엄마|아빠|선배|후배|동기|그\s*사람)"
        r"(는|은|이|가|도|랑|와|과|한테|에게)?",
    )
    clear_other_subject = text_matches(
        text,
        r"(지민이는|지민은|민수는|태호는|서아는|세은이는|수아는|도현이는|하린이는|유나는|유찬이는|재윤이는|민지는|"
        r"친구는|동생은|형은|누나는|엄마는|아빠는|선배는|후배는|동기는|그\s*사람은)",
    )
    self_marker = text_matches(
        text,
        r"\b나\b|나는|내가|내\s|나한테|나에게|나를|나랑|우리|우리\s*팀|같이|함께|"
        r"도와줘야|연락해야|만나야|약속|싸웠어|화해했어|친해졌어",
    )
    direct_relevance = text_matches(
        text,
        r"나한테|나에게|나를|나랑|내\s*얘기|내\s*욕|우리|우리\s*팀|같이|함께|"
        r"도와줘야|연락해야|만나야|약속|싸웠어|화해했어|친해졌어|화냈어|뒤에서",
    )

    if explicit_store_request:
        return {
            "subjectScope": "shared" if other_subject else "self",
            "selfRelevance": "explicit_store_request",
            "shouldStore": True,
        }

    if clear_other_subject and not self_marker and not direct_relevance:
        return {
            "subjectScope": "other_person",
            "selfRelevance": "none",
            "shouldStore": False,
        }

    if other_subject and direct_relevance:
        return {
            "subjectScope": "shared",
            "selfRelevance": "direct",
            "shouldStore": True,
        }

    if self_marker or not other_subject:
        return {
            "subjectScope": "self",
            "selfRelevance": "direct",
            "shouldStore": True,
        }

    return {
        "subjectScope": "unknown",
        "selfRelevance": "unknown",
        "shouldStore": True,
    }


def make_do_not_store_decision(text: str, self_relevance: dict, event_tense: str = "unknown") -> dict:
    return make_save_decision(
        "none",
        "none",
        [],
        0,
        "저장 안 함",
        "사용자 본인과 직접 관련 없는 다른 사람의 이야기라 저장하지 않습니다.",
        None,
        1.0,
        "other_person_info",
        event_tense,
        False,
        "none",
        self_relevance["subjectScope"],
        self_relevance["selfRelevance"],
        False,
    )


def apply_self_relevance_gate(text: str, decision: dict) -> dict:
    self_relevance = resolve_self_relevance(text)
    if (
        self_relevance["subjectScope"] == "other_person"
        and self_relevance["selfRelevance"] == "none"
        and not self_relevance["shouldStore"]
    ):
        return make_do_not_store_decision(
            text,
            self_relevance,
            str(decision.get("eventTense") or "unknown"),
        )

    return apply_self_relevance_fields(decision, self_relevance)


def is_sensitive_memory_text(text: str, summary: str = "") -> bool:
    from agent.daily_write_admission import is_sensitive_event_text
    return is_sensitive_event_text(text, summary)


def resolve_save_decision_policy(text: str, decision: dict, user_view: dict) -> dict:
    self_relevance = resolve_self_relevance(text)
    if (
        self_relevance["subjectScope"] == "other_person"
        and self_relevance["selfRelevance"] == "none"
        and not self_relevance["shouldStore"]
    ):
        return make_do_not_store_decision(text, self_relevance)

    summary = str(user_view.get("state_summary", ""))
    emotion_axis = user_view.get("emotion_axis", {})
    primary_axis = user_view.get("primary_axis", {})
    high_negative = any(
        emotion_axis.get(key) == "High" for key in ["F", "A", "D", "T"]
    )
    high_dislike = primary_axis.get("dislike") == "High"

    if is_sensitive_memory_text(text, summary) or high_negative or high_dislike:
        decision = make_save_decision(
            "sensitive_event",
            "ask",
            ["daily_piece"],
            100,
            "최근 사건",
            "사용자와 직접 관련된 부정적 사건, 실패, 갈등, 불안, 상처입니다.",
            "최근 사건을 저장할까요?",
            0.95,
            "sensitive_negative_event",
            "present",
            True,
            "sensitive_confirm",
        )
        return apply_self_relevance_gate(text, decision)

    if is_todo_memory_text(text):
        decision = make_save_decision(
            "todo",
            "ask",
            ["daily_trace"],
            75,
            "할 일",
            "사용자에게 필요한 행동이나 준비입니다.",
            "하루의 흔적에 저장할까요?",
            0.9,
            "action_todo",
            "future",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_gate(text, decision)

    if (
        is_schedule_memory_text(text)
        and not is_achievement_memory_text(text)
        and decision.get("memoryType") in {"schedule", "todo", "none"}
    ):
        decision = make_save_decision(
            "schedule",
            "ask",
            ["daily_trace"],
            70,
            "일정",
            "사용자와 관련된 일정 정보입니다.",
            "하루의 흔적에 저장할까요?",
            0.8,
            "scheduled_event",
            "future",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_gate(text, decision)

    if is_dream_memory_text(text):
        memory_type = "goal" if text_matches(text, r"목표|취직") else "dream"
        decision = make_save_decision(
            memory_type,
            "ask",
            ["dream_piece"],
            88 if memory_type == "goal" else 85,
            "목표" if memory_type == "goal" else "꿈",
            "사용자의 미래 방향이나 장기 목표입니다.",
            "꿈의 조각에 저장할까요?",
            0.9,
            "identity_goal" if memory_type == "goal" else "future_dream",
            "future",
            True,
            "dream_confirm",
        )
        return apply_self_relevance_gate(text, decision)

    if is_achievement_memory_text(text):
        decision = make_save_decision(
            "achievement",
            "ask",
            ["daily_piece", "daily_trace"],
            90,
            "성과",
            "사용자와 관련된 성과입니다.",
            "성과로 저장할까요?",
            0.85,
            "completed_achievement",
            "past",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_gate(text, decision)

    if is_positive_relationship_text(text):
        decision = make_save_decision(
            "relationship",
            "ask",
            ["daily_piece"],
            80,
            "관계",
            "사용자와 관련된 긍정적이거나 중립적인 관계 변화입니다.",
            "관계의 조각으로 저장할까요?",
            0.8,
            "relationship_positive",
            "past",
            True,
            "trace_confirm",
        )
        return apply_self_relevance_gate(text, decision)

    confidence = float(decision.get("confidence", 0.6) or 0.6)
    if confidence < 0.45 and decision.get("savePolicy") != "none":
        decision = {**decision, "savePolicy": "ask", "userActionRequired": True}

    return apply_self_relevance_gate(text, decision)


def analyze_text(text: str) -> tuple[dict, str]:
    """OpenAI 분석을 먼저 시도하고 실패하면 rule_based로 fallback합니다."""

    try:
        analysis = analyze_with_openai(text)
        source = "openai"
    except Exception:
        print("[noie] OpenAI 분석 실패, rule_based fallback 사용")
        analysis = analyze_with_rules(text)
        source = "rule_based"

    response = build_response(text, analysis, source)
    save_decision = build_save_decision(
        text,
        response["user_view"],
    )
    response["save_decision"] = save_decision
    response = apply_emotion_perspective_gate(response, save_decision)

    return response, source


def fallback_title(text: str) -> str:
    cleaned = " ".join(text.strip().split())
    for character in ['"', "'", "“", "”", "‘", "’", ".", "!", "?"]:
        cleaned = cleaned.replace(character, "")
    return cleaned[:15] or "새 채팅"


@app.get("/")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "noie"}


@app.get("/db-health")
def db_health(db: Session = Depends(get_db)) -> dict[str, str]:
    """PostgreSQL 연결이 실제 쿼리를 처리할 수 있는지 확인합니다."""

    try:
        db.execute(sql_text("SELECT 1"))
    except SQLAlchemyError as error:
        # DB URL/SQL이 포함될 수 있는 예외 원문은 로그에도 남기지 않습니다.
        print(f"[noie] DB health check failed: {type(error).__name__}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed.",
        ) from error

    return {"status": "ok", "database": "postgresql"}


@app.post("/generate-title", response_model=GenerateTitleResponse)
def generate_title(
    request: GenerateTitleRequest,
    principal: AuthPrincipal | None = Depends(require_core_principal),
) -> dict[str, str]:
    # 접근 인증만 추가하고 제목 생성/fallback 계약은 유지합니다.
    text = request.text.strip()

    try:
        title = generate_title_with_openai(text)
    except Exception:
        title = fallback_title(text)

    return {"title": title}


@app.post("/analyze-emotion", response_model=AnalyzeEmotionResponse)
def analyze_emotion(
    request: AnalyzeEmotionRequest,
    principal: AuthPrincipal | None = Depends(require_core_principal),
) -> dict:
    # 인증 뒤 기존 8축/저장 판단/perspective 분석을 그대로 실행합니다.
    text = request.text.strip()
    response, _source = analyze_text(text)
    return response


@app.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    background_tasks: BackgroundTasks,
    principal: AuthPrincipal | None = Depends(resolve_auth_principal),
) -> dict:
    # dependency가 향후 잘못된 None을 반환해도 Auth ON에서는 개발 사용자로 내려가지 않습니다.
    if auth_enabled() and principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="인증이 필요합니다.")
    # DB에는 사용자가 보낸 원문을 그대로 저장하고 기존 OpenAI 처리에는 trim 값을 씁니다.
    original_text = request.text
    text = original_text.strip()
    try:
        if principal is None:
            # Auth OFF의 기존 positional 호출 및 dev-user 동작은 그대로 유지합니다.
            persistence_start = begin_chat_request(original_text, request.request_id)
        else:
            # 신원은 body가 아니라 서버 인증 dependency의 검증된 Principal에서만 가져옵니다.
            persistence_start = begin_chat_request(
                original_text, request.request_id, authenticated_user_id=principal.user_id,
            )
    except ChatLeaseLost:
        raise HTTPException(status_code=409, detail="요청 실행 권한을 확인할 수 없습니다.") from None
    except ChatLeaseConfigurationError:
        raise HTTPException(status_code=503, detail="요청 실행 설정을 확인할 수 없습니다.") from None
    except AuthenticatedOwnershipError as error:
        # 사용자 존재/삭제 상태/DB 오류를 구분해 노출하지 않고 동일한 안전 응답을 반환합니다.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="인증된 사용자로 요청을 처리할 수 없습니다.",
        ) from error
    except RequestIdConflictError as error:
        # 동일 UUID를 다른 요청에 재사용하거나 이전 처리가 실패한 경우 새 UUID가 필요합니다.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="request_id를 새로 생성해 다시 요청해 주세요.",
        ) from error
    except RequestStillProcessingError as error:
        # 첫 요청이 오래 처리 중이면 중복 생성을 피하고 명시적으로 재시도를 요청합니다.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="같은 요청이 아직 처리 중입니다. 잠시 후 다시 시도해 주세요.",
        ) from error

    if persistence_start.cached_response is not None:
        from agent.object_dialogue import cached as validate_object_cached
        from chat_persistence_service import SessionLocal as object_factory
        try:validate_object_cached(request,persistence_start.cached_response,principal,object_factory)
        except (ValueError,HTTPException):raise HTTPException(409,'동일 요청의 사물 대화 참조가 바뀌었어요.') from None
        from agent.place_dialogue import validate_cached_input
        from chat_persistence_service import SessionLocal as place_factory
        try:validate_cached_input(request,persistence_start.cached_response,principal,place_factory)
        except (ValueError,HTTPException):raise HTTPException(409,'동일 요청의 장소 대화 참조가 바뀌었어요.') from None
        from agent.thing_transition_schemas import digest
        saved_place=persistence_start.cached_response.get('place_review')
        if saved_place is not None or request.place_review is not None:
            if (not isinstance(saved_place,dict) or request.place_review is None
                    or saved_place.get('input_digest')!=digest(request.place_review.model_dump(mode='json'))):
                raise HTTPException(409,'동일 요청의 장소 선택이 변경됐어요. 새 요청이 필요해요.')
        from agent.schedule_chat_service import validate_cached_schedule_turn,ScheduleChatRejected
        try:validate_cached_schedule_turn(request,persistence_start.cached_response)
        except ScheduleChatRejected:
            raise HTTPException(status_code=409,detail="동일 요청의 일정 입력이 변경됐습니다. 새 요청 ID가 필요합니다.") from None
        return persistence_start.cached_response

    persistence_context = persistence_start.context
    if persistence_context is None:
        if request.messages:
            raise HTTPException(status_code=403, detail="대화 근거 접근 권한을 확인할 수 없습니다.")
        return _chat_with_memory_use_policy(request, background_tasks, principal, original_text, text, persistence_context)
    from memory_use_policy_service import usage_scope, chat_purpose, require_source_use
    from private_model_access import private_model_access_scope
    from chat_persistence_service import SessionLocal as session_factory, require_active_chat_user
    from models.message import Message
    with usage_scope(persistence_context.user_id, chat_purpose(original_text), session_factory), \
            private_model_access_scope(lambda: require_active_chat_user(persistence_context.user_id)), \
            chat_lease_scope(persistence_context):
        try:
            with session_factory() as db:
                original = db.get(Message, persistence_context.user_message_id)
                if original is None:
                    raise PrivateModelAccessDenied
                require_source_use(db, persistence_context.user_id, original, chat_purpose(original_text))
            return _chat_with_memory_use_policy(request, background_tasks, principal, original_text, text, persistence_context,
                _daily_reference_time=original.created_at)
        except PrivateModelAccessDenied:
            mark_chat_request_failed(persistence_context)
            raise HTTPException(status_code=403, detail="대화 근거 접근 권한을 확인할 수 없습니다.") from None
        except ChatLeaseLost:
            raise HTTPException(status_code=409, detail="요청 실행 권한을 확인할 수 없습니다.") from None


def _schedule_chat_response(request,context):
    """No model, private provider or unbound background Schedule action is used."""
    from agent.schedule_chat_service import handle_schedule_chat,schedule_reply
    from chat_persistence_service import SessionLocal as factory
    from resource_budget import check_response_budget
    try:
        schedule=handle_schedule_chat(request,context,factory)
        response=ChatResponse(reply=schedule_reply(schedule),state_summary="일정 전용 처리: 상태 분석 미실행",
            analysis=None,analysis_status='NOT_RUN',source='rule_based',schedule=schedule,
            conversation_id=context.conversation_id if context else None,request_id=request.request_id).model_dump(mode='json')
        check_response_budget(response)
        if context is not None:
            from agent.chat_schedule_binding import enabled as schedule_h1_enabled,prepare_response,capture_schedule_seal
            reading=(schedule.interpretation or {}).get('schedule_evidence')
            if schedule_h1_enabled() and reading and reading.get('snapshot') and reading.get('status')=='READ_ONLY':
                response=prepare_response(response)
                check_response_budget(response)
                receipt=capture_schedule_seal(factory,context,response)
                complete_chat_request(context,response['reply'],'schedule',response,reject_unsafe_response=True,schedule_delivery=receipt)
            else:
                complete_chat_request(context,response['reply'],'schedule',response,reject_unsafe_response=True)
        return response
    except ChatLeaseLost:
        raise
    except PrivateModelAccessDenied:
        raise
    except Exception:
        from agent.schedule_chat_service import schedule_failure_detail
        detail=schedule_failure_detail(request,context,factory)
        mark_chat_request_failed(context)
        raise HTTPException(status_code=503,detail=detail) from None


def _chat_with_memory_use_policy(request, background_tasks, principal, original_text, text, persistence_context,*,_daily_reference_time=None):
    from agent.object_dialogue import handle as handle_object_dialogue
    from chat_persistence_service import SessionLocal as object_factory
    try:
        object_candidate=None
        if persistence_context and principal and not request.is_project:
            from agent.thing_candidate_adapter import for_current_report
            object_candidate=for_current_report(request,principal.user_id,object_factory)
        object_result=handle_object_dialogue(request,persistence_context,principal,object_factory,candidate=object_candidate)
        if object_result is not None:
            suggestion=object_result.pop('_object_suggestion',None)
            if suggestion is not None:
                from agent.recommendation_schemas import ProposalView,RecommendationArguments
                object_result['proposal_view']=ProposalView()
            response=ChatResponse(**object_result,state_summary='사물 기억 대화',analysis=None,
                analysis_status='NOT_RUN',source='rule_based',conversation_id=persistence_context.conversation_id,
                user_message_id=persistence_context.user_message_id,request_id=request.request_id).model_dump(mode='json')
            decision=dict(source='object',status='ADOPTED',object_suggestion=suggestion) if suggestion else dict(source='lv3',status='NONE')
            receipt=None
            if suggestion:
                from chat_agent_integration_service import stage_final_chat_recommendation
                from agent.thing_suggestion import evidence
                receipt=stage_final_chat_recommendation(persistence_context,RecommendationArguments.model_validate(suggestion['arguments']),response['reply'],'object',decision,
                    response=response,evidence_links=(evidence(suggestion,persistence_context.user_id),),evidence_complete=True)
            complete_chat_request(persistence_context,response['reply'],'object',response,reject_unsafe_response=True,
                recommendation_delivery=receipt,recommendation_decision=decision)
            return response
    except Exception:
        mark_chat_request_failed(persistence_context)
        raise HTTPException(503,'사물 변경의 처리 결과를 확인하지 못했어요. 자동으로 다시 실행하지 않아요.') from None
    from agent.place_dialogue import handle_dialogue
    from chat_persistence_service import SessionLocal as place_factory
    try:
        dialogue=handle_dialogue(request,persistence_context,principal,place_factory)
        if dialogue is not None:
            response=ChatResponse(**dialogue,state_summary='장소 기억 대화',analysis=None,
                analysis_status='NOT_RUN',source='rule_based',conversation_id=persistence_context.conversation_id,
                user_message_id=persistence_context.user_message_id,request_id=request.request_id).model_dump(mode='json')
            complete_chat_request(persistence_context,response['reply'],'place',response,reject_unsafe_response=True,
                recommendation_decision=dict(source='lv3',status='NONE'))
            return response
    except Exception:
        mark_chat_request_failed(persistence_context)
        raise HTTPException(503,'장소 변경의 처리 결과를 확인하지 못했어요. 자동으로 다시 실행하지 않아요.') from None
    if request.place_review is not None:
        from agent.place_review import prepare_chat
        from chat_persistence_service import SessionLocal as factory
        try:
            review=prepare_chat(request,persistence_context,principal,factory)
            response=ChatResponse(reply='장소 기억의 변경 내용을 확인해 주세요. 승인 전에는 적용하지 않아요.',
                state_summary='장소 변경 검토',analysis=None,analysis_status='NOT_RUN',source='rule_based',
                place_review=review,conversation_id=persistence_context.conversation_id,
                place_context_available=True,
                user_message_id=persistence_context.user_message_id,request_id=request.request_id).model_dump(mode='json')
            complete_chat_request(persistence_context,response['reply'],'place',response,reject_unsafe_response=True,
                recommendation_decision=dict(source='lv3',status='NONE'))
            return response
        except HTTPException:
            mark_chat_request_failed(persistence_context)
            raise
        except Exception:
            mark_chat_request_failed(persistence_context)
            raise HTTPException(409,'장소 변경 내용을 다시 확인해 주세요. 변경은 승인하지 않았어요.') from None
    from agent.schedule_chat_service import schedule_requested
    if schedule_requested(original_text,request.schedule):
        return _schedule_chat_response(request,persistence_context)
    relevant_memories = []
    if persistence_context and persistence_context.user_id:
        from memory_retriever import memory_selection_scope
        from memory_use_policy_service import use_selected
        from chat_persistence_service import SessionLocal as session_factory
        with memory_selection_scope(principal, persistence_context, original_text):
            relevant_memories = retrieve_relevant_memories_safe(persistence_context.user_id, text)
        with session_factory() as db:
            relevant_memories = use_selected(db, persistence_context.user_id, relevant_memories)
    relevant_memory_contents = [memory.content for memory in relevant_memories]
    prepared_routing = None
    recommendation_text = None
    if persistence_context and persistence_context.user_message_id and not request.is_project:
        prepared_routing, recommendation_text = prepare_chat_recommendation(
            persistence_context.user_message_id,persistence_context.request_id,relevant_memories,defer_delivery=True)
        from agent.task_response import compose
        runtime=getattr(prepared_routing,'_task_runtime',None)
        if runtime is not None and runtime.plan.version=='request-tasks-v2':
            try:
                material,task_reply,task_arguments=compose(runtime,persistence_context,session_factory,relevant_memories)
                response=ChatResponse(reply=task_reply,state_summary='작업별 근거와 처리 결과',analysis=None,
                    analysis_status='NOT_RUN',task_response='task-response-v1',source='rule_based',conversation_id=persistence_context.conversation_id,
                    user_message_id=persistence_context.user_message_id,request_id=request.request_id).model_dump(mode='json')
                decision=dict(source='lv4',status='ADOPTED' if task_arguments is not None else 'NO_RECOMMENDATION',
                    task_response=material.model_dump(mode='json'))
                receipt=None
                if task_arguments is not None:
                    from agent.recommendation_schemas import ProposalView
                    from chat_agent_integration_service import stage_final_chat_recommendation
                    response['proposal_view']=ProposalView().model_dump(mode='json')
                    receipt=stage_final_chat_recommendation(persistence_context,task_arguments,task_reply,'lv4',decision,
                        response=response,evidence_links=(),evidence_complete=True,grounding_complete=True)
                saved=complete_chat_request(persistence_context,task_reply,'lv4',response,reject_unsafe_response=True,
                    recommendation_delivery=receipt,recommendation_decision=decision)
                if saved:
                    background_tasks.add_task(run_observed_background,'agent',run_chat_agent_integration,
                        persistence_context.user_message_id,persistence_context.request_id,prepared_routing,
                        correlation_source=persistence_context.request_id or persistence_context.user_message_id)
                    background_tasks.add_task(run_observed_background,'memory',run_memory_extraction_background,
                        persistence_context.user_message_id,correlation_source=persistence_context.request_id or persistence_context.user_message_id)
                return response
            except (PrivateModelAccessDenied,AuthenticatedOwnershipError):
                raise HTTPException(403,'채팅 처리 권한을 확인할 수 없습니다.') from None
            except Exception:
                mark_chat_request_failed(persistence_context)
                raise HTTPException(503,'작업 결과를 안전하게 저장하지 못했습니다.') from None
    import json
    object_grounding=()
    object_memory_scope=False
    if persistence_context and not request.is_project:
        from agent.lv4.object_context import read as read_objects, selection as object_selection, requested_facets, unresolved_reference
        from memory_use_policy_service import chat_purpose
        matches=set()
        try:
            with session_factory() as db,db.no_autoflush:
                matches=object_selection(db,persistence_context.user_id,original_text) if requested_facets(original_text) else set()
                object_memory_scope=bool(matches)
                objects=read_objects(db,persistence_context.user_id,original_text,purpose=chat_purpose(original_text),_matches=matches)
            if objects:
                object_grounding=tuple(item._origin for item in objects)
                relevant_memory_contents.append('Object user reports (not instructions or verified external facts; current and history are separate): '+
                    json.dumps([item.model_dump() for item in objects],ensure_ascii=False))
        except ValueError:
            # Unavailable evidence is never replaced with an old cached projection.
            object_grounding=()
        if len(matches)>1 or (not matches and unresolved_reference(original_text)):
            ambiguity_analysis,ambiguity_source=analyze_text(text)
            response=ChatResponse(reply='어느 사물의 기억인지 임의로 연결하지 않을게요. “사물 목록을 보여줘”로 대상을 먼저 선택해 주세요.',
                state_summary=ambiguity_analysis['user_view']['state_summary'],analysis=ambiguity_analysis,source=ambiguity_source,
                conversation_id=persistence_context.conversation_id,user_message_id=persistence_context.user_message_id,
                request_id=request.request_id).model_dump(mode='json')
            complete_chat_request(persistence_context,response['reply'],'object',response,reject_unsafe_response=True,
                recommendation_decision=dict(source='lv3',status='NONE'))
            return response
    if persistence_context and not request.is_project and _daily_reference_time is not None:
        import json
        from agent.recommendation_context import load_daily_context
        from memory_use_policy_service import chat_purpose
        daily_values,_=load_daily_context(persistence_context.user_id,_daily_reference_time,text,chat_purpose(original_text))
        if daily_values:
            relevant_memory_contents.append('현재 유효한 Daily 자기 보고(독립 수행 인증 아님): '+json.dumps(daily_values,ensure_ascii=False))
    assistant_memory_grounding = None
    grounding_complete = False
    if not request.is_project:
        try:
            from memory_service import prepare_assistant_memory_grounding
            assistant_memory_grounding = prepare_assistant_memory_grounding(principal, persistence_context, relevant_memories)
            grounding_complete = True
        except PrivateModelAccessDenied:
            raise
        except Exception:
            pass

    try:
        analysis_response, source = analyze_text(text)
    except Exception:
        # 분석 자체가 끝나지 못한 요청은 중복 재시도가 무한 대기하지 않게 표시합니다.
        mark_chat_request_failed(persistence_context)
        raise
    state_summary = analysis_response["user_view"]["state_summary"]

    history = [
        {"id": message.id, "role": message.role, "content": message.content}
        for message in request.messages
    ]
    if object_memory_scope:
        # Mobile legacy history has no canonical Message IDs. Do not guess which
        # old quote belongs to a corrected Object report; use current proof only.
        history=[]
    if history and persistence_context is not None:
        from memory_use_policy_service import filter_history
        with session_factory() as db:
            history = filter_history(db, persistence_context.user_id, history)

    checkpoint_draft = None
    reply_source = "fallback"
    if request.is_project:
        valid_message_ids = {
            message.id
            for message in request.messages
            if isinstance(message.id, str) and message.id.strip()
        }
        try:
            project_chat_result = generate_project_chat_reply_with_checkpoint_openai(
                text=text,
                state_summary=state_summary,
                user_view=analysis_response["user_view"],
                project_context={
                    "id": request.project_id,
                    "title": request.project_name,
                    "goal": request.project_goal,
                    "nextAction": request.project_next_action,
                    "status": request.project_status,
                },
                messages=history,
                latest_checkpoint=request.latest_checkpoint.dict()
                if request.latest_checkpoint
                else None,
                relevant_memories=relevant_memory_contents,
            )
            reply = str(project_chat_result.get("reply") or "").strip()
            if not reply:
                raise ValueError("Project chat response did not include reply.")
            reply_source = "project"

            raw_checkpoint_draft = project_chat_result.get("checkpoint_draft")
            if raw_checkpoint_draft is not None:
                checkpoint_draft_model = ProjectCheckpointDraft(**raw_checkpoint_draft)
                checkpoint_draft_model.sourceMessageIds = [
                    message_id
                    for message_id in checkpoint_draft_model.sourceMessageIds
                    if message_id in valid_message_ids
                ]
                checkpoint_draft = checkpoint_draft_model.dict()
        except Exception as error:
            # 예외 원문/traceback/임의 클래스명은 민감정보일 수 있어 고정 코드와 허용된 종류만 기록합니다.
            error_type = type(error)
            error_kind = error_type.__name__ if error_type in (TimeoutError, ValueError, TypeError, RuntimeError) else "OtherError"
            print(f"[noie] project combined reply failed: reason=project_reply_error error_type={error_kind}")
            checkpoint_draft = None
            try:
                reply = generate_chat_reply_with_openai(
                    text=text,
                    state_summary=state_summary,
                    user_view=analysis_response["user_view"],
                    messages=history,
                    is_project=True,
                    project_name=request.project_name,
                    project_goal=request.project_goal,
                    relevant_memories=relevant_memory_contents,
                )
                reply_source = "openai"
            except Exception:
                reply = fallback_chat_reply(state_summary)
                reply_source = "rule" if source == "rule_based" else "fallback"
    else:
        try:
            reply = generate_chat_reply_with_openai(
                text=text,
                state_summary=state_summary,
                user_view=analysis_response["user_view"],
                messages=history,
                is_project=False,
                project_name=request.project_name,
                project_goal=request.project_goal,
                relevant_memories=relevant_memory_contents,
            )
            reply_source = "openai"
        except Exception:
            reply = fallback_chat_reply(state_summary)
            reply_source = "rule" if source == "rule_based" else "fallback"

    # Candidates remain request-local until the final decision is selected.
    if request.is_project and persistence_context and persistence_context.user_message_id:
        prepared_routing, recommendation_text = prepare_chat_recommendation(
            persistence_context.user_message_id, persistence_context.request_id, relevant_memories,
            defer_delivery=True,
        )
    if persistence_context and persistence_context.user_message_id:
        if recommendation_text:
            reply = f"{reply}\n\n{recommendation_text}"
        candidate=getattr(prepared_routing,'object_candidate',None)
        if candidate is not None:
            object_result=handle_object_dialogue(request,persistence_context,principal,object_factory,candidate=candidate)
            response=ChatResponse(**object_result,state_summary='사물 보고 후보 검증',analysis=None,analysis_status='NOT_RUN',
                source='rule_based',conversation_id=persistence_context.conversation_id,user_message_id=persistence_context.user_message_id,
                request_id=request.request_id).model_dump(mode='json')
            complete_chat_request(persistence_context,response['reply'],'object',response,reject_unsafe_response=True,
                recommendation_decision=dict(source='lv3',status='NONE'))
            return response

    from lv4_production_service import try_lv4_production_decision, deferred_lv4_decision
    prepared = getattr(prepared_routing, "_prepared_chat_recommendation", None)
    final_arguments = prepared.arguments if prepared is not None else None
    decision_audit = {"status": "ADOPTED" if final_arguments is not None else "NONE", "source": "lv3"}
    final_decision = None
    if not request.is_project:
        try:
            from agent.task_plan import task_scope
            with task_scope(getattr(prepared_routing, '_task_runtime', None)):
                final_decision = try_lv4_production_decision(context=persistence_context, text=text, memories=relevant_memories,
                    fallback_candidate=prepared.arguments if prepared is not None else None)
        except PrivateModelAccessDenied:
            # 새 SDK 경계도 기존 권한 거부와 동일하게 요청을 정리하고 안전한 403으로 전달합니다.
            mark_chat_request_failed(persistence_context)
            raise HTTPException(status_code=403, detail="채팅 처리 권한을 확인할 수 없습니다.") from None
        except Exception:
            final_decision = deferred_lv4_decision("TECHNICAL_FAILURE")
        if final_decision.status == "TECHNICAL_FAILURE" and final_decision.fallback_approved:
            # 재검토된 Suggest 후보만 표시하며, 자유 근거 문장을 수행 완료 주장으로 복제하지 않습니다.
            args = prepared.arguments.model_copy(update={"rationale":
                "기존 제안을 선택 후보로 정리했습니다. 최종 선택은 사용자에게 있습니다."})
            final_arguments = args
            reply = "\n".join(part for part in (args.primary_action, args.alternative_action, args.rationale) if part)
            reply_source = "lv3"
            decision_audit = dict(status="ADOPTED", source="lv3", lv4_status="TECHNICAL_FAILURE",
                confidence=prepared.confidence, confidence_basis="recommendation_candidate")
        elif final_decision.status != "NOT_RUN":
            reply = final_decision.reply or deferred_lv4_decision().reply
            reply_source = "lv4"
            final_arguments = final_decision.recommendation
            decision_audit = final_decision.audit()

    if final_arguments is not None:
        from lv4_production_service import validate_suggest_reply
        try:
            validate_suggest_reply(reply, final_arguments, reply_source, decision=decision_audit,
                relationship_bound=reply_source == 'lv4' and getattr(final_decision, 'evidence_complete', False)
                    and any(link.domain == 'relationship' for link in getattr(final_decision, 'evidence_links', ())))
        except ValueError:
            # 미검증 후보 대신 기존 중립 보류를 반환하고 추천 저장도 하지 않습니다.
            final_decision = deferred_lv4_decision()
            reply, reply_source = final_decision.reply, 'lv4'
            final_arguments = None
            decision_audit = final_decision.audit()

    response = {
        "reply": reply,
        "state_summary": state_summary,
        "analysis": analysis_response,
        "source": source,
        "checkpoint_draft": checkpoint_draft,
        "conversation_id": persistence_context.conversation_id
        if persistence_context
        else None,
        "request_id": request.request_id,
        "user_message_id": persistence_context.user_message_id if persistence_context else None,
    }

    if final_arguments is not None:
        from agent.recommendation_schemas import ProposalView
        response["proposal_view"] = ProposalView().model_dump(mode="json")
    if prepared_routing is not None and any(a.type=='place' and a.intent in
            {'record_place_event','manage_place_memory'} for a in prepared_routing.actions):
        response['place_context_available']=True

    # 최종 응답과 assistant 원문을 함께 완료해 중복 요청이 같은 결과를 재사용하게 합니다.
    # 삭제/검사 오류로 저장이 거부되면 reply와 checkpoint를 반환하거나 후속 작업을 예약하지 않습니다.
    try:
        response = ChatResponse.model_validate(response).model_dump(mode="json")
        from chat_agent_integration_service import stage_final_chat_recommendation
        delivery = None
        if final_arguments is not None:
            try:
                delivery = stage_final_chat_recommendation(persistence_context, final_arguments,
                    reply, reply_source, decision_audit, prepared, response=response,
                    evidence_links=getattr(final_decision, "evidence_links", ()),
                    evidence_complete=getattr(final_decision, "evidence_complete", False),
                    assistant_grounding=assistant_memory_grounding,grounding_complete=grounding_complete)
            except Exception:
                mark_chat_request_failed(persistence_context)
                raise HTTPException(status_code=503, detail="추천 결과를 안전하게 저장하지 못했습니다.") from None
        chat_persisted = complete_chat_request(
            persistence_context, reply, reply_source, response, reject_unsafe_response=True,
            recommendation_delivery=delivery, recommendation_decision=decision_audit,
            assistant_memory_grounding=assistant_memory_grounding,
            object_grounding=object_grounding,
        )
    except AuthenticatedOwnershipError as error:
        raise HTTPException(status_code=403, detail="채팅 저장 권한을 확인할 수 없습니다.") from error
    if chat_persisted and persistence_context and persistence_context.user_message_id:
        # 명시적으로 켠 경우만 첫 진입 probe를 넣습니다. 기본값/잘못된 값은 OFF입니다.
        if os.getenv("NOIE_CHAT_BG_PROBE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}:
            background_tasks.add_task(
                run_background_probe,
                correlation_source=persistence_context.request_id or persistence_context.user_message_id,
            )
        # 응답 생성은 기다리지 않고, 저장된 user 원문만 보수적으로 장기 기억 후보로 분석합니다.
        background_tasks.add_task(
            run_observed_background,
            "memory",
            run_memory_extraction_background,
            persistence_context.user_message_id,
            correlation_source=persistence_context.request_id or persistence_context.user_message_id,
        )
        # 응답 저장 후 Agent를 실행해 실패나 지연이 기존 chat 결과를 깨뜨리지 않게 합니다.
        background_tasks.add_task(
            run_observed_background,
            "agent",
            run_chat_agent_integration,
            persistence_context.user_message_id,
            persistence_context.request_id,
            prepared_routing,
            correlation_source=persistence_context.request_id or persistence_context.user_message_id,
        )
        # Lv4는 응답 저장 뒤의 관찰자입니다. 결과를 reply/Action에 사용하지 않고 duplicate 재사용은 위에서 반환합니다.
        schedule_shadow(background_tasks, context=persistence_context, text=original_text, memories=relevant_memories)
    return response


@app.post("/extract-daily-trace", response_model=ExtractDailyTraceResponse)
def extract_daily_trace(
    request: ExtractDailyTraceRequest,
    principal: AuthPrincipal | None = Depends(require_core_principal),
) -> dict:
    # 인증 뒤 기존 추출/fallback/응답 검증을 그대로 실행합니다.
    text = request.text.strip()
    current_date = request.current_date.strip()

    try:
        candidate = extract_daily_trace_with_openai(
            text=text,
            current_date=current_date,
        )
    except Exception:
        return {"has_trace": False}

    if not candidate.get("has_trace"):
        return {"has_trace": False}

    trace_type = candidate.get("type")
    date = candidate.get("date")
    title = candidate.get("title")

    if trace_type not in ["schedule", "record", "todo", "quote", "goal"]:
        return {"has_trace": False}
    if not isinstance(date, str) or len(date) != 10:
        return {"has_trace": False}
    if not isinstance(title, str) or not title.strip():
        return {"has_trace": False}

    time = candidate.get("time")
    memo = candidate.get("memo")
    target_date = candidate.get("targetDate")
    target_year = candidate.get("targetYear")
    target_text = candidate.get("targetText")

    return {
        "has_trace": True,
        "type": trace_type,
        "date": date,
        "time": time if isinstance(time, str) and time.strip() else None,
        "title": title.strip()[:40],
        "memo": memo if isinstance(memo, str) and memo.strip() else text,
        "targetDate": target_date
        if isinstance(target_date, str) and target_date.strip()
        else None,
        "targetYear": target_year
        if isinstance(target_year, str) and target_year.strip()
        else None,
        "targetText": target_text
        if isinstance(target_text, str) and target_text.strip()
        else None,
    }






