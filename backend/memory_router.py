"""Swagger에서 수동으로 Memory 구조를 검증하기 위한 최소 API입니다."""

from __future__ import annotations

from uuid import UUID
from typing import Annotated

# query 검증도 DB 조회 전에 수행하고 서비스의 한도 재검사를 함께 유지합니다.
from resource_budget import PAGE_SIZE, MAX_PAGE_OFFSET

from fastapi import Query, APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from auth_context import AuthPrincipal, resolve_auth_principal
from auth_ownership import (
    require_core_principal,
    require_matching_user_id,
    require_memory_owner,
)

from database import get_db
from memory_extraction_service import (
    MemoryExtractionAccessError,
    MemoryExtractionDatabaseError,
    MemoryExtractionNotFoundError,
    MemoryExtractionRoleError,
    extract_memory_for_message,
    get_memory_extraction,
)
from memory_schemas import (
    MemoryCreate,
    MemoryExtractionRequest,
    MemoryExtractionResponse,
    MemoryRetrievalPreviewRequest,
    MemoryRetrievalPreviewResponse,
    MemoryResponse,
    MemoryCorrectionRequest,
    MemoryCorrectionTargetView,
    ChatMemoryCorrectionState,
)
from memory_retriever import MemoryRetrievalNotFoundError, retrieve_relevant_memories
from memory_service import (
    MemoryDatabaseError,
    MemoryEvidenceValidationError,
    MemoryNotFoundError,
    create_memory,
    get_memory,
    list_user_memories,
    preview_memory_correction,
    correct_memory,
    MemoryCorrectionConflict,
    read_chat_memory_correction,
)


router = APIRouter(tags=["memories"])


@router.get("/memories/{memory_id}/use-policy")
def get_memory_use_policy(memory_id: UUID, principal=Depends(resolve_auth_principal), db: Session = Depends(get_db)):
    from memory_use_policy_service import read_policy, PolicyNotFound
    owner = _correction_owner(principal)
    try:
        return read_policy(db, owner, memory_id)
    except PolicyNotFound:
        raise _not_found() from None
    except Exception:
        raise _database_error() from None


from memory_schemas import MemoryUsePolicyRequest


@router.put("/memories/{memory_id}/use-policy")
def put_memory_use_policy(memory_id: UUID, data: MemoryUsePolicyRequest,
        principal=Depends(resolve_auth_principal), db: Session = Depends(get_db)):
    from memory_use_policy_service import update_policy, PolicyNotFound, PolicyConflict
    _correction_owner(principal)
    try:
        return update_policy(db, principal, memory_id, data)
    except PolicyNotFound:
        raise _not_found() from None
    except PolicyConflict:
        raise HTTPException(409, "Memory use policy changed or scope unavailable") from None
    except Exception:
        raise _database_error() from None


@router.get('/memories/{memory_id}/time-context')
def get_memory_time_context(memory_id: UUID, principal: AuthPrincipal | None = Depends(resolve_auth_principal),
                            db: Session = Depends(get_db)):
    from memory_temporal import read_temporal_memory
    owner = _correction_owner(principal)
    try:
        return read_temporal_memory(db, owner, memory_id)
    except MemoryNotFoundError:
        raise _not_found() from None
    except MemoryDatabaseError:
        raise _database_error() from None


from memory_schemas import TemporalMemoryCorrectionRequest


@router.post('/memories/{memory_id}/temporal-corrections', response_model=MemoryResponse)
def post_temporal_memory_correction(memory_id: UUID, data: TemporalMemoryCorrectionRequest,
        principal: AuthPrincipal | None = Depends(resolve_auth_principal), db: Session = Depends(get_db)):
    # 명시적 API와 기존 version/source hash Writer를 재사용합니다. 일반 채팅의 실행 승인이 아닙니다.
    owner = _correction_owner(principal)
    from memory_temporal import memory_core_enabled
    if not memory_core_enabled():
        raise _not_found()
    try:
        return correct_memory(db, owner, memory_id, data)
    except MemoryNotFoundError:
        raise _not_found() from None
    except MemoryCorrectionConflict:
        raise HTTPException(409, 'Memory correction changed or unavailable') from None
    except MemoryDatabaseError:
        raise _database_error() from None


