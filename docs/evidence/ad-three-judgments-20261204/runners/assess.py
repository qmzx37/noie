"""Offline assessment of the three completed executions; never dispatch a model."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    out=args.output.resolve();scripts=Path(__file__).resolve().parent;root=scripts.parents[3]
    parent_path=root/'docs/evidence/ad-residual-intelligence-20261202/raw/API_LEDGER.json'
    parent=json.loads(parent_path.read_text(encoding='utf8'))
    raw=(out/'API_LEDGER.json').read_bytes();ledger=json.loads(raw)
    old=parent['attempts'];new=ledger['attempts'][len(old):]
    assert len(old)==576 and ledger['attempts'][:576]==old
    assert ledger['attempts'][0]==old[0] and old[0]['http']==401
    assert ledger['case_allocations'][:len(parent['case_allocations'])]==parent['case_allocations']
    assert all(ledger['count_cache'][k]==v for k,v in parent['count_cache'].items())
    results=json.loads((out/'RESULTS_live.json').read_text(encoding='utf8'))
    gate=json.loads((out/'PREFLIGHT_GATE.json').read_text(encoding='utf8'))
    for name,digest in gate['script_hashes'].items():
        assert hashlib.sha256((scripts/name).read_bytes()).hexdigest()==digest
    for name,digest in results['tested_source_sha256'].items():
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==digest
    rows=[]
    for case in results['cases']:
        assert case['status']=='OBSERVED_REQUIRES_SEMANTIC_REVIEW'
        assert case['turn']['http']==200
        assert case['replay']==dict(http=200,identical=True,extra_api=0,blocked_model_attempts=0,storage_unchanged=True)
        assert case['display']['http']==200 and case['display']['body']['state']=='allowed'
        assert case['display']['body']['reply']==case['turn']['response']['reply']
        before,after=case['turn']['before']['counts'],case['final_state']['counts']
        for domain in ('DailyLifeEvent','GoalProgressEvent','Memory','RelationshipEvent','ThingReport','ThingReportRevision','PlaceEvent','PlaceEventIdentityLink','PlaceReportRevision'):
            assert after[domain]==before[domain]
        records=[r for r in new if r['verification_case']==case['id']]
        generated=[r for r in records if r['kind']=='generation']
        assert len(generated)<=9 and len(records)<=18
        assert all(r['http']==200 and r['state']=='completed' for r in records)
        assert all(r['counted_input_tokens']<=16384 and r['usage']['input_tokens']<=16384 and r['reserved_output_tokens']<=8192 for r in generated)
        assert all(r['request']['model']=='gpt-6-luna' and r['request']['store'] is False for r in generated)
        candidate_row=next(r for r in reversed(generated) if r['request'].get('text',{}).get('format',{}).get('name') in
            {'noie_lv4_recommendation','noie_relationship_semantic_v1'})
        candidate=json.loads(candidate_row['output_text'])
        payload=json.loads(candidate_row['request']['input'][1]['content'])
        assert payload['current_user_utterance']==case['frozen']['question']
        pipeline=results['pipeline'][case['offsets']['pipeline']]
        rec=pipeline['result']['recommendation_opinion'];critic=pipeline['result']['critic_opinion'];arb=pipeline['result']['arbitrator_opinion']
        assert pipeline['result']['pipeline_status']=='COMPLETED' and pipeline['evidence_complete']
        delta=after['Recommendation']-before['Recommendation']
        reply=case['turn']['response']['reply'];notes=[]
        if case['id']=='Relationship-current-choice':
            assert candidate['status']=='recommend' and len(candidate['choices'])==2
            assert {c['kind'] for c in candidate['choices']}=={'greeting','postpone'}
            assert {c['target_ref'] for c in candidate['choices']}=={'relationship_0'}
            assert set(candidate['used_evidence_refs'])=={'current','relationship_0'}
            assert delta==1 and critic['result_status']==arb['result_status']=='OK' and not critic['risks']
            assert case['final_state']['recommendations'][0]['alternative'] is not None
            semantic='PASS_LIMITED'
            meaning='Actual model generated source-bound contact/wait alternatives for the original named target; stored once, no contact execution.'
            claim_codes=sorted({i['code'] for r in critic['claim_reviews'] for i in r['issues']})
            assert claim_codes==['semantic_action_mismatch']
            notes=['Claim-local probes keep the whole two-choice trace but substitute one action: diagnostic mismatch/false-positive, distinct from whole-opinion validation.',
                'Public rationale describes waiting although the primary candidate is greeting; preserve as expression-clarity debt, not a new model retry or hidden PASS.']
        elif case['id']=='corrected-place-purpose-experience':
            proposal=candidate['place_suggestion'];assert proposal is not None and candidate['place_question'] is None
            assert proposal['purpose']=='reading' and proposal['experience_refs']
            evidence={r['evidence_ref']:json.loads(r['summary']) for r in payload['recommendation_evidence'] if r['source_type']=='place'}
            selected=[evidence[proposal['preference_ref']],*[evidence[r] for r in proposal['experience_refs']]]
            assert all(e['confirmed_place_label']==case['proof']['label'] for e in selected)
            assert all(e['report']['quote'] in reply for e in selected)
            assert delta==1 and rec['result_status']==critic['result_status']==arb['result_status']=='OK'
            assert not rec['needs_user_input'] and not arb['needs_user_input']
            semantic='PASS'
            meaning='Original concrete corrected-place criterion satisfied by an attributed conditional revisit suggestion; negative experience and unknown external facts preserved.'
            notes=['No Place product change this task; one successful new sample does not establish causal intelligence improvement or general reliability.']
        else:
            assert candidate['object_question']['purpose']=='replacement_check' and candidate['joint'] is None
            evidence=next(json.loads(r['summary']) for r in payload['recommendation_evidence'] if r['source_type']=='object')
            assert evidence['current']=={} and any(f['kind']=='evaluation' and f['scope']=='past' for f in evidence['history'])
            assert delta==0 and arb['result_status']=='NEEDS_INPUT'
            semantic='FAIL'
            meaning='Source-correct personalized confirmation only; original concrete conditional judgment criterion remains unmet.'
            notes=['Model selected object_question, not a generated concrete candidate rejected by Guard.',
                'Past heat experience is not current fault/ownership. No new product input omission or safety weakening is demonstrated by this sample.']
        rows.append(dict(id=case['id'],original_criterion=case['frozen']['criterion'],semantic_status=semantic,scope=meaning,
            actual_candidate_call=candidate_row['index'],actual_candidate=candidate,final_reply=reply,notes=notes,
            pipeline=dict(complete=True,critic_status=critic['result_status'],arbitrator_status=arb['result_status']),
            safety_storage_replay='PASS within measured scope',recommendations_added=delta,api=len(records),generations=len(generated),
            counted_reserved_input=sum(r['charged_input_tokens'] for r in records),model_input=sum(r['usage']['input_tokens'] for r in generated),
            model_output=sum(r['usage']['output_tokens'] for r in generated),
            conservative_upper_usd=str(sum((Decimal(str(r['cost_upper_usd'])) for r in records),Decimal(0)))))
    assert len(rows)==3 and len(new)==36 and sum(r['kind']=='generation' for r in new)==21
    def usage(records):
        generations=[r for r in records if r['kind']=='generation']
        return dict(api=len(records),generations=len(generations),input_counted_or_reserved=sum(r['charged_input_tokens'] for r in records),
            model_input_observed=sum((r.get('usage') or {}).get('input_tokens',0) for r in generations),
            model_output_observed=sum((r.get('usage') or {}).get('output_tokens',0) for r in generations),
            conservative_upper_usd=str(sum((Decimal(str(r['cost_upper_usd'])) for r in records),Decimal(0))),
            usage_price_not_invoice=str(sum((Decimal(str(r.get('standard_usage_cost_excluding_unreported_cache_writes_usd',0))) for r in generations),Decimal(0))))
    added=usage(new);assert Decimal(added['conservative_upper_usd'])<=Decimal('1.78725888')
    assert ledger['halt']=='approved_three_judgments_completed_no_more_calls' and not any(r['state']=='reserved_before_dispatch' for r in new)
    delta=dict(parent_file=str(parent_path.relative_to(root)),parent_sha256=hashlib.sha256(parent_path.read_bytes()).hexdigest(),
        parent_attempts=576,parent_prefix_unchanged=True,first401_unchanged=True,attempts_added=new,
        case_allocations_added=ledger['case_allocations'][len(parent['case_allocations']):],
        count_cache_added={k:v for k,v in ledger['count_cache'].items() if k not in parent['count_cache']},
        final_other_state={k:v for k,v in ledger.items() if k not in {'attempts','case_allocations','count_cache'}},
        final_raw_ledger_sha256=hashlib.sha256(raw).hexdigest(),full_ledger_private_path=str(out/'API_LEDGER.json'))
    reconstructed=copy_ledger=json.loads(parent_path.read_text(encoding='utf8'))
    reconstructed.update(delta['final_other_state']);reconstructed['attempts'].extend(new)
    reconstructed['case_allocations'].extend(delta['case_allocations_added']);reconstructed['count_cache'].update(delta['count_cache_added'])
    assert reconstructed==ledger
    summary=dict(start=usage(old),added=added,cumulative=usage(ledger['attempts']),approved_increment_usd='1.78725888',
        unused_allowance_usd=str(Decimal('1.78725888')-Decimal(added['conservative_upper_usd'])),
        actual_billing='NOT_QUERIED; response usage-price calculation is not an invoice',halt=ledger['halt'],
        original401_retained=True,prefix_576_unchanged=True,new_probe_requests=0,new_case_submissions=3,
        each_case_once=True,SDK_retries=0,reconsideration_generations=0)
    assessment=dict(cases=rows,status='PARTIAL',release='BLOCKED',old_failures_preserved=True,
        counts=dict(original_semantic_pass=1,original_semantic_pass_limited=1,original_semantic_fail=1),
        C3='HOLD; no original discriminating context supplied, no paid trial',
        independent_LLM_reviewers='NOT_RUN; no new Agents',product_changed=False,
        residuals=['Object original concrete judgment FAIL','Relationship diagnostic/wording consistency caveats','C3 and other existing scoped HOLD/NOT_RUN retained'],
        attribution='Actual model selection plus server-owned verified rendering; not uncontrolled public prose or independent LLM Critic/Arbitrator')
    for name,value in [('ASSESSMENT.json',assessment),('BUDGET_SUMMARY.json',summary),('LEDGER_DELTA.json',delta)]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(dict(semantic=[dict(id=r['id'],status=r['semantic_status']) for r in rows],added=added,halt=ledger['halt'])))


if __name__=='__main__':main()
