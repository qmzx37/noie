"""Bounded canonical Relationship proofs for the existing H1 engine; never a person registry."""
from dataclasses import dataclass
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy import select
from models import AgentAction, Message, Memory, MemoryEvidence, RelationshipEvent
from resource_budget import MAX_EVIDENCE_READ_ITEMS, MAX_READ_CONTENT_CHARS, ResourceBudgetExceeded


@dataclass(frozen=True)
class RelationshipOrigin:
    owner_id: UUID
    record_id: UUID
    record_ids: tuple
    message_ids: tuple
    summary: str
    snapshot: tuple
    evidence_ref: str


def relationship_anchor_ids(db, owner, rows, views, question, now):
    from .recommendation_context import RelationshipContext, related_relationship, contextual_person_question
    if contextual_person_question(question):
        from models import Conversation, User
        from agent.relationship_event_service import _ambiguous_conversation_reference
        # The saved current user turn supplies conversation authority; no latest-person heuristic.
        turns = list(db.scalars(select(Message).join(Conversation, Conversation.id == Message.conversation_id)
            .join(User, User.id == Conversation.user_id).where(Message.user_id == owner, Message.role == 'user',
                Message.created_at <= now, Conversation.user_id == owner, Conversation.deleted_at.is_(None),
                User.deleted_at.is_(None)).order_by(Message.created_at.desc()).limit(2)))
        if (not turns or turns[0].content != question or len(rows) >= 25
                or (len(turns) == 2 and turns[0].created_at == turns[1].created_at)
                or _ambiguous_conversation_reference(db, owner, turns[0], '이전 인물', now)):
            return set()
        rows = [row for row in rows if row.conversation_id == turns[0].conversation_id]
    return {views[row.id]['anchor_id'] for row in rows if views[row.id] is not None and related_relationship(
        RelationshipContext(person_label=row.person_label, identity_kind=row.identity_kind, summary=row.relationship_statement,
            record_kind=row.record_kind, temporal_scope=row.temporal_scope, relevance=1,
            identity_anchor_label=views[row.id]['anchor_label'] if views[row.id]['basis'] else None,
            identity_link_basis=views[row.id]['basis']), question)}


def read_relationship_source(db, owner, record_id, now, question):
    from agent.relationship_event_service import list_relationship_events, relationship_identity_view
    from agent.relationship_temporal import project_history
    from agent.relationship_meaning import project_meanings
    from memory_use_policy_service import require_source_use
    from .recommendation_context import RelationshipContext, related_relationship, relationship_evidence_summary
    if not isinstance(question, str) or not question or len(question) > 500:
        raise PermissionError('relationship_question_missing')
    rows = list_relationship_events(db, owner, 25, use_purpose='RECOMMENDATION', reference_time=now)
    views = {row.id:relationship_identity_view(db, owner, row, now) for row in rows}
    anchors = relationship_anchor_ids(db, owner, rows, views, question, now)
    if len(anchors) != 1:
        raise PermissionError('relationship_identity_ambiguous')
    rows = [row for row in rows if views[row.id] is not None and views[row.id]['anchor_id'] in anchors]
    temporal, meanings = project_history(db, rows), project_meanings(rows)
    projected = []
    for row in rows:
        source = db.get(Message, row.message_id, populate_existing=True);view = views[row.id]
        item = RelationshipContext(person_label=row.person_label, identity_kind=row.identity_kind,
            summary=row.relationship_statement, record_kind=row.record_kind, temporal_scope=row.temporal_scope,
            confidence=row.confidence,relevance=1,observed_at=None,reported_at=source.created_at,recorded_at=row.created_at,
            identity_anchor_label=view['anchor_label'] if view['basis'] else None,identity_link_basis=view['basis'],
            personal_meanings=meanings[row.id],relationship_type=row.relationship_type,meaning_relation_type=row.meaning_relation_type,
            **temporal[row.id])
        if related_relationship(item, question):projected.append((row, item))
    projected.sort(key=lambda pair:pair[1].reported_at, reverse=True)
    selected = projected[:3]
    if record_id not in {row.id for row,_ in selected}:
        raise PermissionError('relationship_selection_changed')
    needed = {ident for row,_ in selected for ident in views[row.id]['event_ids']}
    # Do not quietly seal unrelated history or omit rows used by the derived view.
    if set(row.id for row in rows) - needed:
        raise PermissionError('relationship_dependency_not_bounded')
    if len(needed) > MAX_EVIDENCE_READ_ITEMS:
        raise ResourceBudgetExceeded()
    records = [db.get(RelationshipEvent, ident, populate_existing=True) for ident in sorted(needed,key=str)]
    messages, payload = {}, []
    for row in records:
        if row is None or relationship_identity_view(db, owner, row, now) is None:
            raise PermissionError('relationship_chain_changed')
        source = db.get(Message,row.message_id,populate_existing=True)
        action = db.get(AgentAction,row.agent_action_id,populate_existing=True)
        if (source is None or action is None or source.user_id != owner or source.conversation_id != row.conversation_id
                or action.user_id != owner or action.conversation_id != row.conversation_id or action.message_id != source.id
                or action.status != 'completed' or action.tool_name != 'record_relationship_event'
                or action.intent != 'record_relationship_event' or action.mode != 'record'
                or action.action_type != 'relationship' or action.requires_confirmation
                or row.updated_at.utcoffset() is None or row.created_at.utcoffset() is None
                or row.updated_at > now or row.created_at > now):
            raise PermissionError('relationship_action_or_source_changed')
        raw = (action.arguments or {}).get('records',[])
        from agent.relationship_schemas import RelationshipRecord
        fields = {key:getattr(row,key) for key in RelationshipRecord.model_fields}
        if (not 0 <= row.record_index < len(raw) or RelationshipRecord.model_validate(raw[row.record_index]).model_dump() != fields):
            raise PermissionError('relationship_action_arguments_changed')
        require_source_use(db,owner,source,'RECOMMENDATION');messages[source.id]=source
        revisions = list(db.execute(select(Memory.id,Memory.use_policy_revision,Memory.effective_use_deny_mask)
            .join(MemoryEvidence,MemoryEvidence.memory_id==Memory.id).where(Memory.user_id==owner,
                MemoryEvidence.message_id==source.id).order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS+1)))
        if len(revisions)>MAX_EVIDENCE_READ_ITEMS:raise ResourceBudgetExceeded()
        payload.append((row.id,row.user_id,row.conversation_id,row.message_id,row.agent_action_id,row.record_index,
            fields,row.created_at,row.updated_at,json.dumps(row.metadata_,sort_keys=True,ensure_ascii=True),
            sha256(source.content.encode()).hexdigest(),source.role,source.created_at,
            action.action_id,action.updated_at,tuple(tuple(revision) for revision in revisions)))
    if len(messages)>MAX_EVIDENCE_READ_ITEMS or sum(len(m.content) for m in messages.values())>MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()
    evidence_ref = next(f'relationship_{index}' for index,(row,_) in enumerate(selected) if row.id==record_id)
    snapshot = ('relationship-record-v1',owner,record_id,evidence_ref,sha256(question.encode()).hexdigest(),tuple(payload),
        tuple((row.id,item.model_dump(mode='json')) for row,item in selected))
    summary = next(relationship_evidence_summary(item) for row,item in selected if row.id==record_id)
    return RelationshipOrigin(owner,record_id,tuple(sorted(needed,key=str)),tuple(sorted(messages,key=str)),summary,snapshot,evidence_ref)


