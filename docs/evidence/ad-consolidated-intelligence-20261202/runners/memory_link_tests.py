import sys
import unittest
sys.path.insert(0,'C:/Users/qmzx3/noie-worktrees/ad-integration-20261130/backend')
from agent.lv4.recommendation_context import MemoryContext,selected_memories

Q='새 기기는 사지 않고 오늘은 도서관에서 25분 동안 원고를 다듬고 싶어. 어떤 방법이 좋을까?'
M='원고를 다듬을 때 문장부터 고치면 전체 흐름을 놓쳐 다시 고치는 일이 많았어. 전체 구성과 수정 기준을 먼저 살폈을 때 덜 헤맸어.'
class Tests(unittest.TestCase):
    def test_original_decisive_source_survives_topic_projection(self):
        m=MemoryContext(content=M,relevance=.94,confidence=.9)
        self.assertEqual(selected_memories([m],Q),[m])
    def test_unrelated_same_token_does_not_match_activity(self):
        m=MemoryContext(content='원고라는 단어를 읽었어.',relevance=.94,confidence=.9)
        self.assertEqual(selected_memories([m],Q),[])
    def test_current_reading_not_writing(self):
        m=MemoryContext(content=M,relevance=.94,confidence=.9)
        self.assertEqual(selected_memories([m],'오늘은 글을 읽기만 하고 싶어. 어떤 방법이 좋을까?'),[])

if __name__=='__main__':unittest.main(verbosity=2)
