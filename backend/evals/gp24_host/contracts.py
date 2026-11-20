"""One bounded GP24 HTTP/Web session; these IDs are new, not Native/B6 cases."""
CASES = [
    ('H01', 'http_auth_owner_readonly'), ('H02', 'http_binding_and_generic_gate'),
    ('W01', 'new_pair_minimum_and_reported_completion'), ('W02', 'existing_pair_maximum_not_auto_complete'),
    ('W03', 'cancel_and_duplicate_requests'), ('W04', 'stale_review_requires_recheck'),
    ('W05', 'link_domain_failure_explicit_retry'), ('W06', 'progress_domain_failure_explicit_retry'),
    ('W07', 'link_finalize_failure_explicit_retry'), ('W08', 'progress_finalize_failure_explicit_retry'),
    ('W09', 'lost_response_unknown_readback'), ('W10', 'completed_downward_choices_and_null'),
    ('W11', 'restricted_evidence_and_account_switch'), ('W12', 'desktop_narrow_readonly_layout'),
]
FAULTS = ('none', 'link_domain', 'progress_domain', 'link_finalize', 'progress_finalize', 'response_delay')


def control_filename(kind, sequence):
    if kind not in ('CONTROL', 'CONTROL_ACK') or type(sequence) is not int or sequence < 1:
        raise RuntimeError('INVALID_CONTROL_MESSAGE')
    return kind+'-'+str(sequence)+'.json'