def validate_semantic_audit(decision, sources=None):
    """Validate persisted audit capability, separately from receipt hash integrity."""
    if not isinstance(decision, dict) or 'semantic_selection' not in decision:
        return
    from .relationship_advice import SEMANTIC_VERSION
    audit = decision['semantic_selection']
    if not isinstance(audit, dict):
        raise ValueError('semantic_audit_invalid')
    if audit.get('version') != SEMANTIC_VERSION:
        raise ValueError('semantic_audit_version_unsupported')
    choices = audit.get('choices')
    if (set(audit) != {'version', 'choices'} or not isinstance(choices, list)
            or not 1 <= len(choices) <= 2):
        raise ValueError('semantic_audit_invalid')
    ids = set()
    refs = None if sources is None else {source.evidence_ref for source in sources if source.domain == 'relationship'}
    for choice in choices:
        if not isinstance(choice, dict) or set(choice) != {'candidate_id', 'fingerprint', 'target_ref'}:
            raise ValueError('semantic_audit_invalid')
        for key in ('candidate_id', 'fingerprint'):
            value = choice[key]
            if not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
                raise ValueError('semantic_audit_invalid')
        if (choice['candidate_id'] in ids or not isinstance(choice['target_ref'], str)
                or choice['target_ref'] not in {'relationship_0', 'relationship_1', 'relationship_2'}
                or (refs is not None and choice['target_ref'] not in refs)):
            raise ValueError('semantic_audit_invalid')
        ids.add(choice['candidate_id'])


def validate_relationship_provenance(sources, decision):
    validate_semantic_audit(decision, sources)
    relations = [source for source in sources if source.domain=='relationship']
    trace = decision.get('relationship_provenance') if isinstance(decision,dict) else None
    if not relations and trace is None:return
    if not isinstance(trace,dict) or set(trace)!={'version','supplied_refs','model_refs','product_refs'} or trace['version']!='relationship-h1-v1':
        raise ValueError('relationship_provenance_invalid')
    for key in ('supplied_refs','model_refs','product_refs'):
        if not isinstance(trace[key],list) or any(not isinstance(ref,str) for ref in trace[key]) or len(trace[key])!=len(set(trace[key])):
            raise ValueError('relationship_provenance_invalid')
    refs={source.evidence_ref for source in relations}
    if (len(refs)!=len(relations) or refs!=set(trace['supplied_refs']) or refs!=set(trace['product_refs'])
            or refs!={f'relationship_{index}' for index in range(len(relations))}
            or not set(trace['model_refs'])<=refs or any(source.validity!='VERIFIED_SOURCE' or source.record_id is None
                or not source.message_ids or source.usage!=('MODEL_REPORTED_USED' if source.evidence_ref in trace['model_refs'] else 'PRODUCT_USED')
                for source in relations)):
        raise ValueError('relationship_provenance_invalid')
