"""Bounded predicate/subject/modality grammar, shared by routing and candidate verification.

No object name or test sentence is special-cased. Unsupported clauses stay unknown.
"""
import re
from agent.thing_report_schemas import Fact,ReportPayload

# Semantic predicate families, not a list of complete accepted sentences.
PREDICATES=(
    ('purchase_intent','wish',r'(?:사고|구매하고)\s*싶'),
    ('purchase_intent','plan',r'(?:살|구매할)\s*(?:예정|계획)'),
    ('ownership','not_owns',r'(?:내\s*(?:것|소유)(?:이|가)?\s*아니|소유하지\s*않)'),
    ('ownership','owns',r'(?:내\s*(?:것|소유)(?:이야|예요|입니다)|소유하고\s*있)'),
    ('purchase','bought',r'(?:샀|구매했|구입했)'),
    ('usage','not_using',r'(?:사용하지\s*않|쓰지\s*않|안\s*쓰고)'),
    ('usage','using',r'(?:사용하고\s*있|쓰고\s*있)'),
    ('condition','broken',r'고장\s*(?:났|나\s*있)'),
    ('condition','working',r'(?:정상(?:적으로)?\s*(?:작동|동작)|잘\s*작동)'),
    ('repair','repaired',r'수리(?:했|받았|를\s*마쳤)'),
    ('disposition','sold',r'(?:팔았|판매했)'),
    ('disposition','disposed',r'(?:처분했|폐기했|버렸)'),
    ('evaluation','negative',r'(?:불편|불만족|실망)(?:했|해|스럽)|마음에\s*안\s*들'),
    ('evaluation','positive',r'(?<!불)(?:만족)(?:했|해|스러)|마음에\s*들'),)


def parse(text):
    facts=[]
    if not isinstance(text,str) or len(text)>2000:return None
    clauses=[];cursor=0
    for boundary in re.finditer(r'[.!?。\n]|하지만|반면|그러나|그리고|지만|는데',text):
        if text[cursor:boundary.start()].strip():clauses.append((cursor,boundary.end()))
        cursor=boundary.end()
    if text[cursor:].strip():clauses.append((cursor,len(text)))
    if len(clauses)>8:return None
    speaker='self'
    for start,end in clauses:
        raw=text[start:end]
        # Questions, hypothetical and unbound quoted propositions are not events.
        if re.search(r'[?？]|(?:하면|라면|다면|했으면|났으면|을까|할까|나요|인가요|아닐까)|(?:추측|생각해|것\s*같)',raw):continue
        hearsay=bool(re.search(r'(?:들었|말했|말하더|라고\s*했)',raw))
        if re.search(r'["“”「」]',raw) and not hearsay:continue
        if re.search(r'(?:나는|내가|저는|제가)',raw):speaker='self'
        if hearsay or re.search(r'(?:친구|가족|동료|타인)(?:가|의|는|에게)',raw):speaker='other'
        subject=speaker
        for facet,value,pattern in PREDICATES:
            match=re.search(pattern,raw)
            if match is None:continue
            if facet!='purchase_intent' and re.search(r'내일|다음\s*(?:주|달|번)|앞으로',raw):continue
            # Contradiction applies to the predicate, not a neighboring object name.
            tail=raw[match.end():]
            ending=re.sub(r'(?:하지만|반면|그러나|그리고|지만|는데)$','',tail.strip().rstrip('.!。')).strip()
            finite=r'(?:어|어요|었어|었어요|요|다|해|해요|합니다|습니다|네요|네|야|이야|이에요|예요|입니다)?'
            reported=r'(?:다|다고|다는)\s*(?:들었|말했|말하더|했)(?:어|어요|습니다|라)?'
            if not re.fullmatch(reported if hearsay else finite,ending):continue
            if re.match(r'\s*(?:지\s*않|것은\s*아니|건\s*아니|다는\s*말은\s*아니)',tail):continue
            if facet!='purchase_intent' and re.search(r'(?:안\s*|못\s*)$',raw[:match.start()]):continue
            temporal='future' if facet=='purchase_intent' else 'current' if re.search(r'(?:지금|현재|요즘)|(?:하고\s*있|쓰고\s*있|나\s*있)',raw) else 'past'
            if facet=='ownership' and not re.search(r'(?:어제|예전|과거|그때)',raw):temporal='current'
            reason=re.search(r'([^,;]+?)\s*때문에',raw)
            purpose=re.search(r'(?:목적은|용도는)\s*([^,;.]+)',raw)
            data=dict(facet=facet,value=value,subject=subject,basis='hearsay' if hearsay else 'direct',temporal=temporal,
                span=dict(start=start,end=end))
            if facet=='evaluation' and reason:
                data['reason']=dict(start=start+reason.start(1),end=start+reason.end(1))
            if purpose:data['purpose']=dict(start=start+purpose.start(1),end=start+purpose.end(1))
            facts.append(Fact.model_validate(data))
    if not facts or len(facts)>8:return None
    return ReportPayload(facts=tuple(facts))


def verify(text,payload):
    parsed=parse(text)
    if parsed is None or parsed!=ReportPayload.model_validate(payload):raise ValueError('thing_report_not_supported_by_source')
    return parsed
