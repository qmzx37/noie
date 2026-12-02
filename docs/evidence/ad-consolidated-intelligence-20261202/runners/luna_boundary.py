"""Approved evaluation boundary. No product prompt, ownership or Guard changes."""
import json
import os
import time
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


def recheck():
    from private_model_access import require_private_model_access
    require_private_model_access()
    if revalidate is None:
        raise VerificationStopped('missing_synthetic_case_access_guard')
    revalidate()


def reserve(kind, tokens, output, digest):
    try:
        return pool.reserve(kind, tokens, output, digest, time.time())
    except PoolStopped as exc:
        raise VerificationStopped(str(exc)) from None


original_finish = b.finish


def finish(row, **kwargs):
    t, c = row['charged_input_tokens'], row['cost_upper_usd']
    original_finish(row, **kwargs)
    pool.refund_known_difference(row, t, c)


b.reserve, b.finish = reserve, finish
original_wire = b.wire_guard


def wire_guard(request):
    original_wire(request)
    recheck()
    if not pool.active:
        raise VerificationStopped('no_whole_case_reservation')


b.SDK_CLIENT._client.event_hooks['request'] = [wire_guard]


class LunaClient(b.LunaClient):
    def create(self, **request):
        with pool.dispatch(recheck):
            return super().create(**request)


def summary():
    return dict(b.summary(), active_case=pool.active['name'] if pool.active else None,
                output_tokens_observed=sum((a.get('usage') or {}).get('output_tokens', 0) for a in STATE['attempts']),
                cap_generations_new=256, caps=STATE['caps'])
