"""Rebuild the exact stopped ledger from archived parent plus raw delta; no API."""
import argparse
import hashlib
import json
from pathlib import Path


def rebuild():
    scripts=Path(__file__).resolve().parent;home=scripts.parent;root=scripts.parents[3]
    delta=json.loads((home/'raw/LEDGER_DELTA.original.json').read_text(encoding='utf8'))
    parent=root/delta['parent_file'];raw=parent.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==delta['parent_sha256']
    state=json.loads(raw)
    assert len(state['attempts'])==delta['parent_attempts']
    state.update(delta['final_other_state'])
    state['attempts'].extend(delta['attempts_added'])
    state['case_allocations'].extend(delta['case_allocations_added'])
    state['count_cache'].update(delta['count_cache_added'])
    text=json.dumps(state,ensure_ascii=False,indent=2)
    for newline in ('\r\n','\n'):
        result=text.replace('\n',newline).encode('utf8')
        if hashlib.sha256(result).hexdigest()==delta['final_raw_ledger_sha256']:
            return result
    raise AssertionError('ledger reconstruction hash mismatch')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);args=parser.parse_args()
    result=rebuild()
    if args.output:
        with args.output.open('xb') as file:file.write(result)
    print(json.dumps(dict(exact_raw_reconstruction='PASS',sha256=hashlib.sha256(result).hexdigest(),
        writes=int(args.output is not None),new_api=0)))
