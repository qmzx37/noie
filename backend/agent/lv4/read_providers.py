"""기존 domain 목록 read를 재사용하는 명시적 provider factory입니다. 자동 연결은 없습니다."""

from datetime import timedelta
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from uuid import UUID

from sqlalchemy import or_, text, select

from agent.body_state_event_service import list_body_state_events
from agent.cognitive_state_event_service import list_cognitive_state_events
from agent.emotion_event_service import list_emotion_events
from agent.place_event_service import list_place_events, resolve_current_situation
from agent.relationship_event_service import list_relationship_events
from agent.schedule_service import _visible_schedules
from models.schedule import Schedule
from models.relationship_event import RelationshipEvent
from models.emotion_event import EmotionEvent
from models.body_state_event import BodyStateEvent
from models.cognitive_state_event import CognitiveStateEvent
from models.memory import Memory, MemoryEvidence
from models.place_event import PlaceEvent
from models.message import Message
from models.conversation import Conversation
from models.user import User
from memory_ownership import owned_memory_evidence, pending_memory_correction_ids
from resource_budget import MAX_EVIDENCE_READ_ITEMS, MAX_READ_CONTENT_CHARS, ResourceBudgetExceeded
from chat_storage_service import StorageNotFoundError, _get_active_conversation
from .context_bridge import ContextProviders
from .state_specialist import AXES
from .schemas import EvidenceReadLink
from .place_context import PlaceContext


@dataclass(frozen=True)
class BodyOrigin:
    owner_id: UUID
    record_id: UUID
    message_id: UUID
    recorded_at: object
    values: tuple
    snapshot: tuple


def read_body_source(db, user_id, record_id, now):
    """Revalidate exact canonical identity and recorded-time selection, never observation time."""
    from memory_use_policy_service import canonical_source_predicate, require_source_use
    from models.agent_action import AgentAction
    predicate = canonical_source_predicate(BodyStateEvent, user_id, now, "RECOMMENDATION")
    row = db.scalar(select(BodyStateEvent).where(BodyStateEvent.id == record_id, predicate)
        .execution_options(populate_existing=True))
    latest = db.scalar(select(BodyStateEvent.id).where(predicate,
        BodyStateEvent.created_at >= now - timedelta(minutes=120))
        .order_by(BodyStateEvent.created_at.desc(), BodyStateEvent.id.desc()).limit(1))
    if row is None or latest != row.id:
        raise PermissionError("evidence_body_selection_changed")
    source = db.get(Message, row.message_id, populate_existing=True)
    action = db.get(AgentAction, row.agent_action_id, populate_existing=True)
    if (source is None or action is None or row.created_at.utcoffset() is None
            or row.updated_at.utcoffset() is None or row.updated_at > now):
        raise PermissionError("evidence_body_source_invalid")
    require_source_use(db, user_id, source, "RECOMMENDATION")
    revisions = list(db.execute(select(Memory.id, Memory.use_policy_revision, Memory.effective_use_deny_mask)
        .join(MemoryEvidence, MemoryEvidence.memory_id == Memory.id).where(
            MemoryEvidence.message_id == source.id, Memory.user_id == user_id)
        .order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS + 1)))
    if len(revisions) > MAX_EVIDENCE_READ_ITEMS or len(source.content) > MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()
    values = tuple(getattr(row, key) for key in (*AXES["body"], "confidence"))
    snapshot = ("body-record-v1", row.id, row.user_id, row.conversation_id, row.message_id,
        row.agent_action_id, row.created_at, row.updated_at, values,
        sha256(source.content.encode("utf-8")).hexdigest(), source.user_id, source.conversation_id,
        source.role, source.created_at,
        action.action_id, action.updated_at, tuple(tuple(revision) for revision in revisions))
    return BodyOrigin(user_id, row.id, source.id, row.created_at, values, snapshot)


@dataclass(frozen=True)
class EmotionOrigin:
    owner_id: UUID
    record_id: UUID
    message_id: UUID
    recorded_at: object
    values: tuple
    dominant_emotion: str | None
    extractor_version: str | None
    snapshot: tuple


