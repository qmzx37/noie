"""Bounded owned recurring reads; writes continue through approved Action APIs."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal, require_matching_user_id
from database import get_db
from agent.schedule_recurrence import list_occurrences, load_state, visible_series
from models.schedule_series import ScheduleSeries

router=APIRouter(tags=['schedule-series'])


@router.get('/users/{user_id}/schedule-occurrences')
def occurrences(user_id:UUID,from_at:AwareDatetime,to_at:AwareDatetime,series_id:UUID|None=None,
                include_cancelled:bool=False,principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    owner=require_matching_user_id(principal,user_id)
    try:
        if series_id is not None and db.scalar(visible_series(owner).where(ScheduleSeries.id==series_id)) is None:
            raise HTTPException(404,'Schedule series not found')
        return list_occurrences(db,owner,from_at,to_at,series_id=series_id,include_cancelled=include_cancelled)
    except ValueError:
        raise HTTPException(422,'Invalid or excessive recurrence range; narrow the request') from None
    except SQLAlchemyError:
        raise HTTPException(500,'Schedule read failed') from None


@router.get('/schedule-series/{series_id}')
def series_detail(series_id:UUID,user_id:UUID,principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    owner=require_matching_user_id(principal,user_id)
    try:
        root=db.scalar(visible_series(owner).where(ScheduleSeries.id==series_id))
        if root is None:raise HTTPException(404,'Schedule series not found')
        segments,exceptions=load_state(db,root)
        return dict(series_id=root.id,revision=root.revision,status=root.status,conflict_checked_until=root.conflict_checked_until,
            segments=[dict(segment_id=s.id,revision=s.revision,first_index=s.first_index,cancelled=s.cancelled,spec=s.spec) for s in segments],
            exceptions=[dict(occurrence_index=e.occurrence_index,revision=e.revision,original_start_at=e.original_start_at,
                             cancelled=e.cancelled,replacement=e.replacement) for e in exceptions])
    except ValueError:raise HTTPException(422,'Series history limit exceeded') from None
    except SQLAlchemyError:raise HTTPException(500,'Schedule read failed') from None
