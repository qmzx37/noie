"""Read installed GGUF metadata using the installed upstream GGUF reader."""
from pathlib import Path
import json,sys
sys.path.insert(0,'C:/llm/llama.cpp/gguf-py')
from gguf import GGUFReader
rows=[]
for path in Path('C:/llm/models').glob('*.gguf'):
    reader=GGUFReader(path,'r')
    rows.append({'path':str(path),'size':path.stat().st_size,'metadata':{key:reader.fields[key].contents() for key in
        ('general.name','general.architecture','llama.context_length','llama.rope.scaling.type','llama.rope.scaling.factor') if key in reader.fields}})
Path(__file__).with_name('INSTALLED_MODEL_METADATA.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(rows,ensure_ascii=False))
