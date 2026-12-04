"""Focused offline regression with existing local dependency assets only."""
import json
from pathlib import Path
import sys
import unittest

H=Path(__file__).resolve().parent
sys.path[:0]=['C:/Users/qmzx3/noie-worktrees/ad-integration-20261130/backend',
    'C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps']
import dotenv
dotenv.load_dotenv=lambda *a,**kw:False
from evals.run_security_object_action_scope_tests import ObjectActionScopeTests
results=[]
for name in unittest.defaultTestLoader.getTestCaseNames(ObjectActionScopeTests):
    result=unittest.TestResult()
    ObjectActionScopeTests(name).run(result)
    results.append(dict(id=name,status='PASS' if result.wasSuccessful() else 'FAIL',
        errors=[detail for _,detail in result.errors+result.failures]))
(H/'UNIT_RESULTS.json').write_text(json.dumps(dict(scope='synthetic SQLite; NOT PG contention',cases=results),indent=2),encoding='utf8')
for r in results:print(r['id'],r['status'])
raise SystemExit(int(any(r['status']!='PASS' for r in results)))
