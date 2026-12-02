"""Current RAM product with exact captured Recommendation; no model transport."""
import ast,json
from pathlib import Path
H=Path(__file__).resolve().parent
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
source=(OLD/'web_backend.py').read_text(encoding='utf8')
source=source.replace("str(H/'deps')",repr(str(OLD/'deps')))
start=source.index("    if MODE=='Memory':")
end=source.index('    ledger=',start)
source=source[:start]+'''    for text in json.loads((H/'WEB_CAPTURE.json').read_text(encoding='utf8'))[MODE]['memories']:
        mid=c.message(text)
        with c.factory() as db:
            row=Memory(user_id=c.uid,kind='experience',content=text,metadata_={});db.add(row);db.flush()
            db.add(MemoryEvidence(memory_id=row.id,message_id=mid));db.flush();bind_provenance(db,row);db.commit();ident=row.id
        memories.append(SelectedMemory(memory_id=ident,content=text,relevance=.95,confidence=.95,
            reason='Exact synthetic captured source',evidence_message_ids=frozenset({mid})))
'''+source[end:]
source=source.replace("captured=next(json.loads(r['output_text']) for r in ledger['attempts'] if r['index']==115)",
 "captured=json.loads((H/'WEB_CAPTURE.json').read_text(encoding='utf8'))[MODE]['candidate']")
start=source.index("model_scope=")
end=source.index('\n    for line',start)
source=source[:start]+"model_scope='exact captured Luna Recommendation replay, auxiliary models controlled; NOT fresh live inference'))"+source[end:]
tree=ast.parse(source)
class Rewrite(ast.NodeTransformer):
    def visit_FunctionDef(self,node):
        self.generic_visit(node)
        if node.name=='writer':node.body[0]=ast.parse('value=captured').body[0]
        return node
exec(compile(ast.fix_missing_locations(Rewrite().visit(tree)),str(OLD/'web_backend.py'),'exec'),globals())