def _correction_owner(principal):
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, "Authentication required")
    return principal.user_id


@router.get("/memory-corrections/chat/{request_id}", response_model=ChatMemoryCorrectionState)
def get_chat_memory_correction(request_id: UUID, principal: AuthPrincipal | None = Depends(resolve_auth_principal),
                               db: Session = Depends(get_db), choices: bool = False,
                               offset: Annotated[int, Query(ge=0, le=MAX_PAGE_OFFSET)] = 0):
    owner = _correction_owner(principal)
    try:
        return read_chat_memory_correction(db, owner, request_id, choices=choices, offset=offset)
    except MemoryNotFoundError:
        raise _not_found() from None
    except MemoryCorrectionConflict:
        raise HTTPException(409, "Memory correction changed or unavailable") from None
    except MemoryDatabaseError:
        raise _database_error() from None


@router.get("/memories/{memory_id}/correction-target", response_model=MemoryCorrectionTargetView)
def get_correction_target(memory_id: UUID, principal: AuthPrincipal | None = Depends(resolve_auth_principal),
                          db: Session = Depends(get_db)):
    owner = _correction_owner(principal)
    try:
        return preview_memory_correction(db, owner, memory_id)
    except MemoryNotFoundError:
        raise _not_found() from None
    except MemoryCorrectionConflict:
        raise HTTPException(409, "Memory correction changed or unavailable") from None
    except MemoryDatabaseError:
        raise _database_error() from None


@router.post("/memories/{memory_id}/corrections", response_model=MemoryResponse)
def post_memory_correction(memory_id: UUID, data: MemoryCorrectionRequest,
                          principal: AuthPrincipal | None = Depends(resolve_auth_principal), db: Session = Depends(get_db)):
    owner = _correction_owner(principal)
    try:
        return correct_memory(db, owner, memory_id, data)
    except MemoryNotFoundError:
        raise _not_found() from None
    except MemoryCorrectionConflict:
        raise HTTPException(409, "Memory correction changed or unavailable") from None
    except MemoryDatabaseError:
        raise _database_error() from None


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="요청한 활성 리소스 또는 evidence를 찾을 수 없습니다.",
    )


def _invalid_evidence(error: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=str(error),
    )


def _database_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="데이터베이스 작업 중 오류가 발생했습니다.",
    )


@router.post(
    "/memories",
    response_model=MemoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_memory(data: MemoryCreate,
                principal: AuthPrincipal | None = Depends(require_core_principal),
                db: Session = Depends(get_db)) -> MemoryResponse:
    try:
        # owner만 Principal로 고정하고 기존 evidence/conversation 검증을 재사용합니다.
        owner = require_matching_user_id(principal, data.user_id)
        owned_data = data if principal is None else data.model_copy(update={"user_id": owner})
        return create_memory(db, owned_data)
    except MemoryNotFoundError as error:
        raise _not_found() from error
    except MemoryEvidenceValidationError as error:
        raise _invalid_evidence(error) from error
    except MemoryDatabaseError as error:
        raise _database_error() from error


@router.get("/users/{user_id}/memories", response_model=list[MemoryResponse])
def get_user_memories(
    user_id: UUID,
    principal: AuthPrincipal | None = Depends(require_core_principal),
    db: Session = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=PAGE_SIZE)] = PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_PAGE_OFFSET)] = 0,
) -> list[MemoryResponse]:
    try:
        # ownership/privacy 필터는 그대로 두고 부모 Memory 조회만 페이지로 제한합니다.
        return list_user_memories(db, require_matching_user_id(principal, user_id), limit=limit, offset=offset)
    except MemoryNotFoundError as error:
        raise _not_found() from error
    except MemoryDatabaseError as error:
        raise _database_error() from error


