"""Reuse previous isolation/access/store observers, not its completed case dispatcher."""
import ast
from pathlib import Path
OLD=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130/docs/evidence/ad-consolidated-intelligence-20261202/runners')
tree=ast.parse((OLD/'case_driver.py').read_text(encoding='utf8'))
nodes=[]
for node in tree.body:
    if isinstance(node,ast.If) and "PHASE == 'offline'" in ast.unparse(node.test):break
    nodes.append(node)
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(OLD/'case_driver.py'),'exec'),globals())
exec((H/'residual_driver.py').read_text(encoding='utf8'),globals())
