"""Read-only interpretation/preview and explicit submission to existing approval."""
from fastapi import APIRouter,Depends,HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal,require_matching_user_id
from database import get_db
from agent.schedule_preview_schemas import InterpretScheduleRequest,ScheduleCandidate,PrepareSchedulePreviewRequest
from agent.schedule_interpretation import interpret_schedule
from agent.schedule_preview_service import preview_schedule,prepare_schedule_preview
from agent.action_schemas import AgentActionResponse
from agent.action_service import ActionConflictError,ActionValidationError,ActionDatabaseError

router=APIRouter(tags=['schedule-preview'])


def _read_only(db):
    if db.new or db.dirty or db.deleted:raise HTTPException(409,'Read-only schedule session required')
    if db.get_bind().dialect.name=='postgresql':db.execute(text('SET TRANSACTION READ ONLY'))


@router.post('/schedule/interpret')
def interpret(data:InterpretScheduleRequest,principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    require_matching_user_id(principal,data.user_id)
    try:
        _read_only(db)
        return interpret_schedule(db,data)
    except ValueError:
        return {'status':'NEEDS_CLARIFICATION','intent':'UNKNOWN','questions':[
            '기준 시각·시간대·대상·변경 범위를 다시 확인해 주세요.'],
            'candidate':None,'options':[],'state':None}
    except SQLAlchemyError:raise HTTPException(500,'Schedule read failed') from None
    finally:db.rollback()


@router.post('/schedule/preview')
def preview(data:ScheduleCandidate,principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    require_matching_user_id(principal,data.user_id)
    try:
        _read_only(db)
        return preview_schedule(db,data)
    except ValueError:raise HTTPException(409,'Schedule preview is invalid or stale') from None
    except SQLAlchemyError:raise HTTPException(500,'Schedule read failed') from None
    finally:db.rollback()


@router.post('/schedule/preview/prepare',status_code=201)
def prepare(data:PrepareSchedulePreviewRequest,principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    require_matching_user_id(principal,data.candidate.user_id)
    try:
        action,view=prepare_schedule_preview(db,data)
        return {'action':AgentActionResponse.model_validate(action),'preview':view,'preview_digest':view['preview_digest']}
    except (ValueError,ActionConflictError,ActionValidationError):
        db.rollback();raise HTTPException(409,'Schedule preview is invalid or stale') from None
    except (SQLAlchemyError,ActionDatabaseError):
        db.rollback();raise HTTPException(500,'Schedule plan could not be saved') from None
