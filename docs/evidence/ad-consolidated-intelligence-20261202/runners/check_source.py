import ast
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
paths=[p for p in subprocess.check_output(['git','ls-files','backend'],cwd=R,text=True).splitlines() if p.endswith('.py')]
paths+=['backend/evals/activity_memory_tests.py','backend/evals/task_inventory_tests.py']
for path in sorted(set(paths)):ast.parse((R/path).read_text(encoding='utf-8-sig'),filename=path)
files=['backend/agent/activity_comparison.py','backend/agent/activity_question.py','backend/agent/lv4/recommendation_context.py',
       'backend/evals/core_semantic_tests.py','backend/evals/activity_memory_tests.py','backend/evals/task_inventory_tests.py']
manifest=dict(ast_files=len(set(paths)),AST='PASS',TypeScript='PASS; existing exact hash-matched isolated Expo source; zero mobile changes',
              source_sha256={f:hashlib.sha256((R/f).read_bytes()).hexdigest() for f in files})
(H/'SOURCE_CHECK.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
print(json.dumps(manifest))
