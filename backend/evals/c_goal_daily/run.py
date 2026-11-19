"""Bounded launcher for relocated, unchanged C test Assertions and B RAM fixtures."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = [
    'test_G06_reuse_normal', 'test_D06_reuse_normal',
    'test_G14_nullable', 'test_D14_nullable',
    'test_G01_reuse_owner', 'test_D01_reuse_owner',
    'test_G08_cache_result_id', 'test_D09_cache_result_flag',
    'test_G11_plan_payload', 'test_D11_plan_payload',
    'test_I01_owned_read_only_example', 'test_I04_foreign_missing_and_invalid',
    'test_I06_corrupt_source_and_payload', 'test_I11_existing_policy_revocation',
    'test_I15_cumulative_seven_domains_read_only',
    'test_I16_c_failures_preserve_seven_domain_controls',
    'test_P01_goal_classification_binding', 'test_P02_daily_classification_binding',
    'test_P24_normal_cache', 'test_L01_changed_tool_cannot_skip_registration_binding',
    'test_B11_complete_owner', 'test_C19_complete_normal',
    'test_E18_complete_normal', 'test_R09_valid_batch_replay_read_only',
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', nargs='*', help='Exact existing test method names; default: 24 portability cases')
    names = parser.parse_args().cases or DEFAULT_CASES
    if len(set(names)) != len(names) or any(not name.startswith('test_') for name in names):
        parser.error('unique existing test method names required')
    output = Path(tempfile.mkdtemp(prefix='noie-c-portability-'))
    (output/'results').mkdir()
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT'}}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1',
               PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1', NOIE_C_TEST_OUTPUT=str(output))
    timed_out = False
    with (output/'stdout.txt').open('x') as stdout, (output/'stderr.txt').open('x') as stderr:
        process = subprocess.Popen([sys.executable, '-I', '-u', '-B', str(ROOT/'c_regression.py'),
                                    'portability', *names], cwd=ROOT, env=env, stdout=stdout, stderr=stderr)
        try:
            code = process.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()  # This launcher owns the one child; its existing audit denies descendants.
            code = process.wait(timeout=10)
    record = dict(exit=code, timeout=timed_out, retries=0, child_pid=process.pid,
                  child_exited=process.poll() is not None, python=sys.executable,
                  scope='PORTABILITY_RAM_ONLY_NOT_NATIVE_HTTP_OR_DEVICE')
    with (output/'process.json').open('x', encoding='utf8') as stream:
        json.dump(record, stream, indent=2)
    print(json.dumps(dict(result_path=str(output), **record)), flush=True)
    return code if code != 0 else (1 if timed_out else 0)


if __name__ == '__main__':
    raise SystemExit(main())
