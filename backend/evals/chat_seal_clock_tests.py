"""Seal clock consistency through the current RAM/ASGI product path."""
from pathlib import Path
import sys


def run():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from behavior_reply_safety_tests import build_cases
    out, subject = Path(sys.argv[2]), Path(sys.argv[3])
    Base = build_cases(subject)
    import json
    import unittest
    from datetime import datetime, timedelta
    from unittest.mock import patch
    from sqlalchemy import select
    from models import AgentAction, Recommendation
    from agent import chat_recommendation_binding as binding
    import chat_recovery_service as recovery

    class Cases(Base):
        def test_unleased_policy_does_not_compare_database_seal_to_host_clock(self):
            class BehindClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime.now(tz) - timedelta(seconds=2)

            with patch.dict('os.environ', NOIE_CHAT_RECOVERY_ENABLED='true',
                            NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300',
                            NOIE_CHAT_RECOVERY_POLICY_VERSION='explicit-chat-recovery-v1'), \
                    patch.object(binding, 'datetime', BehindClock):
                self.assert_published(self.send())

        def test_disabled_recovery_does_not_capture_a_different_host_clock(self):
            class AheadClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime.now(tz) + timedelta(seconds=2)

            with patch.dict('os.environ', NOIE_CHAT_RECOVERY_ENABLED='false'), \
                    patch.object(recovery, 'datetime', AheadClock):
                self.assert_published(self.send())

        def test_explicit_validation_time_still_rejects_future_seal(self):
            self.assert_published(self.send())
            with self.factory() as db:
                action = db.scalar(select(AgentAction))
                row = db.scalar(select(Recommendation))
                seal = binding._read_binding(action)
                with self.assertRaisesRegex(ValueError, 'source_invalid'):
                    binding._validate_sealed_delivery(db, self.last_context, row, action,
                        now=min(seal.captured_at, seal.reported_at) - timedelta(seconds=1))

    suite = unittest.TestSuite(Cases(name) for name in (
        'test_unleased_policy_does_not_compare_database_seal_to_host_clock',
        'test_disabled_recovery_does_not_capture_a_different_host_clock',
        'test_explicit_validation_time_still_rejects_future_seal',
    ))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    (out/'CLOCK_RESULTS.json').write_text(json.dumps(dict(tests=result.testsRun,
        failures=len(result.failures), errors=len(result.errors), actual_model='NOT_RUN',
        database='SQLite RAM/ASGI, not PostgreSQL')), encoding='utf8')
    return int(not result.wasSuccessful())


if __name__ == '__main__':
    if '--child' in sys.argv:
        raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
