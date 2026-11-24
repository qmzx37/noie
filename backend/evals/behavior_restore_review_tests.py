"""Focused source/conversation ownership review on real RAM ASGI product code."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def child():
    out, subject = Path(sys.argv[2]), Path(sys.argv[3])
    from proposal_view_tests import build
    Base = build(subject)
    import unittest
    from uuid import uuid4
    from auth_context import AuthPrincipal
    from models import Recommendation, AgentAction, ChatRequestRecord, Message, DailyLifeEvent, GoalProgressEvent, Conversation

    class Cases(Base):
        def snapshot(self):
            with self.factory() as db:
                return {m.__tablename__: [dict(r) for r in db.execute(m.__table__.select()).mappings()]
                        for m in (Recommendation, AgentAction, ChatRequestRecord, Message, DailyLifeEvent, GoalProgressEvent, Conversation)}

        def test_RB01_exact_conversation_and_owner(self):
            self.assert_published(self.send())
            source = self.last_context.user_message_id
            own_conversation = self.last_context.conversation_id
            other_conversation = uuid4()
            with self.factory() as db:
                db.add(Conversation(id=other_conversation, user_id=self.uid, title='synthetic-other'))
                db.commit()
            before, calls = self.snapshot(), len(self.captured)
            cases = []
            for conversation, owner, expected in ((own_conversation, self.uid, 200),
                                                   (other_conversation, self.uid, 404),
                                                   (own_conversation, self.oid, 404)):
                self.principal = AuthPrincipal(owner)
                response = self.call('GET', f'/recommendations/display?conversation_id={conversation}&message_id={source}')
                cases.append(dict(conversation=str(conversation), principal=str(owner), status=response.status_code, body=response.json()))
                self.observations['requests'] = cases
                self.assertEqual(response.status_code, expected, response.text)
                if expected == 200:
                    self.assertEqual(response.json()['state'], 'allowed')
                else:
                    self.assertNotIn('개발해볼까요', response.text)
                    self.assertNotIn('reply', response.json())
                self.assertEqual(self.snapshot(), before)
            self.assertEqual(len(self.captured), calls)
            self.observations.update(no_read_writes=True, model_regeneration=0)

    case, result = Cases('test_RB01_exact_conversation_and_owner'), unittest.TestResult()
    case.run(result)
    from relationship_regression import SAFE
    record = dict(id='RB01', status='ERROR' if result.errors else 'FAIL' if result.failures else 'PASS',
                  observations=getattr(case, 'observations', {}), errors=[v for _, v in result.errors+result.failures], safety=SAFE)
    (out/'summary.json').write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    print(record['status'], flush=True)
    return int(record['status'] != 'PASS')


if __name__ == '__main__':
    if '--child' in sys.argv:
        raise SystemExit(child())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(entrypoint=__file__))
