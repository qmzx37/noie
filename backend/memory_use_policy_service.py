"""Explicit, owner-bound Memory use restrictions. Never calls a model or executes a tool."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
import re
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from account_write_guard import bound_lifecycle_lock_wait
from auth_context import AuthPrincipal
from memory_ownership import owned_memory_evidence
from models.conversation import Conversation
from models.memory import Memory, MemoryEvidence
from models.memory_use_policy import MemoryUseDependency, MemoryUsePolicyEvent
from models.message import Message
from models.user import User
from private_model_access import PrivateModelAccessDenied, private_model_access_scope
from resource_budget import MAX_EVIDENCE_READ_ITEMS, MAX_READ_CONTENT_CHARS

PURPOSES = {"RECOMMENDATION": 1, "GENERAL_PERSONALIZATION": 2, "SELF_ANALYSIS": 2,
            "PERSONALIZATION_MAINTENANCE": 2, "MIXED": 3}
POLICIES = {"RECOMMENDATION_RESTRICTED": 1, "PERSONALIZATION_RESTRICTED": 3}
MAX_REVISION = 2**63 - 1
STATE_SCHEMA = "memory-use-state-v1"
PROVENANCE_SCHEMA = "memory-use-provenance-v1"
BINDING_SCHEMA = "memory-use-binding-v1"
SIDECAR_KEY = "memory_use_authority_v1"


class MemoryUseDenied(PrivateModelAccessDenied):
    pass


class PolicyConflict(ValueError):
    pass


class PolicyNotFound(LookupError):
    pass


def enabled():
    return os.getenv("NOIE_MEMORY_USE_RESTRICTION_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                             allow_nan=False, default=str).encode()).hexdigest()


def content_hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def purpose_bits(purpose=None):
    if purpose is None:
        state = _usage.get()
        return state.bits if state is not None else 3
    if isinstance(purpose, int) and not isinstance(purpose, bool) and purpose in (1, 2, 3):
        return purpose
    if purpose not in PURPOSES:
        raise MemoryUseDenied("memory_use_purpose_unknown")
    return PURPOSES[purpose]


def chat_purpose(text):
    from agent.recommendation_context import recommendation_needed
    from memory_constraint import schedule_booking_question, budget_purchase_question
    return "RECOMMENDATION" if (recommendation_needed(text) or schedule_booking_question(text) is not None
        or budget_purchase_question(text) is not None) else "GENERAL_PERSONALIZATION"


def use_predicate(purpose=None):
    from agent.daily_revision_service import unchanged_memory
    bits = purpose_bits(purpose)
    return and_(unchanged_memory(),or_(Memory.effective_use_deny_mask.op("&")(bits) == 0,
               Memory.use_policy_rules["approved_views"][str(bits)]["valid"].as_boolean() == True))


def _mask(row):
    value = row.effective_use_deny_mask
    if value not in (0, 1, 3) or row.explicit_use_deny_mask not in (0, 1, 3) or not 1 <= row.use_policy_revision <= MAX_REVISION:
        raise MemoryUseDenied("memory_use_policy_invalid")
    return value


def _safe_span(text, start, end):
    if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
            or (start and text[:start].rstrip() and text[:start].rstrip()[-1] not in ".!?;")
            or (end < len(text) and text[end-1] not in ".!?;\n")):
        raise PolicyConflict("scope_requires_complete_clause")
    # Do not sever an attribution, quote, condition or parenthesis to manufacture an independent claim.
    fragment = text[start:end]
    if any(fragment.count(left) != fragment.count(right) for left, right in (("(", ")"), ("[", "]"), ("“", "”"), ("‘", "’"))):
        raise PolicyConflict("scope_unresolved")
    if fragment.count('"') % 2 or (start and (text[:start].count('"') % 2
            or text[:start].count('“')!=text[:start].count('”') or text[:start].count('‘')!=text[:start].count('’'))):
        raise PolicyConflict("scope_unresolved")
    return fragment


def _sources(db, row):
    rows = db.execute(select(MemoryEvidence, Message).join(Message, Message.id == MemoryEvidence.message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(MemoryEvidence.memory_id == row.id, Conversation.user_id == row.user_id,
               Conversation.deleted_at.is_(None)).order_by(Message.id).limit(MAX_EVIDENCE_READ_ITEMS + 1)).all()
    if (len(rows) > MAX_EVIDENCE_READ_ITEMS or sum(len(m.content) for _, m in rows) > MAX_READ_CONTENT_CHARS
            or any((m.role == "user" and m.user_id != row.user_id) or m.user_id not in (None,row.user_id) for _,m in rows)):
        raise MemoryUseDenied("memory_use_source_unavailable")
    return rows


def _exact_scope(source, memory):
    positions = [m.start() for m in re.finditer(re.escape(memory.content), source.content)]
    if len(positions) != 1:
        return None
    start, end = positions[0], positions[0] + len(memory.content)
    try:
        _safe_span(source.content, start, end)
    except PolicyConflict:
        return None
    return start, end


def bind_provenance(db, row):
    for evidence, source in _sources(db, row):
        if source.role != "user":
            continue
        span = _exact_scope(source, row)
        if span is None:
            continue
        start, end = span
        evidence.use_provenance = dict(schema=PROVENANCE_SCHEMA, source_sha256=content_hash(source.content),
            memory_content_sha256=content_hash(row.content), claims=[dict(source_claim_key=digest((str(source.id), start, end)),
                source_start=start, source_end=end, span_sha256=content_hash(source.content[start:end]),
                memory_start=0, memory_end=len(row.content), binding_basis="EXACT_SOURCE_SPAN")])


def _anchor(source, start, end):
    _safe_span(source.content, start, end)
    return dict(message_id=str(source.id), source_sha256=content_hash(source.content), start=start, end=end,
                span_sha256=content_hash(source.content[start:end]))


def _validate_anchor(source, anchor):
    start, end = anchor["start"], anchor["end"]
    return all(anchor.get(k) == v for k,v in _anchor(source,start,end).items())


def _anchors_for_source(row,source,bits=3,scope_key=None):
    values=[]
    span=_exact_scope(source,row)
    for rule in row.use_policy_rules.get("explicit_rules",[]):
        if scope_key is not None and rule["scope_key"]!=scope_key:continue
        if not rule["deny_mask"] & bits:continue
        direct=[a for a in rule.get("anchors",[]) if a["message_id"]==str(source.id)]
        if direct:
            values.extend(direct);continue
        if span is not None:
            if rule["scope_type"]=="WHOLE_MEMORY":
                values.append(_anchor(source,*span))
            else:
                for anchor in rule["anchors"]:
                    if anchor.get("memory_start") is not None:
                        try:values.append(_anchor(source,span[0]+anchor["memory_start"],span[0]+anchor["memory_end"]))
                        except PolicyConflict:pass
    return values


def approved_view(row, purpose=None):
    bits = purpose_bits(purpose)
    if not (_mask(row) & bits):
        return row.content
    state = row.use_policy_rules
    if not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA:
        raise MemoryUseDenied("memory_use_restricted")
    view = state.get("approved_views", {}).get(str(bits), {})
    if not view.get("valid") or view.get("content_sha256") != content_hash(row.content):
        raise MemoryUseDenied("memory_use_restricted")
    try:
        spans = view["spans"]
        if len(spans) > MAX_EVIDENCE_READ_ITEMS:
            raise ValueError()
        content = " ".join(_safe_span(row.content, a, b).strip() for a, b in spans)
        if not content or content_hash(content) != view["view_sha256"]:
            raise ValueError()
    except (ValueError, KeyError, TypeError, PolicyConflict):
        raise MemoryUseDenied("memory_use_view_invalid") from None
    return content


def _snapshot(row, view, bits):
    return dict(memory_id=str(row.id), revision=row.use_policy_revision, purpose=bits,
                content_sha256=content_hash(row.content), view_sha256=content_hash(view),
                content_version=digest(dict(id=str(row.id),kind=row.kind,status=row.status,
                    content_sha256=content_hash(row.content),supersedes=str(row.supersedes_memory_id))),
                provenance_sha256=digest(row.use_policy_rules))


@dataclass
class Usage:
    user_id: UUID
    bits: int
    grants: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    legacy_history_sha: str | None = None
    worker_write_guard: bool = False
    daily: dict | None = None
    daily_snapshots: dict = field(default_factory=dict)


_usage = ContextVar("memory_use_scope", default=None)


@contextmanager
def independent_read_scope(user_id, purpose):
    """별도로 생성한 읽기 투영만 격리합니다. 모델/쓰기/공유 응답 재사용 권한은 없습니다."""
    parent = _usage.get()
    if parent is not None and parent.user_id != user_id:
        raise MemoryUseDenied('memory_use_owner_changed')
    state = Usage(user_id, purpose_bits(purpose))
    token = _usage.set(state)
    def no_generation():
        raise PrivateModelAccessDenied
    try:
        with private_model_access_scope(no_generation):
            yield
    finally:
        _usage.reset(token)


@contextmanager
def usage_scope(user_id, purpose, session_factory=None):
    parent = _usage.get()
    if parent is not None and parent.user_id != user_id:
        raise MemoryUseDenied("memory_use_owner_changed")
    bits = purpose_bits(purpose)
    state = Usage(user_id, bits, parent.grants if parent else {}, parent.sources if parent else {},
                  parent.legacy_history_sha if parent else None, parent.worker_write_guard if parent else False)
    state.daily=deepcopy(parent.daily) if parent is not None else None
    state.daily_snapshots=parent.daily_snapshots if parent is not None else {}
    if state.daily is None:
        if session_factory is None:
            from database import SessionLocal
            session_factory=SessionLocal
        if session_factory is not None:
            from agent.daily_derived_binding import empty,epoch
            with session_factory() as db:
                with db.no_autoflush:state.daily=empty(user_id,epoch(db,user_id))
    token = _usage.set(state)
    try:
        with private_model_access_scope(lambda: verify_usage(session_factory=session_factory)):
            yield state
    finally:
        _usage.reset(token)


def register(row, view, purpose=None):
    bits = purpose_bits(purpose)
    grant = _snapshot(row, view, bits)
    state = _usage.get()
    if state is not None:
        if row.user_id != state.user_id or len(state.grants) >= MAX_EVIDENCE_READ_ITEMS:
            raise MemoryUseDenied("memory_use_scope_unavailable")
        key = (row.id, bits)
        if key in state.grants and state.grants[key] != grant:
            raise MemoryUseDenied("memory_use_changed")
        state.grants[key] = grant
    return grant


def validate_grants(db, user_id, grants):
    from agent.daily_revision_service import unchanged_memory
    if len(grants) > MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    ids = {UUID(item["memory_id"]) for item in grants}
    if not ids:
        return
    rows = {row.id: row for row in db.scalars(select(Memory).join(User).where(Memory.id.in_(ids),
        Memory.user_id == user_id, User.deleted_at.is_(None), Memory.deleted_at.is_(None),
        Memory.status == "active", owned_memory_evidence(),unchanged_memory()).execution_options(populate_existing=True))}
    from memory_dependency_current import valid_ids
    if valid_ids(db,user_id,rows.values())!=ids:raise MemoryUseDenied('memory_dependency_changed')
    all_anchors={row.id:[a for r in row.use_policy_rules.get("explicit_rules",[]) for a in r.get("anchors",[])] for row in rows.values()}
    source_ids={UUID(a["message_id"]) for anchors in all_anchors.values() for a in anchors}
    source_rows={}
    if source_ids:
        fetched=db.execute(select(MemoryEvidence.memory_id,Message).join(Message,Message.id==MemoryEvidence.message_id)
            .join(Conversation,Conversation.id==Message.conversation_id).where(MemoryEvidence.memory_id.in_(ids),
                Message.id.in_(source_ids),Conversation.user_id==user_id,Conversation.deleted_at.is_(None))
            .limit(MAX_EVIDENCE_READ_ITEMS+1)).all()
        if len(fetched)>MAX_EVIDENCE_READ_ITEMS:raise MemoryUseDenied("memory_use_budget")
        source_rows={(mid,str(source.id)):source for mid,source in fetched}
    for grant in grants:
        row = rows.get(UUID(grant["memory_id"]))
        if row is None or _snapshot(row, approved_view(row, grant["purpose"]), grant["purpose"]) != grant:
            raise MemoryUseDenied("memory_use_changed")
        anchors=all_anchors[row.id]
        if anchors:
            if any((row.id,a["message_id"]) not in source_rows or not _validate_anchor(source_rows[row.id,a["message_id"]],a) for a in anchors):
                raise MemoryUseDenied("memory_use_source_changed")


def verify_usage(db=None, *, session_factory=None):
    state = _usage.get()
    if state is None or not (state.grants or state.sources or state.legacy_history_sha or state.daily is not None):
        return
    if db is not None:
        if state.daily is not None:
            from agent.daily_derived_binding import validate
            validate(db,state.user_id,state.daily)
        validate_grants(db, state.user_id, tuple(state.grants.values()))
        validate_source_grants(db,state.user_id,tuple(state.sources.values()))
        if state.legacy_history_sha is not None and state.legacy_history_sha != _policy_fingerprint(db,state.user_id):
            raise MemoryUseDenied("memory_use_history_changed")
        return
    if session_factory is None:
        from database import SessionLocal
        session_factory = SessionLocal
    if session_factory is None:
        raise MemoryUseDenied("memory_use_unavailable")
    with session_factory() as fresh:
        verify_usage(fresh)


def require_worker_write(db,user_id):
    state=_usage.get()
    if state is not None and state.worker_write_guard:
        if state.user_id!=user_id:raise MemoryUseDenied("memory_use_owner_changed")
        verify_usage(db)


@contextmanager
def worker_write_scope():
    state=_usage.get()
    if state is None:raise MemoryUseDenied("memory_use_worker_scope_missing")
    previous=state.worker_write_guard
    state.worker_write_guard=True
    try:yield
    finally:state.worker_write_guard=previous


def authority_sidecar(context, response_hash=None,*,selected=None):
    state = _usage.get()
    if state is None or not (state.grants or state.sources or state.legacy_history_sha or state.daily is not None):
        if selected is None:return None
        grants=[deepcopy(getattr(item,"use_grant",None)) for item in selected]
        if any(grant is None for grant in grants):return None
        return dict(schema=BINDING_SCHEMA,user_id=str(context.user_id),request_id=str(context.request_id),
                    response_sha256=response_hash,grants=grants,sources=[],legacy_history_sha=None)
    if state.user_id != context.user_id:
        raise MemoryUseDenied("memory_use_owner_changed")
    return dict(schema=BINDING_SCHEMA, user_id=str(state.user_id), request_id=str(context.request_id),
                response_sha256=response_hash, grants=deepcopy(list(state.grants.values())),
                sources=deepcopy(list(state.sources.values())),legacy_history_sha=state.legacy_history_sha,
                **({'daily':deepcopy(state.daily)} if state.daily is not None else {}))


def validate_sidecar(db, user_id, sidecar, *, request_id=None, response_hash=None,_daily_epoch=None):
    if (not isinstance(sidecar, dict) or sidecar.get("schema") != BINDING_SCHEMA
            or sidecar.get("user_id") != str(user_id)
            or (request_id is not None and sidecar.get("request_id") != str(request_id))
            or (response_hash is not None and sidecar.get("response_sha256") != response_hash)
            or not isinstance(sidecar.get("grants"), list)):
        raise MemoryUseDenied("memory_use_binding_invalid")
    if 'daily' in sidecar:
        from agent.daily_derived_binding import validate
        validate(db,user_id,sidecar['daily'],known_epoch=_daily_epoch)
    validate_grants(db, user_id, sidecar["grants"])
    validate_source_grants(db,user_id,sidecar.get("sources",[]))
    if sidecar.get("legacy_history_sha") is not None and sidecar["legacy_history_sha"] != _policy_fingerprint(db,user_id):
        raise MemoryUseDenied("memory_use_history_changed")


def _policy_fingerprint(db,user_id):
    from agent.daily_revision_service import epoch_count
    rows=db.execute(select(Memory.id,Memory.use_policy_revision).where(Memory.user_id==user_id,
        Memory.effective_use_deny_mask!=0).order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS+1)).all()
    if len(rows)>MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    revisions=db.scalar(select(epoch_count(user_id)))
    legacy=[tuple(r) for r in rows]
    return digest(dict(memories=legacy,daily_revision_count=revisions)) if revisions else digest(legacy)


def reject_unbound_reuse(db,user_id,material):
    if material and (enabled() or _policy_fingerprint(db,user_id)!=digest([])):
        raise MemoryUseDenied("memory_use_legacy_material_unbound")


def _inherited_source_anchors(db,owner,row,source,bits):
    """파생 기억의 제한을 무관한 원문 절로 역전파하지 않습니다. 모호한 관계는 계속 보류합니다."""
    if row.use_policy_rules.get('explicit_rules') or not row.use_policy_rules.get('effective_claims'):return None
    from memory_dependency_current import checked_rows
    rows,edges=checked_rows(db,owner,{row.id})
    owned=set(db.scalars(select(Memory.id).where(Memory.id.in_(rows),Memory.user_id==owner,owned_memory_evidence())))
    if owned!=set(rows):return None
    pairs=db.execute(select(MemoryEvidence.memory_id,MemoryEvidence.message_id).where(
        MemoryEvidence.memory_id.in_(rows)).limit(MAX_EVIDENCE_READ_ITEMS+1)).all()
    if len(pairs)>MAX_EVIDENCE_READ_ITEMS:raise MemoryUseDenied('memory_use_budget')
    sources={mid:{sid for rid,sid in pairs if rid==mid} for mid in rows}
    def resolve(mid,seen):
        if mid in seen:return None
        current=rows.get(mid)
        if current is None:return None
        if not current.effective_use_deny_mask & bits:return []
        if current.use_policy_rules.get('explicit_rules'):
            if source.id not in sources[mid]:return []
            return _anchors_for_source(current,source,bits) or None
        incoming=[e for e in edges if e.child_memory_id==mid]
        claims=current.use_policy_rules.get('effective_claims',[])
        if not incoming or {str(e.parent_memory_id) for e in incoming}!={c.get('parent') for c in claims}:return None
        if current.use_policy_rules.get('schema')!=STATE_SCHEMA:return None
        anchors=[]
        inherited=0
        for edge in incoming:
            parent=rows.get(edge.parent_memory_id)
            if (parent is None or content_hash(parent.content)!=edge.parent_content_sha256
                    or content_hash(current.content)!=edge.child_content_sha256 or edge.provenance_sha256!=digest((str(parent.id),
                        str(current.id),edge.parent_scope_key,edge.child_scope_key))):return None
            contribution=_mask(parent)
            if edge.parent_scope_key!='memory':
                contribution=0
                for rule in parent.use_policy_rules.get('explicit_rules',[]):
                    if rule['scope_key']==edge.parent_scope_key:contribution|=rule['deny_mask']
                for claim in parent.use_policy_rules.get('effective_claims',[]):contribution|=claim.get('deny_mask',parent.effective_use_deny_mask)
            if not any(c.get('parent')==str(parent.id) and c.get('relation')==edge.relation_kind
                    and c.get('deny_mask')==contribution for c in claims):return None
            inherited|=contribution
            if not contribution & bits:continue
            if edge.parent_scope_key!='memory' and parent.use_policy_rules.get('explicit_rules'):
                part=(_anchors_for_source(parent,source,bits,edge.parent_scope_key) or None) if source.id in sources[parent.id] else []
            else:part=resolve(parent.id,seen|{mid})
            if part is None:return None
            anchors.extend(part)
        if inherited!=_mask(current):return None
        return anchors
    return resolve(row.id,set())


def source_view(db,user_id,source,purpose=None,*,track=True,_rows=None,_daily_checked=False):
    if purpose!='PERSONALIZATION_MAINTENANCE' and not _daily_checked:
        from agent.daily_revision_service import unchanged_source
        if not db.scalar(select(unchanged_source(user_id,source.id))):
            raise MemoryUseDenied('daily_source_superseded')
    bits=purpose_bits(purpose)
    rows=_rows if _rows is not None else list(db.scalars(select(Memory).join(MemoryEvidence).where(MemoryEvidence.message_id==source.id,
        Memory.user_id==user_id,Memory.effective_use_deny_mask.op("&")(bits)!=0)
        .distinct().limit(MAX_EVIDENCE_READ_ITEMS+1)))
    if len(rows)>MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    blocked=[]
    for row in rows:
        relevant=_anchors_for_source(row,source,bits)
        if not relevant:relevant=_inherited_source_anchors(db,user_id,row,source,bits)
        if relevant is None:
            blocked.append((0,len(source.content)));continue
        for anchor in relevant:
            if not _validate_anchor(source,anchor):
                raise MemoryUseDenied("memory_use_source_changed")
            blocked.append((anchor["start"],anchor["end"]))
    spans=[]
    for match in re.finditer(r"[^.!?;\n]+[.!?;\n]?",source.content):
        a,b=match.span()
        if not any(a<end and start<b for start,end in blocked):
            try:_safe_span(source.content,a,b)
            except PolicyConflict:continue
            spans.append((a,b))
    value=source.content if not blocked else " ".join(source.content[a:b].strip() for a,b in spans)
    grant=dict(message_id=str(source.id),content_sha256=content_hash(source.content),view_sha256=content_hash(value),
               purpose=bits,policy_sha256=digest(sorted((str(r.id),r.use_policy_revision) for r in rows)))
    state=_usage.get()
    if track and state is not None:
        if state.user_id!=user_id or len(state.sources)>=MAX_EVIDENCE_READ_ITEMS:
            raise MemoryUseDenied("memory_use_owner_or_budget")
        key=(source.id,bits)
        if key in state.sources and state.sources[key]!=grant:
            raise MemoryUseDenied("memory_use_source_changed")
        state.sources[key]=grant
    return value,grant


def source_views(db,user_id,sources,purpose=None,*,track=True):
    bits=purpose_bits(purpose)
    sources={source.id:source for source in sources}
    if len(sources)>MAX_EVIDENCE_READ_ITEMS:raise MemoryUseDenied("memory_use_budget")
    if not sources:return {}
    if purpose!='PERSONALIZATION_MAINTENANCE':
        from agent.daily_revision_service import unchanged_source
        changed=db.scalar(select(Message.id).where(Message.id.in_(sources),
            ~unchanged_source(user_id,Message.id)).limit(1))
        if changed is not None:raise MemoryUseDenied('daily_source_superseded')
    rows=db.execute(select(MemoryEvidence.message_id,Memory).join(Memory,Memory.id==MemoryEvidence.memory_id)
        .where(MemoryEvidence.message_id.in_(sources),Memory.user_id==user_id,
               Memory.effective_use_deny_mask.op("&")(bits)!=0).limit(MAX_EVIDENCE_READ_ITEMS+1)).all()
    if len(rows)>MAX_EVIDENCE_READ_ITEMS:raise MemoryUseDenied("memory_use_budget")
    grouped={mid:[] for mid in sources}
    for mid,row in rows:grouped[mid].append(row)
    return {mid:source_view(db,user_id,source,purpose,track=track,_rows=grouped[mid],_daily_checked=True) for mid,source in sources.items()}


def validate_source_grants(db,user_id,grants):
    if len(grants)>MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    ids={UUID(grant["message_id"]) for grant in grants}
    if not ids:return
    sources={m.id:m for m in db.scalars(select(Message).join(Conversation).join(User).where(Message.id.in_(ids),
            Conversation.user_id==user_id,Conversation.deleted_at.is_(None),User.deleted_at.is_(None))
            .execution_options(populate_existing=True))}
    if set(sources)!=ids:raise MemoryUseDenied("memory_use_source_changed")
    for bits in {grant["purpose"] for grant in grants}:
        current=source_views(db,user_id,sources.values(),bits,track=False)
        if any(current[UUID(grant["message_id"])][1]!=grant for grant in grants if grant["purpose"]==bits):
            raise MemoryUseDenied("memory_use_source_changed")


def require_source_use(db,user_id,source,purpose):
    value,_=source_view(db,user_id,source,purpose)
    if value!=source.content:
        raise MemoryUseDenied("memory_use_source_restricted")


def place_source_predicate(user_id, reference_time, purpose="RECOMMENDATION"):
    """Only directly source-bound Place rows can become model input; apply before LIMIT."""
    from models.place_event import PlaceEvent
    from models.agent_action import AgentAction
    if reference_time is None or reference_time.utcoffset() is None:
        raise MemoryUseDenied("place_source_time_unknown")
    bits = purpose_bits(purpose)
    restricted = select(MemoryEvidence.id).join(Memory, Memory.id == MemoryEvidence.memory_id).where(
        MemoryEvidence.message_id == Message.id, Memory.user_id == user_id,
        Memory.effective_use_deny_mask.op("&")(bits) != 0).correlate(Message).exists()
    source = select(Message.id).join(Conversation, Conversation.id == Message.conversation_id).join(
        User, User.id == Conversation.user_id).join(AgentAction, AgentAction.id == PlaceEvent.agent_action_id).where(
        PlaceEvent.user_id == user_id, PlaceEvent.created_at <= reference_time,
        Message.id == PlaceEvent.message_id, Message.role == "user", Message.user_id == user_id,
        Message.created_at <= reference_time, Conversation.user_id == user_id,
        Conversation.deleted_at.is_(None), User.deleted_at.is_(None),
        or_(PlaceEvent.conversation_id.is_(None), PlaceEvent.conversation_id == Conversation.id),
        AgentAction.user_id == user_id, AgentAction.message_id == Message.id,
        or_(AgentAction.conversation_id.is_(None), AgentAction.conversation_id == Conversation.id),
        AgentAction.action_type == "place", AgentAction.intent == "record_place_event",
        AgentAction.tool_name == "record_place_event", AgentAction.mode == "record",
        AgentAction.status == "completed", AgentAction.requires_confirmation.is_(False),
        AgentAction.confirmation_status == "not_required", ~restricted).correlate(PlaceEvent).exists()
    return source


def authorized_place_events(db, user_id, rows, reference_time, purpose="RECOMMENDATION"):
    """Recheck canonical linkage and register the existing source grants, never raw-source fallback."""
    from models.place_event import PlaceEvent
    rows = tuple(rows)
    if len(rows) > MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    ids = [row.id for row in rows if isinstance(getattr(row, "id", None), UUID)]
    if not ids:
        return []
    pairs = db.execute(select(PlaceEvent, Message).join(Message, Message.id == PlaceEvent.message_id).where(
        PlaceEvent.id.in_(ids), place_source_predicate(user_id, reference_time, purpose))
        .execution_options(populate_existing=True)).all()
    views = source_views(db, user_id, [source for _, source in pairs], purpose)
    allowed = {row.id: row for row, source in pairs if views[source.id][0] == source.content}
    return [allowed[row.id] for row in rows if getattr(row, "id", None) in allowed]


def schedule_source_predicate(user_id, reference_time, purpose="RECOMMENDATION", *, include_revisions=False):
    """Use only owner-bound, confirmed Schedule sources; filter before ordering/LIMIT."""
    from models.schedule import Schedule
    from models.agent_action import AgentAction
    if reference_time is None or reference_time.utcoffset() is None:
        raise MemoryUseDenied("schedule_source_time_unknown")
    bits = purpose_bits(purpose)
    restricted = select(MemoryEvidence.id).join(Memory, Memory.id == MemoryEvidence.memory_id).where(
        MemoryEvidence.message_id == Message.id, Memory.user_id == user_id,
        Memory.effective_use_deny_mask.op("&")(bits) != 0).correlate(Message).exists()
    source = select(Message.id).join(Conversation, Conversation.id == Message.conversation_id).join(
        User, User.id == Conversation.user_id).join(AgentAction, AgentAction.id == Schedule.agent_action_id).where(
        Schedule.user_id == user_id, Schedule.created_at <= reference_time,
        Schedule.status == "active", Schedule.revision >= 1 if include_revisions else Schedule.revision == 1,
        Message.id == Schedule.message_id, Message.role == "user", Message.user_id == user_id,
        Message.created_at <= reference_time, Conversation.user_id == user_id,
        Conversation.deleted_at.is_(None), User.deleted_at.is_(None),
        or_(Schedule.conversation_id.is_(None), Schedule.conversation_id == Conversation.id),
        AgentAction.user_id == user_id, AgentAction.message_id == Message.id,
        or_(AgentAction.conversation_id.is_(None), AgentAction.conversation_id == Conversation.id),
        AgentAction.action_type == "schedule", AgentAction.intent == "create_schedule",
        AgentAction.tool_name == "create_schedule", AgentAction.mode == "execute",
        AgentAction.status == "completed", AgentAction.requires_confirmation.is_(True),
        AgentAction.confirmation_status == "confirmed", ~restricted).correlate(Schedule).exists()
    return source


def authorized_schedules(db, user_id, rows, reference_time, purpose="RECOMMENDATION", *, include_revisions=False, _verified=None):
    """Reuse source-view grants so dispatch, prepared reuse and adoption see revocation."""
    from models.schedule import Schedule
    rows = tuple(rows)
    if len(rows) > MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    ids = [row.id for row in rows if isinstance(getattr(row, "id", None), UUID)]
    if not ids:
        return []
    pairs = db.execute(select(Schedule, Message).join(Message, Message.id == Schedule.message_id).where(
        Schedule.id.in_(ids), schedule_source_predicate(user_id, reference_time, purpose,include_revisions=include_revisions))
        .execution_options(populate_existing=True)).all()
    views = source_views(db, user_id, [source for _, source in pairs], purpose)
    allowed = {row.id: row for row, source in pairs if views[source.id][0] == source.content}
    if include_revisions:
        from datetime import timedelta
        from agent.schedule_evidence_source import _single,ScheduleEvidenceError,ScheduleEvidenceForbidden
        from agent.schedule_evidence_schemas import EvidenceWindow
        window=EvidenceWindow(from_at=reference_time,to_at=reference_time+timedelta(hours=24),timezone_name='UTC')
        for identity,row in list(allowed.items()):
            if row.revision==1:continue
            try:
                evidence=_single(db,user_id,row,window,reference_time,require_binding=True)
                if _verified is not None:_verified[identity]=evidence
            except (ScheduleEvidenceError,ScheduleEvidenceForbidden,MemoryUseDenied,ValueError):allowed.pop(identity)
    return [allowed[row.id] for row in rows if getattr(row, "id", None) in allowed]


def canonical_source_predicate(model, user_id, reference_time, purpose="RECOMMENDATION"):
    """Shared source proof for the six existing Record providers, before ORDER/LIMIT."""
    from models.agent_action import AgentAction
    from models.relationship_event import RelationshipEvent
    from models.daily_life_event import DailyLifeEvent
    from models.dream_goal import DreamGoal
    from models.emotion_event import EmotionEvent
    from models.body_state_event import BodyStateEvent
    from models.cognitive_state_event import CognitiveStateEvent
    specs = {
        RelationshipEvent: ("relationship", "record_relationship_event"),
        DailyLifeEvent: ("daily_life", "record_daily_trace"),
        DreamGoal: ("dream_goal", "record_dream_goal"),
        EmotionEvent: ("emotion", "record_emotion"),
        BodyStateEvent: ("body_state", "record_body_state"),
        CognitiveStateEvent: ("cognitive_state", "record_cognitive_state"),
    }
    if model not in specs:
        raise MemoryUseDenied("canonical_source_type_unknown")
    daily_current=True
    if model is DailyLifeEvent:
        from agent.daily_revision_service import unchanged_daily
        daily_current=unchanged_daily()
    if reference_time is None or reference_time.utcoffset() is None:
        raise MemoryUseDenied("canonical_source_time_unknown")
    action_type, intent = specs[model]
    bits = purpose_bits(purpose)
    restricted = select(MemoryEvidence.id).join(Memory, Memory.id == MemoryEvidence.memory_id).where(
        MemoryEvidence.message_id == Message.id, Memory.user_id == user_id,
        Memory.effective_use_deny_mask.op("&")(bits) != 0).correlate(Message).exists()
    return select(Message.id).join(Conversation, Conversation.id == Message.conversation_id).join(
        User, User.id == Conversation.user_id).join(AgentAction, AgentAction.id == model.agent_action_id).where(
        model.user_id == user_id, model.created_at <= reference_time,
        Message.id == model.message_id, Message.role == "user", Message.user_id == user_id,
        Message.created_at <= reference_time, Conversation.user_id == user_id,
        Conversation.deleted_at.is_(None), User.deleted_at.is_(None),
        or_(model.conversation_id.is_(None), model.conversation_id == Conversation.id),
        AgentAction.user_id == user_id, AgentAction.message_id == Message.id,
        or_(AgentAction.conversation_id.is_(None), AgentAction.conversation_id == Conversation.id),
        AgentAction.action_type == action_type, AgentAction.intent == intent,
        AgentAction.tool_name == intent, AgentAction.mode == "record",
        AgentAction.status == "completed", AgentAction.requires_confirmation.is_(False),
        AgentAction.confirmation_status == "not_required", ~restricted,daily_current).correlate(model).exists()


def authorized_canonical_records(db, user_id, rows, model, reference_time, purpose="RECOMMENDATION"):
    """Batch canonical source checks and reuse existing source grants; no raw fallback."""
    predicate = canonical_source_predicate(model, user_id, reference_time, purpose)
    rows = tuple(rows)
    if len(rows) > MAX_EVIDENCE_READ_ITEMS:
        raise MemoryUseDenied("memory_use_budget")
    ids = [row.id for row in rows if isinstance(getattr(row, "id", None), UUID)]
    if not ids:
        return []
    pairs = db.execute(select(model, Message).join(Message, Message.id == model.message_id).where(
        model.id.in_(ids), predicate).execution_options(populate_existing=True)).all()
    views = source_views(db, user_id, [source for _, source in pairs], purpose)
    allowed = {row.id: row for row, source in pairs if views[source.id][0] == source.content}
    return [allowed[row.id] for row in rows if getattr(row, "id", None) in allowed]


def filter_history(db,user_id,history,purpose=None):
    fingerprint=_policy_fingerprint(db,user_id)
    restricted=fingerprint!=digest([])
    result=[]
    for item in history:
        try:
            mid=UUID(str(item.get("id")))
        except (ValueError,TypeError):
            if not restricted:
                result.append(item)
                state=_usage.get()
                if state is not None:state.legacy_history_sha=fingerprint
            continue
        source=db.scalar(select(Message).join(Conversation).where(Message.id==mid,
            Conversation.user_id==user_id,Conversation.deleted_at.is_(None)))
        if source is None or source.content!=item.get("content") or source.role!=item.get("role"):
            if not restricted:
                result.append(item)
                state=_usage.get()
                if state is not None:state.legacy_history_sha=fingerprint
            continue
        sidecar=source.metadata_.get(SIDECAR_KEY)
        if source.role=="assistant" and restricted:
            if sidecar is None:
                continue
            from agent.daily_derived_binding import require_metadata
            try:require_metadata(db,user_id,source.metadata_)
            except MemoryUseDenied:continue
        try:view,_=source_view(db,user_id,source,purpose)
        except MemoryUseDenied as error:
            if str(error)=='daily_source_superseded':continue
            raise
        if view:result.append({**item,"content":view})
    return result


def use_selected(db, user_id, items, purpose=None):
    ids = [getattr(item, "memory_id", None) for item in items]
    if not ids:
        return []
    rows = {r.id: r for r in db.scalars(select(Memory).where(Memory.id.in_(ids), Memory.user_id == user_id,
        Memory.deleted_at.is_(None), Memory.status == "active", owned_memory_evidence()))}
    from memory_dependency_current import valid_ids
    if valid_ids(db,user_id,rows.values())!=set(ids):raise MemoryUseDenied('memory_dependency_changed')
    result = []
    for item in items:
        row = rows.get(item.memory_id)
        if row is None:
            raise MemoryUseDenied("memory_use_source_unavailable")
        view = approved_view(row, purpose)
        grant = getattr(item, "use_grant", None)
        expected = _snapshot(row, view, purpose_bits(purpose))
        if grant is not None:
            prior_view=approved_view(row,grant.get("purpose"))
            if grant!=_snapshot(row,prior_view,purpose_bits(grant.get("purpose"))) or item.content!=prior_view:
                raise MemoryUseDenied("memory_use_changed")
        if grant is None and item.content != row.content:
            raise MemoryUseDenied("memory_use_source_changed")
        value = item.model_copy(update={"content": view, "use_grant": register(row, view, purpose)})
        result.append(value)
    if result:
        sources = db.execute(select(MemoryEvidence.memory_id, Message).join(Message,
            Message.id == MemoryEvidence.message_id).join(Conversation,
            Conversation.id == Message.conversation_id).where(
                MemoryEvidence.memory_id.in_([item.memory_id for item in result]),
                Conversation.user_id == user_id, Conversation.deleted_at.is_(None))
            .limit(MAX_EVIDENCE_READ_ITEMS + 1)).all()
        if len(sources) > MAX_EVIDENCE_READ_ITEMS or sum(len(source.content) for _, source in sources) > MAX_READ_CONTENT_CHARS:
            raise MemoryUseDenied("memory_use_budget")
        grouped = {item.memory_id: set() for item in result}
        for memory_id, source in sources:
            grouped[memory_id].add(source.id)
        if any(item.evidence_message_ids is not None and set(item.evidence_message_ids) != grouped[item.memory_id]
                for item in result):
            raise MemoryUseDenied("memory_use_evidence_changed")
        source_views(db, user_id, [source for _, source in sources], purpose)
    return result


def check_memory_view(row,candidate=None,purpose=None):
    view=approved_view(row,purpose)
    if candidate is not None:
        grant=getattr(candidate,"use_grant",None)
        prior_bits=grant.get("purpose") if grant is not None else purpose
        prior_view=approved_view(row,prior_bits)
        if (candidate.content!=view or (grant is not None and grant!=_snapshot(row,prior_view,purpose_bits(prior_bits)))):
            raise MemoryUseDenied("memory_use_view_changed")
    return register(row,view,purpose)


def semantic_source_views(session_factory,user_id,links,purpose=None):
    links=tuple(link for link in links if link.domain=="memory" and link.validity=="VERIFIED_SOURCE")
    if not links:return ()
    if session_factory is None:raise MemoryUseDenied("memory_use_unavailable")
    values=[]
    with session_factory() as db:
        originals={mid:original for link in links for mid,original,_ in link.snapshot[2]}
        if len(originals)>MAX_EVIDENCE_READ_ITEMS:raise MemoryUseDenied("memory_use_budget")
        sources={m.id:m for m in db.scalars(select(Message).where(Message.id.in_(originals),Message.user_id==user_id,Message.role=="user"))}
        views=source_views(db,user_id,sources.values(),purpose)
        for link in links:
            if link.domain!="memory" or link.validity!="VERIFIED_SOURCE":continue
            for mid,original,_ in link.snapshot[2]:
                source=sources.get(mid)
                if source is None or source.content!=original or source.user_id!=user_id or source.role!="user":
                    raise MemoryUseDenied("memory_use_source_changed")
                value,_=views[mid]
                if value:values.append(value)
    return tuple(values)


def public_memory_projection(db,user_id,items,purpose):
    return use_selected(db,user_id,items,purpose)


def routing_memory_projection(db,user_id,items):
    # The multi-purpose router can generate a Suggest even for a general utterance.
    # Validate the captured context first, then omit purpose-denied items only here.
    checked=use_selected(db,user_id,items)
    if not checked:return []
    allowed=set(db.scalars(select(Memory.id).where(Memory.id.in_([item.memory_id for item in checked]),
        Memory.user_id==user_id,use_predicate("MIXED"))))
    return use_selected(db,user_id,[item for item in checked if item.memory_id in allowed],"MIXED")


def restore_authority(db,user_id,sidecar):
    validate_sidecar(db,user_id,sidecar)
    from agent.daily_derived_binding import register as register_daily,epoch
    if 'daily' not in sidecar and epoch(db,user_id)!=0:
        raise MemoryUseDenied('daily_derived_unbound')
    if 'daily' in sidecar:register_daily(sidecar['daily'])
    state=_usage.get()
    if state is not None:
        if state.user_id!=user_id:raise MemoryUseDenied("memory_use_owner_changed")
        for grant in sidecar["grants"]:state.grants[(UUID(grant["memory_id"]),grant["purpose"])]=deepcopy(grant)
        for grant in sidecar.get("sources",[]):state.sources[(UUID(grant["message_id"]),grant["purpose"])]=deepcopy(grant)
        if sidecar.get("legacy_history_sha") is not None:state.legacy_history_sha=sidecar["legacy_history_sha"]


def detached_memories(items):
    values=[]
    for item in items:
        value=dict(content=item.content,relevance=item.relevance,confidence=getattr(item,"confidence",None))
        if isinstance(getattr(item,"memory_id",None),UUID):
            value.update(memory_id=str(item.memory_id),reason="Supplied context.",
                use_grant=deepcopy(getattr(item,"use_grant",None)),
                evidence_message_ids=tuple(str(mid) for mid in (getattr(item,"evidence_message_ids",None) or ())))
        values.append(value)
    return tuple(values)


def consume_detached(db,user_id,payloads,purpose):
    from memory_schemas import SelectedMemory
    selected=[SelectedMemory.model_validate(item) for item in payloads]
    return use_selected(db,user_id,selected,purpose)


def _lock_owner(db, user_id):
    with db.no_autoflush:
        bound_lifecycle_lock_wait(db)
        if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None)).with_for_update()) is None:
            raise PolicyNotFound()


def _target(db, user_id, memory_id):
    row = db.scalar(select(Memory).join(User).where(Memory.id == memory_id, Memory.user_id == user_id,
        Memory.deleted_at.is_(None), User.deleted_at.is_(None), owned_memory_evidence())
        .execution_options(populate_existing=True))
    if row is None:
        raise PolicyNotFound()
    return row


def read_policy(db, user_id, memory_id):
    row = _target(db, user_id, memory_id)
    return dict(memory_id=row.id, policy_revision=row.use_policy_revision,
        explicit_deny_mask=row.explicit_use_deny_mask, effective_deny_mask=row.effective_use_deny_mask,
        content_version=content_hash(row.content), rules=deepcopy(row.use_policy_rules.get("explicit_rules", [])))


def _write_state(db, row, rules, effective):
    if row.use_policy_revision >= MAX_REVISION:
        raise PolicyConflict("policy_revision_exhausted")
    explicit = 0
    for rule in rules.get("explicit_rules", []):
        explicit |= rule["deny_mask"]
    before = dict(explicit=row.explicit_use_deny_mask, effective=row.effective_use_deny_mask,
                  revision=row.use_policy_revision, rules=deepcopy(row.use_policy_rules))
    if (explicit, effective, rules) == (before["explicit"], before["effective"], before["rules"]):
        return before
    table = Memory.__table__
    changed = db.execute(update(table).where(table.c.id == row.id, table.c.user_id == row.user_id,
        table.c.use_policy_revision == before["revision"]).values(explicit_use_deny_mask=explicit,
            effective_use_deny_mask=effective, use_policy_revision=before["revision"]+1,
            use_policy_rules=rules, updated_at=table.c.updated_at).returning(table.c.id)).scalars().all()
    if changed != [row.id]:
        raise PolicyConflict("policy_version_changed")
    db.expire(row)
    return before


def _event(db, row, before, operation, root, request_hash, kind, reason):
    db.add(MemoryUsePolicyEvent(user_id=row.user_id, actor_user_id=row.user_id, operation_id=operation,
        event_kind=kind, target_memory_id=row.id, root_memory_id=root, request_sha256=request_hash,
        reason_code=reason, before_explicit_mask=before["explicit"], after_explicit_mask=row.explicit_use_deny_mask,
        before_effective_mask=before["effective"], after_effective_mask=row.effective_use_deny_mask,
        before_revision=before["revision"], after_revision=row.use_policy_revision,
        before_rules=before["rules"], after_rules=deepcopy(row.use_policy_rules)))


def _add_edge(db, child, parent, kind="DERIVED", parent_scope="memory", child_scope="memory"):
    if child.user_id != parent.user_id or child.id == parent.id:
        raise PolicyConflict("dependency_owner_or_cycle")
    edges = list(db.scalars(select(MemoryUseDependency).where(MemoryUseDependency.user_id == child.user_id)
        .limit(MAX_EVIDENCE_READ_ITEMS+1)))
    if len(edges) >= MAX_EVIDENCE_READ_ITEMS:
        raise PolicyConflict("dependency_budget")
    reachable, pending = set(), [parent.id]
    while pending:
        mid = pending.pop()
        if mid == child.id:
            raise PolicyConflict("dependency_cycle")
        if mid not in reachable:
            reachable.add(mid)
            pending.extend(e.parent_memory_id for e in edges if e.child_memory_id == mid)
    if any((e.child_memory_id,e.parent_memory_id,e.parent_scope_key,e.child_scope_key) ==
           (child.id,parent.id,parent_scope,child_scope) for e in edges):
        return
    db.add(MemoryUseDependency(user_id=child.user_id, child_memory_id=child.id, parent_memory_id=parent.id,
        parent_scope_key=parent_scope, child_scope_key=child_scope, relation_kind=kind,
        parent_content_sha256=content_hash(parent.content), child_content_sha256=content_hash(child.content),
        provenance_sha256=digest((str(parent.id),str(child.id),parent_scope,child_scope))))
    db.flush()


def _discover_shared(db, root):
    frontier,seen=[root.id],{root.id}
    parents={root.id:root}
    while frontier:
        children=list(db.scalars(select(Memory).where(Memory.supersedes_memory_id.in_(frontier),
            Memory.user_id==root.user_id,Memory.deleted_at.is_(None)).order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS+1)))
        if len(seen)+len(children)>MAX_EVIDENCE_READ_ITEMS:raise PolicyConflict("dependency_budget")
        frontier=[]
        for child in children:
            if child.id in seen:raise PolicyConflict("dependency_cycle")
            _add_edge(db,child,parents[child.supersedes_memory_id],"SUPERSEDES")
            seen.add(child.id);parents[child.id]=child;frontier.append(child.id)
    sources = _sources(db, root)
    for _, source in sources:
        anchors=_anchors_for_source(root,source)
        rows = list(db.scalars(select(Memory).join(MemoryEvidence).where(MemoryEvidence.message_id == source.id,
            Memory.user_id == root.user_id, Memory.id != root.id, Memory.deleted_at.is_(None))
            .order_by(Memory.id).limit(MAX_EVIDENCE_READ_ITEMS+1)))
        if len(rows) > MAX_EVIDENCE_READ_ITEMS:
            raise PolicyConflict("dependency_budget")
        for child in rows:
            scope = _exact_scope(source, child)
            relevant = anchors
            if scope and relevant and all(scope[1] <= a["start"] or a["end"] <= scope[0] for a in relevant):
                continue
            rules=root.use_policy_rules.get("explicit_rules",[])
            keys=[r["scope_key"] for r in rules if not scope or not r.get("anchors") or any(
                scope[0]<a["end"] and a["start"]<scope[1]
                for a in _anchors_for_source(root,source,scope_key=r["scope_key"]))]
            for key in keys:
                _add_edge(db, child, root, "DERIVED" if scope else "SCOPE_UNRESOLVED",parent_scope=key)


def _views(row, rules, inherited):
    effective = inherited
    for rule in rules:
        effective |= rule["deny_mask"]
    views = {}
    for bits in (1,2,3):
        if not effective & bits or inherited & bits:
            continue
        denied = [r for r in rules if r["deny_mask"] & bits]
        if any(r["scope_type"] == "WHOLE_MEMORY" for r in denied):
            continue
        intervals = []
        for rule in denied:
            for anchor in rule["anchors"]:
                if anchor.get("memory_start") is None:
                    intervals = None
                    break
                intervals.append((anchor["memory_start"],anchor["memory_end"]))
            if intervals is None:
                break
        if intervals is None:
            continue
        spans = []
        for match in re.finditer(r"[^.!?;\n]+[.!?;\n]?",row.content):
            a,b = match.span()
            if not any(a < end and start < b for start,end in intervals):
                try:
                    _safe_span(row.content,a,b)
                except PolicyConflict:
                    continue
                spans.append((a,b))
        value = " ".join(row.content[a:b].strip() for a,b in spans)
        if value:
            views[str(bits)] = dict(valid=True, spans=spans, content_sha256=content_hash(row.content), view_sha256=content_hash(value))
    return effective, views


def _recompute(db, user_id, root_id, operation=None, request_hash=None, root_before=None):
    edges = list(db.scalars(select(MemoryUseDependency).where(MemoryUseDependency.user_id == user_id)
        .limit(MAX_EVIDENCE_READ_ITEMS+1)))
    if len(edges) > MAX_EVIDENCE_READ_ITEMS:
        raise PolicyConflict("dependency_budget")
    affected, pending = {root_id}, [root_id]
    while pending:
        mid = pending.pop()
        for e in edges:
            if e.parent_memory_id == mid and e.child_memory_id not in affected:
                affected.add(e.child_memory_id); pending.append(e.child_memory_id)
    ids = affected | {e.parent_memory_id for e in edges if e.child_memory_id in affected}
    rows = {m.id:m for m in db.scalars(select(Memory).where(Memory.id.in_(ids),Memory.user_id==user_id)
        .order_by(Memory.id).with_for_update().execution_options(populate_existing=True))}
    done = set(ids - affected)
    remaining = set(affected)
    while remaining:
        ready = sorted((mid for mid in remaining if all(e.parent_memory_id in done
            for e in edges if e.child_memory_id==mid)),key=str)
        if not ready:
            raise PolicyConflict("dependency_cycle")
        for mid in ready:
            row=rows[mid]
            inherited=0
            contributions=[]
            for edge in edges:
                if edge.child_memory_id==mid:
                    parent=rows[edge.parent_memory_id]
                    if (content_hash(parent.content)!=edge.parent_content_sha256
                            or content_hash(row.content)!=edge.child_content_sha256):
                        raise MemoryUseDenied("dependency_content_changed")
                    contribution=parent.effective_use_deny_mask
                    if edge.parent_scope_key!="memory":
                        contribution=0
                        for rule in parent.use_policy_rules.get("explicit_rules",[]):
                            if rule["scope_key"]==edge.parent_scope_key:contribution|=rule["deny_mask"]
                        for claim in parent.use_policy_rules.get("effective_claims",[]):
                            contribution|=claim.get("deny_mask",parent.effective_use_deny_mask)
                    inherited |= contribution
                    contributions.append(dict(parent=str(edge.parent_memory_id),relation=edge.relation_kind,deny_mask=contribution))
            explicit = deepcopy(row.use_policy_rules.get("explicit_rules",[]))
            effective, views = _views(row,explicit,inherited)
            state=dict(schema=STATE_SCHEMA,explicit_rules=explicit,effective_claims=contributions,approved_views=views)
            before = _write_state(db,row,state,effective)
            if operation is not None:
                _event(db,row,root_before if mid==root_id else before,operation,root_id,request_hash,
                    "POLICY_CHANGE" if mid==root_id else "DERIVED_EFFECT",
                    "owner_restrict" if mid==root_id and row.explicit_use_deny_mask else
                    "owner_release" if mid==root_id else "dependency_changed")
            done.add(mid);remaining.remove(mid)


def inherit_policy(db, row, parent_id=None):
    bind_provenance(db,row)
    parents=[]
    if parent_id is not None:
        parents.append((_target(db,row.user_id,parent_id),"SUPERSEDES","memory"))
    source_ids=[m.id for _,m in _sources(db,row)]
    if source_ids:
        candidates=list(db.scalars(select(Memory).join(MemoryEvidence).where(MemoryEvidence.message_id.in_(source_ids),
            Memory.user_id==row.user_id,Memory.id!=row.id,Memory.effective_use_deny_mask!=0,
            Memory.deleted_at.is_(None)).distinct().limit(MAX_EVIDENCE_READ_ITEMS+1)))
        if len(candidates)>MAX_EVIDENCE_READ_ITEMS:
            raise PolicyConflict("dependency_budget")
        for parent in candidates:
            shared=[m for _,m in _sources(db,row)]
            if shared and all((anchors:=_anchors_for_source(parent,m)) and (span:=_exact_scope(m,row)) is not None and
                all(span[1]<=a["start"] or a["end"]<=span[0] for a in anchors) for m in shared):
                continue
            keys=set()
            uncertain=False
            for source in shared:
                span=_exact_scope(source,row)
                if span is None:uncertain=True;break
                for rule in parent.use_policy_rules.get("explicit_rules",[]):
                    if any(span[0]<a["end"] and a["start"]<span[1]
                           for a in _anchors_for_source(parent,source,scope_key=rule["scope_key"])):
                        keys.add(rule["scope_key"])
            if keys and not uncertain:
                parents.extend((parent,"DERIVED",key) for key in sorted(keys))
            else:parents.append((parent,"SCOPE_UNRESOLVED","memory"))
    if not enabled() and not any(parent.effective_use_deny_mask for parent,_,_ in parents):
        return
    for parent,kind,key in parents:
        _add_edge(db,row,parent,kind,parent_scope=key)
    if parents:
        _recompute(db,row.user_id,row.id)


def update_policy(db, principal, memory_id, data):
    if not isinstance(principal,AuthPrincipal):
        raise MemoryUseDenied("authentication_required")
    if not enabled():
        raise PolicyNotFound()
    user_id=principal.user_id
    try:
        _lock_owner(db,user_id)
        row=_target(db,user_id,memory_id)
        request_hash=digest(dict(target=str(memory_id),request=data.model_dump(mode="json")))
        old=db.scalar(select(MemoryUsePolicyEvent).where(MemoryUsePolicyEvent.user_id==user_id,
            MemoryUsePolicyEvent.operation_id==data.operation_id,MemoryUsePolicyEvent.event_kind=="POLICY_CHANGE"))
        if old is not None:
            if old.request_sha256!=request_hash or old.target_memory_id!=memory_id:
                raise PolicyConflict("operation_payload_changed")
            return dict(operation_id=data.operation_id,applied_revision=old.after_revision,
                        current=read_policy(db,user_id,memory_id),replayed=True)
        if row.use_policy_revision!=data.expected_use_policy_revision or content_hash(row.content)!=data.content_version:
            raise PolicyConflict("policy_target_changed")
        before=dict(explicit=row.explicit_use_deny_mask,effective=row.effective_use_deny_mask,
                    revision=row.use_policy_revision,rules=deepcopy(row.use_policy_rules))
        rules=deepcopy(row.use_policy_rules.get("explicit_rules",[]))
        if data.action=="RELEASE":
            key=data.scope_key or "memory"
            if not any(r["scope_key"]==key for r in rules):
                raise PolicyConflict("scope_not_found")
            rules=[r for r in rules if r["scope_key"]!=key]
        else:
            anchors=[]
            if data.scope is not None:
                source_rows=[m for _,m in _sources(db,row) if m.id==data.scope.message_id]
                if len(source_rows)!=1:
                    raise PolicyConflict("scope_source_unavailable")
                source=source_rows[0]
                anchor=_anchor(source,data.scope.start,data.scope.end)
                if anchor["source_sha256"]!=data.scope.source_sha256:
                    raise PolicyConflict("scope_source_changed")
                fragment=source.content[data.scope.start:data.scope.end]
                matches=[m.start() for m in re.finditer(re.escape(fragment),row.content)]
                if len(matches)==1:
                    anchor.update(memory_start=matches[0],memory_end=matches[0]+len(fragment))
                else:
                    raise PolicyConflict("scope_memory_mapping_unresolved")
                anchors.append(anchor)
                key=digest((str(source.id),data.scope.start,data.scope.end))
            else:
                key="memory"
                for _,source in _sources(db,row):
                    span=_exact_scope(source,row) or (0,len(source.content))
                    anchors.append(_anchor(source,*span))
            mask=POLICIES[data.policy]
            existing=next((r for r in rules if r["scope_key"]==key),None)
            if existing is not None and existing["deny_mask"] & ~mask:
                raise PolicyConflict("explicit_release_required")
            rules=[r for r in rules if r["scope_key"]!=key]+[dict(scope_key=key,
                scope_type="SOURCE_CLAIM" if data.scope else "WHOLE_MEMORY",deny_mask=mask,anchors=anchors)]
        # Policy writes do not participate in the legacy content timestamp/hash.
        state=dict(schema=STATE_SCHEMA,explicit_rules=rules,effective_claims=[],approved_views={})
        direct=0
        for rule in rules:
            direct |= rule["deny_mask"]
        _write_state(db,row,state,row.effective_use_deny_mask | direct)
        _discover_shared(db,row)
        _recompute(db,user_id,row.id,data.operation_id,request_hash,before)
        db.flush()
        result=dict(operation_id=data.operation_id,applied_revision=row.use_policy_revision,
                    current=read_policy(db,user_id,memory_id),replayed=False)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
