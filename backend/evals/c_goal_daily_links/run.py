"""One bounded synthetic RAM test process; no provider credentials or services."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', required=True)
    parser.add_argument('cases', nargs='*')
    args = parser.parse_args()
    if not args.label.replace('-', '').isalnum():
        parser.error('safe label required')
    root = Path(__file__).resolve().parent
    output = Path(tempfile.mkdtemp(prefix='noie-goal-daily-links-'))
    (output/'results').mkdir()
    env = {key: value for key, value in os.environ.items() if key.upper() in
           {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT'}}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1',
               PYTHONDONTWRITEBYTECODE='1', NOIE_C_TEST_OUTPUT=str(output))
    hashes = {str(p.relative_to(root.parents[1])): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in root.parents[1].rglob('*.py')}
    timeout = False
    with (output/'stdout.txt').open('x') as stdout, (output/'stderr.txt').open('x') as stderr:
        child = subprocess.Popen([sys.executable, '-I', '-u', '-B', str(root/'link_tests.py'),
            args.label, *args.cases], cwd=root, env=env, stdout=stdout, stderr=stderr)
        try:
            code = child.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timeout = True
            child.kill()
            code = child.wait(timeout=10)
    with (output/'process.json').open('x', encoding='utf8') as stream:
        json.dump(dict(exit=code, timeout=timeout, automatic_retries=0, child_pid=child.pid,
            child_exited=child.poll() is not None, source_hashes=hashes, python=sys.executable), stream, indent=2)
    print(json.dumps(dict(result_path=str(output), label=args.label, exit=code, timeout=timeout, retries=0)))
    return code if code else int(timeout)


if __name__ == '__main__':
    raise SystemExit(main())
