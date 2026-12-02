import json
import shutil
from pathlib import Path

H = Path(__file__).resolve().parent
assert H.name!='runners', 'Archived initialization is not authorization to reset a budget'
R = Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
old = R/'docs/evidence/ad-memory-contrast-20261202'
s = json.loads((old/'raw/API_LEDGER.json').read_text(encoding='utf8'))
assert len(s['attempts']) == 164
assert sum(a['charged_input_tokens'] for a in s['attempts']) == 1876367
assert sum(a['kind'] == 'generation' for a in s['attempts']) == 80
assert s['attempts'][0]['http'] == 401 and s['attempts'][0]['charged_input_tokens'] == 1050000
assert not (H/'API_LEDGER.json').exists(), 'Never reset an existing ledger'
s.setdefault('approval_events', []).append(dict(scope='user-approved consolidated integration 2026-12-02',
    starting_requests=164, starting_generations=80, old_caps=s['caps'], prior_halt=s['halt'],
    unknown_401_retained=True))
s['caps'] = dict(requests=680, input_tokens=10000000, usd=12.0, output_per_call=8192)
s.update(halt=None, baseline_requests=164, baseline_generations=80)
(H/'API_LEDGER.json').write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding='utf8')
shutil.copy2(old/'runners/luna_boundary.py', H/'base_boundary.py')
shutil.copy2(R/'docs/evidence/ad-core-four-20261202/runners/core_trace.py', H/'core_trace.py')
shutil.copy2(old/'NEXT_BATCH_PLAN.json', H/'APPROVED_PLAN.json')
print('Inherited 164 requests,80 generations,1876367 input; approved caps transitioned without release.')
