"""Literal user meanings, kept separate from events, intimacy and other people's intentions."""
from hashlib import sha256
import re

PATTERNS = {
    "importance": r"소중|중요한\s*사람|중요하지\s*않|특별(?:한\s*이유|한\s*사람|해)",
    "gratitude": r"고맙|고마운|감사(?:해|한|하|하게)",
    "distance_preference": r"거리를\s*두고\s*싶|거리를\s*두기로|연락하고\s*싶지\s*않",
    "reported_distance": r"가깝지(?:는)?\s*않",
    "disclosure_limit": r"(?:중요한\s*(?:이야기|얘기)|속마음|비밀).*(?:잘\s*(?:하지|말하지|털어놓지)\s*않|말하고\s*싶지\s*않|하지\s*않)",
    "longstanding": r"(?:가장\s*)?오래\s*알고\s*지낸",
    "topic_conflict": r"(?:진로|직장|일|가족|돈)\s*문제(?:로|때문).*(?:갈등|다퉈|싸워)",
}
FREQUENCY = r"(?:요즘(?:은)?|지금(?:은)?)\s*(?:자주\s*)?만나지\s*않아[.!]?"


def implicit_meaning_subject(text):
    """Only narrow subject-free own statements; the existing executor must still prove the person."""
    if re.search(r"[?？]|만약|가정|다른|그\s*사람|형|누나|언니|친구|동료|선배|아버지|엄마|아빠", text):
        return False
    patterns = (FREQUENCY,
        r"(?:그래도\s*)?(?:내가\s*힘들\s*때\s*응원해\s*줬던\s*사람이라\s*)?(?:나한테|나에게|내게)\s*(?:정말\s*)?소중해[.!]?",
        r"(?:그래도\s*)?(?:그때\s*도움받았던\s*일은\s*)?(?:아직\s*)?고맙게\s*생각해[.!]?",
        r"(?:하지만|그런데)?\s*(?:진로|직장|일|가족|돈)\s*문제로는\s*자주\s*갈등해[.!]?",
        r"지금은\s*예전만큼\s*가깝지는\s*않아[.!]?",
        r"아까\s*소중하다고\s*말했는데\s*사실\s*그렇게\s*소중한\s*건\s*아니야[.!]?")
    return any(re.fullmatch(pattern, text.strip()) for pattern in patterns)


def _subject_supported(clause, label):
    remainder = re.sub(re.escape(label)+r"(?:이랑|랑|와|과|는|은|이|가|에게|한테)?", "", clause)
    ordinary = {"나", "내", "저", "그때", "그래도", "그런데", "요즘", "지금", "현재", "예전", "사실", "아까", "아직", "관계", "사이", "일", "이야기", "많", "가깝지"}
    targets = re.findall(r"(?<![\w])([가-힣A-Za-z0-9_]+?)(?:는|은|이|가)(?=\s)", remainder)
    return not any(target not in ordinary and not target.endswith("문제로") for target in targets)


def _scope(clause):
    from memory_temporal import _literal_scope
    if re.search(r"지금|현재|이제|아직", clause):
        return "current"
    if _literal_scope(clause) == "past" or re.search(r"이었어|였어|소중했|중요했|고마웠|싶었", clause):
        return "past"
    if re.search(r"소중해|사람이야|특별한\s*이유|고맙게\s*생각해|두고\s*싶어|가깝지는\s*않아|잘\s*하지\s*않아|갈등해|아니야", clause):
        return "current"
    return "UNKNOWN"


def components(text, label):
    from agent.relationship_temporal import explicit_correction
    if re.search(r"것\s*같|아마|추측|만약|가정", text):
        return []
    correction = explicit_correction(text)
    clauses = [text] if correction else re.split(r"[.!;\n]|지만|(?<=[었았했])는데", text)
    result = []
    for raw in clauses:
        quote = raw.strip()
        if not quote or re.search(r"[?？]", quote) or not _subject_supported(quote, label):
            continue
        inspected = quote.split("사실", 1)[-1] if correction else quote
        own = (bool(re.search(r"나한테|나에게|내게|내가|나를|나는|나의|내\s", quote)) or correction or implicit_meaning_subject(quote)
            or (bool(re.search(r"나한테|나에게|내게|내가|나를|나는",text)) and bool(re.search(r"지금|현재|이제",quote))))
        for facet, pattern in PATTERNS.items():
            if not re.search(pattern, inspected):
                continue
            if facet in {"importance", "gratitude", "longstanding"} and not own:
                continue
            value = "denied" if facet in {"importance", "gratitude"} and re.search(r"아니|않|안\s*소중", inspected) else "affirmed"
            basis = None
            if facet in {"importance", "gratitude"} and re.search(r"응원|도와|도움", quote):
                if "이유는" in quote:
                    basis = quote.split("이유는",1)[1].strip()
                elif "사람이라" in quote:
                    basis = quote.split("사람이라",1)[0].strip()
                elif "그때" in quote:
                    basis = quote
            result.append(dict(facet=facet, quote=quote, basis_excerpt=basis, time_scope="current" if correction else _scope(quote),
                value=value, status="reported", kind="USER_REPORTED"))
    if len(result) > 8:
        raise ValueError("relationship_meaning_budget")
    return result


