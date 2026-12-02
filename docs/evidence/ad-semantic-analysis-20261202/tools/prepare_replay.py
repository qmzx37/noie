"""Reuse the previous exact RAM runner with only offline transport/observability."""
import ast
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
path=R/'docs/evidence/ad-live-resume-20261201/raw/api/luna_product_run.py'
tree=ast.parse(path.read_text(encoding='utf8'))
for i,node in enumerate(tree.body):
    if isinstance(node,ast.Import) and any(a.name=='luna_boundary' for a in node.names):
        tree.body[i]=ast.Import(names=[ast.alias(name='offline_boundary',asname='boundary')])
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='OUT' for t in node.targets):
        tree.body.insert(i+1,ast.parse("OUT['scope']='OFFLINE captured model responses / fresh RAM-ASGI; no new model intelligence'; import offline_trace; offline_trace.install()").body[0])
        tree.body.insert(i+2,ast.parse('import offline_trace; offline_trace.install()').body[0])
        tree.body.insert(i+3,ast.parse('offline_trace.install()').body[0])
        break
ast.fix_missing_locations(tree)
(H/'replay_product.py').write_text(ast.unparse(tree)+'\n',encoding='utf8')
print('Prepared offline transport copy; product and original runner unchanged.')
