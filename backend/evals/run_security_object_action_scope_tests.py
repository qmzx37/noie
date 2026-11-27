"""Object-only parent ownership at shared Action entry points."""
import unittest
from agent.action_schemas import ConfirmationRequest
from agent.action_service import (ActionNotFoundError, confirm_action, get_action,
                                  list_user_actions)
from evals.run_security_object_mention_tests import ObjectMentionTests


class ObjectActionScopeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ObjectMentionTests('test_unconfirmed_action_never_writes')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)

    def rebound_pending(self):
        fixture = self.fixture
        action = fixture.plan(confirm=False)
        fixture.message.user_id = fixture.bid
        fixture.db.commit()
        return action

    def test_rebound_source_owner_hides_action_detail(self):
        action = self.rebound_pending()
        with self.assertRaises(ActionNotFoundError):
            get_action(self.fixture.db, action.action_id, self.fixture.aid)

    def test_rebound_source_owner_hides_action_list(self):
        action = self.rebound_pending()
        rows = list_user_actions(self.fixture.db, self.fixture.aid)
        self.assertNotIn(action.id, [row.id for row in rows])

    def test_rebound_source_owner_denies_confirmation_as_missing(self):
        action = self.rebound_pending()
        with self.assertRaises(ActionNotFoundError):
            confirm_action(self.fixture.db, action.action_id, ConfirmationRequest(
                user_id=self.fixture.aid, confirmation_id=action.confirmation_id))
        self.fixture.db.refresh(action)
        self.assertEqual(action.status, 'pending_confirmation')
        self.assertEqual(action.confirmation_status, 'pending')
        self.assertEqual(self.fixture.count(), 0)


if __name__ == '__main__':
    unittest.main()
