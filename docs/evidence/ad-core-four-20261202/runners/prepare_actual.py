"""Reuse the prior actual product runner; only approved four cases, no old PASS rerun."""
import ast
from pathlib import Path
H=Path(__file__).resolve().parent
tree=ast.parse((H/'luna_product_run.py').read_text(encoding='utf8'))
tree.body[0:0]=ast.parse("import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).resolve().parent/'deps'))").body
for i,node in list(enumerate(tree.body)):
    if isinstance(node,ast.Import) and any(a.name=='luna_boundary' for a in node.names):
        tree.body[i+1:i+1]=ast.parse("boundary.apply_approved_core_budget() if boundary.STATE['caps']['requests']==96 else None\nassert boundary.STATE['caps']==dict(requests=160,input_tokens=2500000,usd=3.0,output_per_call=8192)").body
        break
class Edit(ast.NodeTransformer):
    def visit_Expr(self,n):
        if isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=='check' and n.value.args and isinstance(n.value.args[0],ast.Constant) and n.value.args[0].value=='N01-ORIGINAL-PLACE-ACTUAL-CHAT':return None
        return self.generic_visit(n)
    def visit_With(self,n):
        self.generic_visit(n)
        if any(isinstance(i.optional_vars,ast.Name) and i.optional_vars.id=='stack' for i in n.items):
            n.body[:0]=ast.parse('import core_trace; core_trace.install(OUT,stack)').body
        return n
tree=Edit().visit(tree)
ast.fix_missing_locations(tree)
(H/'core_model_run.py').write_text(ast.unparse(tree)+'\n',encoding='utf8')
print('Prepared four actual cases; no API transmission in preparation.')
