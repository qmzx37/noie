"""Offline PROPOSAL checks, not link/unlink implementation or DB execution tests."""
import ast
import json
import platform
from pathlib import Path
import sys
import unittest

ATTEMPTS = dict(network=0, subprocess=0, database=0, environment_file=0)


def protect(event, args):
    if event in {'socket.connect', 'socket.bind', 'socket.getaddrinfo'}:
        ATTEMPTS['network'] += 1
        raise PermissionError('NO_NETWORK')
    if event in {'subprocess.Popen', 'os.system'}:
        ATTEMPTS['subprocess'] += 1
        raise PermissionError('NO_SUBPROCESS')
    if event == 'sqlite3.connect':
        ATTEMPTS['database'] += 1
        raise PermissionError('NO_DB_EXECUTION')
    if event == 'open' and isinstance(args[0], str) and Path(args[0]).name.startswith('.env'):
        ATTEMPTS['environment_file'] += 1
        raise PermissionError('NO_ENVIRONMENT_FILES')


sys.addaudithook(protect)
platform.machine = lambda: 'AMD64'  # Existing offline Windows test import convention.
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from sqlalchemy import CheckConstraint, UniqueConstraint
from schema_draft import draft_metadata, proposed_upgrade_sql


class ProposalChecks(unittest.TestCase):
    def setUp(self):
        self.metadata = draft_metadata()
        self.link = self.metadata.tables['goal_daily_links']

    def test_01_only_one_new_domain_table(self):
        self.assertEqual(set(self.metadata.tables), {'users', 'dream_goals', 'daily_life_events', 'agent_actions', 'goal_daily_links'})

    def test_02_owner_matched_target_foreign_keys(self):
        for target, field in [('dream_goals', 'goal_id'), ('daily_life_events', 'daily_life_event_id')]:
            fk, = [fk for fk in self.link.foreign_key_constraints if fk.referred_table.name == target]
            self.assertEqual(list(fk.column_keys), ['user_id', field])
            self.assertEqual([e.column.name for e in fk.elements], ['user_id', 'id'])
            self.assertEqual(fk.ondelete, 'RESTRICT')

    def test_03_owner_matched_action_foreign_keys(self):
        fks = [fk for fk in self.link.foreign_key_constraints if fk.referred_table.name == 'agent_actions']
        self.assertEqual(sorted(tuple(fk.column_keys) for fk in fks),
                         [('user_id', 'create_action_id'), ('user_id', 'unlink_action_id')])

    def test_04_request_uniqueness(self):
        keys = {tuple(c.columns.keys()) for c in self.link.constraints if isinstance(c, UniqueConstraint)}
        self.assertEqual(keys, {('create_action_id',), ('unlink_action_id',)})

    def test_05_pair_not_global_one_to_one(self):
        index, = self.link.indexes
        self.assertTrue(index.unique)
        self.assertEqual(list(index.columns.keys()), ['user_id', 'goal_id', 'daily_life_event_id'])
        self.assertEqual(str(index.dialect_options['postgresql']['where']), "status = 'active'")

    def test_06_terminal_unlink_shape(self):
        lifecycle, = [str(c.sqltext) for c in self.link.constraints if c.name == 'ck_gdl_lifecycle']
        self.assertIn("status = 'unlinked'", lifecycle)
        self.assertIn('unlink_action_id IS NOT NULL AND unlinked_at IS NOT NULL', lifecycle)
        self.assertIn('unlink_action_id IS NULL AND unlinked_at IS NULL', lifecycle)

    def test_07_fixed_basis_and_snapshot(self):
        checks = {c.name: str(c.sqltext) for c in self.link.constraints if isinstance(c, CheckConstraint)}
        self.assertEqual(checks['ck_gdl_basis'], "basis = 'user_confirmed'")
        self.assertIn('goal-daily-link-v1', checks['ck_gdl_snapshot_version'])
        self.assertIn('^[0-9a-f]{64}$', checks['ck_gdl_digest'])

    def test_08_no_payload_or_progress_storage(self):
        self.assertEqual(set(self.link.columns.keys()), {'id', 'user_id', 'goal_id', 'daily_life_event_id',
            'create_action_id', 'unlink_action_id', 'basis', 'status', 'snapshot_version',
            'approved_evidence_sha256', 'created_at', 'unlinked_at'})

    def test_09_draft_alters_only_owner_uniques(self):
        sql = proposed_upgrade_sql()
        self.assertEqual(len(sql), 5)
        self.assertTrue(all(' ADD CONSTRAINT ' in stmt and 'UNIQUE (user_id, id)' in stmt for stmt in sql[:3]))
        self.assertEqual(sum('CREATE TABLE' in stmt for stmt in sql), 1)
        self.assertIn('CREATE UNIQUE INDEX uq_gdl_active_pair', sql[-1])

    def test_10_no_db_or_product_registration_code(self):
        tree = ast.parse((ROOT/'schema_draft.py').read_text(encoding='utf8'))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertTrue(names.isdisjoint({'create_all', 'execute', 'connect', 'begin', 'commit'}))
        modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertTrue(modules.isdisjoint({'database', 'models'}))

    def test_11_nullable_evidence_not_a_new_source_fk(self):
        self.assertNotIn('message_id', self.link.c)
        self.assertTrue(self.link.c.unlink_action_id.nullable)
        self.assertTrue(self.link.c.unlinked_at.nullable)

    def test_12_source_goal_daily_not_altered_by_draft(self):
        for name in ('dream_goals', 'daily_life_events', 'agent_actions'):
            self.assertEqual(set(self.metadata.tables[name].columns.keys()), {'id', 'user_id'})


if __name__ == '__main__':
    result = unittest.TestResult()
    result.failfast = True
    unittest.defaultTestLoader.loadTestsFromTestCase(ProposalChecks).run(result)
    summary = dict(scope='UNAPPLIED_PROPOSAL_METADATA_AND_POSTGRESQL_DDL_COMPILATION_ONLY',
        executed=result.testsRun, FAIL=len(result.failures), ERROR=len(result.errors),
        PASS=result.testsRun-len(result.failures)-len(result.errors), attempts=ATTEMPTS,
        link_query_unlink_runtime='NOT_RUN_NOT_IMPLEMENTED', schema_applied=False)
    print(json.dumps(summary), flush=True)
    if not result.wasSuccessful():
        for test, error in result.failures+result.errors:
            print(test.id(), error, file=sys.stderr)
    raise SystemExit(0 if result.wasSuccessful() else 1)
