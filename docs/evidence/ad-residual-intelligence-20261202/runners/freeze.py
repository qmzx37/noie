import json,hashlib
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
OLD=R/'docs/evidence/ad-consolidated-intelligence-20261202'
f=json.loads((OLD/'CASES_FROZEN.json').read_text(encoding='utf8'))
ids={'IC01-original','IC02-original','ORDER-sufficient-contrast','ORDER-missing','IC01-decisive-prepare','IC01-decisive-start'}
cases=[c for c in f['cases'] if c['id'] in ids]
domains=json.loads((OLD/'DOMAINS_FROZEN.json').read_text(encoding='utf8'))
cases += [c for c in domains if c['id'] in {'owned-vs-desired','revoked-source-followup','corrected-place-purpose-experience'}]
assert len(cases)==9
value=dict(cases=cases,source_originals=[str(OLD/'CASES_FROZEN.json'),str(OLD/'DOMAINS_FROZEN.json')],
    evaluation='Original questions/criteria unchanged. New method metadata/order/read schema under test; semantic assertions never sent to model.',
    comparisons='Reuse old actual A/B and old non-decisive R/I controls; no new superiority benchmark or independent model reviewer claimed.',
    C3='HOLD, original three still share one generic request and injected candidates; no discriminating original context has been supplied.',
    reserves='BATCH_RESERVATION_PROOF.json;9*10 verification ceiling, not a product-generation-limit change')
assert not (H/'RESIDUAL_FROZEN.json').exists()
(H/'RESIDUAL_FROZEN.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
print('Frozen',len(cases),hashlib.sha256((H/'RESIDUAL_FROZEN.json').read_bytes()).hexdigest())
