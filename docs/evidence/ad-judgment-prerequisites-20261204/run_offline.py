"""Reproduce only sanitized local tests; no credentials, API client or DB server."""
import argparse
import ast
import json
import os
from pathlib import Path
import site
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--deps', type=Path, required=True)
    parser.add_argument('--suite', choices=['focused', 'supplement', 'memory', 'critic', 'arbitrator'], default='focused')
    parser.add_argument('--baseline-boundary', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    out = args.output.resolve()
    out.mkdir(); (out/'results').mkdir()
    suites = {
        'focused': ('relationship_target_tests.py', ['RT01','RT02','RT03','RT04','RT05','RT06','RT07','RT08','RT09']),
        'supplement': ('relationship_target_tests.py', ['RT08','RT09']),
        'memory': ('a2_memory_selection_tests.py', ['DA','DE']),
        'critic': ('a2_critic_logic_product_tests.py', ['LP02']),
        'arbitrator': ('a2_arbitrator_acceptance_product_tests.py', ['Z02'])}
    entry, cases = suites[args.suite]
    env = {k: os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(DATABASE_URL='', OPENAI_API_KEY='', PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1',
               NOIE_C_TEST_OUTPUT=str(out), PYTHONIOENCODING='utf-8')
    if args.baseline_boundary:
        if args.suite != 'focused':
            raise ValueError('baseline boundary applies only to RT01')
        source = subprocess.check_output(['git', 'show',
            '4b73690e57b1911061f9640bcd7d575d12164b45:backend/agent/lv4/relationship_advice.py'], cwd=root).decode('utf8')
        function = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'semantic_subject')
        env['NOIE_TEST_BASELINE_SUBJECT'] = ast.get_source_segment(source, function)
        cases = ['RT01']
    code = ("import sys,runpy,os;sys.path[:0]=[sys.argv.pop(1),sys.argv.pop(1)];"
            "sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__',"
            "init_globals={'BASELINE_SUBJECT_SOURCE':os.environ.pop('NOIE_TEST_BASELINE_SUBJECT','')})")
    command = [sys.executable, '-B', '-c', code, str(args.deps.resolve()), site.getusersitepackages(),
               str(root/'backend/evals'/entry), '--child', str(out), str(root), *cases]
    with (out/'stdout.txt').open('x', encoding='utf8') as stdout, (out/'stderr.txt').open('x', encoding='utf8') as stderr:
        result = subprocess.run(command, env=env, stdout=stdout, stderr=stderr, timeout=180)
    (out/'PROCESS.json').write_text(json.dumps(dict(exit=result.returncode, suite=args.suite,
        baseline_boundary=args.baseline_boundary, actual_model='NOT_RUN', new_paid_api=0)), encoding='utf8')
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
