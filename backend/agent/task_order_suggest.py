"""Declared task references and dependencies; the model, not this module, orders them."""
import re


def inventory(question):
    """Bounded explicit lists only. Names are exact source slices, not identities."""
    found=[]
    for match in re.finditer(r'(?:^|[.!?\n])\s*(?:작업|(?:해야\s*)?할\s*일)(?:은|는|\s*:)\s*([^.!?\n]+)',question):
        body=match[1]
        body=re.sub(r'(?:이야|이에요|입니다|이다)\s*$','',body)
        parts=list(re.finditer(r'[^,;]+',body))
        if not 2<=len(parts)<=12:continue
        items=[]
        for part in parts:
            label=part[0].strip()
            if not 1<=len(label)<=80:return None
            start=match.start(1)+part.start()+len(part[0])-len(part[0].lstrip())
            items.append(dict(ref=len(items),label=label,start=start,end=start+len(label)))
        if len({i['label'] for i in items})!=len(items):return None
        found.append(items)
    if len(found)!=1:return None
    items=found[0];edges=[]
    # An unambiguous head is an utterance-local reference, never an Object alias.
    heads=[i['label'].split()[0] for i in items]
    variants={i['ref']:[i['label'],*([heads[i['ref']]] if len(i['label'].split())>1 and heads.count(heads[i['ref']])==1 else [])] for i in items}
    for sentence in re.finditer(r'[^.!?\n]+[.!?]?',question):
        text=sentence[0]
        if not re.search(r'(?:뒤|후|앞|전)(?:에|로)?\s',text):continue
        if re.search(r'만약|가정|친구|[?"“”]|하지\s*마|않|아니',text):return None
        matched=[]
        for later in items:
            for earlier in items:
                if later is earlier:continue
                a=r'(?<![\w])(?:'+'|'.join(re.escape(v) for v in variants[later['ref']])+')'
                b=r'(?<![\w])(?:'+'|'.join(re.escape(v) for v in variants[earlier['ref']])+')'
                if re.search(a+r'(?:은|는|이|가|을|를)?\s*'+b+r'\s*(?:뒤|후)(?:에|로)?\s',text):
                    matched.append((earlier['ref'],later['ref']))
                if re.search(a+r'(?:은|는|이|가|을|를)?\s*'+b+r'\s*(?:앞|전)(?:에|으로)?\s',text):
                    matched.append((later['ref'],earlier['ref']))
        if not matched:return None
        for before,after in matched:
            row=dict(before=before,after=after,quote=text.strip())
            if row not in edges:edges.append(row)
    if not edges:return None
    return dict(tasks=items,dependencies=edges,scope='reported_dependencies_only',duration='unknown')


def validate(order,question):
    data=inventory(question)
    if data is None:raise ValueError('task_order_source_unavailable')
    if order is None or any(type(i) is not int for i in order) or sorted(order)!=list(range(len(data['tasks']))):
        raise ValueError('task_order_not_permutation')
    positions={ref:index for index,ref in enumerate(order)}
    if any(positions[e['before']]>=positions[e['after']] for e in data['dependencies']):
        raise ValueError('task_order_dependency_conflict')
    return data


def render(order,question):
    data=validate(order,question)
    action=' → '.join(data['tasks'][ref]['label'] for ref in order)+' 순서로 진행하는 것을 제안해요.'
    reason='말씀하신 선행 조건 '+ ' / '.join(dict.fromkeys(e['quote'] for e in data['dependencies']))
    reason+='에 맞춘 순서예요. 실제 소요 시간·수행 능력·마감 내 완료는 확인하지 않았고, 실행 승인이나 완료 보고가 아니에요. '
    return action,reason,''
