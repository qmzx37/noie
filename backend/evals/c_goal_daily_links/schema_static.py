"""Check real unmodified ORM types/approved graph and compile PG DDL, without a DB."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import sys

ATTEMPTS = dict(network=0, process=0, database=0, environment_file=0)


def protect(event, args):
    if event in {'socket.connect', 'socket.bind', 'socket.getaddrinfo'}:
        ATTEMPTS['network'] += 1
        raise PermissionError('NO_NETWORK')
    if event in {'subprocess.Popen', 'os.system'}:
        ATTEMPTS['process'] += 1
        raise PermissionError('NO_SUBPROCESS')
    if event == 'sqlite3.connect':
        ATTEMPTS['database'] += 1
        raise PermissionError('NO_DATABASE')
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(os.fsdecode(args[0])).name.startswith('.env'):
        ATTEMPTS['environment_file'] += 1
        raise PermissionError('NO_ENVIRONMENT_FILES')


sys.addaudithook(protect)
os.environ.update(DATABASE_URL='', PYTHON_DOTENV_DISABLED='1')
platform.machine = lambda: 'AMD64'
sys.dont_write_bytecode = True
BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
import database
import models
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.schema import CreateTable
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == '__main__':
    approved = load('approved_gdl', BACKEND.parent/'docs/proposals/goal_daily_link/schema_draft.py')
    draft = approved.draft_metadata().tables['goal_daily_links']
    actual = models.GoalDailyLink.__table__
    assert list(draft.c.keys()) == list(actual.c.keys())
    for expected, column in zip(draft.c, actual.c):
        assert expected.nullable == column.nullable
        assert expected.type.compile(dialect=dialect()) == column.type.compile(dialect=dialect())
    def fks(table):
        return {(tuple(fk.column_keys), tuple(element.target_fullname for element in fk.elements), fk.ondelete)
                for fk in table.foreign_key_constraints}
    assert fks(actual) == fks(draft)
    def uniques(table):
        return {(c.name, tuple(c.columns.keys())) for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert uniques(actual) == uniques(draft)
    for name in ('dream_goals', 'daily_life_events', 'agent_actions'):
        assert (f'uq_{name}_user_id_id', ('user_id', 'id')) in uniques(database.Base.metadata.tables[name])
    compiled = str(CreateTable(actual).compile(dialect=dialect()))
    for check in draft.constraints:
        if isinstance(check, CheckConstraint):
            assert str(check.sqltext) in compiled
    assert 'GLOB' not in compiled
    index, = actual.indexes
    assert (index.name, tuple(index.columns.keys()), index.unique) == (
        'uq_gdl_active_pair', ('user_id', 'goal_id', 'daily_life_event_id'), True)
    assert str(index.dialect_options['postgresql']['where']) == "status = 'active'"
    migration = load('gdl_migration', BACKEND/'migrations/versions/20261119_0031_goal_daily_links.py')
    assert ScriptDirectory(str(BACKEND/'migrations')).get_heads() == [migration.revision]
    assert migration.down_revision == '20261102_0030'
    output = io.StringIO()
    migration.op = Operations(MigrationContext.configure(dialect_name='postgresql', opts={'as_sql': True, 'output_buffer': output}))
    migration.upgrade()
    sql = output.getvalue()
    assert sql.count('CREATE TABLE') == 1 and sql.count('ADD CONSTRAINT') == 3
    for check in draft.constraints:
        if isinstance(check, CheckConstraint):
            assert str(check.sqltext) in sql
    for fk in draft.foreign_key_constraints:
        assert fk.name in sql
    assert 'TIMESTAMP WITH TIME ZONE' in sql
    report = dict(status='PASS', scope='UNADAPTED_MODEL_AND_MIGRATION_POSTGRESQL_DDL_STATIC_ONLY',
        new_tables=1, owner_unique_constraints=3, owner_FKs=len(actual.foreign_key_constraints),
        exact_approved_columns_types_nullability=True, postgres_DDL_sha256=hashlib.sha256(sql.encode()).hexdigest(),
        actual_postgresql_execution='NOT_RUN', attempts=ATTEMPTS)
    if len(sys.argv) > 1:
        with Path(sys.argv[1]).open('x', encoding='utf8') as stream:
            json.dump(report, stream, indent=2)
    print(json.dumps(report), flush=True)
