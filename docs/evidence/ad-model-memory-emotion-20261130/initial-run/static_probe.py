"""Read-only source/metadata inventory; never imports app settings or credentials."""
import ast,collections,hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
out={'baseline':'bb4f50d85effafd2964cab270b68136befecb4cf','prompts':{}}
for file,name in [('backend/openai_analyzer.py','SYSTEM_PROMPT'),('backend/agent/prompts.py','ORCHESTRATOR_SYSTEM_PROMPT')]:
    data=(REPO/file).read_bytes();tree=ast.parse(data.decode('utf-8-sig'))
    node=next(n.value for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in n.targets))
    if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='strip' and not node.args and not node.keywords:
        text=ast.literal_eval(node.func.value).strip()
    else:text=ast.literal_eval(node)
    positions=collections.defaultdict(list)
    for i,line in enumerate(text.splitlines(),1):
        if line.strip():positions[line].append(i)
    out['prompts'][name]={'file':file,'source_sha256':hashlib.sha256(data).hexdigest(),'chars':len(text),
        'exact_duplicate_lines':[{'text':line,'positions':nums} for line,nums in positions.items() if len(nums)>1]}
sys.path.insert(0,'C:/llm/llama.cpp/gguf-py')
from gguf import GGUFReader
out['models']=[]
for path in Path('C:/llm/models').glob('*.gguf'):
    reader=GGUFReader(path,'r')
    out['models'].append({'file':str(path),'bytes':path.stat().st_size,'context':reader.fields['llama.context_length'].contents(),
        'architecture':reader.fields['general.architecture'].contents(),'name':reader.fields['general.name'].contents()})
out['base_model_sha256']=hashlib.file_digest(Path('C:/llm/models/llama3-8b-instruct.Q4_K_M.gguf').open('rb'),'sha256').hexdigest()
(ROOT/'STATIC.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(out,ensure_ascii=False,indent=2))
