"""Bounded declared goals, not an inference of current lifecycle or progress."""
import json
from hashlib import sha256
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID
from pydantic import AwareDatetime, PrivateAttr
from sqlalchemy import select
from .schemas import ContractModel, ShortText


class GoalContext(ContractModel):
    statement: ShortText
    reported_at: AwareDatetime
    _origin: object = PrivateAttr(default=None)

    def summary(self):
        return json.dumps(dict(statement=self.statement,reported_at=self.reported_at.isoformat(),
            basis='USER_DECLARED',lifecycle='unknown',progress='not_evaluated'),ensure_ascii=False,sort_keys=True)


@dataclass(frozen=True)
class GoalOrigin:
    owner_id: UUID
    record_id: UUID
    message_ids: tuple[UUID,...]
    snapshot: tuple
    statement: str
    reported_at: datetime


def related(statement,question):
    from .recommendation_specialist import GOAL_WORDS
    # Existing choice domains only; no general semantic matching or fabricated active status.
    return any(any(w in statement.lower() for w in words) and any(w in question.lower() for w in words)
        for words in GOAL_WORDS.values())


def requested(question):
    from agent.recommendation_context import recommendation_needed
    from .recommendation_specialist import GOAL_WORDS
    return recommendation_needed(question) and any(w in question.lower() for words in GOAL_WORDS.values() for w in words)


def candidates(db,owner,question):
    from models import DreamGoal
    rows=db.scalars(select(DreamGoal).where(DreamGoal.user_id==owner,DreamGoal.kind=='goal')
        .order_by(DreamGoal.created_at.desc(),DreamGoal.id.desc()).limit(25).execution_options(populate_existing=True)).all()
    return [row for row in rows if related(row.statement,question)]


def read_source(db,owner,ident,now,question,*,for_read=False):
    from models import DreamGoal,Message,Conversation,User,AgentAction,ChatRequestRecord
    from memory_use_policy_service import canonical_source_predicate,source_view
    from agent.declared_record_binding import validate_declared_record
    from agent.schedule_service import utc_time
    from agent.chat_recommendation_binding import digest
    row=db.scalar(select(DreamGoal).where(DreamGoal.id==ident,DreamGoal.user_id==owner,
        canonical_source_predicate(DreamGoal,owner,now,'RECOMMENDATION')).execution_options(populate_existing=True))
    if row is None or row.kind!='goal' or not (requested(question) or (for_read and '목표' in question)) or not related(row.statement,question):
        raise ValueError('goal_source_unavailable')
    from .recommendation_specialist import _context_clauses
    # A nominalized activity ("...하는 것이 목표") is not another person's subject.
    if not _context_clauses(row.statement,factual=True,nominal_subjects=('것',)):
        raise ValueError('goal_self_report_unconfirmed')
    matches=candidates(db,owner,question)
    if len(matches)!=1 or matches[0].id!=ident:raise ValueError('goal_selection_ambiguous_or_changed')
    message=db.get(Message,row.message_id,populate_existing=True) if row.message_id else None
    conversation=db.get(Conversation,message.conversation_id,populate_existing=True) if message else None
    action=db.get(AgentAction,row.agent_action_id,populate_existing=True)
    if (message is None or message.user_id!=owner or message.role!='user' or conversation is None
            or conversation.user_id!=owner or conversation.deleted_at is not None or row.conversation_id!=conversation.id
            or utc_time(message.created_at)>now or utc_time(row.created_at)>now
            or db.scalar(select(User.id).where(User.id==owner,User.deleted_at.is_(None))) is None):
        raise ValueError('goal_source_invalid')
    if action is None or action.status!='completed':raise ValueError('goal_action_unavailable')
    validate_declared_record(db,action,item=row,completed=True)
    requests=list(db.scalars(select(ChatRequestRecord).where(
        ChatRequestRecord.user_message_id==message.id,ChatRequestRecord.conversation_id==conversation.id)))
    if len(requests)!=1 or requests[0].request_hash!=sha256(message.content.encode()).hexdigest() or row.statement!=message.content:
        raise ValueError('goal_original_hash_unavailable')
    view,_=source_view(db,owner,message,'RECOMMENDATION',track=False)
    if view!=message.content:raise ValueError('goal_source_restricted')
    snapshot=(dict(version='declared-goal-v1',id=str(row.id),owner=str(owner),statement=row.statement,
        kind=row.kind,updated_at=utc_time(row.updated_at).isoformat(),message_id=str(message.id),
        content_sha256=digest(message.content),reported_at=utc_time(message.created_at).isoformat(),
        action_id=str(action.id),arguments=action.arguments),)
    return GoalOrigin(owner,row.id,(message.id,),snapshot,row.statement,utc_time(message.created_at))


def provider(factory):
    def read(owner,question,now):
        if not requested(question):return []
        from agent.schedule_evidence_snapshot import readonly_session
        with readonly_session(factory) as db:
            rows=candidates(db,owner,question)
            if len(rows)!=1:return []
            for row in rows:
                if not related(row.statement,question):continue
                try:origin=read_source(db,owner,row.id,now,question)
                except (ValueError,PermissionError):return []
                return [dict(statement=origin.statement,reported_at=origin.reported_at,_goal_origin=origin)]
            return []
    return read
