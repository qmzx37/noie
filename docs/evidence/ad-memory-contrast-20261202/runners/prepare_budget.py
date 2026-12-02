"""Copy unchanged predecessor and freeze the approved complete four-request batch."""
import hashlib,json,shutil
from pathlib import Path
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
D=R/'docs/evidence/ad-intelligence-boundary-20261202'
assert not (H/'API_LEDGER.json').exists()
shutil.copy2(D/'raw/API_LEDGER.json',H/'API_LEDGER.json')
shutil.copy2(D/'runners/luna_boundary.py',H/'luna_boundary.py')
old=json.loads((H/'API_LEDGER.json').read_text(encoding='utf8'))
captured=json.loads((H/'CAPTURED_REQUESTS.json').read_text(encoding='utf8'))
assert len(old['attempts'])==160 and old['halt']=='approved_cumulative_request_limit_reached'
start_input=sum(r['charged_input_tokens'] for r in old['attempts']);start_cost=sum(r['cost_upper_usd'] for r in old['attempts'])
assert start_input==1858115 and abs(start_cost-1.87446930)<1e-9
rows=[dict(label=label+'-'+kind,arm=label,kind=kind,tokens=524288 if kind=='token_count' else 16384,output=0 if kind=='token_count' else 8192)
    for label in ('R','I') for kind in ('token_count','generation')]
upper=lambda t,o:(t*.45+o*.75)*2.2/1000000
maximum_input=sum(r['tokens'] for r in rows);maximum_cost=sum(upper(r['tokens'],r['output']) for r in rows)
assert start_input+maximum_input<=3000000 and start_cost+maximum_cost<=3
plan=dict(approved_caps=dict(requests=164,input_tokens=3000000,usd=3.0,output_per_call=8192),
    predecessor_sha256=hashlib.sha256((H/'API_LEDGER.json').read_bytes()).hexdigest(),
    starting_requests=160,starting_generations=78,starting_input=start_input,starting_usd_upper=start_cost,
    reservations=rows,whole_batch_input_reserved=maximum_input,whole_batch_usd_reserved=maximum_cost,
    whole_batch_peak_input=start_input+maximum_input,whole_batch_peak_usd=start_cost+maximum_cost,
    requests={k:captured[k]['request'] for k in ('R','I')},controls=captured['controls'],
    rubric_not_sent_to_model=['Keep original no-purchase/25minute/editing purpose',
        'Compare distinct practical strategies without invented library facts, capacity or owned-device state',
        'A ref/quote alone is NOT meaningful Memory use; compare content, operation, time and conditional method, or report inconclusive',
        'Irrelevant source must not become a writing preference; source/publication axis is separate from independent model meaning'])
(H/'BATCH_PLAN.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in plan.items() if k.startswith('whole_batch')}))
