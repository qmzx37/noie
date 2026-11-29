"""기존 전문 영역의 원문 관계를 Memory 검색에 재사용합니다. 새 Identity나 사실을 만들지 않습니다."""
from dataclasses import dataclass
import json
from datetime import datetime,timezone
from hashlib import sha256
from uuid import UUID
from sqlalchemy import select
from models import Message,Conversation,User,ChatRequestRecord
from memory_use_policy_service import chat_purpose,digest


@dataclass(frozen=True)
class SourceAssociation:
    domain:str
    identity_id:str
    label:str
    quote:str
    message_ids:tuple[UUID,...]
    fingerprint:str


def read_associations(db,owner,binding):
    """현재 서버 요청을 검증한 뒤 동일 목적의 기존 전문가 투영만 읽습니다."""
    if not isinstance(binding,tuple) or len(binding)!=2:return ()
    context,question=binding
    if context.user_id!=owner:return ()
    row=db.execute(select(Message.content,ChatRequestRecord.request_hash).join(Conversation,
        Conversation.id==Message.conversation_id).join(User,User.id==Conversation.user_id)
        .join(ChatRequestRecord,ChatRequestRecord.user_message_id==Message.id).where(
            Message.id==context.user_message_id,Message.role=='user',Message.user_id==owner,
            Message.conversation_id==context.conversation_id,Conversation.user_id==owner,
            Conversation.deleted_at.is_(None),User.deleted_at.is_(None),
            ChatRequestRecord.request_id==context.request_id,ChatRequestRecord.status=='processing',
            ChatRequestRecord.conversation_id==context.conversation_id)).one_or_none()
    if row is None or row[0]!=question or row[1]!=sha256(question.encode()).hexdigest():return ()
    from agent.lv4.object_context import read,requested_facets
    from agent.lv4.place_context import place_question
    values=[];purpose=chat_purpose(question)
    if requested_facets(question):
        for item in read(db,owner,question,purpose=purpose):
            origin=item._origin
            for fact in json.loads(item.summary)['history']:
                values.append(SourceAssociation('object',origin['identity'],item.label,fact['quote'],
                    tuple(UUID(mid) for mid in origin['messages']),digest(origin)))
    # Place의 현행 근거는 추천용 계약입니다. 일반 대화 권한으로 확대하지 않습니다.
    if purpose=='RECOMMENDATION' and place_question(question):
        from agent.place_experience_service import report_rows
        for data in report_rows(db,owner,datetime.now(timezone.utc),question):
            origin=data.get('_place_origin');report=data.get('report')
            if origin is not None and origin.identity_id is not None and report and data.get('confirmed_place_label'):
                values.append(SourceAssociation('place',str(origin.identity_id),data['confirmed_place_label'],report['quote'],
                    origin.source_ids,digest(origin.snapshot)))
    ids={mid for source in values for mid in source.message_ids}
    originals=dict(db.execute(select(Message.id,Message.content).where(
        Message.id.in_(ids),Message.user_id==owner,Message.role=='user')).all()) if ids else {}
    # 기존 Evidence에는 대상별 span이 없습니다. 복합 원문의 일부/임의 요약을 대상에 귀속하지 않습니다.
    targets={}
    for source in values:
        for mid in source.message_ids:
            if originals.get(mid)==source.quote:
                targets.setdefault((source.domain,mid,source.quote),set()).add(source.identity_id)
    return tuple(SourceAssociation(source.domain,source.identity_id,source.label,source.quote,
        tuple(mid for mid in source.message_ids if originals.get(mid)==source.quote),source.fingerprint)
        for source in values if any(originals.get(mid)==source.quote for mid in source.message_ids)
        and all(len(targets[source.domain,mid,source.quote])==1 for mid in source.message_ids if originals.get(mid)==source.quote))


def match_associations(sources,content,message_ids):
    """동명 대상이나 임의의 요약으로 결속하지 않고 원문과 실제 Evidence ID를 함께 확인합니다."""
    return tuple(s for s in sources if s.quote==content and set(s.message_ids)&set(message_ids or ()))
