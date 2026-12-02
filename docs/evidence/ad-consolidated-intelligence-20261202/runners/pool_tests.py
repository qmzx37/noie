import copy
import threading
import time
import unittest
from reservation_pool import ReservationPool, PoolStopped, cost


class Tests(unittest.TestCase):
    def setUp(self):
        self.s = dict(attempts=[dict(kind='token_count', charged_input_tokens=1050000,
                                   cost_upper_usd=1.0395, state='failed', http=401)],
                      caps=dict(requests=680, input_tokens=10000000, usd=12),
                      baseline_requests=164, baseline_generations=80)
        self.p = ReservationPool(self.s, lambda: None)

    def test_pool_and_requests_are_separate(self):
        self.p.start('case'); self.assertEqual(len(self.s['attempts']), 1)
        self.p.reserve('token_count', 524288, 0, 'x', time.time())
        self.assertEqual(self.p.usage()['requests'], 2)
        self.assertEqual(self.p.usage()['generations'], 0)

    def test_unknown_is_never_released(self):
        before = copy.deepcopy(self.s['attempts'][0]); self.p.start('case')
        r = self.p.reserve('token_count', 524288, 0, 'x', time.time())
        r['state'] = 'failed'; self.p.close()
        self.assertEqual(r['charged_input_tokens'], 524288)
        self.assertEqual(self.s['attempts'][0], before)

    def test_no_overlapping_case(self):
        self.p.start('a')
        with self.assertRaises(PoolStopped): self.p.start('b')

    def test_unfinished_durable_reservation_rejects_restart(self):
        self.p.start('a'); other = ReservationPool(self.s, lambda: None)
        with self.assertRaises(PoolStopped): other.start('b')

    def test_global_caps_before_any_wire(self):
        for key, value in [('requests', 1), ('input_tokens', 1050000), ('usd', 1.04)]:
            old = self.s['caps'][key]; self.s['caps'][key] = value
            with self.assertRaises(PoolStopped): self.p.start('case')
            self.assertEqual(len(self.s['attempts']), 1); self.s['caps'][key] = old

    def test_individual_generation_and_output(self):
        self.p.start('small', generations=1)
        for tokens, output in [(32769, 8192), (1000, 8193)]:
            with self.assertRaises(PoolStopped): self.p.reserve('generation', tokens, output, 'x', 0)
        r = self.p.reserve('generation', 1000, 8192, 'x', 0); r['state'] = 'completed'
        with self.assertRaises(PoolStopped): self.p.reserve('generation', 1000, 8192, 'x', 0)

    def test_success_settlement_only_returns_known_difference(self):
        self.p.start('case'); r = self.p.reserve('token_count', 524288, 0, 'x', 0)
        old_t, old_c = r['charged_input_tokens'], r['cost_upper_usd']
        r.update(charged_input_tokens=5000, cost_upper_usd=cost(5000), state='completed')
        self.p.refund_known_difference(r, old_t, old_c)
        self.assertEqual(self.p.active['remaining']['input_tokens'] + self.p.usage()['input_tokens'],
                         self.p.active['initial']['input_tokens'] + 1050000)

    def test_serial_gate_rechecks_after_wait(self):
        allowed = [True]; checked = threading.Event(); rejected = []
        def check():
            checked.set()
            if not allowed[0]: raise PoolStopped('permission_revoked')
        def worker():
            try:
                with self.p.dispatch(check): rejected.append('sent')
            except PoolStopped: rejected.append('blocked')
        with self.p.gate:
            t = threading.Thread(target=worker); t.start()
            self.assertFalse(checked.wait(.05)); allowed[0] = False
        t.join(); self.assertEqual(rejected, ['blocked'])

    def test_unsettled_and_halt_stop_without_retry(self):
        self.p.start('case'); r = self.p.reserve('token_count', 524288, 0, 'x', 0)
        with self.assertRaises(PoolStopped): self.p.close()
        self.s['halt'] = '401'
        with self.assertRaises(PoolStopped): self.p.reserve('token_count', 524288, 0, 'x', 0)
        self.assertEqual(len(self.s['attempts']), 2)


if __name__ == '__main__': unittest.main(verbosity=2)