def read_emotion_source(db, user_id, record_id, now):
    """Exact canonical extraction record; recording time is not emotion occurrence time."""
    from memory_use_policy_service import canonical_source_predicate, require_source_use
    from models.agent_action import AgentAction
    predicate = canonical_source_predicate(EmotionEvent, user_id, now, "RECOMMENDATION")
    row = db.scalar(select(EmotionEvent).where(EmotionEvent.id == record_id, predicate)
        .execution_options(populate_existing=True))
    latest = db.scalar(select(EmotionEvent.id).where(predicate,
        EmotionEvent.created_at >= now - timedelta(minutes=120))
        .order_by(EmotionEvent.created_at.desc(), EmotionEvent.id.desc()).limit(1))
    if row is None or latest != row.id:
        raise PermissionError("evidence_emotion_selection_changed")
    source = db.get(Message, row.message_id, populate_existing=True)
    action = db.get(AgentAction, row.agent_action_id, populate_existing=True)
    values = tuple(getattr(row, key.lower()) for key in AXES["emotion"]) + (row.confidence,)
    if (source is None or action is None or row.created_at.utcoffset() is None
            or row.updated_at.utcoffset() is None or row.updated_at > now
            or any(isinstance(value, bool) or not isinstance(value, (float, int))
                or not math.isfinite(value) or not 0 <= value <= 1 for value in values)
            or row.dominant_emotion not in (None, *AXES["emotion"]) or not isinstance(row.metadata_, dict)):
        raise PermissionError("evidence_emotion_source_invalid")
    provenance = (row.source, *(row.metadata_.get(key) for key in ("record_kind", "extractor_version", "pipeline")))
    if any(value is not None and (not isinstance(value, str) or len(value) > 500) for value in provenance):
        raise PermissionError("evidence_emotion_provenance_invalid")
    require_source_use(db, user_id, source, "RECOMMENDATION")
    revisions = list(db.execute(select(Memory.id, Memory.use_policy_revision, Memory.effective_use_deny_mask)
        .join(MemoryEvidence, MemoryEvidence.memory_id == Memory.id).where(
            MemoryEvidence.message_id == source.id, Memory.user_id == user_id)
        .order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS + 1)))
    if len(revisions) > MAX_EVIDENCE_READ_ITEMS or len(source.content) > MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()
    snapshot = ("emotion-record-v1", row.id, row.user_id, row.conversation_id, row.message_id,
        row.agent_action_id, row.created_at, row.updated_at, values, row.dominant_emotion, provenance,
        sha256(source.content.encode("utf-8")).hexdigest(), source.user_id, source.conversation_id,
        source.role, source.created_at, action.action_id, action.updated_at,
        tuple(tuple(revision) for revision in revisions))
    return EmotionOrigin(user_id, row.id, source.id, row.created_at, values,
        row.dominant_emotion, row.metadata_.get("extractor_version"), snapshot)


@dataclass(frozen=True)
class CognitiveOrigin:
    owner_id: UUID
    record_id: UUID
    message_id: UUID
    recorded_at: object
    values: tuple
    snapshot: tuple


