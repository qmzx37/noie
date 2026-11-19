"""Unadapted PostgreSQL DDL compilation; all DB/network/process access blocked."""
import ast
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import sys

ATTEMPTS=dict(network=0,database=0,process=0,environment_file=0)


def guard(event,args):
    if event in ('socket.connect','socket.bind','socket.getaddrinfo'):
        ATTEMPTS['network']+=1;raise PermissionError('NO_NETWORK')
    if event in ('subprocess.Popen','os.system'):
        ATTEMPTS['process']+=1;raise PermissionError('NO_PROCESS')
    if event=='sqlite3.connect':
        ATTEMPTS['database']+=1;raise PermissionError('NO_DATABASE')
    if event=='open' and isinstance(args[0],(str,bytes)) and Path(os.fsdecode(args[0])).name.startswith('.env'):
        ATTEMPTS['environment_file']+=1;raise PermissionError('NO_ENVIRONMENT_FILES')


sys.addaudithook(guard)
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1')
platform.machine=lambda:'AMD64'
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
import database
import models
from models.goal_progress_spec import GoalProgressSpec
from models.goal_progress_event import GoalProgressEvent
from sqlalchemy.schema import CreateTable,CreateIndex
from sqlalchemy.dialects.postgresql import dialect
from alembic.script import ScriptDirectory
from alembic.operations import Operations
from alembic.migration import MigrationContext


def main():
    tables=[GoalProgressSpec.__table__,GoalProgressEvent.__table__]
    ddl=[str(CreateTable(t).compile(dialect=dialect())).strip() for t in tables]
    ddl += [str(CreateIndex(i).compile(dialect=dialect())).strip() for t in tables for i in sorted(t.indexes,key=lambda x:x.name)]
    root=Path(__file__).resolve().parents[2]
    capture=dict(ddl=ddl,attempts=ATTEMPTS,tables=[dict(name=t.name,columns=[dict(name=x.name,type=x.type.compile(dialect=dialect()),nullable=x.nullable) for x in t.columns]) for t in tables])
    if sys.argv[1]=='capture':
        Path(sys.argv[2]).write_text(json.dumps(capture,indent=2)+'\n',encoding='utf8')
        print(json.dumps(dict(status='DDL_CAPTURED_NOT_EXECUTED',statements=len(ddl),attempts=ATTEMPTS)));return
    file=root/'migrations/versions/20261119_0032_goal_progress.py'
    spec=importlib.util.spec_from_file_location('progress_migration',file);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert list(module.FROZEN_DDL)==ddl,'MIGRATION_MODEL_DDL_DRIFT'
    assert ScriptDirectory(str(root/'migrations')).get_heads()==['20261119_0032']
    assert module.down_revision=='20261119_0031'
    output=io.StringIO();module.op=Operations(MigrationContext.configure(dialect_name='postgresql',opts={'as_sql':True,'output_buffer':output}))
    module.upgrade();sql=output.getvalue()
    assert sql.count('CREATE TABLE')==2 and sql.count('ADD CONSTRAINT')==1
    assert 'NUMERIC(18, 3)' in sql and 'DEFERRABLE INITIALLY DEFERRED' in sql
    assert 'uq_gdl_owner_pair_id' in sql and 'uq_gpe_apply' in sql
    assert 'GLOB' not in sql and 'typeof(' not in sql
    assert 'CASCADE' not in sql and 'SET NULL' not in sql
    compiled=0
    for py in root.rglob('*.py'):
        ast.parse(py.read_text(encoding='utf-8-sig'));compile(py.read_text(encoding='utf-8-sig'),str(py),'exec');compiled+=1
    report=dict(status='PASS',scope='POSTGRESQL_DDL_AND_PYTHON_STATIC_ONLY',compiled_python=compiled,
        migration='20261119_0032',new_tables=2,additional_link_unique=1,statements=len(ddl),attempts=ATTEMPTS,
        actual_postgresql='NOT_RUN')
    Path(sys.argv[2]).write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report),flush=True)


if __name__=='__main__':main()
