"""Bounded interpretations of original reports, never a current-person truth or event clock."""
from hashlib import sha256
from datetime import timezone
import re


def explicit_correction(text):
    return bool(not re.search(r"[?？]|만약|가정", text) and re.search(
        r"(?:말했|얘기했|표현했|정정|다고\s*했).*(?:사실|잘못|정정).*(?:아니|잘못|정정)|잘못\s*말했|정정할게", text))


def explicit_unknown_state(text):
    return bool(re.fullmatch(r"(?:(?:그런데|근데)\s+)?(?:지금|현재)(?:은|는)?\s+얼마나\s+친한지는\s+(?:나도\s+)?(?:잘\s+)?모르겠(?:어|어요)[.!]?", text.strip()))


def implicit_subject(record):
    if record.person_label != "이전 인물" or record.identity_kind != "temporary":
        return False
    source = getattr(record, "relationship_statement", getattr(record, "summary", "")).strip()
    from agent.relationship_meaning import implicit_meaning_subject
    if implicit_meaning_subject(source):
        return True
    if explicit_unknown_state(source) or re.fullmatch(
            r"그\s+사람(?:이랑|과)\s+(?:요즘\s+)?(?:친해졌|다퉜|화해했)(?:어|어요)[.!]?", source):
        return True
    if re.fullmatch(r"예전에는\s*친했는데\s*지난주에\s*다퉜어[.!]?", source):
        return True
    if re.search(r"[?？]|만약|가정|친구|형|누나|언니|동료|선배|사람", source):
        return False
    return bool(re.fullmatch(r"(?:(?:어제|오늘|아까|방금|지난\s*주(?:에)?)\s*)?(?:화해했|싸웠|다퉜|연락했)(?:어|어요|다)[.!]?", source)
        or (explicit_correction(source) and re.search(r"친하|사이가", source))
        or re.fullmatch(r"예전에는\s*친했는데\s*지금은\s*연락하지\s*않아[.!]?", source))


def report_interpretation(record):
    from memory_temporal import _literal_scope
    text = record.relationship_statement
    correction = explicit_correction(text)
    change = bool(not correction and re.search(r"예전|과거|전에는", text)
        and re.search(r"지금|현재|이제", text) and re.search(r"는데|지만", text))
    inference = bool(re.search(r"것\s*같|생각해|아마|추측|느낌", text))
    tail = re.split(r"사실|지금(?:은)?|현재(?:는)?|이제(?:는)?", text)[-1] if correction or change else text
    negative = bool(re.search(r"서먹|사이가\s*안\s*좋|친한\s*건\s*아니", tail))
    positive = bool(re.search(r"친해|친했|친하|사이가\s*좋|잘\s*지내", tail))
    polarity = "negative" if negative else "positive" if positive else "unknown"
    if explicit_unknown_state(text):
        kind, polarity = "state_report", "unknown"
    elif inference:
        kind, polarity = "user_inference", "unknown"
    elif correction:
        kind = "correction"
    elif change:
        kind = "change"
    elif re.search(r"화해했|이야기하고\s*풀었", text):
        kind, polarity = "reconciliation_event", "unknown"
    elif re.search(r"싸웠|다퉜", text):
        kind, polarity = "conflict_event", "unknown"
    elif record.record_kind in {"relationship_state", "social_relation"}:
        kind = "state_report"
    else:
        kind, polarity = "experience", "unknown"
    markers = re.findall(r"\d{4}-\d{2}-\d{2}|\d+\s*(?:개월|달|주|일|년)\s*전|지난\s*주|어제|오늘|아까|방금|예전(?:에는)?|요즘|지금|현재|이제", text)
    scope = _literal_scope(text)
    if change or correction or re.search(r"지금|현재|요즘|이제|오늘", tail):
        scope = "current"
    elif re.search(r"지난\s*주|\d+\s*(?:개월|달|주|일|년)\s*전", text):
        scope = "past"
    return dict(kind=kind, polarity=polarity, scope=scope, markers=markers[:6],
        occurred_at=None, actual_reported_at=None, chronology_known=False)


