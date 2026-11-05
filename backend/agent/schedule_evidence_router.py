"""서버 principal로만 소유자를 결정하는 읽기 전용 근거 API입니다."""
from uuid import UUID
from fastapi import APIRouter,Depends
from pydantic import AwareDatetime,BaseModel,ConfigDict,Field
from auth_context import AuthPrincipal
from auth_ownership import require_core_principal,require_matching_user_id
import database
from agent.schedule_evidence_schemas import EvidenceWindow,ScheduleEvidenceRead
from agent.schedule_evidence_reader import read_schedule_question

class EvidenceQuestion(BaseModel):
    model_config=ConfigDict(extra='forbid')
    user_id:UUID
    text:str=Field(min_length=1,max_length=500)
    reference_at:AwareDatetime
    timezone_name:str='Asia/Seoul'
    window:EvidenceWindow|None=None

router=APIRouter(tags=['schedule-evidence'])

@router.post('/schedule/evidence/read',response_model=ScheduleEvidenceRead)
def read_evidence(request:EvidenceQuestion,principal:AuthPrincipal|None=Depends(require_core_principal)):
    owner=require_matching_user_id(principal,request.user_id)
    return read_schedule_question(database.SessionLocal,owner,request.text,request.reference_at,request.timezone_name,window=request.window)
