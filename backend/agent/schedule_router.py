"""내부 일정의 읽기 전용 API입니다. 생성은 confirm/execute 흐름을 사용합니다."""

from uuid import UUID
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import AwareDatetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent.schedule_schemas import ScheduleResponse
from agent.schedule_service import ScheduleDatabaseError, ScheduleNotFoundError, get_schedule, list_schedules
from database import get_db
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal, require_matching_user_id

# AUTH ON에서는 client UUID만으로 다른 사용자 기록에 접근할 수 없습니다.
# Principal이 authority이며, path/query UUID는 일치 여부만 확인합니다.

router = APIRouter(tags=["schedules"])
from agent.schedule_series_router import router as series_router
router.include_router(series_router)
from agent.schedule_preview_router import router as preview_router
router.include_router(preview_router)
from agent.schedule_evidence_router import router as evidence_router
router.include_router(evidence_router)


@router.get("/schedules/{schedule_id}", response_model=ScheduleResponse)
def get_schedule_by_id(schedule_id: UUID, user_id: UUID = Query(), include_cancelled: bool = False, principal: AuthPrincipal | None = Depends(require_core_principal), db: Session = Depends(get_db)):
    """user_id로 소유권을 확인한 뒤 일정 상세를 반환합니다."""
    try:
        return get_schedule(db, schedule_id, require_matching_user_id(principal, user_id), include_cancelled=include_cancelled)
    except ScheduleNotFoundError as error:
        raise HTTPException(status_code=404, detail="일정을 찾을 수 없습니다.") from error
    except ScheduleDatabaseError as error:
        raise HTTPException(status_code=500, detail="일정 조회에 실패했습니다.") from error


@router.get("/users/{user_id}/schedules", response_model=list[ScheduleResponse])
def get_user_schedules(user_id: UUID, limit: int = Query(default=50, ge=1, le=100),
                       from_at: AwareDatetime | None = None, to_at: AwareDatetime | None = None,
                       date_from: date | None = None, date_to: date | None = None,
                       timezone_name: str = "Asia/Seoul", include_cancelled: bool = False,
                       principal: AuthPrincipal | None = Depends(require_core_principal), db: Session = Depends(get_db)):
    """사용자별 일정을 제한된 개수로 반환합니다."""
    try:
        owner = require_matching_user_id(principal, user_id)
        if date_from is not None or date_to is not None:
            if date_from is None or from_at is not None or to_at is not None:
                raise ValueError("Choose dates or offset timestamps, not both")
            zone = ZoneInfo(timezone_name)
            from_at = datetime.combine(date_from, time.min, zone)
            to_at = datetime.combine(date_to or date_from + timedelta(days=1), time.min, zone)
        return list_schedules(db, owner, limit, from_at=from_at, to_at=to_at, include_cancelled=include_cancelled)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise HTTPException(status_code=422, detail="일정 조회 기간 또는 시간대가 올바르지 않습니다.") from error
    except ScheduleNotFoundError as error:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.") from error
    except ScheduleDatabaseError as error:
        raise HTTPException(status_code=500, detail="일정 목록 조회에 실패했습니다.") from error