def temporal_metadata(record, message):
    if message.created_at is None or message.created_at.utcoffset() is None:
        raise ValueError("relationship_report_time_unknown")
    return dict(version="relationship-temporal-v1", source_sha256=sha256(message.content.encode()).hexdigest(),
        statement_sha256=sha256(record.relationship_statement.encode()).hexdigest(),
        message_recorded_at=message.created_at.astimezone(timezone.utc).isoformat(), **report_interpretation(record))


def valid_temporal_metadata(row, message):
    metadata = row.metadata_ or {}
    stored = metadata.get("relationship_temporal")
    if metadata.get("extractor_version") in {"relationship-v1-temporal", "relationship-v1-meaning"} and stored is None:
        return False
    return stored is None or stored == temporal_metadata(row, message)


def project_history(db, rows):
    """Rows have already passed identity/source/authority checks and belong to ONE anchor."""
    facts = {row.id:report_interpretation(row) for row in rows}
    corrected, historical = set(), set()
    resolved = []
    for row in rows:
        fact = facts[row.id]
        link = (row.metadata_ or {}).get("identity_link", {})
        parent = next((item for item in rows if str(item.id) == link.get("parent_event_id")), None)
        if parent is not None and fact["kind"] in {"correction", "change"} and facts[parent.id]["kind"] == "state_report":
            # Only a linked, unambiguous previous state is superseded. It is never deleted.
            before = re.split(r"사실|지금|현재|이제", row.relationship_statement)[0]
            prior_negative = bool(re.search(r"서먹|안\s*좋|안\s*친|연락하지\s*않", before))
            prior_polarity = "negative" if prior_negative else "positive" if re.search(r"친하|친했|사이가\s*좋", before) else "unknown"
            if prior_polarity != "unknown" and facts[parent.id]["polarity"] == prior_polarity:
                (corrected if fact["kind"] == "correction" else historical).add(parent.id)
                resolved.append(row.id)
    active = [facts[row.id] for row in rows if row.id not in corrected|historical
        and facts[row.id]["kind"] in {"state_report", "correction", "change"} and facts[row.id]["scope"] != "past"]
    polarities = {item["polarity"] for item in active if item["polarity"] != "unknown"}
    events = any(item["kind"] in {"conflict_event", "reconciliation_event"} for item in facts.values())
    unresolved_correction = any(facts[row.id]["kind"] == "correction" and row.id not in resolved for row in rows)
    if unresolved_correction:
        resolution, current = "UNKNOWN", "unknown"
    elif len(polarities) > 1:
        resolution, current = "CONFLICT", "unknown"
    elif corrected:
        resolution, current = "CORRECTED", next(iter(polarities), "unknown")
    elif any(fact["kind"] == "change" for fact in active):
        resolution, current = "EXPLICIT_CHANGE", next(iter(polarities), "unknown")
    elif events:
        resolution, current = "HISTORY_ONLY", "unknown"
    elif active and all(fact["scope"] == "current" for fact in active):
        resolution, current = "REPORTED_CURRENT", next(iter(polarities), "unknown")
    else:
        resolution, current = "UNKNOWN", "unknown"
    return {row.id:dict(temporal_kind=facts[row.id]["kind"], temporal_resolution=resolution,
        current_claim=current, time_markers=facts[row.id]["markers"], chronology_known=False,
        superseded_by_correction=row.id in corrected, historical_report=row.id in historical)
        for row in rows}


def unsupported_relationship_claim(items, text):
    compact = re.sub(r"\s+", "", text)
    if re.search(r"단정하지않|확정하지않|알수없|보고했|말했|이라면|경우에는", compact):
        return False
    polarity = "positive" if re.search(r"사이가좋으니|친하니|친한사이니|관계가회복됐으니", compact) else (
        "negative" if re.search(r"사이가안좋으니|서먹하니", compact) else None)
    if "연락하지않으니" in compact and not any(item.temporal_kind in {"state_report", "change"}
            and not item.historical_report and not item.superseded_by_correction
            and re.search(r"지금(?:은)?\s*연락하지\s*않", item.summary) for item in items):
        return True
    if re.search(r"너를싫어|널싫어|상대는.*(?:분명|확실).*싫어", compact):
        return bool(items)
    return bool(polarity and any(item.current_claim != polarity or item.temporal_resolution in {
        "UNKNOWN", "CONFLICT", "HISTORY_ONLY"} for item in items))
