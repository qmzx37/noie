"""Mechanical extraction; semantic judgments are separately authored in REPORT."""
import hashlib,json
from decimal import Decimal
from pathlib import Path
H=Path(__file__).resolve().parent;R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
def read(p):return json.loads(Path(p).read_text(encoding='utf8'))
ledger=read(H/'API_LEDGER.json');prior=read(R/'docs/evidence/ad-consolidated-intelligence-20261202/raw/API_LEDGER.json')
assert ledger['attempts'][:448]==prior['attempts'];assert len(prior['attempts'])==448
def stats(rows):
    usage=[r for r in rows if r.get('usage')]
    return dict(requests=len(rows),generations=sum(r['kind']=='generation'for r in rows),
      input_counted_or_reserved=sum(r.get('charged_input_tokens',0)for r in rows),
      upper_usd=str(sum((Decimal(str(r.get('cost_upper_usd',0)))for r in rows),Decimal(0))),
      observed_usage_rows=len(usage),observed_input_tokens=sum(r['usage'].get('input_tokens',0)for r in usage),
      observed_output_tokens=sum(r['usage'].get('output_tokens',0)for r in usage),
      standard_usage_cost_not_invoice=str(sum((Decimal(str(r.get('standard_usage_cost_excluding_unreported_cache_writes_usd',0)))for r in rows),Decimal(0))))
budget=dict(start=stats(ledger['attempts'][:448]),added=stats(ledger['attempts'][448:]),cumulative=stats(ledger['attempts']),
 caps=ledger['caps'],original_448_rows_byte_semantics_unchanged=True,first_401_reservation_preserved=True,
 actual_billing='NOT_QUERIED; response usage and standard prices are not an invoice',active_cases=[c for c in ledger['case_allocations']if c['status']=='active'])
assert not budget['active_cases'];assert ledger['halt'] is None
(H/'BUDGET_SUMMARY.json').write_text(json.dumps(budget,indent=2),encoding='utf8')
rows=[]
for phase in ('core','memory','domains','verify'):
    d=read(H/f'RESULTS_{phase}.json')
    for c in d['cases']:
        domain=isinstance(c['observed'],dict)
        t=c['observed']['turn'] if domain else c['observed'][0]
        before=c['observed']['before_decision'] if domain else t['before']
        retry=c['observed']['retry']if domain else c['retry']
        counts=t['after']['counts'];prior_counts=before['counts']
        rows.append(dict(phase=phase,id=c['id'],question=c['frozen']['question'],criterion=c['frozen']['criterion'],
         reply=t['response'].get('reply'),http=t['http'],retry=retry,SQL=t['sql'],api=c['api_requests'],seconds=c['seconds'],
         delta={k:v-prior_counts[k]for k,v in counts.items()},source_manifest=d.get('tested_source_sha256')))
        assert t['http']==200 and retry['http']==200 and retry['identical']and retry['extra_api']==0
(H/'OBSERVATIONS.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
comparison=[]
for name in ('RJ01','RJ02','RJ03','RJ04','RJ05'):
    data={}
    for key,path in [('before','baseline-results/EVIDENCE.json'),('after','focused/EVIDENCE.json')]:
        value=next(r for r in read(H/path)['results']if r['id']==name)
        calls=[o for o in value['observations']if o.get('path')=='/chat']
        data[key]=dict(status=value['status'],error=value['error'],SQL=[o['SQL']for o in calls])
    comparison.append(dict(id=name,**data))
(H/'CONTROLLED_BEFORE_AFTER.json').write_text(json.dumps(comparison,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(budget,ensure_ascii=False,indent=2));print([(r['id'],r['SQL'])for r in rows]);print(comparison)
