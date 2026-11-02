"""원문 시각과 제한된 시간 범위를 투영합니다. 사건 시각이나 인물은 추측하지 않습니다."""
from datetime import datetime, timezone
from hashlib import sha256
import os
import re

from agent.semantic_grounding import _source_propositions, _clauses, _direct_source_text, _QUOTES, _proposition


def memory_core_enabled():
    return os.getenv('NOIE_MEMORY_CORE_ENABLED', '').strip().lower() in {'1', 'true', 'yes', 'on'}


def _literal_scope(text, claim=None):
    if re.search(r'\d{4}-\d{2}-\d{2}\s*(?:부터|까지)', text):
        return 'UNKNOWN'  # 날짜의 시간대/경계가 명시되지 않아 현재 유효성을 추측하지 않습니다.
    if re.search(r'그날만|오늘만|당시에만|이번만|지금만|피곤해서', text):
        return 'contextual'
    if re.search(r'예전|작년|과거|어제|당시|좋아했|선호했|싫어했', text):
        return 'past'
    if re.search(r'내일|다음\s*주|다음\s*달', text):
        return 'future'
    if claim is not None and claim[1] in {'current', 'enduring'}:
        return 'current'
    return 'UNKNOWN'


def source_scope(text):
    # 인용/제3자 절의 범위를 직접 본인 절로 확장하지 않습니다.
    scopes = []
    for clause in _clauses(_direct_source_text(text)):
        if _QUOTES.search(clause):
            continue
        for part in re.split(r'\s*(?:하지만|지만)\s*', clause):
            claim = _proposition(part, source=True)
            if claim is not None:
                scopes.append(_literal_scope(part, claim))
    if scopes:
        return scopes[0] if len(set(scopes)) == 1 else 'UNKNOWN'
    if re.search(r'[?？"“”‘’`]|친구|그녀|그는|만약|이라면|한다고\s*가정', text):
        return 'UNKNOWN'
    return _literal_scope(text)


def temporal_view(memory, sources, reference_time):
    """검증된 소유권의 행만 호출자가 전달합니다. NULL은 시각을 모른다는 뜻입니다."""
    aware = lambda dt: isinstance(dt, datetime) and dt.utcoffset() is not None
    source_scopes = [source_scope(row.content) for row in sources]
    scopes = set(source_scopes)
    scope = next(iter(scopes)) if len(scopes) == 1 else 'UNKNOWN'
    if memory.metadata_.get('scope') == 'contextual':
        scope = 'contextual'
    valid_reports = bool(sources and aware(reference_time) and all(
        row.role == 'user' and row.user_id == memory.user_id and aware(row.created_at)
        and row.created_at <= reference_time for row in sources))
    return dict(schema='memory-time-v1', memory_id=str(memory.id), status=memory.status,
        known_at=memory.created_at.isoformat() if aware(memory.created_at) else None,
        stored_at=memory.created_at.isoformat() if aware(memory.created_at) else None,
        changed_at=memory.updated_at.isoformat() if aware(memory.updated_at) else None,
        occurred_at=None, valid_from=None, valid_until=None, scope=scope,
        current_eligible=bool(memory.status == 'active' and valid_reports and scope == 'current'),
        semantic_status='UNVERIFIED', report_times_valid=valid_reports, scope_applies_to='parsed_direct_propositions_or_explicit_time_marker',
        reports=[dict(message_id=str(row.id), reported_at=row.created_at.isoformat() if aware(row.created_at) else None,
            source_sha256=sha256(row.content.encode()).hexdigest(), scope=source_scope_value,
            declared_date_bounds=[dict(date=date, relation=relation, instant=None) for date,relation in
                re.findall(r'(\d{4}-\d{2}-\d{2})\s*(부터|까지)',row.content)]) for row, source_scope_value in zip(sources, source_scopes)])


def historical_question(query):
    return bool(re.search(r'예전에|과거에|작년에|그때|당시에', query))


