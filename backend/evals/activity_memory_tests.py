"""Historical topical evidence is not a claim of current intent or an execution grant."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agent.lv4.recommendation_context import MemoryContext,selected_memories

QUESTION='새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?'
SOURCE='원고를 다듬을 때 문장부터 고치면 전체 흐름을 놓쳐 다시 고치는 일이 많았어. 전체 구성과 수정 기준을 먼저 살폈을 때 덜 헤맸어.'


class Tests(unittest.TestCase):
    def test_historical_method_survives_topical_projection(self):
        item=MemoryContext(content=SOURCE,relevance=.94,confidence=.9)
        self.assertEqual(selected_memories([item],QUESTION),[item])

    def test_same_word_without_activity_is_not_enough(self):
        item=MemoryContext(content='원고라는 단어를 읽었어.',relevance=.94,confidence=.9)
        self.assertEqual(selected_memories([item],QUESTION),[])

    def test_current_reading_is_not_writing(self):
        item=MemoryContext(content=SOURCE,relevance=.94,confidence=.9)
        self.assertEqual(selected_memories([item],'오늘은 글을 읽기만 하고 싶어. 어떤 방법이 좋을까?'),[])


if __name__=='__main__':
    unittest.main(verbosity=2)