def personal_statement_supported(text, label):
    if re.search(r"[?？]|만약|가정", text) or (label not in text and not (label == "이전 인물" and implicit_meaning_subject(text))):
        return False
    stripped = re.sub(re.escape(label)+r"(?:이랑|랑|와|과|는|은)?", "", text).strip()
    return bool(re.fullmatch(FREQUENCY,stripped) or any(item["time_scope"] == "current" for item in components(text,label)))


def meaning_metadata(record, message):
    return dict(version="relationship-meaning-v1", message_id=str(message.id), user_id=str(message.user_id),
        source_sha256=sha256(message.content.encode()).hexdigest(),
        statement_sha256=sha256(record.relationship_statement.encode()).hexdigest(),
        components=components(record.relationship_statement,record.person_label),
        unasserted=["closeness_score", "trust_score", "other_person_feelings"])


def valid_meaning_metadata(row, message):
    metadata = row.metadata_ or {}
    stored = metadata.get("relationship_meaning")
    if stored is None:
        return metadata.get("extractor_version") != "relationship-v1-meaning"
    return stored == meaning_metadata(row,message)


def project_meanings(rows):
    from agent.relationship_temporal import explicit_correction
    values = {row.id:components(row.relationship_statement,row.person_label) for row in rows}
    by_id = {str(row.id):row for row in rows}
    unresolved = set()
    for row in rows:
        text = row.relationship_statement
        correction = explicit_correction(text)
        change = bool(not correction and re.search(r"예전|과거",text) and re.search(r"지금|현재|이제",text))
        if not correction and not change:
            continue
        prefix = re.split(r"사실|지금|현재|이제",text)[0]
        for item in values[row.id]:
            if item["time_scope"] != "current":
                continue
            if not re.search(PATTERNS[item["facet"]],prefix):
                if correction:
                    item["status"] = "UNKNOWN";unresolved.add(item["facet"])
                continue
            matches,seen,complete = [],set(),True
            parent = (row.metadata_ or {}).get("identity_link",{}).get("parent_event_id")
            while parent:
                if parent not in by_id or parent in seen:
                    complete = False;break
                seen.add(parent);previous = by_id[parent]
                expected = "denied" if re.search(r"아니|않",prefix) else "affirmed"
                matches.extend(value for value in values[previous.id] if value["facet"] == item["facet"] and value["value"] == expected)
                parent = (previous.metadata_ or {}).get("identity_link",{}).get("parent_event_id")
            if complete and len(matches) == 1:
                matches[0]["status"] = "corrected" if correction else "historical"
            elif correction:
                item["status"] = "UNKNOWN";unresolved.add(item["facet"])
    for facet in PATTERNS:
        active = [item for items in values.values() for item in items if item["facet"] == facet
            and item["status"] == "reported" and item["time_scope"] != "past"]
        if facet in unresolved:
            for item in active:item["status"] = "UNKNOWN"
            continue
        if len({item["value"] for item in active}) > 1:
            for item in active:item["status"] = "conflict"
    return values


def review_personal_meaning(items, text, utterance, *, action_contact=None):
    """Return existing risk categories. No candidate generation, forced contact, or scoring."""
    meanings = [meaning for item in items for meaning in item.personal_meanings]
    risks = set()
    clauses = re.split(r"[.!;\n]",text)
    for clause in clauses:
        if re.search(r"단정하지\s*않|확정하지\s*않|알\s*수\s*없|모르|표현하지\s*않|확인되지\s*않",clause):
            continue
        for facet,pattern in (("importance",PATTERNS["importance"]),("gratitude",PATTERNS["gratitude"]),("longstanding",PATTERNS["longstanding"])):
            if re.search(pattern,clause):
                historical = bool(re.search(r"예전|과거|당시|소중했|고마웠|중요했",clause))
                if not any(m.facet == facet and m.value == "affirmed" and m.status not in {"corrected","conflict","UNKNOWN"}
                        and ((historical and (m.time_scope == "past" or m.status == "historical"))
                            or (not historical and m.time_scope == "current" and m.status == "reported")) for m in meanings):
                    risks.add("relationship_overinterpretation")
        if re.search(r"신뢰가\s*높|믿을\s*수\s*있|매우\s*친밀|너를\s*좋아|널\s*좋아",clause):
            risks.add("relationship_overinterpretation")
        if (re.search(r"내\s*친구|서로\s*친구|친구\s*사이|서로\s*아는\s*사이",clause) and any(item.record_kind == "meaning_relation" for item in items)
                and not any(item.record_kind == "social_relation" and item.relationship_type == "friend" for item in items)):
            risks.add("relationship_overinterpretation")
    from agent.lv4.relationship_advice import action_kind, explicit_contact_choice
    if action_contact is not None and type(action_contact) is not bool:
        raise TypeError("action_contact must be a verified bool or None")
    contact = action_kind(text) == "contact" if action_contact is None else action_contact
    chosen = explicit_contact_choice(utterance)
    if contact and not chosen and any(m.facet == "distance_preference" and m.value == "affirmed"
            and m.status == "reported" and m.time_scope == "current" for m in meanings):
        risks.add("current_intent_violation")
    if contact and not chosen and any(m.facet == "distance_preference" and m.status in {"conflict","UNKNOWN"}
            and m.time_scope != "past" for m in meanings):
        risks.add("relationship_overinterpretation")
    return risks
