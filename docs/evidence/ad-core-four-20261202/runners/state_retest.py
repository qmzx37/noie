"""One paid original-state retest only; cumulative boundary and old results preserved."""
import ast, hashlib, json
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
tree=ast.parse((H/'core_model_run.py').read_text(encoding='utf8'))
class OnlyState(ast.NodeTransformer):
    def visit_For(self,n):
        if 'freeze[\'cases\']' in ast.unparse(n.iter):return None
        return self.generic_visit(n)
    def visit_Expr(self,n):
        if isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=='check':
            if n.value.args[0].value!='AD-STATE-TIME-RECOMMENDATION-OBSERVATION':return None
        return self.generic_visit(n)
    def visit_Constant(self,n):
        if n.value=='LUNA_PRODUCT_RESULTS.json':return ast.copy_location(ast.Constant('STATE_RETEST_RESULTS.json'),n)
        return n
files=['backend/agent/activity_comparison.py','backend/agent/joint_judgment.py',
    'backend/agent/lv4/recommendation_adapter.py','backend/agent/lv4/recommendation_specialist.py',
    'backend/agent/lv4/profile_reconsideration.py','backend/lv4_production_service.py',
    'backend/agent/activity_question.py','backend/evals/core_semantic_tests.py']
(H/'VERIFIED_SOURCE_MANIFEST.json').write_text(json.dumps({f:hashlib.sha256((R/f).read_bytes()).hexdigest() for f in files},indent=2),encoding='utf8')
exec(compile(ast.fix_missing_locations(OnlyState().visit(tree)),str(H/'core_model_run.py'),'exec'),globals())
