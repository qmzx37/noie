"""Reuse existing guarded actual RAM backend; replay real C generation, no API."""
from pathlib import Path
H=Path(__file__).resolve().parent
OLD=Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1')
source=(OLD/'web_backend.py').read_text(encoding='utf8')
source=source.replace("str(H/'deps')",repr(str(OLD/'deps')))
source=source.replace("captured=next(json.loads(r['output_text']) for r in ledger['attempts'] if r['index']==115)",
    "captured=json.loads(json.loads((H/'C_RESULTS.json').read_text(encoding='utf8'))['output'])")
source=source.replace("if MODE=='Question':value=captured","if True:value=captured")
source=source.replace("'controlled typed Memory candidate; NOT independent actual IC01 model PASS'",
    "'actual generation158 Recommendation replay; other boundaries controlled, NOT fresh full /chat inference'")
exec(compile(source,str(OLD/'web_backend.py'),'exec'),globals())
