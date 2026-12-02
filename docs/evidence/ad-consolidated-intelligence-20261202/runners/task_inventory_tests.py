import sys
import unittest
from pathlib import Path
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
sys.path.insert(0,str(R/'backend'))
from agent.activity_question import ActivityQuestion

class Tests(unittest.TestCase):
    def test_original_sufficient_tasks_must_not_be_called_missing(self):
        text='작업은 자료 수집, 분석, 보고서 작성이야. 분석은 자료 수집 뒤에 하고, 보고서는 분석 뒤에 써야 해. 작업 순서를 추천해줘.'
        with self.assertRaisesRegex(ValueError,'tasks_already_supplied'):
            ActivityQuestion(missing='task_list').render(text)

    def test_unseen_labels_same_explicit_inventory_contract(self):
        for text in ('할 일은 표 정리, 검토, 제출이에요. 작업 순서를 추천해줘.',
                     '해야 할 일: 촬영, 녹음. 작업 순서를 추천해줘.'):
            with self.subTest(text=text),self.assertRaisesRegex(ValueError,'tasks_already_supplied'):
                ActivityQuestion(missing='task_list').render(text)

    def test_absent_and_single_task_still_need_list(self):
        for text in ('작업 순서를 추천해줘.','작업은 정리야. 작업 순서를 추천해줘.'):
            self.assertIn('알려주실래요',ActivityQuestion(missing='task_list').render(text))

    def test_old_behavior_inventory_is_preserved(self):
        with self.assertRaisesRegex(ValueError,'tasks_already_supplied'):
            ActivityQuestion(missing='task_list').render('공부했어. 운동했어. 작업 순서를 추천해줘.')

if __name__=='__main__':unittest.main(verbosity=2)
