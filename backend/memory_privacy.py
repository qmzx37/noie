"""Memory 승격/자동 재사용 정책입니다. 원문 삭제나 완전한 개인정보 탐지기가 아닙니다."""

import math
import re
import unicodedata
from enum import StrEnum

MEMORY_PRIVACY_POLICY_VERSION = "memory-privacy-v1"
PRIVACY_BLOCK_REASON = "Blocked by memory privacy policy."


class PrivacyClass(StrEnum):
    STANDARD = "STANDARD"
    SENSITIVE = "SENSITIVE"
    RESTRICTED_SECRET = "RESTRICTED_SECRET"
    THIRD_PARTY_SENSITIVE = "THIRD_PARTY_SENSITIVE"


# 알려진 라벨/진단 표현 안의 짧은 공백·기호만 접습니다. 문장 전체를 붙이지 않습니다.
_PRIVACY_LABELS = (
    "card number", "bank account", "private key", "secret key", "access token",
    "refresh token", "api key", "password", "passwd", "bearer",
    "카드 비밀번호", "비밀번호", "패스워드", "접근 토큰", "갱신 토큰", "시크릿 키",
    "API 키", "토큰", "카드번호", "계좌번호", "진단", "받았다", "받았어",
    "받았습니다", "받았어요", "진단했다",
)
# 일반 검사본은 문장 부호를 유지합니다. credential만 별도 검사본에서 구두점 우회를 검사합니다.
_LABEL_SEPARATOR = r"[\s*_\-]*"
_CREDENTIAL_SEPARATOR = r"[\s\W_]*"
_LABEL_LOOK_ALIKES = {"a": "аα", "c": "с", "e": "е", "i": "іι", "o": "оο",
                     "p": "рρ", "s": "ѕ", "x": "хχ", "y": "у"}


def _label_pattern(label: str, separator: str):
    """알려진 라벨 내부에서만 시각적으로 비슷한 문자와 삽입 기호를 검사합니다."""
    chars = ["[" + re.escape(char + _LABEL_LOOK_ALIKES.get(char, "")) + "]"
             for char in label.casefold() if char != " "]
    return re.compile(r"[`\"']{0,3}" + separator.join(chars) + r"[`\"']{0,3}", re.I)


_NORMALIZED_LABELS = tuple(
    (_label_pattern(label, _LABEL_SEPARATOR), label.casefold())
    for label in sorted(_PRIVACY_LABELS, key=len, reverse=True)
)
_CREDENTIAL_LABELS = tuple((_label_pattern(label, _CREDENTIAL_SEPARATOR), label.casefold())
                          for label in sorted(_PRIVACY_LABELS, key=len, reverse=True))


def normalize_privacy_view(text: str) -> str:
    """검사용 복사본만 정규화합니다. 원문·Evidence·저장 내용은 변경하지 않습니다."""
    # 분해 뒤 결합 표식을 제거해 라벨의 악센트 삽입도 검사합니다. 한글은 다시 조합합니다.
    view = unicodedata.normalize("NFKD", text).casefold()
    # format/combining 문자는 비밀 라벨을 보이지 않게 쪼갤 수 있습니다. 원문에는 적용하지 않습니다.
    view = "".join(char for char in view if unicodedata.category(char) not in {"Cf", "Mn", "Me"})
    view = unicodedata.normalize("NFKC", view)
    for pattern, label in _NORMALIZED_LABELS:
        view = pattern.sub(lambda _match, value=label: value, view)
    return re.sub(r"\s+", " ", view)


