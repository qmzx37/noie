"""Authenticated, explicit replay of already bound results; no model or background work."""

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from auth_context import AuthPrincipal, resolve_auth_principal
from chat_recovery_service import RecoveryRejected, recover_chat_request, recovery_enabled
from chat_expiration_service import expire_chat_request, cleanup_chat_requests
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()


@router.post("/chat/requests/{request_id}/recover")
def recover(request_id: UUID, principal=Depends(resolve_auth_principal)):
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(status_code=401, detail="Authentication required")
    if not recovery_enabled():
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return recover_chat_request(principal, request_id)
    except RecoveryRejected as error:
        raise HTTPException(status_code=error.status, detail=error.reason) from None


class CleanupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=10, ge=1, le=25, strict=True)
    after: UUID | None = None


@router.post("/chat/requests/{request_id}/expire")
def expire(request_id: UUID, principal=Depends(resolve_auth_principal)):
    try:
        return expire_chat_request(principal, request_id)
    except RecoveryRejected as error:
        raise HTTPException(status_code=error.status, detail=error.reason) from None


@router.post("/chat/requests/cleanup")
def cleanup(request: CleanupRequest, principal=Depends(resolve_auth_principal)):
    try:
        return cleanup_chat_requests(principal, limit=request.limit, after=request.after)
    except RecoveryRejected as error:
        raise HTTPException(status_code=error.status, detail=error.reason) from None
