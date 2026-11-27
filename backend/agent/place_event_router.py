"""Place 기록을 변경하지 않는 소유자 제한 읽기 API입니다."""

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from database import get_db
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal, require_matching_user_id

# AUTH ON에서는 client UUID만으로 다른 사용자 기록에 접근할 수 없습니다.
# Principal이 authority이며, path/query UUID는 일치 여부만 확인합니다.
from agent.place_schemas import PlaceEventResponse
from agent.place_event_service import PlaceEventDatabaseError, PlaceEventNotFoundError, get_place_event, list_place_events
from agent.place_identity_read import CandidateRequest, PreviewRequest, CandidatesView, PreviewView, identity_candidates, identity_preview
from memory_use_policy_service import MemoryUseDenied
from agent.place_read_scope import read_scope,prime_histories

router = APIRouter(tags=["place-events"])


@router.get('/place-events/chat-review')
def get_place_chat_review(conversation_id:UUID,message_id:UUID,
        principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    from agent.place_review import chat_context
    try:return chat_context(db,principal,conversation_id,message_id)
    except MemoryUseDenied:raise HTTPException(403,'장소 근거의 사용이 제한됐어요.') from None
    except ValueError:raise HTTPException(409,'장소 근거를 다시 확인해 주세요.') from None


def _identity_read(operation,db,principal,place_id,request):
    from memory_use_policy_service import MemoryUseDenied
    from sqlalchemy.exc import SQLAlchemyError
    try:
        return operation(db,principal,place_id,request)
    except PlaceEventNotFoundError:
        raise HTTPException(404,'Place 기록을 찾을 수 없습니다.') from None
    except MemoryUseDenied:
        raise HTTPException(403,'장소 근거의 사용 권한을 확인할 수 없습니다.') from None
    except ValueError:
        raise HTTPException(409,'장소 선택 근거를 다시 확인해 주세요.') from None
    except (SQLAlchemyError,PlaceEventDatabaseError):
        raise HTTPException(500,'장소 선택 조회에 실패했습니다.') from None


@router.post('/place-events/{place_event_id}/identity-candidates',response_model=CandidatesView)
def get_identity_candidates(place_event_id:UUID,request:CandidateRequest,
        principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    return _identity_read(identity_candidates,db,principal,place_event_id,request)


@router.post('/place-events/{place_event_id}/identity-preview',response_model=PreviewView)
def get_identity_preview(place_event_id:UUID,request:PreviewRequest,
        principal:AuthPrincipal|None=Depends(require_core_principal),db:Session=Depends(get_db)):
    return _identity_read(identity_preview,db,principal,place_event_id,request)


@router.get("/place-events/{place_event_id}", response_model=PlaceEventResponse)
def get_place_event_by_id(place_event_id: UUID, user_id: UUID = Query(), principal: AuthPrincipal | None = Depends(require_core_principal), db: Session = Depends(get_db)):
    """다른 소유자와 없는 기록은 동일한 404로 처리합니다."""
    try:
        from agent.place_memory_service import project
        try:
            with read_scope(db):
                row=get_place_event(db,place_event_id,require_matching_user_id(principal,user_id))
                prime_histories(db,[row])
                return project(db,row,include_withdrawn=True)
        except ValueError:
            raise HTTPException(409,'장소 근거를 다시 확인해 주세요.') from None
        except MemoryUseDenied:
            raise HTTPException(403,'장소 근거의 사용이 제한됐어요.') from None
    except PlaceEventNotFoundError as error:
        raise HTTPException(status_code=404, detail="Place 기록을 찾을 수 없습니다.") from error
    except PlaceEventDatabaseError as error:
        raise HTTPException(status_code=500, detail="Place 기록 조회에 실패했습니다.") from error


@router.get("/users/{user_id}/place-events", response_model=list[PlaceEventResponse])
def get_user_place_events(user_id: UUID, limit: int = Query(default=50, ge=1, le=100), principal: AuthPrincipal | None = Depends(require_core_principal), db: Session = Depends(get_db)):
    """목록은 기본 50개, 최대 100개로 제한합니다."""
    try:
        from agent.place_memory_service import project
        rows=[]
        with read_scope(db):
            originals=list_place_events(db,require_matching_user_id(principal,user_id),limit)
            prime_histories(db,originals)
            for row in originals:
                try:rows.append(project(db,row))
                except (ValueError,MemoryUseDenied):continue
        return rows
    except PlaceEventNotFoundError as error:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.") from error
    except PlaceEventDatabaseError as error:
        raise HTTPException(status_code=500, detail="Place 목록 조회에 실패했습니다.") from error
