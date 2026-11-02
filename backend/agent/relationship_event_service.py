"""Relationship 소유권 조회와 실제 Message 원문 근거를 검증합니다."""

import re
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from agent.relationship_schemas import RecordRelationshipArguments, RelationshipRecord
from models.relationship_event import RelationshipEvent
from models.user import User
from agent.relationship_temporal import implicit_subject, explicit_correction, valid_temporal_metadata


class RelationshipNotFoundError(Exception):
    """없는 기록과 다른 소유자의 기록을 동일하게 처리합니다."""


class RelationshipDatabaseError(Exception):
    """내부 DB 정보가 응답에 노출되지 않도록 경계를 둡니다."""


def _current_relationship_supported(statement: str, label: str) -> bool:
    """원문에 명시된 현재/지속 상태만 확인합니다. 사건 시각이나 관계 상태를 생성하지 않습니다."""
    from agent.relationship_meaning import personal_statement_supported
    from agent.relationship_temporal import explicit_unknown_state
    if label == "이전 인물" and explicit_unknown_state(statement):
        return True
    if label == "이전 인물" and statement.startswith("그 사람"):
        label = "그 사람"
    if personal_statement_supported(statement, label):
        return True
    if explicit_correction(statement):
        remaining = re.sub(re.escape(label) + r"(?:이랑|랑|와|과|는|은)?", "", statement)
        targets = re.findall(r"(?<![\w])([가-힣A-Za-z0-9_]+?)(?:와|과|랑|하고|는|은)(?=\s)", remaining)
        return (label == "이전 인물" or label in statement) and not any(
            target not in {"아까", "전에", "나", "저", "사실", "지금", "그렇게", "관계", "사이"} for target in targets)
    past = r"지난\s*(?:주|달|월|해)|어제|엊그제|그제|예전에|과거에|옛날에|\d+\s*(?:일|주|달|개월|년)\s*전"
    present = r"(?:서먹해(?:요)?|불편해(?:요)?|잘\s*지내(?:요)?|친해(?:요)?|친해졌(?:어|어요)|사이가\s*(?:좋아|안\s*좋아)|연락하지\s*않아|관계가\s*(?:좋아|나빠)|자주\s*(?:만나|연락해)|(?:친구|동료|가족)(?:야|이야|입니다))\s*[.!]?\s*$"
    completed = r"(?:다퉜|싸웠|만났|화해했|풀었|연락했|도와줬|이야기했)(?:어|어요|다|습니다)\s*[.!]?\s*$"
    subject = rf"(?<![\w]){re.escape(label)}(?=\s|와|과|랑|하고|는|은|이|가|의|[.!;,]|$)"
    for clause in re.split(r"[.!;\n]|지만|는데|(?<=[었았했웠])고", statement):
        # 다른 대상의 현재 상태를 앞선 대상에게 붙이지 않습니다. 인물 동일성은 해소하지 않습니다.
        others = re.sub(subject + r"(?:이랑|와|과|랑|하고|는|은|이|가|의)?", "", clause)
        targets = re.findall(r"(?<![\w])([가-힣A-Za-z0-9_]+?)(?:와|과|랑|하고|는|은)(?=\s)", others)
        ordinary = {"지금", "현재", "오늘", "요즘", "이제", "아직", "관계", "사이", "상태", "나", "저", "우리"}
        if any(target != label and target not in ordinary for target in targets):
            continue
        anchor = re.search(r"지금(?:까지|도|은|는)?|현재(?:까지|도|는)?|요즘|이제|오늘|아직도", clause)
        if anchor is not None:
            tail = clause[anchor.start():]
            if not re.search(past, tail) and (re.search(present, tail)
                    or re.search(r"(?:화해했|풀었)(?:어|어요|다|습니다)\s*$", tail)
                    or (anchor.group().startswith(("오늘", "지금", "현재")) and re.search(completed, tail))):
                return True
        if re.search(subject, clause) and re.search(present, clause):
            if not re.search(past, clause) or (re.search(rf"(?:{past})부터", clause) and "까지" not in clause):
                return True
    return False


