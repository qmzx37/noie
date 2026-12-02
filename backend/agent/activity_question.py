"""Source-bound task clarification, without model wording or execution authority."""
import re
from typing import Literal
from agent.lv4.schemas import ContractModel


def has_explicit_task_inventory(question):
    """A bounded declared list can disprove missing tasks, never authorize an order."""
    for clause in re.split(r'[.!?\n]', question):
        match = re.fullmatch(r'\s*(?:작업|(?:해야\s*)?할\s*일)(?:은|는|\s*:)\s*(.+)', clause)
        if match is None:
            continue
        items = [item.strip() for item in re.split(r'[,、;]', match[1])]
        if 2 <= len(items) <= 12 and all(1 <= len(item) <= 80 for item in items):
            return True
    return False


class ActivityQuestion(ContractModel):
    missing: Literal['task_list']

    def render(self, question):
        from agent.activity_comparison import categories
        from agent.behavior_schemas import BehaviorContext
        from agent.behavior_specialist import BehaviorSpecialist
        if 'planning' not in categories(question):
            raise ValueError('activity_question_purpose_unconfirmed')
        actions=BehaviorSpecialist().analyze(BehaviorContext(current_utterance=question)).behaviors
        if len({a.action for a in actions})>=2 or has_explicit_task_inventory(question):
            raise ValueError('activity_question_tasks_already_supplied')
        return '순서를 정할 작업과 마감·선행 조건을 알려주실래요?'
