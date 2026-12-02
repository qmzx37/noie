"""Package only synthetic evidence and historical runner snapshots; no browser profile."""
import hashlib
import json
import re
import shutil
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
T=R/'docs/evidence/ad-consolidated-intelligence-20261202'
assert T.resolve().is_relative_to((R/'docs/evidence').resolve())
assert not T.exists(),'Preserve any preexisting evidence packet'
T.mkdir();(T/'raw').mkdir();(T/'runners').mkdir();(T/'chrome').mkdir()
s=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
correction={}
for mode,name in [('Question','ORDER-missing'),('ProvidedTasks','ORDER-missing'),('Memory','IC01-decisive-prepare')]:
    allocation=next(p['id'] for p in reversed(s['case_allocations']) if p['name']==name)
    row=next(r for r in s['attempts'] if r.get('case_allocation_id')==allocation and r['kind']=='generation'
        and (r['request'].get('text') or {}).get('format',{}).get('name')=='noie_lv4_recommendation')
    expected=json.loads((H/'WEB_CAPTURE.json').read_text(encoding='utf8'))[mode]
    assert json.loads(row['output_text'])==expected
    correction[mode]=dict(actual_generation_index=row['index'],original_case=name,
        scope='Captured actual Recommendation replay through current RAM /chat in actual Chrome; auxiliary model outputs controlled, not fresh inference',
        raw_label_issue='Inherited old fixture label115/Memory; this source-verified mapping corrects labels, not observations/assertions')
(H/'WEB_SCOPE_CORRECTION.json').write_text(json.dumps(correction,ensure_ascii=False,indent=2),encoding='utf8')
for p in H.glob('*.py'):shutil.copy2(p,T/'runners'/p.name)
for p in H.glob('*.json'):
    target=T/'raw'/p.name if p.name.startswith('RESULTS_') or p.name in {'API_LEDGER.json','WEB_CAPTURE.json'} else T/p.name
    shutil.copy2(p,target)
shutil.copy2(H/'REPORT.txt',T/'REPORT.txt')
shutil.copytree(H/'focused',T/'focused')
for mode in ('Question','Memory','ProvidedTasks'):
    dst=T/'chrome'/mode;dst.mkdir()
    for p in (H/'chrome-batch'/mode).iterdir():
        if p.is_file() and p.suffix in {'.json','.png','.log'}:shutil.copy2(p,dst/p.name)
shutil.copy2(H/'chrome-batch/SUMMARY.json',T/'chrome/SUMMARY.json')
files=[]
for p in sorted(T.rglob('*')):
    if p.is_file():
        raw=p.read_bytes()
        if p.suffix in {'.py','.json','.txt','.log'}:
            assert not re.search(rb'sk-[A-Za-z0-9_-]{16,}',raw), 'Potential secret; stop packaging without echoing it'
        files.append(dict(path=str(p.relative_to(T)).replace('\\','/'),size=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
(T/'MANIFEST.json').write_text(json.dumps(dict(files=files,excludes=['browser profiles','runtime dependencies','tokens/headers','operating data'],
    runner_note='Historical snapshots. Default run is blocked by missing/halted continued ledger; no new approval implied.'),indent=2),encoding='utf8')
print(json.dumps(dict(packet=str(T),files=len(files),bytes=sum(f['size'] for f in files),potential_key_literals=0)))