def validate_relationship_evidence(arguments: RecordRelationshipArguments, content: str) -> None:
    """원문 없는 이름/구간을 차단하며 명백한 질문·가정·부정을 사실화하지 않습니다."""
    for record in arguments.records:
        statement = record.relationship_statement
        if statement not in content or (record.person_label not in content and not implicit_subject(record)):
            raise ValueError("relationship_evidence_not_in_message")
        start = content.find(statement)
        left = max(content.rfind(mark, 0, start) for mark in (".", "!", "?", "\n", "？")) + 1
        ends = [content.find(mark, start + len(statement)) for mark in (".", "!", "?", "\n", "？")]
        right = min((end + 1 for end in ends if end >= 0), default=len(content))
        source_sentence = content[left:right]
        if record.record_kind in ("observation", "relationship_state") and re.search(
            r"[?？]|만약|가정|농담|다면|라면|였으면|(?:싸우|다투|화해하|만나|연락하)지\s*않|안\s*(?:싸|다투|만나|화해|연락)|(?:싸운|다툰)\s*적(?:이|은)?\s*없|(?:사실|말|이야기)(?:이|가|은|는)?\s*아니",
            source_sentence,
        ) and not (record.record_kind == "relationship_state" and not re.search(r"[?？]|만약|가정", source_sentence)
            and _current_relationship_supported(statement, record.person_label)):
            raise ValueError("relationship_nonpositive_event_statement")
        # 명백한 미래 희망/계획은 아직 관찰된 사건이나 현재 관계 상태가 아닙니다.
        # 과거에 희망을 말했던 실제 사건은 말했어/이야기했어로 끝나므로 이 검사와 구분됩니다.
        if record.record_kind in ("observation", "relationship_state") and re.search(
            r"(?:내일|모레|다음\s*(?:주|달|월|해)).*(?:싶(?:어|다|어요)|(?:할|갈|먹을|만날)\s*거(?:야|예요)|예정이야|계획이야)[.!]?\s*$",
            statement,
        ):
            raise ValueError("relationship_future_as_observed_state")
        if record.record_kind == "social_relation":
            # 의미 전체 판단은 현재 발화 전용 LLM이 하며 이 검사는 보수적 방어선입니다.
            # 질문/부정 뒤를 잘라낸 substring도 원래 문장의 경계를 확인해 차단합니다.
            if re.search(r"[?？]|였으면|라면|이라면|아니|않|아닌|농담|가정|라고\s*(?:해보|가정)", source_sentence):
                raise ValueError("relationship_nonpositive_social_statement")
            # 이름만 일치해도 제3자 관계는 사용자 관계가 아닙니다. 명시적 '내/제' 소유는 구분합니다.
            own_relation = re.search(r"(?:내|나의|제|저의|우리)\s*(?:친구|동료|가족|연인|지인)", source_sentence)
            if not own_relation and (re.search(r"(?:와|과)\s*(?!나는|저는|나\s|저\s|우리)[^\s]+(?:는|은)\s*(?:친구|동료|가족|연인|지인)", source_sentence)
                                     or re.search(r"(?<!나)(?<!저)[^\s]+의\s*(?:친구|동료|가족|연인|지인)", source_sentence)):
                raise ValueError("relationship_third_party_social_statement")
            # 빈도/싸움/감정만으로 사회관계 type을 붙인 수동 계획도 거부합니다.
            explicit_types = {
                "friend": r"친구", "colleague": r"동료|같은\s*(?:회사|직장)", "acquaintance": r"지인|아는\s*사이",
                "partner": r"애인|연인|남자친구|여자친구", "family": r"가족|엄마|아빠|부모|형제|자매|누나|언니|동생|남편|아내|배우자|아들|딸|형",
                "other": r"스승|선생|멘토|파트너|상사|후배|선배|제자",
            }
            if not re.search(explicit_types[record.relationship_type], statement):
                raise ValueError("relationship_social_type_without_explicit_evidence")
        if record.temporal_scope == "current":
            past = re.search(r"지난\s*(?:주|달|월|해)|어제|엊그제|그제|예전에|과거에|옛날에|\d+\s*(?:일|주|달|개월|년)\s*전|다퉜|싸웠", statement)
            if (past or record.record_kind == "relationship_state") and not _current_relationship_supported(statement, record.person_label):
                raise ValueError("relationship_past_as_current" if past else "relationship_current_without_explicit_evidence")


