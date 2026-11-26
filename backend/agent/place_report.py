"""Bounded locative clauses: time, subject, assertion and transition stay separate."""
from dataclasses import dataclass, replace
import re

from memory_privacy import automatic_memory_allowed

# SQL discovery is only a bounded prefilter, never evidence of a location.
PLACE_REPORT_CUES = ('지금', '현재', '이제', '있', '도착', '나왔')
_LABEL = r'[가-힣A-Za-z0-9][가-힣A-Za-z0-9 _-]{0,59}?'
_SELF = re.compile(r'(?:나는|내가|나|저는|제가)\s+')
_TIME = re.compile(r'(?P<word>지금|현재|이제|방금|아까|어제|예전|내일|모레|앞으로)(?:은|는)?\s+')
_PAST = {'아까', '어제', '예전'}
_FUTURE = {'내일', '모레', '앞으로'}
_DECLARATIVE = r'(?:어(?:요)?|다|습니다)'
_COPULA = r'(?:이야|야|이에요|예요|이다|입니다)'
_BOUNDARY = re.compile(r'[,;]\s*|[.!]\s+|(?<=는데)\s+|(?<=지만)\s+')
_CONTRAST = re.compile(rf'(?P<excluded>{_LABEL})(?:이|가)\s+아니라\s+(?P<positive>.+)')
_INVALID_LABEL = re.compile(r'(?:^|\s)(?:안|못|친구|엄마|아빠|그|그녀)(?:\s|$)|(?:이|가|는|은|만|도|의|라고|라는|에서|에)\s|아니|않|가정|만약')


@dataclass(frozen=True)
class PlaceReport:
    place: str
    change: str
    activity: str | None = None
    temporal: str = 'current'
    affirmed: bool = True
    classification_required: bool = False
    excluded_places: tuple[str, ...] = ()

    def context(self):
        if self.temporal != 'current' or not self.affirmed:
            return None
        return dict(version='context-v1', change=self.change, place=self.place, activity=self.activity)


def _label(value):
    return (value is not None and re.fullmatch(_LABEL, value) is not None
        and value not in {'거기', '저기', '여기', '그 장소', '이곳', '그곳', '저곳'}
        and _INVALID_LABEL.search(value) is None)


def _clause(text):
    text = text.strip().rstrip('.!').strip()
    speaker = _SELF.match(text)
    if speaker:
        text = text[speaker.end():]
    time = _TIME.match(text)
    temporal = 'current'
    if time:
        word = time['word']
        temporal = 'past' if word in _PAST else 'future' if word in _FUTURE else 'current'
        text = text[time.end():]
        if not speaker:
            second = _SELF.match(text)
            if second:
                text = text[second.end():]
    contrast = _CONTRAST.fullmatch(text)
    excluded = None
    if contrast:
        excluded = contrast['excluded']
        if not _label(excluded):
            return None
        text = contrast['positive']

    # Case particles bind the target; conjugation belongs to the predicate, not to labels.
    forms = (
        ('present', rf'(?P<place>{_LABEL})에서\s+(?P<activity>{_LABEL})\s+중{_COPULA}', True, False),
        ('present', rf'(?P<place>{_LABEL})에\s+있{_DECLARATIVE}', True, False),
        ('present', rf'(?P<place>{_LABEL})에\s+(?:없{_DECLARATIVE}|안\s+있{_DECLARATIVE}|있지\s+않(?:아(?:요)?|다|습니다))', False, False),
        ('present', rf'(?P<place>{_LABEL})에\s+도착했{_DECLARATIVE}', True, False),
        ('left', rf'(?P<place>{_LABEL})에서\s+나왔{_DECLARATIVE}', True, False),
        ('present', rf'(?P<place>{_LABEL}){_COPULA}', True, True),
        ('historical', rf'(?P<place>{_LABEL})에\s+있었(?:{_DECLARATIVE}|는데|지만)', True, False),
        ('future', rf'(?P<place>{_LABEL})에\s+있을\s+거(?:야|예요)', True, False),
    )
    for change, pattern, affirmed, needs_classification in forms:
        match = re.fullmatch(pattern, text)
        if match is None:
            continue
        place, activity = match['place'], match.groupdict().get('activity')
        if not _label(place) or (activity is not None and not _label(activity)) or place == excluded:
            return None
        if needs_classification and time is None:
            return None
        if change == 'historical':
            if time and temporal != 'past':
                return None
            temporal = 'past'
        elif change == 'future':
            temporal = 'future'
        # Arrival without a past/future qualifier is a fresh user report, not GPS proof.
        return PlaceReport(place, change, activity, temporal, affirmed, needs_classification,
            (excluded,) if excluded else ())
    return None


def parse_place_report(source: str) -> PlaceReport | None:
    """Classify clauses; only context() can project an affirmative current assertion."""
    if not automatic_memory_allowed(source) or any(mark in source for mark in ('"', "'", '“', '”', '‘', '’', '`', '>', '?')):
        return None
    parts = [part for part in _BOUNDARY.split(source.strip()) if part.strip()]
    if not 1 <= len(parts) <= 4:
        return None
    clauses = [_clause(part) for part in parts]
    if any(clause is None for clause in clauses):
        return None
    if len(clauses) == 1:
        return clauses[0]
    current = [clause for clause in clauses if clause.temporal == 'current']
    if len(current) != 1 or any(clause.temporal != 'past' for clause in clauses if clause is not current[0]):
        return None
    previous = tuple(clause.place for clause in clauses if clause.temporal == 'past' and clause.place != current[0].place)
    return replace(current[0], excluded_places=tuple(dict.fromkeys((*current[0].excluded_places, *previous))))