# 실제 값 형태 또는 소유/할당 표현을 요구합니다. 단순 '비밀번호 기능 개발'은 차단하지 않습니다.
SECRET_PATTERNS = tuple(re.compile(pattern, re.I) for pattern in (
    # 비밀번호 라벨 안의 공백만 허용합니다. 값 할당/소유 문맥 없이 일반 개발 주제를 차단하지 않습니다.
    r"비\s*밀\s*번\s*호\s*[:=]\s*\S+",
    r"(?:내|나의|사용자의)\s*비\s*밀\s*번\s*호\s*(?:는|은|이|가|is|:|=)\s*\S+",
    r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----",
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}",
    r"\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b",
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
    # private key/토큰도 값 할당이 있을 때만 secret으로 취급합니다.
    r"(?:password|passwd|비밀번호|패스워드|토큰|access[_ -]?token|refresh[_ -]?token|api[_ -]?key|secret[_ -]?key|private[_ -]?key|접근 토큰|갱신 토큰|API 키|시크릿 키)\s*[:=]\s*\S+",
    r"(?:내|나의|사용자의|my)\s*(?:비밀번호|패스워드|password|토큰|access[_ -]?token|refresh[_ -]?token|api\s*(?:키|key)|secret\s*key|private\s*key|시크릿 키|접근 토큰|갱신 토큰)\s*(?:는|은|이|가|is|:|=)\s*\S+",
    r"(?:카드번호|계좌번호|카드 비밀번호|card number|bank account|PIN)\s*(?:는|은|:|=|is)\s*[0-9][0-9 -]{3,}",
    r"(?<!\d)\d{6}-[1-8]\d{6}(?!\d)",
))
# 민감 주제 자체가 아니라 개인의 진단/소속/성향/재정 등을 진술하는 문맥을 찾습니다.
# 동일한 개인 주어 변형을 재사용해 '친구가/친구는'과 가족 진술을 일관되게 처리합니다.
THIRD_PARTY_SUBJECT = (
    r"(?:친구|동료|지인|엄마|아빠|어머니|아버지|남편|아내|형|누나|언니|오빠|동생|가족|그녀|그)"
    r"(?:\s+[A-Za-z가-힣0-9]{1,12})?(?:은|는|이|가|의|에게)"
)
# '친구와 앱 개발'은 개인의 민감 진술 주어가 아닙니다. named subject와 가족만 보완합니다.
PERSON_SUBJECT = r"(?:(?<![가-힣])(?:나는|내가|나에게|내게|사용자는|사용자가|사용자에게)|" + THIRD_PARTY_SUBJECT + r")"
SENSITIVE_PATTERNS = tuple(re.compile(pattern, re.I) for pattern in (
    # 개인의 투약/치료 행위는 진단명 없이도 의료 정보입니다. 개발·공부 주제와 구분합니다.
    PERSON_SUBJECT + r"[^.!?;]{0,45}(?:주사\s*(?:를|을)?\s*맞|약\s*(?:을|를)?\s*(?:먹|복용)|(?:복용|투약|투석|항암|치료)\s*(?:중|받|하고|한다|해))",
    PERSON_SUBJECT + r"[^.!?;]{0,35}(?:인슐린|항우울제|항암제|진통제|수면제)[^.!?;]{0,15}(?:맞|먹|복용|투여)",
    r"\b(?:I|he|she|my friend)\b[^.!?;]{0,45}\b(?:takes?|injects?|receives?)\b[^.!?;]{0,25}\b(?:insulin|medication|antidepressants?|chemotherapy|dialysis)\b",
    # 조사/띄어쓰기 변형도 명시적 진단으로 취급하며 '병원 앱 개발'에는 적용하지 않습니다.
    r"(?:암|당뇨|우울증|조울증|정신질환|HIV|에이즈|질환|병)\s*(?:을|를|이|가|에)?\s*(?:진단\s*(?:을)?\s*받|확진|있어|있다|있습니다|앓|걸렸|치료받|치료 받)",
    PERSON_SUBJECT + r"[^.!?;]{0,30}(?:진단\s*(?:을)?\s*받|확진|정신과 치료|항우울제 복용)",
    # 진단 앱이라는 주제가 아니라 의사가 특정 사람에게 내린 진단만 검사합니다.
    r"(?:의사가|의료진이)[^.!?;]{0,12}(?:나에게|내게|사용자에게|" + THIRD_PARTY_SUBJECT + r")[^.!?;]{0,35}진단(?:했다|했|하였|하셨|을 내렸)",
    PERSON_SUBJECT + r".{0,25}(?:성생활|성적 지향|성관계|동성애자|양성애자|성병|불임|낙태|게이|레즈비언)",
    r"(?:나의|내|사용자의|친구의).{0,10}(?:종교|정치 성향|성적 지향).{0,10}(?:는|은|:|=)",
    PERSON_SUBJECT + r".{0,25}(?:기독교|불교|천주교|이슬람|무신론).{0,15}(?:신자|믿|신봉|이다|이야)",
    # 일반 종교 주제와 실제 믿음 진술을 구분합니다.
    PERSON_SUBJECT + r"[^.!?;]{0,15}종교\s*(?:를|을)?\s*(?:믿|신봉)",
    PERSON_SUBJECT + r".{0,25}(?:정당|민주당|국민의힘|보수|진보).{0,15}(?:지지|성향|당원|투표)",
    PERSON_SUBJECT + r".{0,25}(?:노동조합|노조).{0,15}(?:가입|조합원|소속)",
    r"(?:전과|범죄 이력).{0,10}(?:있|는|:)|" + PERSON_SUBJECT + r".{0,30}(?:유죄 판결|실형|수감|성범죄)",
    r"(?:내|나의|사용자의|친구의|동료의|어머니의|아버지의).{0,12}(?:연봉|월급|부채|대출|잔고|자산|재산).{0,12}\d+[\d,.]*\s*(?:억|만|원|달러)",
    r"(?:내|나의|사용자의|친구의|동료의|어머니의|아버지의).{0,8}주소\s*(?:는|은|:|=).{0,40}(?:로|길|동|번지|호)\s*\d+",
    r"\b(?:I|he|she)\s+(?:have|has|am|is|was diagnosed with).{0,20}(?:diabetes|cancer|HIV|depression|gay|bisexual|Christian|Muslim|union member)",
    r"\b(?:my|his|her)\s+(?:religion|sexual orientation|political affiliation|criminal record|medical diagnosis|bank balance|salary|home address)\s*(?:is|:|=)",
))
THIRD_PARTY = re.compile(THIRD_PARTY_SUBJECT + r"|\b(?:friend|he|she|his|her)\b", re.I)