def read_cognitive_source(db, user_id, record_id, now):
    """Bind the nullable extraction axes to one eligible canonical record, not an observation time."""
    from memory_use_policy_service import canonical_source_predicate, require_source_use
    from models.agent_action import AgentAction
    predicate = canonical_source_predicate(CognitiveStateEvent, user_id, now, "RECOMMENDATION")
    row = db.scalar(select(CognitiveStateEvent).where(CognitiveStateEvent.id == record_id, predicate)
        .execution_options(populate_existing=True))
    latest = db.scalar(select(CognitiveStateEvent.id).where(predicate,
        CognitiveStateEvent.created_at >= now - timedelta(minutes=120))
        .order_by(CognitiveStateEvent.created_at.desc(), CognitiveStateEvent.id.desc()).limit(1))
    if row is None or latest != row.id:
        raise PermissionError("evidence_cognitive_selection_changed")
    source = db.get(Message, row.message_id, populate_existing=True)
    action = db.get(AgentAction, row.agent_action_id, populate_existing=True)
    axes = tuple(getattr(row, key) for key in AXES["cognitive"])
    values = (*axes, row.confidence)
    if (source is None or action is None or row.created_at.utcoffset() is None
            or row.updated_at.utcoffset() is None or row.updated_at > now
            or row.created_at > now or all(value is None for value in axes) or row.confidence is None
            or any(isinstance(value, bool) or not isinstance(value, (float, int))
                or not math.isfinite(value) or not 0 <= value <= 1
                for value in values if value is not None) or not isinstance(row.metadata_, dict)):
        raise PermissionError("evidence_cognitive_source_invalid")
    provenance = (row.source, row.metadata_.get("extractor_version"))
    if any(value is not None and (not isinstance(value, str) or len(value) > 500) for value in provenance):
        raise PermissionError("evidence_cognitive_provenance_invalid")
    require_source_use(db, user_id, source, "RECOMMENDATION")
    revisions = list(db.execute(select(Memory.id, Memory.use_policy_revision, Memory.effective_use_deny_mask)
        .join(MemoryEvidence, MemoryEvidence.memory_id == Memory.id).where(
            MemoryEvidence.message_id == source.id, Memory.user_id == user_id)
        .order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS + 1)))
    if len(revisions) > MAX_EVIDENCE_READ_ITEMS or len(source.content) > MAX_READ_CONTENT_CHARS:
        raise ResourceBudgetExceeded()
    snapshot = ("cognitive-record-v1", row.id, row.user_id, row.conversation_id, row.message_id,
        row.agent_action_id, row.created_at, row.updated_at, values, provenance,
        sha256(source.content.encode("utf-8")).hexdigest(), source.user_id, source.conversation_id,
        source.role, source.created_at, action.action_id, action.updated_at,
        tuple(tuple(revision) for revision in revisions))
    return CognitiveOrigin(user_id, row.id, source.id, row.created_at, values, snapshot)


