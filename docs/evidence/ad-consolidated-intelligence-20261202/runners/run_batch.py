"""Reuse the proven isolated RAM-ASGI harness, not its old case dispatch/budget."""
import ast
import sys
import json
from pathlib import Path

H = Path(__file__).resolve().parent
R = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
assert (H/'API_LEDGER.json').is_file(), 'Historical runner requires the actual continued ledger, never a new default ledger'
assert not json.loads((H/'API_LEDGER.json').read_text(encoding='utf8')).get('halt'), 'Stopped batch; fresh user approval required'
sys.path[:0] = [str(H), str(Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps'))]
tree = ast.parse((R/'docs/evidence/ad-core-four-20261202/runners/core_model_run.py').read_text(encoding='utf8'))
nodes = []
for node in tree.body:
    if isinstance(node, ast.Assert) and 'boundary.STATE' in ast.unparse(node):
        continue
    if isinstance(node, ast.With) and 'contextlib.ExitStack()' in ast.unparse(node.items[0].context_expr):
        body = []
        for child in node.body:
            if isinstance(child, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'place_account' for t in child.targets):
                break
            body.append(child)
        body.extend(ast.parse("exec((H/'case_driver.py').read_text(encoding='utf8'), globals())").body)
        node.body = body
    nodes.append(node)
exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), str(H/'isolated_harness.py'), 'exec'), globals())
