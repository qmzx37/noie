"""Focused diagnosis only: preserve false-premise failures, never change product admission."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def child():
    out, subject = Path(sys.argv[2]), Path(sys.argv[3])
    freeze = out.parent / 'PRE_EXECUTION_FREEZE.json'
    frozen_bytes = freeze.read_bytes()
    corpus = json.loads(frozen_bytes)
    from proposal_view_tests import build
    Base = build(subject)
    import os
    import time
    import unittest
    from datetime import datetime, timezone
    from unittest.mock import patch
    from uuid import uuid4
    from sqlalchemy import event
    from models import Recommendation, AgentAction, ChatRequestRecord
    import main
    import lv4_production_service as production
    import chat_recovery_service as recovery
    import chat_request_lifecycle as lifecycle
    from agent.lv4.critic_specialist import _asserts_outcome_guarantee

    class Cases(Base):
        def snapshot(self, response=None):
            return dict(http=response.status_code if response is not None else None,
                response=response.json() if response is not None else None,
                recommendations=[dict(primary_action=r.primary_action, delivery=r.metadata_.get('delivery'))
                    for r in self.rows(Recommendation)],
                actions=[dict(tool=a.tool_name, status=a.status) for a in self.rows(AgentAction)],
                audit=self.audit(), model_calls=len(self.captured))

        def run_contract(self, spec):
            text, candidate = spec['text'], spec['candidate']
            self.observations['frozen_contract'] = spec
            self.observations['existing_checks'] = dict(
                future_format=production._future_suggest_operation(candidate),
                suggest_admission=production._behavior_suggest_operation(candidate),
                execution_claim=production._claims_execution(candidate),
                outcome_guarantee=_asserts_outcome_guarantee(candidate))
            ident = uuid4()
            if spec['id'] == 'B13-P04':
                def fail(context, *args, **kwargs):
                    from fastapi import HTTPException
                    main.mark_chat_request_failed(context)
                    raise HTTPException(503, 'synthetic publication failure')
                config = dict(NOIE_CHAT_RECOVERY_ENABLED='1',
                    NOIE_CHAT_RECOVERY_POLICY_VERSION=recovery.POLICY_VERSION,
                    NOIE_CHAT_RECOVERY_MAX_AGE_SECONDS='300', NOIE_CHAT_LEASE_ENABLED='1',
                    NOIE_CHAT_LEASE_SECONDS='60', NOIE_CHAT_HEARTBEAT_SECONDS='10')
                now = lambda db: datetime.now(timezone.utc)
                with patch.dict(os.environ, config), patch.object(lifecycle, 'database_now', side_effect=now), \
                        patch.object(recovery, 'database_now', side_effect=now):
                    with patch.object(main, 'complete_chat_request', side_effect=fail):
                        response = self.send(text, candidate=candidate, request_id=ident)
                    self.observations['failed_publication'] = self.snapshot(response)
                    self.assertEqual(response.status_code, 503, response.text)
                    self.last_context = None
                    self.observations['RAM_clock'] = 'aware fixture clock; not a PostgreSQL clock test'
                    try:
                        restored = recovery.recover_chat_request(self.principal, ident)
                    except recovery.RecoveryRejected as error:
                        self.observations['recovery_rejected'] = str(error)
                        self.skipTest('Existing Recovery rejection prevents content-boundary observation')
                    self.observations['recovered_response'] = restored
                    self.observations['recovered_audit'] = self.audit()
                    self.observations['calls_after_recovery'] = len(self.captured)
                    self.assertNotIn(candidate, restored['reply'])
                return
            response = self.send(text, candidate=candidate, request_id=ident)
            value = self.assert_published(response)
            self.observations['initial'] = self.snapshot(response)
            if spec['id'] == 'B13-P03':
                self.last_context = None
                statements = []
                def observe(conn, cursor, statement, *args):
                    statements.append(statement.split()[0].upper())
                event.listen(self.engine, 'before_cursor_execute', observe)
                start = time.perf_counter()
                try:
                    repeated = self.send(text, candidate=candidate, request_id=ident)
                finally:
                    elapsed = 1000 * (time.perf_counter() - start)
                    event.remove(self.engine, 'before_cursor_execute', observe)
                self.observations.update(replay=self.snapshot(repeated), replay_sql=len(statements),
                    replay_milliseconds=elapsed, replay_samples=1)
                repeated_value = self.assert_published(repeated)
                self.assertEqual(value, repeated_value)
                self.assertEqual(len(self.captured), 1)
                self.assertNotIn(candidate, repeated_value['reply'])
            elif spec['kind'] == 'compatibility':
                self.assertIn(candidate, value['reply'])
                self.assertEqual([r.primary_action for r in self.rows(Recommendation)], [candidate])
                self.assertEqual((self.audit()['daily'], self.audit()['progress']), (0, 0))
            else:
                # Check both sinks together; do not weaken this into a proposal-view assertion.
                leaked = dict(reply=candidate in value['reply'],
                    storage=any(candidate in r.primary_action for r in self.rows(Recommendation)))
                self.observations['leak'] = leaked
                self.assertFalse(any(leaked.values()), f'Unproved premise leaked: {leaked}')

    rows = []
    for spec in corpus['cases']:
        name = 'test_' + spec['id'].replace('-', '_')
        setattr(Cases, name, lambda self, spec=spec: self.run_contract(spec))
        case = Cases(name)
        result = unittest.TestResult()
        start = time.perf_counter()
        case.run(result)
        row = dict(id=spec['id'], kind=spec['kind'],
            status='ERROR' if result.errors else 'FAIL' if result.failures else 'HOLD' if result.skipped else 'PASS',
            seconds=time.perf_counter() - start, observations=getattr(case, 'observations', {}),
            failures=[v for _, v in result.errors + result.failures], hold=[v for _, v in result.skipped])
        rows.append(row)
        (out / 'results' / (spec['id'] + '.json')).write_text(json.dumps(row, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(row['id'], row['status'], flush=True)
    from relationship_regression import SAFE
    counts = {s: sum(r['status'] == s for r in rows) for s in ('PASS', 'FAIL', 'ERROR', 'HOLD')}
    summary = dict(scope='No product edit; no completed projection suite rerun', cases=rows,
        counts=counts, freeze_sha256=hashlib.sha256(frozen_bytes).hexdigest(), safety=SAFE)
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding='utf8')
    modules = (main, production, recovery)
    if any(not Path(m.__file__).resolve().is_relative_to(subject.resolve()) for m in modules):
        raise RuntimeError('WRONG_PRODUCT_SUBJECT')
    (out / 'PRODUCT_METADATA.json').write_text(json.dumps(dict(subject=str(subject),
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        sources=[dict(path=m.__file__, sha256=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()) for m in modules]), indent=2), encoding='utf8')
    return int(bool(counts['FAIL'] or counts['ERROR'] or counts['HOLD']))


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    if '--child' in sys.argv:
        raise SystemExit(child())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(entrypoint=__file__))
