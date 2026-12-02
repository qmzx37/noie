"""Source-bound task clarification, without model wording or execution authority."""
from typing import Literal
from agent.lv4.schemas import ContractModel


class ActivityQuestion(ContractModel):
    missing: Literal['task_list']

    def render(self, question):
        from agent.activity_comparison import categories
        from agent.behavior_schemas import BehaviorContext
        from agent.behavior_specialist import BehaviorSpecialist
        if 'planning' not in categories(question):
            raise ValueError('activity_question_purpose_unconfirmed')
        actions=BehaviorSpecialist().analyze(BehaviorContext(current_utterance=question)).behaviors
        if len({a.action for a in actions})>=2:
            raise ValueError('activity_question_tasks_already_supplied')
        return '순서를 정할 작업과 마감·선행 조건을 알려주실래요?'