@router.get("/memories/{memory_id}", response_model=MemoryResponse)
def get_memory_by_id(
    memory_id: UUID,
    principal: AuthPrincipal | None = Depends(require_core_principal),
    db: Session = Depends(get_db),
) -> MemoryResponse:
    try:
        # evidence 원문까지 로드하기 전에 Memory 소유권을 확인합니다.
        require_memory_owner(db, principal, memory_id)
        return get_memory(db, memory_id)
    except MemoryNotFoundError as error:
        raise _not_found() from error
    except MemoryDatabaseError as error:
        raise _database_error() from error


def _raise_extraction_error(error: Exception, principal: AuthPrincipal | None = None) -> None:
    """추출 API의 내부 예외를 안정적인 HTTP 상태로 변환합니다."""

    if isinstance(error, MemoryExtractionNotFoundError):
        raise _not_found() from error
    if isinstance(error, MemoryExtractionAccessError):
        # ON에서는 다른 사용자 message와 없는 message를 구분해서 노출하지 않습니다.
        if principal is not None:
            raise _not_found() from error
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="다른 사용자의 message에는 접근할 수 없습니다.",
        ) from error
    if isinstance(error, MemoryExtractionRoleError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="user message만 자동 Memory 추출 대상으로 사용할 수 있습니다.",
        ) from error
    raise _database_error() from error


@router.post(
    "/messages/{message_id}/extract-memory",
    response_model=MemoryExtractionResponse,
)
def post_extract_memory(
    message_id: UUID,
    data: MemoryExtractionRequest,
    principal: AuthPrincipal | None = Depends(require_core_principal),
) -> MemoryExtractionResponse:
    try:
        # 서비스가 OpenAI/lease 획득 전에 conversation 소유권을 검사합니다.
        return extract_memory_for_message(message_id, require_matching_user_id(principal, data.user_id))
    except (
        MemoryExtractionNotFoundError,
        MemoryExtractionAccessError,
        MemoryExtractionRoleError,
        MemoryExtractionDatabaseError,
    ) as error:
        _raise_extraction_error(error, principal)


@router.get(
    "/messages/{message_id}/memory-extraction",
    response_model=MemoryExtractionResponse,
)
def get_message_memory_extraction(
    message_id: UUID,
    user_id: UUID = Query(),
    principal: AuthPrincipal | None = Depends(require_core_principal),
) -> MemoryExtractionResponse:
    try:
        return get_memory_extraction(message_id, require_matching_user_id(principal, user_id))
    except (
        MemoryExtractionNotFoundError,
        MemoryExtractionAccessError,
        MemoryExtractionRoleError,
        MemoryExtractionDatabaseError,
    ) as error:
        _raise_extraction_error(error, principal)


@router.post(
    "/memory-retrieval/preview",
    response_model=MemoryRetrievalPreviewResponse,
)
def post_memory_retrieval_preview(
    data: MemoryRetrievalPreviewRequest,
    principal: AuthPrincipal | None = Depends(require_core_principal),
) -> MemoryRetrievalPreviewResponse:
    """후보와 최종 선택을 개발자가 Swagger에서 함께 확인합니다."""

    # mismatch는 기존 preview fallback의 넓은 except에서 삼키지 않도록 밖에서 검사합니다.
    owner = require_matching_user_id(principal, data.user_id)
    try:
        candidates, selected = retrieve_relevant_memories(owner, data.query)
        return MemoryRetrievalPreviewResponse(
            candidates=candidates,
            selected_memories=selected,
        )
    except MemoryRetrievalNotFoundError:
        # 계정이 검색 도중 비활성화됐다면 성공 fallback으로 감추지 않고 payload 없이 거부합니다.
        raise _not_found() from None
    except Exception as error:
        # Preview도 내부 오류를 노출하지 않고 fallback 여부만 명시합니다.
        print(f"[noie] memory retrieval preview failed: {type(error).__name__}")
        return MemoryRetrievalPreviewResponse(
            candidates=[],
            selected_memories=[],
            fallback_used=True,
        )