def get_relationship_event(db: Session, event_id: UUID, user_id: UUID) -> RelationshipEvent:
    """상세 읽기에도 활성 소유자 조건을 적용합니다. user_id는 인증이 아닙니다."""
    try:
        item = db.scalar(select(RelationshipEvent).join(User).where(
            RelationshipEvent.id == event_id, RelationshipEvent.user_id == user_id, User.deleted_at.is_(None),
        ))
        if item is None:
            raise RelationshipNotFoundError
        return item
    except SQLAlchemyError as error:
        raise RelationshipDatabaseError from error


def list_relationship_events(db: Session, user_id: UUID, limit: int, *, use_purpose=None, reference_time=None) -> list[RelationshipEvent]:
    """현재 관계 정답이 아니라 생성 시각/UUID 역순의 보존된 근거를 조회합니다."""
    try:
        if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
            raise RelationshipNotFoundError
        statement = select(RelationshipEvent).where(RelationshipEvent.user_id == user_id)
        if use_purpose is not None:
            from memory_use_policy_service import canonical_source_predicate
            statement = statement.where(canonical_source_predicate(RelationshipEvent, user_id, reference_time, use_purpose))
        return list(db.scalars(statement
                    .order_by(RelationshipEvent.created_at.desc(), RelationshipEvent.id.desc()).limit(limit)).all())
    except SQLAlchemyError as error:
        raise RelationshipDatabaseError from error


def _identity_source(db, user_id, row, now):
    from memory_use_policy_service import authorized_canonical_records
    from models.message import Message
    if row is None or row.user_id != user_id or not authorized_canonical_records(
            db, user_id, [row], RelationshipEvent, now, "RECOMMENDATION"):
        return None
    message = db.get(Message, row.message_id, populate_existing=True)
    try:
        fields = {name: getattr(row, name) for name in RelationshipRecord.model_fields}
        validate_relationship_evidence(RecordRelationshipArguments(records=[fields]), message.content)
        if not valid_temporal_metadata(row, message) or (implicit_subject(row) and not (row.metadata_ or {}).get("identity_link")):
            return None
        from agent.relationship_meaning import valid_meaning_metadata
        if not valid_meaning_metadata(row,message):
            return None
    except (ValueError, AttributeError):
        return None
    return message


def _explicit_identity_reference(statement, label):
    return bool(re.search(rf"(?:전에|이전에|아까|어제)\s*(?:내가\s*)?말한\s*{re.escape(label)}(?=\s|이|가|와|과|랑|은|는|의|[.!?]|$)", statement))


def _previous_user_message(db, message):
    from models.message import Message
    previous = list(db.scalars(select(Message).where(Message.conversation_id == message.conversation_id,
        Message.user_id == message.user_id, Message.role == "user", Message.created_at < message.created_at)
        .order_by(Message.created_at.desc()).limit(2)))
    if not previous or (len(previous) == 2 and previous[0].created_at == previous[1].created_at):
        return None
    intervening = list(db.scalars(select(Message).where(Message.conversation_id == message.conversation_id,
        Message.role != "user", Message.created_at > previous[0].created_at,
        Message.created_at < message.created_at).limit(9)))
    # Rich assistant text may introduce another referent. Only plain acknowledgements are transparent.
    acknowledgements = {"알겠어.", "알겠습니다.", "그렇군요.", "기록했어.", "기록했습니다.", "응."}
    if len(intervening) > 8 or any(turn.role != "assistant" or turn.content.strip() not in acknowledgements
            for turn in intervening):
        return None
    # Equal report times do not establish order, even if UUIDs differ.
    if db.scalar(select(Message.id).where(Message.conversation_id == message.conversation_id,
            Message.role == "user", Message.created_at == message.created_at, Message.id != message.id)) is not None:
        return None
    return previous[0]


