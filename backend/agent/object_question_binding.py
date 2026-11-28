"""Reuse source bindings for an Object question without creating a Recommendation."""
from datetime import datetime,timezone
from hashlib import sha256
from pydantic import BaseModel,ConfigDict,Field
from agent.lv4.object_question import ObjectQuestion

KEY='object_question_receipt_v1'


class QuestionReceipt(BaseModel):
    model_config=ConfigDict(extra='forbid')
    candidate:ObjectQuestion
    source_bindings:list[dict]=Field(min_length=1,max_length=1)
    input_sha256:str=Field(pattern='^[0-9a-f]{64}$')
    reply_sha256:str=Field(pattern='^[0-9a-f]{64}$')


def make_receipt(choice,links,text,reply):
    from agent.chat_recommendation_binding import SourceBinding,digest
    sources=[SourceBinding(domain='object',evidence_ref=link.evidence_ref,owner_id=link.owner_id,record_id=link.record_id,
        message_ids=link.message_ids,snapshot_sha256=digest(link.snapshot),usage='MODEL_REPORTED_USED').model_dump(mode='json')
        for link in links if link.domain=='object' and link.evidence_ref in choice.refs() and link.validity=='VERIFIED_SOURCE']
    if len(sources)!=1:raise ValueError('object_question_source_incomplete')
    return QuestionReceipt(candidate=choice,source_bindings=sources,input_sha256=sha256(text.encode()).hexdigest(),
        reply_sha256=sha256(reply.encode()).hexdigest()).model_dump(mode='json')


def check_receipt(db,context,response,material):
    from models import Message
    from agent.chat_recommendation_binding import SourceBinding,digest,_source_snapshot
    checked=QuestionReceipt.model_validate(material)
    source=db.get(Message,context.user_message_id,populate_existing=True)
    if (source is None or source.user_id!=context.user_id or source.role!='user' or source.conversation_id!=context.conversation_id
            or response.get('user_message_id')!=str(source.id) or response.get('conversation_id')!=str(context.conversation_id)
            or response.get('request_id')!=str(context.request_id) or response.get('proposal_view') is not None
            or checked.input_sha256!=sha256(source.content.encode()).hexdigest()
            or checked.reply_sha256!=sha256(response['reply'].encode()).hexdigest()):raise ValueError('object_question_request_changed')
    binding=SourceBinding.model_validate(checked.source_bindings[0])
    if binding.domain!='object' or binding.owner_id!=context.user_id or binding.evidence_ref!=checked.candidate.object_ref:
        raise ValueError('object_question_owner_changed')
    snapshot=_source_snapshot(db,binding,datetime.now(timezone.utc),question=source.content)
    if digest(snapshot)!=binding.snapshot_sha256:raise ValueError('object_question_source_changed')
    # _source_snapshot returns the exact revalidated Object read, including its label.
    projection=snapshot[0]['projection']
    if checked.candidate.render(source.content,{binding.evidence_ref:projection['summary']},{binding.evidence_ref:projection['label']})!=response['reply']:
        raise ValueError('object_question_reply_changed')
    return source,digest(checked.model_dump(mode='json'))


def bind_question(db,context,assistant,response,decision):
    material=decision.get('object_question') if isinstance(decision,dict) else None
    if material is None:return
    if decision.get('status')!='NEEDS_INPUT' or decision.get('source')!='lv4':raise ValueError('object_question_status_changed')
    source,stamp=check_receipt(db,context,response,material)
    source.metadata_={**source.metadata_,KEY:stamp}
    assistant.metadata_={**assistant.metadata_,KEY:stamp}


def verify_question(db,context,assistant,response):
    decision=(assistant.metadata_ or {}).get('recommendation_decision')
    material=decision.get('object_question') if isinstance(decision,dict) else None
    stamp=(assistant.metadata_ or {}).get(KEY)
    if material is None and stamp is None:return
    if material is None or decision.get('status')!='NEEDS_INPUT' or decision.get('source')!='lv4':raise ValueError('object_question_receipt_missing')
    source,expected=check_receipt(db,context,response,material)
    if stamp!=expected or source.metadata_.get(KEY)!=expected or assistant.content!=response['reply']:raise ValueError('object_question_receipt_changed')


def require_marker(source_metadata,assistant_metadata):
    stamp=(source_metadata or {}).get(KEY);metadata=assistant_metadata or {}
    decision=metadata.get('recommendation_decision')
    if stamp is not None and (metadata.get(KEY)!=stamp or not isinstance(decision,dict) or decision.get('object_question') is None):
        raise ValueError('object_question_receipt_missing')
