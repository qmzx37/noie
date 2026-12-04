"""Ordered RAM faults, NOT PostgreSQL lock/concurrency or live-model evidence."""
import sys
from pathlib import Path


def extend(previous, env):
    from datetime import datetime, timedelta, timezone
    from uuid import UUID
    from sqlalchemy import select
    from agent import executor_service as common
    from agent.executor_registry import ExecutorContext, get_executor
    from models import AgentAction, ObjectAlias, ObjectIdentity

    def setup(c):
        _, ids, _ = c.identity()
        mid = c.chat('Explicit synthetic alias request')
        action = c.confirm(c.plan('add_thing_identity_alias', dict(identity_id=ids['identity_id'],
            expected_revision=1, alias='Residual alias', naming_basis='user_label'), mid))
        _, lease = common._acquire_lease(UUID(action['action_id']), c.uid)
        return action, ids, lease

    def context(lease):
        return ExecutorContext(str(lease.action_id), str(lease.user_id), lease.tool_name, lease.attempt_count)

    def takeover(c, old):
        # Deliberate lease-clock fault on this new synthetic Action only; no approval is manufactured.
        with c.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == old.action_id))
            row.lease_expires_at = datetime.now(timezone.utc)-timedelta(seconds=2)
            db.commit()
        _, new = common._acquire_lease(old.action_id, c.uid)
        c.assertEqual(new.attempt_count, old.attempt_count+1)
        return new

    def pre_domain(c):
        action, ids, old = setup(c)
        new = takeover(c, old)
        writer = get_executor(old.tool_name)
        before = c.fingerprint()
        with c.assertRaises(Exception):
            writer(context(old))
        c.assertEqual(before, c.fingerprint())
        result = writer(context(new))
        row, fenced = common._finish_success(new, result)
        c.assertFalse(fenced)
        c.assertEqual(row.status, 'completed')
        c.assertEqual(len(c.rows(ObjectAlias)), 2)
        c.assertFalse(c.execute(action)['executor_called'])
        c.observations.append(dict(contract='pre-domain stale attempt rejected, new attempt writes once',
            old_attempt=old.attempt_count, new_attempt=new.attempt_count, alias_count=2,
            postgresql_concurrency='NOT_RUN'))

    def post_domain(c):
        action, ids, old = setup(c)
        writer = get_executor(old.tool_name)
        committed = writer(context(old))
        c.assertEqual(len(c.rows(ObjectAlias)), 2)
        new = takeover(c, old)
        before = c.fingerprint()
        row, fenced = common._finish_success(old, committed)
        c.assertTrue(fenced)
        c.assertEqual((row.status, row.attempt_count), ('processing', new.attempt_count))
        c.assertEqual(before, c.fingerprint())
        with c.assertRaises(Exception):
            writer(context(old))
        recovered = writer(context(new))
        c.assertTrue(recovered.data['reused'])
        row, fenced = common._finish_success(new, recovered)
        c.assertFalse(fenced)
        c.assertEqual(row.status, 'completed')
        c.assertEqual(len(c.rows(ObjectAlias)), 2)
        c.assertFalse(c.execute(action)['executor_called'])
        c.observations.append(dict(contract='late finalize cannot overwrite takeover; valid receipt recovered once',
            old_attempt=old.attempt_count, new_attempt=new.attempt_count, alias_count=2,
            postgresql_concurrency='NOT_RUN'))

    def late_failure(c):
        action, ids, old = setup(c)
        new = takeover(c, old)
        result = get_executor(new.tool_name)(context(new))
        current, fenced = common._finish_success(new, result)
        c.assertFalse(fenced)
        before = c.fingerprint()
        row, fenced = common._finish_failure(old, RuntimeError('synthetic late old worker failure'))
        c.assertTrue(fenced)
        c.assertEqual((row.status, row.attempt_count), ('completed', new.attempt_count))
        c.assertEqual(before, c.fingerprint())
        c.observations.append(dict(contract='old failure cannot corrupt newer completed result',
            alias_count=2, postgresql_concurrency='NOT_RUN'))

    def unavailable_origin(c):
        _, ids, action = c.identity()
        mid = c.chat('Explicit synthetic alias request')
        pending = c.plan('add_thing_identity_alias', dict(identity_id=ids['identity_id'],
            expected_revision=1, alias='Unapproved alias', naming_basis='user_label'), mid)
        with c.factory() as db:
            row = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(action['action_id'])))
            meta = dict(row.metadata_)
            c.assertIn('object_identity_source_binding', meta)
            del meta['object_identity_source_binding']
            row.metadata_ = meta
            db.commit()
        before = c.fingerprint()
        # Public Thing references deliberately hide unavailable/corrupt sources as 404.
        c.request('/objects/things/read', dict(identity_id=ids['identity_id']), 404)
        c.request('/agent/actions/'+pending['action_id']+'/confirm', dict(user_id=str(c.uid),
            confirmation_id=pending['confirmation_id']), 409)
        c.assertEqual(before, c.fingerprint())
        c.assertEqual(len(c.rows(ObjectAlias)), 1)
        c.assertEqual(len(c.rows(ObjectIdentity)), 1)
        c.observations.append(dict(contract='missing trusted origin binding denies read and new approval, no backfill',
            compatibility='HOLD; this is fail-closed evidence, NOT recovery of actual historical data'))

    return dict(LF01=pre_domain, LF02=post_domain, LF03=late_failure, OH01=unavailable_origin)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(sys.argv[3])/'backend/evals'))
    from d2_object_acceptance_tests import run
    raise SystemExit(run(extend))