def _single_reference(message, label):
    remaining = message.content.replace(label, "", 1)
    if label == "이전 인물" and message.content.startswith("그 사람"):
        remaining = message.content.replace("그 사람", "", 1)
    from agent.relationship_meaning import implicit_meaning_subject, components
    if components(message.content,label):
        remaining = re.sub(r"(?:소중한|중요한|고마운|특별한)\s*사람(?:이야|이었어|이라)", "", remaining)
        remaining = re.sub(r"(?:가장\s*)?오래\s*알고\s*지낸\s*사람이야", "", remaining)
    if label == "이전 인물" and implicit_meaning_subject(message.content):
        remaining = re.sub(r"(?<![\w])사람이라(?:서)?", "", remaining)
    return not re.search(r"다른|두\s*명|둘|(?<![\w])(?:그\s*|저\s*|이\s*)?(?:형|누나|언니|친구|선배|동료|사람)(?=이|가|도|와|과|랑|은|는|을|를|\s|[.!?,]|$)", remaining)


def _ambiguous_conversation_reference(db, user_id, message, label, now):
    generic = label == "이전 인물"
    if not generic and not re.fullmatch(r"그 (?:형|누나|언니|친구|선배|동료)", label):
        return False
    from models.message import Message
    rows = list(db.scalars(select(RelationshipEvent).join(Message, Message.id == RelationshipEvent.message_id).where(
        RelationshipEvent.user_id == user_id, Message.user_id == user_id,
        Message.conversation_id == message.conversation_id, Message.created_at < message.created_at,
        Message.id != message.id).order_by(Message.created_at.desc()).limit(26)))
    if len(rows) > 25:
        return True
    roots = set()
    for row in rows:
        if not generic and not row.person_label.endswith(label[2:]):
            continue
        # Validate source/hash chains without recursively rescanning the same bounded history.
        view = relationship_identity_view(db, user_id, row, now, _check_ambiguity=False)
        if view is None or re.fullmatch(r"그 (?:형|누나|언니|친구|선배|동료|사람)|이전 인물", view["anchor_label"]):
            return True
        roots.add(view["anchor_id"])
    return len(roots) > 1


def relationship_identity_view(db, user_id, row, now, *, _check_ambiguity=True):
    """Recheck an append-only evidence chain; an anchor is an Event, never a person master."""
    if row is None or row.user_id != user_id:
        return None
    row = db.get(RelationshipEvent, row.id, populate_existing=True)
    visited, current, basis, reported_at, suffixes = [], row, None, None, []
    for _ in range(8):
        if current is None or current.id in visited:
            return None
        message = _identity_source(db, user_id, current, now)
        if message is None:
            return None
        if not visited:
            reported_at = message.created_at
        visited.append(current.id)
        link = (current.metadata_ or {}).get("identity_link")
        if link is None:
            if any(not current.person_label.endswith(suffix) for suffix in suffixes):
                return None
            return dict(anchor_id=current.id, anchor_label=current.person_label, basis=basis,
                event_ids=tuple(visited), reported_at=reported_at, recorded_at=row.created_at)
        if not isinstance(link, dict) or set(link) != {"version", "parent_event_id", "parent_message_id",
                "source_sha256", "parent_source_sha256", "basis"} or link["version"] != "relationship-reference-v1":
            return None
        try:
            parent = db.get(RelationshipEvent, UUID(link["parent_event_id"]), populate_existing=True)
        except (ValueError, TypeError, AttributeError):
            return None
        parent_message = _identity_source(db, user_id, parent, now)
        if (parent_message is None or parent.identity_kind != current.identity_kind
                or str(parent.message_id) != link["parent_message_id"]
                or parent_message.created_at >= message.created_at
                or sha256(message.content.encode()).hexdigest() != link["source_sha256"]
                or sha256(parent_message.content.encode()).hexdigest() != link["parent_source_sha256"]):
            return None
        if link["basis"] == "conversation_reference":
            if _check_ambiguity and _ambiguous_conversation_reference(db, user_id, message, current.person_label, now):
                return None
            previous = _previous_user_message(db, message)
            if (previous is None or previous.id != parent.message_id
                    or not (implicit_subject(current) or re.fullmatch(r"그 (?:형|누나|언니|친구|선배|동료)", current.person_label))
                    or not _single_reference(message, current.person_label)
                    or not _single_reference(parent_message, parent.person_label)
                    or re.search(r"다른|말고|아니라", message.content)):
                return None
            if not implicit_subject(current):
                suffixes.append(current.person_label[2:])
        elif link["basis"] != "explicit_reference" or not _explicit_identity_reference(
                current.relationship_statement, parent.person_label):
            return None
        basis = basis or link["basis"]
        current = parent
    return None


