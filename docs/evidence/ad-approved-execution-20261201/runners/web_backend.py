"""Reuse the prior guarded RAM product fixture against the current source."""
import ast
from pathlib import Path
prior=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-h12-bundles-20261130-1/backend_worker.py')
tree=ast.parse(prior.read_text(encoding='utf8'))
for node in tree.body:
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='SUBJECT' for t in node.targets):
        node.value=ast.parse("Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')",mode='eval').body
serve=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='serve')
index=next(i for i,n in enumerate(serve.body) if isinstance(n,ast.For) and ast.unparse(n.iter)=='sys.stdin')
serve.body[index:index]=ast.parse('''
from datetime import datetime,timedelta
import agent.chat_recommendation_binding as clock_binding
class BehindClock(datetime):
 @classmethod
 def now(cls,tz=None):return datetime.now(tz)-timedelta(seconds=2)
c.stack.enter_context(patch.object(clock_binding,'datetime',BehindClock))
''').body
exec(compile(ast.fix_missing_locations(tree),str(prior),'exec'),globals())
