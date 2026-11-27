"""확인 질문은 추천/실행이 아니며 현재 원문과 장소 근거에만 결속합니다."""
from datetime import datetime, timezone
from hashlib import sha256

from pydantic import BaseModel, ConfigDict, Field
from agent.lv4.place_question import PlaceQuestion

KEY = 'place_question_receipt_v1'


class QuestionReceipt(BaseModel):
    model_config = ConfigDict(extra='forbid')
    candidate: PlaceQuestion
    source_bindings: list[dict] = Field(min_length=1,max_length=2)
    input_sha256: str = Field(pattern='^[0-9a-f]{64}$')
    reply_sha256: str = Field(pattern='^[0-9a-f]{64}$')


def make_receipt(choice, links, text, reply):
    from agent.chat_recommendation_binding import SourceBinding, digest
    sources = [SourceBinding(domain='place', evidence_ref=link.evidence_ref, owner_id=link.owner_id,
        record_id=link.record_id, message_ids=link.message_ids, snapshot_sha256=digest(link.snapshot),
        usage='MODEL_REPORTED_USED').model_dump(mode='json') for link in links
        if link.evidence_ref in choice.refs() and link.domain == 'place' and link.validity == 'VERIFIED_SOURCE']
    if len(sources) != len(choice.refs()):
        raise ValueError('place_question_source_incomplete')
    return QuestionReceipt(candidate=choice,source_bindings=sources,
        input_sha256=sha256(text.encode()).hexdigest(),reply_sha256=sha256(reply.encode()).hexdigest()).model_dump(mode='json')


def _check_receipt(db, context, response, material):
    from models.message import Message
    from agent.chat_recommendation_binding import SourceBinding, digest, _source_snapshot
    from agent.place_experience_service import read_place_source
    checked = QuestionReceipt.model_validate(material)
    source = db.get(Message, context.user_message_id, populate_existing=True)
    if (source is None or source.user_id != context.user_id or source.role != 'user'
            or source.conversation_id != context.conversation_id
            or response.get('user_message_id') != str(source.id)
            or response.get('conversation_id') != str(context.conversation_id)
            or response.get('request_id') != str(context.request_id)
            or checked.input_sha256 != sha256(source.content.encode()).hexdigest()
            or checked.reply_sha256 != sha256(response['reply'].encode()).hexdigest()
            or response.get('proposal_view') is not None):
        raise ValueError('place_question_request_changed')
    now = datetime.now(timezone.utc)
    summaries = {}
    for value in checked.source_bindings:
        binding = SourceBinding.model_validate(value)
        if binding.domain != 'place' or binding.owner_id != context.user_id or binding.evidence_ref in summaries:
            raise ValueError('place_question_owner_changed')
        if digest(_source_snapshot(db,binding,now,question=source.content)) != binding.snapshot_sha256:
            raise ValueError('place_question_source_changed')
        summaries[binding.evidence_ref] = read_place_source(db,context.user_id,binding.record_id,now,source.content).summary
    if set(summaries) != set(checked.candidate.refs()) or checked.candidate.render(source.content,summaries) != response['reply']:
        raise ValueError('place_question_reply_changed')
    return source, digest(checked.model_dump(mode='json'))


def check_receipt(db, context, response, material):
    try:
        return _check_receipt(db,context,response,material)
    except PermissionError:
        raise ValueError('place_question_source_unavailable') from None


def bind_question(db, context, assistant, response, decision):
    material = decision.get('place_question') if isinstance(decision,dict) else None
    if material is None:
        return
    if decision.get('status') != 'NEEDS_INPUT' or decision.get('source') != 'lv4':
        raise ValueError('place_question_status_changed')
    source, stamp = check_receipt(db,context,response,material)
    source.metadata_ = {**(source.metadata_ or {}), KEY: stamp}
    assistant.metadata_ = {**(assistant.metadata_ or {}), KEY: stamp}


def verify_question(db, context, assistant, response):
    decision = (assistant.metadata_ or {}).get('recommendation_decision')
    material = decision.get('place_question') if isinstance(decision,dict) else None
    stamp = (assistant.metadata_ or {}).get(KEY)
    # 원문의 marker도 대조하며 기존 일반 응답은 Place 용도로 바꾸지 않습니다.
    if material is None and stamp is None:
        return
    if material is None or decision.get('status') != 'NEEDS_INPUT' or decision.get('source') != 'lv4':
        raise ValueError('place_question_receipt_missing')
    source, expected = check_receipt(db,context,response,material)
    if stamp != expected or source.metadata_.get(KEY) != expected or assistant.content != response['reply']:
        raise ValueError('place_question_receipt_changed')


def require_marker(source_metadata, assistant_metadata):
    stamp = (source_metadata or {}).get(KEY)
    metadata = assistant_metadata or {}
    decision = metadata.get('recommendation_decision')
    material = decision.get('place_question') if isinstance(decision,dict) else None
    if stamp is not None and (metadata.get(KEY) != stamp or material is None):
        raise ValueError('place_question_receipt_missing')
