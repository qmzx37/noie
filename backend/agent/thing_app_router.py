"""Existing authenticated Thing search/read entry; no app write commands."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from auth_context import AuthPrincipal, resolve_auth_principal
from database import get_db
from agent import thing_app_service as service
from agent.thing_app_schemas import ThingSearch, ThingRead, ThingCatalog, ThingView

router = APIRouter(prefix='/objects/things', tags=['things'])


def require_thing_principal(principal=Depends(resolve_auth_principal)):
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, 'Authentication required')
    return principal


def invoke(db, call):
    try:
        return call()
    except HTTPException:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, 'Thing unavailable') from None
    except ValueError:
        db.rollback()
        raise HTTPException(409, 'Thing approval or source changed') from None
    except Exception:
        db.rollback()
        raise HTTPException(503, 'Thing unavailable') from None


@router.post('/search', response_model=ThingCatalog)
def search(data: ThingSearch, principal=Depends(require_thing_principal), db=Depends(get_db)):
    return invoke(db, lambda: service.catalog(db, principal, data.query))


@router.post('/read', response_model=ThingView)
def read(data: ThingRead, principal=Depends(require_thing_principal), db=Depends(get_db)):
    return invoke(db, lambda: service.read_thing(db, principal, data.identity_id))
