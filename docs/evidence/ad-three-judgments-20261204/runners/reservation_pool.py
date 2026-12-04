"""Offline-testable, durable case allocation separate from transmitted attempts."""
import threading
from contextlib import contextmanager


def cost(tokens, output=0):
    return (tokens * .99 + output * 1.65) / 1000000


class PoolStopped(RuntimeError):
    pass


class ReservationPool:
    def __init__(self, state, persist):
        self.s, self.persist = state, persist
        self.lock = threading.RLock()
        self.gate = threading.RLock()
        self.active = None
        state.setdefault('case_allocations', [])

    def usage(self):
        rows = self.s['attempts']
        return dict(requests=len(rows), generations=sum(r['kind'] == 'generation' for r in rows),
                    input_tokens=sum(r['charged_input_tokens'] for r in rows),
                    usd=sum(r['cost_upper_usd'] for r in rows))

    def start(self, name, generations=24):
        with self.lock:
            if self.active or any(p['status'] == 'active' for p in self.s['case_allocations']):
                raise PoolStopped('unfinished_case_allocation')
            allocation = dict(requests=2 * generations, generations=generations,
                              input_tokens=generations * (16384 + 17408) + 524288,
                              usd=cost(generations * (16384 + 17408) + 524288, generations * 8192))
            current = self.usage()
            caps = dict(self.s['caps'], generations=self.s['baseline_generations'] + 256)
            caps['requests'] = min(caps['requests'], self.s['baseline_requests'] + 512)
            if any(current[k] + v > caps[k] + 1e-10 for k, v in allocation.items()):
                raise PoolStopped('complete_case_allocation_unavailable')
            self.active = dict(id=len(self.s['case_allocations']) + 1, name=name, status='active',
                               initial=dict(allocation), remaining=dict(allocation))
            self.s['case_allocations'].append(self.active)
            self.persist()

    def reserve(self, kind, tokens, output, digest, now):
        with self.lock:
            if not self.active or self.s.get('halt'):
                raise PoolStopped('no_active_approved_case')
            if kind not in ('token_count', 'generation') or output > 8192:
                raise PoolStopped('invalid_call_contract')
            if kind == 'generation' and (tokens > 17408 or output < 16):
                raise PoolStopped('case_generation_input_or_output_cap')
            if kind == 'token_count' and (tokens != 524288 or output != 0):
                raise PoolStopped('count_reservation_contract')
            values = dict(requests=1, generations=int(kind == 'generation'), input_tokens=tokens, usd=cost(tokens, output))
            remaining = self.active['remaining']
            if any(v > remaining[k] + 1e-10 for k, v in values.items()):
                raise PoolStopped('individual_case_cap_before_dispatch')
            for k, v in values.items():
                remaining[k] -= v
            row = dict(index=len(self.s['attempts']) + 1, kind=kind, request_sha256=digest,
                       charged_input_tokens=tokens, reserved_output_tokens=output, cost_upper_usd=values['usd'],
                       state='reserved_before_dispatch', started_at=now, case_allocation_id=self.active['id'])
            self.s['attempts'].append(row)
            self.persist()
            return row

    def refund_known_difference(self, row, old_tokens, old_cost):
        with self.lock:
            p = self.active
            if not p or row['case_allocation_id'] != p['id']:
                raise PoolStopped('settlement_outside_active_case')
            p['remaining']['input_tokens'] += old_tokens - row['charged_input_tokens']
            p['remaining']['usd'] += old_cost - row['cost_upper_usd']
            self.persist()

    def close(self):
        with self.lock:
            if any(r['state'] == 'reserved_before_dispatch' for r in self.s['attempts']
                   if r.get('case_allocation_id') == self.active['id']):
                raise PoolStopped('unsettled_dispatch')
            self.active['status'] = 'closed_unused_allocation_only'
            self.active = None
            self.persist()

    @contextmanager
    def dispatch(self, recheck):
        with self.gate:
            recheck()
            yield
