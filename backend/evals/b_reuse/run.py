"""Run selected existing RAM regressions in a bounded, sanitized child process."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = [
    'test_P01_cache_owner', 'test_P24_normal_cache',
    'test_L01_changed_tool_cannot_skip_registration_binding',
    'test_Route03_mismatched_principal_is_403',
    'test_B11_complete_owner', 'test_B19_complete_normal',
    'test_C11_complete_owner', 'test_C19_complete_normal',
    'test_E10_complete_owner', 'test_E18_complete_normal',
    'test_M01_five_domains_cumulative_read_only',
    'test_M02_relationship_failure_retry_preserves_five_domains',
]


def child(output, names):
    # Existing helper installs the network/process/file-DB/.env audit before product imports.
    sys.path.insert(0, str(ROOT))
    sys.argv = [str(__file__), 'portable', *names]
    import public_action_regression as public
    import relationship_regression as prior

    if len(set(names)) != len(names) or any(
            not name.startswith('test_') or not callable(getattr(public.Cases, name, None))
            for name in names):
        raise ValueError('UNKNOWN_OR_DUPLICATE_CASE')
    result = prior.SafeResult()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        unittest.TestSuite(public.Cases(name) for name in names).run(result)
    done = {row['case'] for row in result.rows}
    result.rows.extend(dict(case=name, status='NOT_RUN') for name in names if name not in done)
    counts = {state: sum(row['status'] == state for row in result.rows)
              for state in ('PASS', 'FAIL', 'ERROR', 'NOT_RUN')}
    report = dict(cases=result.rows, counts=counts, safety=prior.SAFE,
                  scope='PORTABLE_RAM_REGRESSIONS_NOT_NATIVE_HTTP_OR_FROZEN7', retries=0)
    with (output/'cases.json').open('x', encoding='utf8') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print(json.dumps(dict(counts=counts, safety=prior.SAFE)), flush=True)
    return 0 if result.wasSuccessful() else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('cases', nargs='*', help='Existing test method names; default: 12 portability cases')
    args = parser.parse_args()
    names = args.cases or DEFAULT_CASES
    if args.child is not None:
        return child(args.child, names)
    output = Path(tempfile.mkdtemp(prefix='noie-b-reuse-'))
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT'}}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1',
               PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    timed_out = False
    with (output/'stdout.txt').open('x') as stdout, (output/'stderr.txt').open('x') as stderr:
        try:
            process = subprocess.run([sys.executable, '-I', '-u', '-B', str(__file__),
                                      '--child', str(output), *names], cwd=ROOT,
                                     env=env, stdout=stdout, stderr=stderr, timeout=180,
                                     check=False)
            code = process.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            code = 1
    with (output/'process.json').open('x', encoding='utf8') as stream:
        json.dump(dict(exit=code, timeout=timed_out, retries=0, python=sys.executable), stream)
    print(json.dumps(dict(result_path=str(output), exit=code, timeout=timed_out, retries=0)))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
