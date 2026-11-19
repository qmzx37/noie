"""Reuse the bounded synthetic process transport with a Progress-only entrypoint."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label',required=True)
    parser.add_argument('cases',nargs='*')
    args=parser.parse_args()
    if not args.label.replace('-','').isalnum(): parser.error('safe label required')
    root=Path(__file__).resolve().parent
    output=Path(tempfile.mkdtemp(prefix='noie-goal-progress-'));(output/'results').mkdir()
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',NOIE_C_TEST_OUTPUT=str(output))
    timeout=False
    backend=root.parents[1]
    def snapshot():
        return {str(f.relative_to(backend)):hashlib.sha256(f.read_bytes()).hexdigest() for f in backend.rglob('*.py')}
    hashes=snapshot()
    with (output/'stdout.txt').open('x') as stdout,(output/'stderr.txt').open('x') as stderr:
        child=subprocess.Popen([sys.executable,'-I','-u','-B',str(root/'progress_tests.py'),args.label,*args.cases],cwd=root,env=env,stdout=stdout,stderr=stderr)
        try: code=child.wait(timeout=300)
        except subprocess.TimeoutExpired:
            timeout=True;child.kill();code=child.wait(timeout=10)
    (output/'process.json').write_text(json.dumps(dict(exit=code,timeout=timeout,automatic_retries=0,child_pid=child.pid,
        child_exited=child.poll() is not None,python=sys.executable,source_hashes_before=hashes,
        source_hashes_after=snapshot())),encoding='utf8')
    print(json.dumps(dict(result_path=str(output),label=args.label,exit=code,timeout=timeout,retries=0)),flush=True)
    return code if code else int(timeout)


if __name__=='__main__': raise SystemExit(main())