def classify_memory_text(text: str) -> PrivacyClass:
    """탐지 결과만 반환하며 원문/비밀 값이나 상세 사유를 로그/metadata에 복제하지 않습니다."""
    # 모든 자동/수동/RAG gate가 동일한 검사용 view를 사용합니다.
    view = normalize_privacy_view(text)
    credential_view = view
    for pattern, label in _CREDENTIAL_LABELS:
        credential_view = pattern.sub(lambda _match, value=label: value, credential_view)
    # 소유/할당/값 조건을 계속 요구하므로 비밀번호 관리 앱 같은 주제는 차단하지 않습니다.
    if any(pattern.search(view) or pattern.search(credential_view) for pattern in SECRET_PATTERNS):
        return PrivacyClass.RESTRICTED_SECRET
    # 민감 진술이 없는 별도 문장의 친구 언급만으로 제3자 정보라고 분류하지 않습니다.
    sensitive = False
    for clause in re.split(r"[!?;]|\.(?!\d)", view):
        if any(pattern.search(clause) for pattern in SENSITIVE_PATTERNS):
            if THIRD_PARTY.search(clause):
                return PrivacyClass.THIRD_PARTY_SENSITIVE
            sensitive = True
    if sensitive:
        return PrivacyClass.SENSITIVE
    return PrivacyClass.STANDARD


def automatic_memory_allowed(text: str) -> bool:
    """별도 동의 UX가 없는 v0.1은 sensitive/third-party/secret 자동 승격과 RAG를 허용하지 않습니다."""
    return classify_memory_text(text) == PrivacyClass.STANDARD


def automatic_memory_payload_allowed(payload, *, _depth=0) -> bool:
    """모델에 보낼 JSON 객체의 모든 문자열을 검사합니다. 원본 객체는 변경하지 않습니다."""
    # content 외 kind/summary/metadata/evidence와 향후 보조 필드도 같은 경계를 통과합니다.
    # JSON에 없는 객체/과도한 중첩은 허용하지 않아 검사가 예외로 우회되지 않게 합니다.
    try:
        if _depth > 32:
            return False
        if isinstance(payload, str):
            return automatic_memory_allowed(payload)
        if payload is None or isinstance(payload, (bool, int)):
            return True
        if isinstance(payload, float):
            # NaN/Infinity는 JSON 숫자가 아니므로 허용된 값으로 추측하지 않습니다.
            return math.isfinite(payload)
        if isinstance(payload, (list, tuple)):
            return all(automatic_memory_payload_allowed(value, _depth=_depth + 1) for value in payload)
        if isinstance(payload, dict):
            return all(
                isinstance(key, str) and automatic_memory_allowed(key)
                and automatic_memory_payload_allowed(value, _depth=_depth + 1)
                # password와 값이 별도 JSON key/value로 나뉘어 있어도 할당 문맥을 검사합니다.
                and (not isinstance(value, (str, int, float, bool))
                     or automatic_memory_allowed(f"{key}: {value}"))
                for key, value in payload.items()
            )
        return False
    except Exception:
        # 검사 실패는 전송 거부입니다. 민감한 예외 본문을 로그에 복제하지 않습니다.
        return False


def blocked_memory_decision():
    """기존 completed/should_remember=false 계약을 사용해 privacy 차단의 재시도 loop를 막습니다."""
    from memory_schemas import MemoryExtractionDecision
    return MemoryExtractionDecision(should_remember=False, reason=PRIVACY_BLOCK_REASON,
                                    content="", kind="other", importance=0, confidence=0)


def validate_auto_decision(decision):
    """모델 출력도 authority가 아닙니다. content뿐 아니라 저장될 reason도 다시 검사합니다."""
    # schema에 필드가 추가되더라도 모델에서 생성된 보조 문자열도 공통 검사를 거칩니다.
    if not automatic_memory_payload_allowed(decision.model_dump(mode="json")):
        return blocked_memory_decision()
    return decision