def lexical_terms(query):
    """부분 문자열 검색용 어휘만 반환합니다. 의미적 동치나 사용자 속성을 인증하지 않습니다."""
    stop = {'나는','저는','내','나의','내가','제가','취향','선호','추천','추천해','추천해주세요',
        '추천해줘','하나','맞는','맞춰','알려줘','무엇','어떤','지금','현재','예전에','과거에','맞게','줘'}
    result = []
    for word in re.findall(r'[가-힣A-Za-z0-9]{2,32}', query.lower()):
        word = re.sub(r'(?:에서는|으로|에서|에는|에게|은|는|을|를|이|가)$', '', word)
        if len(word) >= 2 and word not in stop and word not in result:
            result.append(word)
    return tuple(result[:8])


def scoped_reinforcement(source, candidate, target, previous_sources):
    """동일 문구도 사건/기간이 다르면 같은 기억이라고 자동 통합하지 않습니다."""
    if candidate.kind != 'preference':
        return True
    claim = tuple(_source_propositions(source))
    return bool(candidate.content == target.content and source_scope(source) == 'current' and len(claim) == 1
        and claim[0][0] == 'preference' and previous_sources
        and all(row.role == 'user' and row.user_id == target.user_id and row.content == source
            and source_scope(row.content) == 'current' for row in previous_sources))


def revised_source_pairs(db, user_id, source_ids):
    """정정된 해석의 원문은 보존하되, 같은 kind의 새 자동 권위로 되살리지 않습니다."""
    from sqlalchemy import select
    from sqlalchemy.orm import aliased
    from models.memory import Memory, MemoryEvidence
    from resource_budget import MAX_EVIDENCE_READ_ITEMS, ResourceBudgetExceeded
    ids = set(source_ids)
    if len(ids) > MAX_EVIDENCE_READ_ITEMS:
        raise ResourceBudgetExceeded()
    if not ids:
        return set()
    prior, successor = aliased(Memory), aliased(Memory)
    rows = db.execute(select(MemoryEvidence.message_id, prior.kind)
        .join(prior, prior.id == MemoryEvidence.memory_id)
        .join(successor, successor.supersedes_memory_id == prior.id)
        .where(MemoryEvidence.message_id.in_(ids), prior.user_id == user_id,
            successor.user_id == user_id, prior.status == 'superseded',
            prior.deleted_at.is_(None), successor.deleted_at.is_(None))
        .distinct().limit(MAX_EVIDENCE_READ_ITEMS + 1)).all()
    if len(rows) > MAX_EVIDENCE_READ_ITEMS:
        raise ResourceBudgetExceeded()
    return {(message_id, kind) for message_id, kind in rows}


def read_temporal_memory(db, user_id, memory_id):
    """현재/역사 행을 덮어쓰지 않고 기존 Memory와 원문, 정정 링크를 함께 반환합니다."""
    from sqlalchemy import select, func
    from memory_service import get_memory, _correction_target, _correction_version
    from models.memory import Memory
    _correction_target(db, user_id, memory_id)
    memory = get_memory(db, memory_id)
    now = db.scalar(select(func.current_timestamp()))
    if now.utcoffset() is None and db.bind.dialect.name == 'sqlite':
        now = now.replace(tzinfo=timezone.utc)  # SQLite 서버 함수의 UTC 계약에만 적용합니다.
    sources = [link.message for link in memory.evidence]
    view = temporal_view(memory, sources, now)
    revised = revised_source_pairs(db, user_id, [row.id for row in sources])
    view['revision_status'] = 'REVISED_SOURCE' if any((row.id,memory.kind) in revised for row in sources) else 'UNCHANGED'
    if view['revision_status'] == 'REVISED_SOURCE':
        view['current_eligible'] = False
    view.update(version=_correction_version(db, memory), supersedes_memory_id=str(memory.supersedes_memory_id)
        if memory.supersedes_memory_id else None)
    # 소유권이 확인되지 않은 successor의 ID조차 공개하지 않습니다.
    from memory_ownership import owned_memory_evidence
    successor = db.scalar(select(Memory.id).where(Memory.supersedes_memory_id == memory.id,
        Memory.user_id == user_id, Memory.deleted_at.is_(None), owned_memory_evidence()))
    view['successor_memory_id'] = str(successor) if successor else None
    return view