def read_evidence_links(*, session_factory, user_id, memories, evidence, reference_time, question=None, body_origin=None, emotion_origin=None, cognitive_origin=None, relationship_origins=(), place_origins=(), object_origins=(), schedule_origins=(), goal_origins=(), object_memory_refs=(), relationship_memory_refs=None):
    """선택한 근거와 현재/보고된 Place를 원문으로 역추적합니다. 식별자는 모델에 보내지 않습니다."""
    selected = tuple(memories)[:4]
    targets = [item for item in evidence if item.source_type in {"memory", "place", "relationship", "object", "schedule", "goal"}
        or (item.source_type == "state" and item.evidence_ref in {"body_source", "emotion_source", "cognitive_source"})]
    if not targets:
        return ()
    if len(targets) > 7:
        raise ResourceBudgetExceeded()
    state_domains = {"body_source": "body", "emotion_source": "emotion", "cognitive_source": "cognitive"}
    unknown = lambda item: EvidenceReadLink(state_domains.get(item.evidence_ref, item.source_type), item.evidence_ref, user_id)
    if not isinstance(user_id, UUID) or session_factory is None:
        return tuple(unknown(item) for item in targets)
    from agent.place_read_scope import read_scope
    from contextlib import nullcontext
    with session_factory() as db, db.no_autoflush, (read_scope(db) if any(item.source_type=='place' for item in targets) else nullcontext()):
        db.execute(text("SET TRANSACTION READ ONLY"))
        try:
            if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
                raise PermissionError("evidence_owner_unavailable")
            result, held = [], pending_memory_correction_ids(db, user_id)
            proof_sources = {}
            fresh_schedules=None
            def account(rows):
                proof_sources.update((row.id, len(row.content)) for row in rows)
                if len(proof_sources) > MAX_EVIDENCE_READ_ITEMS or sum(proof_sources.values()) > MAX_READ_CONTENT_CHARS:
                    raise ResourceBudgetExceeded()
            for item in targets:
                link = unknown(item)
                if item.source_type == 'goal':
                    from .goal_context import GoalOrigin,GoalContext,read_source
                    origin=next((o for o in goal_origins if isinstance(o,GoalOrigin)),None)
                    if origin is None or origin.owner_id!=user_id or item.evidence_ref!='goal_0':raise PermissionError('goal_origin_missing')
                    current=read_source(db,user_id,origin.record_id,reference_time,question)
                    if current!=origin or item.summary!=GoalContext(statement=current.statement,reported_at=current.reported_at).summary():
                        raise PermissionError('goal_source_changed')
                    account([db.get(Message,ident) for ident in current.message_ids])
                    link=EvidenceReadLink('goal',item.evidence_ref,user_id,current.record_id,current.message_ids,'VERIFIED_SOURCE',snapshot=current.snapshot)
                elif item.source_type == 'schedule':
                    from .schedule_source import ScheduleOrigin,read_sources
                    origin={o.evidence_ref:o for o in schedule_origins if isinstance(o,ScheduleOrigin)}.get(item.evidence_ref)
                    if origin is None or origin.owner_id!=user_id:raise PermissionError('schedule_origin_missing')
                    if fresh_schedules is None:fresh_schedules=read_sources(db,user_id,reference_time,question)
                    current=next((o for o in fresh_schedules if o.evidence_ref==item.evidence_ref),None)
                    if current!=origin or item.summary!=current.summary():raise PermissionError('schedule_source_changed')
                    account([db.get(Message,ident) for ident in current.message_ids])
                    link=EvidenceReadLink('schedule',item.evidence_ref,user_id,current.record_id,current.message_ids,
                        'VERIFIED_SOURCE',snapshot=current.snapshot)
                elif item.source_type == 'object':
                    from .object_context import revalidate
                    origins={f'object_{i}':o for i,o in enumerate(object_origins)}
                    origin=origins.get(item.evidence_ref)
                    current=revalidate(db,user_id,origin)
                    if current.summary!=item.summary or origin['question']!=question:raise PermissionError('object_evidence_changed')
                    link=EvidenceReadLink('object',item.evidence_ref,user_id,UUID(origin['identity']),
                        tuple(UUID(x) for x in origin['messages']),'VERIFIED_SOURCE',snapshot=(origin,))
                elif item.source_type == "relationship":
                    from .relationship_source import RelationshipOrigin, read_relationship_source
                    origins = {f'relationship_{i}':origin for i,origin in enumerate(relationship_origins)}
                    origin = origins.get(item.evidence_ref)
                    if not isinstance(origin,RelationshipOrigin) or origin.owner_id!=user_id:
                        raise PermissionError('relationship_origin_missing')
                    current = read_relationship_source(db,user_id,origin.record_id,reference_time,question)
                    if current!=origin or item.summary!=current.summary or item.observed_at is not None or item.evidence_ref!=current.evidence_ref:
                        raise PermissionError('relationship_projection_changed')
                    account([db.get(Message,ident) for ident in current.message_ids])
                    link = EvidenceReadLink('relationship',item.evidence_ref,user_id,current.record_id,current.message_ids,
                        'VERIFIED_SOURCE',snapshot=current.snapshot)
                elif item.source_type == "state" and item.evidence_ref == "cognitive_source":
                    if not isinstance(cognitive_origin, CognitiveOrigin) or cognitive_origin.owner_id != user_id:
                        raise PermissionError("evidence_cognitive_origin_missing")
                    current = read_cognitive_source(db, user_id, cognitive_origin.record_id, reference_time)
                    if current != cognitive_origin:
                        raise PermissionError("evidence_cognitive_changed")
                    expected = "cognitive: " + ", ".join(f"{axis}={value}" for axis, value in zip(AXES["cognitive"], current.values[:5]) if value is not None)
                    expected += "; time_basis=recorded_at; actual_observed_at=unknown"
                    if item.summary != expected or item.observed_at is not None:
                        raise PermissionError("evidence_cognitive_projection_changed")
                    account([db.get(Message, current.message_id)])
                    link = EvidenceReadLink("cognitive", item.evidence_ref, user_id, current.record_id,
                        (current.message_id,), "VERIFIED_SOURCE", snapshot=current.snapshot)
                elif item.source_type == "state" and item.evidence_ref == "emotion_source":
                    if not isinstance(emotion_origin, EmotionOrigin) or emotion_origin.owner_id != user_id:
                        raise PermissionError("evidence_emotion_origin_missing")
                    current = read_emotion_source(db, user_id, emotion_origin.record_id, reference_time)
                    if current != emotion_origin:
                        raise PermissionError("evidence_emotion_changed")
                    expected = "emotion: " + ", ".join(f"{axis}={value}" for axis, value in zip(AXES["emotion"], current.values[:8]))
                    expected += "; time_basis=recorded_at; actual_observed_at=unknown"
                    if item.summary != expected or item.observed_at is not None:
                        raise PermissionError("evidence_emotion_projection_changed")
                    account([db.get(Message, current.message_id)])
                    link = EvidenceReadLink("emotion", item.evidence_ref, user_id, current.record_id,
                        (current.message_id,), "VERIFIED_SOURCE", snapshot=current.snapshot)
                elif item.source_type == "state":
                    if not isinstance(body_origin, BodyOrigin) or body_origin.owner_id != user_id:
                        raise PermissionError("evidence_body_origin_missing")
                    current = read_body_source(db, user_id, body_origin.record_id, reference_time)
                    if current != body_origin:
                        raise PermissionError("evidence_body_changed")
                    expected = "body: " + ", ".join(f"{axis}={value}" for axis, value in zip(AXES["body"], current.values[:6]) if value is not None)
                    expected += "; time_basis=recorded_at; actual_observed_at=unknown"
                    if item.summary != expected or item.observed_at is not None:
                        raise PermissionError("evidence_body_projection_changed")
                    account([db.get(Message, current.message_id)])
                    link = EvidenceReadLink("body", item.evidence_ref, user_id, current.record_id,
                        (current.message_id,), "VERIFIED_SOURCE", snapshot=current.snapshot)
                elif item.source_type == "memory":
                    candidates = [row for row in selected if getattr(row, "content", "")[:500] == item.summary]
                    if len(candidates) > 1:
                        raise PermissionError("evidence_memory_ambiguous")
                    if len(candidates) != 1 or not isinstance(getattr(candidates[0], "memory_id", None), UUID):
                        result.append(link)
                        continue
                    candidate = candidates[0]
                    memory = db.scalar(select(Memory).where(Memory.id == candidate.memory_id,
                        Memory.user_id == user_id, Memory.status == "active", Memory.deleted_at.is_(None),
                        Memory.id.not_in(held), owned_memory_evidence()))
                    if memory is None or memory.content != candidate.content:
                        raise PermissionError("evidence_memory_unavailable")
                    from memory_use_policy_service import check_memory_view, require_source_use
                    check_memory_view(memory, candidate, "RECOMMENDATION")
                    link = EvidenceReadLink("memory", item.evidence_ref, user_id, memory.id)
                    rows = db.execute(select(Message).join(MemoryEvidence, MemoryEvidence.message_id == Message.id)
                        .join(Conversation, Conversation.id == Message.conversation_id).where(
                            MemoryEvidence.memory_id == memory.id, Conversation.user_id == user_id,
                            Conversation.deleted_at.is_(None)).order_by(Message.id)
                        .limit(MAX_EVIDENCE_READ_ITEMS + 1)).scalars().all()
                    account(rows)
                    expected = getattr(candidate, "evidence_message_ids", None)
                    if expected is not None and frozenset(row.id for row in rows) != expected:
                        raise PermissionError("evidence_memory_rebound")
                    if item.evidence_ref in object_memory_refs:
                        if len(object_origins)!=1:raise PermissionError('object_memory_scope_missing')
                        origin=object_origins[0]
                        quotes={f['quote'].strip(' .!?') for f in json.loads(origin['projection']['summary'])['history']}
                        if (not {str(r.id) for r in rows}&set(origin['messages']) or memory.content.strip(' .!?') not in quotes):
                            raise PermissionError('object_memory_source_mismatch')
                    for source in rows:
                        require_source_use(db, user_id, source, "RECOMMENDATION")
                    from .relationship_advice import memory_preference
                    if item.evidence_ref in (relationship_memory_refs or {}):
                        target=next((origin for origin in relationship_origins if origin.evidence_ref==relationship_memory_refs[item.evidence_ref]),None)
                        if (target is None or target.owner_id!=user_id or memory_preference(item.summary,question) is None or memory.kind!='preference'
                                or item.summary!=memory.content or len(rows)!=1 or rows[0].content!=memory.content
                                or rows[0].id not in target.message_ids):
                            raise PermissionError('relationship_preference_source_mismatch')
                    from memory_temporal import memory_core_enabled, revised_source_pairs
                    if memory_core_enabled():
                        revised = revised_source_pairs(db, user_id, [source.id for source in rows])
                        if any((source.id, memory.kind) in revised for source in rows):
                            raise PermissionError("evidence_memory_revised")
                    if rows and expected and all(row.role == "user" and row.user_id == user_id for row in rows):
                        from agent.recommendation_context import value_context_requested
                        if question is not None and value_context_requested(memory.content, question):
                            from memory_service import _value_source_structure
                            structure = _value_source_structure(memory.content, rows[0].id) if len(rows) == 1 else None
                            if (memory.kind != "value" or memory.metadata_.get("representation") != "source_statement"
                                    or structure is None or memory.metadata_.get("value_structure") != structure
                                    or rows[0].content != memory.content):
                                result.append(link)
                                continue
                        link = EvidenceReadLink("memory", item.evidence_ref, user_id, memory.id,
                            tuple(row.id for row in rows), "VERIFIED_SOURCE", snapshot=(memory.content,
                                memory.updated_at, tuple((row.id, row.content, row.created_at) for row in rows)))
                else:
                    try:
                        payload = json.loads(item.summary)
                    except (TypeError, ValueError):
                        result.append(link)
                        continue
                    from agent.place_experience_service import PlaceOrigin, read_place_source
                    origin = {f'place_{i}': value for i, value in enumerate(place_origins)}.get(item.evidence_ref)
                    if isinstance(origin, PlaceOrigin):
                        if origin.owner_id != user_id:
                            raise PermissionError('place_origin_owner_changed')
                        current = read_place_source(db, user_id, origin.record_id, reference_time, question)
                        if current != origin or item.summary != current.summary or item.observed_at != current.observed_at:
                            raise PermissionError('place_origin_changed')
                        ids=current.source_ids or (current.message_id,)
                        account([db.get(Message, ident) for ident in ids])
                        result.append(EvidenceReadLink('place', item.evidence_ref, user_id, current.record_id,
                            ids, 'VERIFIED_SOURCE', snapshot=current.snapshot))
                        continue
                    if payload.get("kind") != "context":
                        if payload.get('report') is not None:
                            raise PermissionError('place_report_origin_missing')
                        result.append(link)
                        continue
                    state = resolve_current_situation(db, user_id, reference_time)
                    if state is None:
                        result.append(link)
                        continue
                    if state.temporal_status != "current" or state.place_event_id is None:
                        raise PermissionError("evidence_place_unavailable")
                    place = db.get(PlaceEvent, state.place_event_id)
                    source = db.get(Message, place.message_id)
                    from memory_use_policy_service import require_source_use, place_source_predicate
                    require_source_use(db, user_id, source, "RECOMMENDATION")
                    # Preserve the Provider's record time and unknown event time, not report time.
                    account([source])
                    projected = PlaceContext(place_name=place.place_name, kind="context", relevance=1,
                        created_at=place.created_at, occurred_at=place.occurred_at)
                    excluded = {"confidence", "relevance", "preference_provenance"}
                    try:
                        observed = PlaceContext.model_validate({**payload, "relevance": 1})
                    except (ValueError, TypeError):
                        raise PermissionError("evidence_place_changed") from None
                    if observed.model_dump(exclude=excluded) != projected.model_dump(exclude=excluded):
                        raise PermissionError("evidence_place_changed")
                    # Equal instants or labels alone cannot select one of two canonical records.
                    candidates = list(db.scalars(select(PlaceEvent).where(
                        place_source_predicate(user_id, reference_time, "RECOMMENDATION"),
                        PlaceEvent.kind == "context", PlaceEvent.place_name == place.place_name,
                        PlaceEvent.preference.is_(None),
                        PlaceEvent.created_at > place.created_at - timedelta(seconds=1),
                        PlaceEvent.created_at < place.created_at + timedelta(seconds=1),
                    ).order_by(PlaceEvent.created_at.desc(), PlaceEvent.id.desc()).limit(26)))
                    if len(candidates) > 25:
                        raise ResourceBudgetExceeded()
                    matches = [row.id for row in candidates if row.created_at == place.created_at
                        and row.occurred_at == place.occurred_at]
                    if matches != [place.id]:
                        raise PermissionError("evidence_place_ambiguous")
                    link = EvidenceReadLink("place", item.evidence_ref, user_id, place.id, (source.id,),
                        "VERIFIED_SOURCE", snapshot=(source.content, source.created_at, place.updated_at,
                            json.dumps(place.metadata_, sort_keys=True, ensure_ascii=True),
                            place.created_at, place.occurred_at))
                result.append(link)
            return tuple(result)
        finally:
            db.rollback()


