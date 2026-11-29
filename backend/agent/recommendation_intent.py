"""현재 자신의 의사만 읽는 제한된 계약. 승인/실행 권한이나 영구 선호를 만들지 않습니다."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Attitude:
    operation: str
    kind: str
    quote: str


def operation_attitudes(question, vocabulary):
    from agent.lv4.recommendation_specialist import _context_clauses
    subjects=tuple(word for words in vocabulary.values() for word in words)
    result={}
    for clause in _context_clauses(question,nominal_subjects=subjects):
        if re.search(r'["“”‘’?？]|만약|가정|라면|다면|거라면|뜻은아니',clause):continue
        for operation,words in vocabulary.items():
            for word in words:
                for match in re.finditer(re.escape(word)+r'(?:는|은|를|을)?',clause):
                    tail=clause[match.end():]
                    kind=None
                    if re.match(r'하지마|하지말|하지않|안할|원치않|원하지않|말고',tail):kind='forbid'
                    elif re.match(r'(?:검토|비교)해도괜찮|해도괜찮|해도돼|(?:검토|비교)해볼|할래',tail):kind='allow'
                    elif re.match(r'하고싶|원해|선호해|좋아',tail):kind='prefer'
                    elif re.match(r'싫|별로|선호하지않|좋아하지않',tail):kind='avoid'
                    if kind:result[operation]=Attitude(operation,kind,clause)
    return result


def forbidden(question,vocabulary):
    return {operation for operation,item in operation_attitudes(question,vocabulary).items() if item.kind=='forbid'}
