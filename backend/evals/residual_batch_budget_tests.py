"""Offline reservation proof only: no SDK, credentials, ledger writes or dispatch."""
import copy
import hashlib
import json
from pathlib import Path
import runpy


def main():
    root = Path(__file__).resolve().parents[2]
    evidence = root/'docs/evidence/ad-residual-intelligence-20261202'
    ledger_path = evidence/'raw/API_LEDGER.json'
    original = ledger_path.read_bytes()
    ledger = json.loads(original)
    module = runpy.run_path(str(evidence/'runners/reservation_pool.py'))
    Pool, Stopped, cost = module['ReservationPool'], module['PoolStopped'], module['cost']
    state = copy.deepcopy(ledger)
    # 승인 이후의 산술만 메모리 사본에서 가정합니다. 원본 halt/원장은 변경하지 않습니다.
    state['halt'] = None
    pool = Pool(state, lambda: None)
    first = copy.deepcopy(state['attempts'][0])
    # 기존 원장의 내부 생성 상한도 지킵니다. 30회는 현재 잔여 생성 한도를 넘습니다.
    try:
        pool.start('PROPOSAL_ONLY-rejected-30', generations=30)
    except Stopped:
        pass
    else:
        raise AssertionError('existing generation ceiling bypassed')
    pool.start('PROPOSAL_ONLY-three-residual-cases', generations=27)
    allocation = dict(pool.active['initial'])
    assert allocation == dict(requests=54, generations=27, input_tokens=2266112, usd=cost(2266112, 221184))
    # Only one count request is outstanding: a shared temporary reserve, NOT shared source authority/cache.
    for case in range(3):
        for generation in range(9):
            row = pool.reserve('token_count', 524288, 0, str((case, generation)), 'offline')
            previous_tokens, previous_cost = row['charged_input_tokens'], row['cost_upper_usd']
            row.update(charged_input_tokens=31744, cost_upper_usd=cost(31744), state='completed')
            pool.refund_known_difference(row, previous_tokens, previous_cost)
            row = pool.reserve('generation', 32768, 8192, str((case, generation)), 'offline')
            row['state'] = 'completed'
    try:
        pool.reserve('token_count', 524288, 0, 'one-too-many', 'offline')
    except Stopped:
        pass
    else:
        raise AssertionError('batch request cap not enforced')
    pool.close()
    assert state['attempts'][0] == first and ledger_path.read_bytes() == original
    # Unknown count usage is not refunded and the pool cannot close successfully.
    pending_state = copy.deepcopy(ledger)
    pending_state['halt'] = None
    pending = Pool(pending_state, lambda: None)
    pending.start('PROPOSAL_ONLY-unknown-count', generations=27)
    pending.reserve('token_count', 524288, 0, 'unknown', 'offline')
    try:
        pending.close()
    except Stopped:
        pass
    else:
        raise AssertionError('unsettled usage was released')
    print(json.dumps(dict(status='PASS', scope='Offline arithmetic, not API execution or execution approval',
        batch_allocation=allocation, output_reservation=221184, per_case_generation_cap=9,
        existing_generation_ceiling=state['baseline_generations']+256, rejected_30_generation_plan=True,
        original_halt_preserved=ledger.get('halt'), paid_execution_authorized=False,
        serial_only=True, unknown_usage_not_released=True,
        original_401_unchanged=True, ledger_sha256=hashlib.sha256(original).hexdigest(),
        new_actual_requests=0, new_actual_cost_usd='0')))


if __name__ == '__main__':
    main()
