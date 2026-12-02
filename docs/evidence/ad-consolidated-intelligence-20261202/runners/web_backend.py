"""Chrome product-route replay of captured live candidates; no external inference."""
import ast
import json
from pathlib import Path
H=Path(__file__).resolve().parent
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
source=(OLD/'web_backend.py').read_text(encoding='utf8')
source=source.replace("str(H/'deps')",repr(str(OLD/'deps')))
source=source.replace("text='사용자는 조용한 공간에서 글을 쓰는 것을 선호한다고 명시했다. 도서관의 현재 혼잡도나 영업시간은 확인되지 않았다.'",
    "text='원고를 다듬을 때 문장부터 고치면 전체 흐름을 놓쳐 다시 고치는 일이 많았어. 전체 구성과 수정 기준을 먼저 살폈을 때 덜 헤맸어.'")
source=source.replace("kind='preference'","kind='experience'")
source=source.replace("captured=next(json.loads(r['output_text']) for r in ledger['attempts'] if r['index']==115)",
    "captured=json.loads((H/'WEB_CAPTURE.json').read_text(encoding='utf8'))[MODE]")
source=source.replace("'controlled typed Memory candidate; NOT independent actual IC01 model PASS'",
    "'captured actual fixed Memory Recommendation replay; other models controlled, not fresh live /chat'")
tree=ast.parse(source)
class Replace(ast.NodeTransformer):
    def visit_FunctionDef(self,node):
        self.generic_visit(node)
        if node.name=='writer':
            assert isinstance(node.body[0],ast.If)
            node.body[0]=ast.parse('value=captured').body[0]
        return node
tree=Replace().visit(tree)
exec(compile(ast.fix_missing_locations(tree),str(OLD/'web_backend.py'),'exec'),globals())
