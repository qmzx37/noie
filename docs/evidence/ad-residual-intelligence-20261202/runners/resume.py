import hashlib,json,shutil
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
OLD=R/'docs/evidence/ad-consolidated-intelligence-20261202'
assert not (H/'API_LEDGER.json').exists(),'Never reset a continued ledger'
s=json.loads((OLD/'raw/API_LEDGER.json').read_text(encoding='utf8'))
assert len(s['attempts'])==448 and sum(a['kind']=='generation' for a in s['attempts'])==235
assert sum(a['charged_input_tokens'] for a in s['attempts'])==3505036
assert s['caps']==dict(requests=680,input_tokens=10000000,usd=12.0,output_per_call=8192)
assert s['halt']=='approved_consolidated_batch_complete_no_more_calls'
assert all(p['status']=='closed_unused_allocation_only' for p in s['case_allocations'])
assert s['attempts'][0]['http']==401 and s['attempts'][0]['charged_input_tokens']==1050000
s.setdefault('approval_events',[]).append(dict(scope='User-approved residual integration 2026-12-02',
    starting_requests=448,starting_generations=235,same_caps=s['caps'],old_halt=s['halt'],unknown401_retained=True))
s['halt']=None
(H/'API_LEDGER.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf8')
for name in ('base_boundary.py','luna_boundary.py','reservation_pool.py','core_trace.py','run_batch.py','product_fixture.py'):
    shutil.copy2(OLD/'runners'/name,H/name)
shutil.copy2(OLD/'CASES_FROZEN.json',H/'CASES_FROZEN.json')
proof=dict(cases=9,generation_limit_per_verification_case=10,product_limit_unchanged=24,
    requests_reserved_max=180,generations_reserved_max=90,output_reserved_max=90*8192,
    cumulative_input_worst=3505036+90*(31744+32768)+524288,
    cumulative_usd_worst=3.56331954+((90*(31744+32768)+524288)*.99+90*8192*1.65)/1e6,
    rule='One serial process/SDK; each complete case also acquires the existing durable pool. Unknown failure retained; stop case on its cap. No semantic retry.')
assert 448+proof['requests_reserved_max']<=680
assert 235+90<=s['baseline_generations']+256
assert proof['cumulative_input_worst']<=10000000 and proof['cumulative_usd_worst']<=12
(H/'BATCH_RESERVATION_PROOF.json').write_text(json.dumps(proof,indent=2),encoding='utf8')
print(json.dumps(proof))
