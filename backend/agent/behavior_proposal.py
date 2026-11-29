"""Existing short proposal grammar, shared without any publication authority."""
import re

def short_behavior_proposal(text):
    from agent.behavior_schemas import BehaviorContext
    from agent.behavior_specialist import BehaviorSpecialist
    value=' '.join(text.split())
    if value in {'쉬어볼까요?','잠시 쉬어볼까요?','잠깐 쉬어볼까요?'}:return True
    endings=('해볼까요?',' 실행 여부를 확인해볼까요?',
        '을 완료하지 않았어요. 먼저 확인해볼까요?','을 실행하지 않았어요. 직접 선택할 수 있어요.')
    for ending in endings:
        if not value.endswith(ending):continue
        name=value[:-len(ending)].strip()
        if ending=='해볼까요?':
            for prefix in ('먼저 ','가볍게 ','짧게 '):name=name.removeprefix(prefix)
            duration=re.fullmatch(r'[1-9][0-9]*(?:분|시간) (.+)',name)
            if duration:name=duration[1]
        analysis=BehaviorSpecialist().analyze(BehaviorContext(current_utterance=name+'할까?'))
        if (len(analysis.behaviors)==1 and analysis.behaviors[0].status=='candidate'
                and name in {analysis.behaviors[0].action,analysis.behaviors[0].action+'을',analysis.behaviors[0].action+'를'}
                and analysis.behaviors[0].evidence.summary==name+'할까'):return True
    return False
