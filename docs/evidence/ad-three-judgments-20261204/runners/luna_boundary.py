"""Approved evaluation boundary. No product prompt, ownership or Guard changes."""
import json
import os
import time
from contextvars import ContextVar
from pathlib import Path
import base_boundary as b
from reservation_pool import ReservationPool, PoolStopped

STATE, MODEL, LOCK, LEDGER = b.STATE, b.MODEL, b.LOCK, b.LEDGER
VerificationStopped = b.VerificationStopped


def persist():
    tmp = LEDGER.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(STATE, ensure_ascii=False, indent=2), encoding='utf8')
    os.replace(tmp, LEDGER)


b.persist = persist
pool = ReservationPool(STATE, persist)
revalidate = None
wire_access = ContextVar('approved_verification_wire', default=False)
CASE = None
REPLAY = False
MODEL_ATTEMPTS = 0
BLOCKED_REPLAY = 0
ALLOWED_CASES = {'Relationship-current-choice','corrected-place-purpose-experience','corrected-experience-judgment'}
SEEN_CASES = set()
BASE_REQUESTS = 576
BASE_GENERATIONS = 307
BASE_INPUT = 4167376
BASE_USD = 4.24811904
INCREMENT = 1.78725888


def begin_case(name):
    global CASE
    if CASE is not None or name not in ALLOWED_CASES or name in SEEN_CASES:
        raise VerificationStopped('case_not_unique_or_authorized')
    CASE = dict(name=name,requests=0,generations=0)
    SEEN_CASES.add(name)


def end_case():
    global CASE
    result = dict(CASE)
    CASE = None
    return result


def recheck():
    from private_model_access import require_private_model_access
    require_private_model_access()
    if revalidate is None:
        raise VerificationStopped('missing_synthetic_case_access_guard')
    revalidate()


def reserve(kind, tokens, output, digest):
    if CASE is None or REPLAY:
        raise VerificationStopped('no_current_unique_case_or_replay_only')
    usage=pool.usage()
    value=(tokens*.99+output*1.65)/1000000
    if (CASE['requests']>=18 or (kind=='generation' and CASE['generations']>=9)
            or usage['requests']-BASE_REQUESTS>=54
            or usage['generations']-BASE_GENERATIONS+int(kind=='generation')>27
            or usage['input_tokens']-BASE_INPUT+tokens>1436672
            or usage['usd']-BASE_USD+value>INCREMENT+1e-10):
        STATE['halt']='approved_three_batch_cap_would_be_exceeded';persist()
        raise VerificationStopped('approved_three_batch_cap_would_be_exceeded')
    try:
        row=pool.reserve(kind, tokens, output, digest, time.time())
        row['verification_case']=CASE['name']
        CASE['requests']+=1
        CASE['generations']+=int(kind=='generation')
        persist()
        return row
    except PoolStopped as exc:
        raise VerificationStopped(str(exc)) from None


original_finish = b.finish


def finish(row, **kwargs):
    t, c = row['charged_input_tokens'], row['cost_upper_usd']
    original_finish(row, **kwargs)
    if kwargs.get('error') or (row['kind']=='generation' and kwargs.get('usage') is None):
        STATE['halt']='verification_error_or_unknown_usage';persist()
        return
    pool.refund_known_difference(row, t, c)


b.reserve, b.finish = reserve, finish
original_wire = b.wire_guard


def wire_guard(request):
    original_wire(request)
    recheck()
    if not pool.active:
        raise VerificationStopped('no_whole_case_reservation')
    wire_access.set(True)


if b.SDK_CLIENT is not None:
    b.SDK_CLIENT._client.event_hooks['request'] = [wire_guard]


class LunaClient(b.LunaClient):
    def create(self, **request):
        global MODEL_ATTEMPTS, BLOCKED_REPLAY
        MODEL_ATTEMPTS+=1
        if REPLAY:
            BLOCKED_REPLAY+=1
            raise VerificationStopped('replay_must_not_generate')
        if not b.LIVE:
            raise VerificationStopped('offline_preflight_no_model')
        if CASE is None or CASE['generations']>=9:
            STATE['halt']='case_generation_limit';persist()
            raise VerificationStopped('case_generation_limit')
        try:
            with pool.dispatch(recheck):
                return super().create(**request)
        finally:
            wire_access.set(False)


def summary():
    return dict(b.summary(), active_case=pool.active['name'] if pool.active else None,
                output_tokens_observed=sum((a.get('usage') or {}).get('output_tokens', 0) for a in STATE['attempts']),
                cap_generations_new=256, caps=STATE['caps'])