def make_read_providers(*, session_factory, memory_provider=None) -> ContextProviders:
    """세션과 엄격한 retrieval callback을 주입합니다. safe retrieval의 빈 fallback은 사용하지 않습니다."""
    if not callable(session_factory):
        raise TypeError("명시적 session_factory가 필요합니다.")
    from .object_context import provider as object_provider
    from .goal_context import provider as goal_provider

    def nearby_schedules(db, user_id, limit, reference_time):
        """기존 활성 데이터 조회식을 재사용하고 오래된 일정이 후보 한도를 차지하지 않게 합니다."""
        from memory_use_policy_service import schedule_source_predicate
        statement = _visible_schedules(user_id).where(
            schedule_source_predicate(user_id, reference_time, "RECOMMENDATION"),
            Schedule.start_at <= reference_time + timedelta(hours=24),
            or_(Schedule.start_at >= reference_time, Schedule.end_at >= reference_time),
        ).order_by(Schedule.start_at, Schedule.id).limit(limit)
        return list(db.scalars(statement).all())

    def provider(service, fields, *, schedule=False, place=False, record_model=None):
        """목록 조회·활성 대화 검증은 기존 서비스를 사용하고 반환 전에 세션을 닫습니다."""
        def read(user_id, question, reference_time, *, _proof_only=False):
            """단일 source의 최대 25개 후보만 읽습니다. commit/flush/외부 호출은 없습니다."""
            with session_factory() as db:
                # PostgreSQL 서버에서도 이번 adapter의 transaction 쓰기를 차단합니다.
                db.execute(text("SET TRANSACTION READ ONLY"))
                if place:
                    from agent.place_experience_service import report_rows
                    return report_rows(db, user_id, reference_time, question)
                elif schedule:
                    from .schedule_source import provider_rows
                    return provider_rows(db,user_id,reference_time,question)
                elif record_model is not None:
                    from memory_use_policy_service import authorized_canonical_records
                    rows = service(db, user_id, 25, use_purpose="RECOMMENDATION", reference_time=reference_time)
                    rows = authorized_canonical_records(db, user_id, rows, record_model, reference_time, "RECOMMENDATION")
                else:
                    rows = service(db, user_id, 25, reference_time) if schedule else service(db, user_id, 25)
                    if schedule:
                        from memory_use_policy_service import authorized_schedules
                        rows = authorized_schedules(db, user_id, rows, reference_time, "RECOMMENDATION")
                identity_views, temporal_views, meaning_views = {}, {}, {}
                if record_model is RelationshipEvent:
                    from agent.relationship_event_service import relationship_identity_view
                    from .recommendation_context import RelationshipContext, related_relationship
                    identity_views = {row.id: relationship_identity_view(db, user_id, row, reference_time) for row in rows}
                    from .relationship_source import relationship_anchor_ids
                    anchors = relationship_anchor_ids(db, user_id, rows, identity_views, question, reference_time)
                    # An ambiguous label must not mix independent people's experience histories.
                    if len(anchors) != 1:
                        return []
                    rows = [row for row in rows if identity_views[row.id] is not None
                        and identity_views[row.id]["anchor_id"] in anchors]
                    from agent.relationship_temporal import project_history
                    temporal_views = project_history(db, rows)
                    from agent.relationship_meaning import project_meanings
                    meaning_views = project_meanings(rows)
                result, conversations = [], {}
                for row in rows:
                    if row.user_id != user_id:
                        raise PermissionError("provider ownership mismatch")
                    if row.created_at > reference_time:
                        continue
                    if row.conversation_id is not None:
                        if row.conversation_id not in conversations:
                            try:
                                conversations[row.conversation_id] = _get_active_conversation(db, row.conversation_id).user_id == user_id
                            except StorageNotFoundError:
                                conversations[row.conversation_id] = False
                        if not conversations[row.conversation_id]:
                            continue
                    # 원문/PK/metadata/GPS를 복사하지 않으며 실제 record의 필드만 투영합니다.
                    data = {"created_at": row.created_at, **{target: getattr(row, original) for target, original in fields.items()}}
                    if record_model is BodyStateEvent:
                        # Origin stays server-only; equal values cannot select a different row.
                        try:
                            data["_body_origin"] = read_body_source(db, user_id, row.id, reference_time)
                        except PermissionError:
                            continue
                    elif record_model is EmotionEvent:
                        try:
                            data["_emotion_origin"] = read_emotion_source(db, user_id, row.id, reference_time)
                        except PermissionError:
                            continue
                    elif record_model is CognitiveStateEvent:
                        try:
                            data["_cognitive_origin"] = read_cognitive_source(db, user_id, row.id, reference_time)
                        except PermissionError:
                            continue
                    elif record_model is RelationshipEvent:
                        view = identity_views[row.id]
                        if view is None:
                            continue
                        data.update(observed_at=None, reported_at=db.get(Message, row.message_id).created_at,
                            recorded_at=row.created_at)
                        data.update(temporal_views[row.id])
                        data.update(personal_meanings=meaning_views[row.id], relationship_type=row.relationship_type,
                            meaning_relation_type=row.meaning_relation_type, _relationship_owner=user_id)
                        source_message = db.get(Message, row.message_id)
                        data["_relationship_source_key"] = (str(row.id), str(row.message_id), str(row.updated_at),
                            tuple(str(ident) for ident in view["event_ids"]), row.metadata_,
                            sha256(source_message.content.encode()).hexdigest(), source_message.created_at)
                        if view["basis"] is not None:
                            data.update(identity_anchor_label=view["anchor_label"], identity_link_basis=view["basis"])
                    result.append(data)
                if record_model is RelationshipEvent:
                    # Order reports for presentation, not inferred event/observation times.
                    result.sort(key=lambda data: data["reported_at"], reverse=True)
                    from .relationship_source import read_relationship_source
                    for data in result:
                        try:
                            data['_relationship_origin'] = read_relationship_source(db,user_id,
                                UUID(data['_relationship_source_key'][0]),reference_time,question)
                        except (PermissionError,ResourceBudgetExceeded):
                            data['_relationship_origin'] = None
                    if not _proof_only:
                        fingerprint = json.dumps(result, sort_keys=True, default=str, ensure_ascii=True)
                        def unchanged():
                            from datetime import datetime, timezone
                            current = read(user_id, question, max(reference_time, datetime.now(timezone.utc)), _proof_only=True)
                            if json.dumps(current, sort_keys=True, default=str, ensure_ascii=True) != fingerprint:
                                raise PermissionError("relationship_source_changed")
                        for data in result:
                            data["_relationship_guard"] = unchanged
                return result
        return read

    states = {name: provider(service, {**{axis: axis.lower() if name == "emotion" else axis for axis in AXES[name]}, "confidence": "confidence"},
        record_model={"emotion": EmotionEvent, "body": BodyStateEvent, "cognitive": CognitiveStateEvent}[name]) for name, service in (
        ("emotion", list_emotion_events), ("body", list_body_state_events), ("cognitive", list_cognitive_state_events))}
    return ContextProviders(memory=memory_provider, **states,
        goal=goal_provider(session_factory),
        object=object_provider(session_factory),
        schedule=provider(nearby_schedules, {"title": "title", "start_at": "start_at", "end_at": "end_at"}, schedule=True),
        relationship=provider(list_relationship_events, {"person_label": "person_label", "identity_kind": "identity_kind", "relationship_statement": "relationship_statement", "record_kind": "record_kind", "temporal_scope": "temporal_scope", "confidence": "confidence"}, record_model=RelationshipEvent),
        place=provider(list_place_events, {"place_name": "place_name", "kind": "kind", "preference": "preference", "occurred_at": "occurred_at"}, place=True))