def relationship_identity_metadata(db, record, message, now):
    """Only a unique explicit reference or an immediate single-person turn may link experiences."""
    from memory_use_policy_service import require_source_use, MemoryUseDenied
    if re.search(r"[?？]|만약|가정|다른|말고|아니라", message.content):
        return {}
    try:
        require_source_use(db, message.user_id, message, "RECOMMENDATION")
    except MemoryUseDenied:
        return {}
    explicit = bool(re.search(r"(?:전에|이전에|아까|어제)\s*(?:내가\s*)?말한", record.relationship_statement))
    if explicit:
        candidates = list(db.scalars(select(RelationshipEvent).where(RelationshipEvent.user_id == message.user_id,
            RelationshipEvent.message_id != message.id).order_by(RelationshipEvent.created_at.desc()).limit(26)))
        if len(candidates) > 25:
            return {}
        candidates = [item for item in candidates if _explicit_identity_reference(record.relationship_statement, item.person_label)]
        basis = "explicit_reference"
    elif implicit_subject(record) or re.fullmatch(r"그 (?:형|누나|언니|친구|선배|동료)", record.person_label):
        if _ambiguous_conversation_reference(db, message.user_id, message, record.person_label, now):
            return {}
        previous = _previous_user_message(db, message)
        if previous is None:
            return {}
        candidates = list(db.scalars(select(RelationshipEvent).where(RelationshipEvent.user_id == message.user_id,
            RelationshipEvent.message_id == previous.id).limit(9)))
        basis = "conversation_reference"
    else:
        return {}
    if not candidates or len(candidates) > 8:
        return {}
    roots, valid = set(), []
    for parent in candidates:
        view = relationship_identity_view(db, message.user_id, parent, now)
        if view is None or parent.identity_kind != record.identity_kind or len(view["event_ids"]) >= 8:
            return {}
        roots.add(view["anchor_id"])
        valid.append(parent)
    if len(roots) != 1:
        return {}
    parent = max(valid, key=lambda item: (item.created_at, str(item.id)))
    parent_message = _identity_source(db, message.user_id, parent, now)
    if parent_message.created_at >= message.created_at:
        return {}
    if basis == "conversation_reference" and ((not implicit_subject(record) and not view["anchor_label"].endswith(record.person_label[2:]))
            or not _single_reference(message, record.person_label) or not _single_reference(parent_message, parent.person_label)):
        return {}
    return {"identity_link": dict(version="relationship-reference-v1", parent_event_id=str(parent.id),
        parent_message_id=str(parent.message_id), source_sha256=sha256(message.content.encode()).hexdigest(),
        parent_source_sha256=sha256(parent_message.content.encode()).hexdigest(), basis=basis)}
