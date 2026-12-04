"""Explicit preflight/live modes. Never restart a started paid batch."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import site
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['preflight','live']);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();scripts=Path(__file__).resolve().parent;root=scripts.parents[3];out=args.output.resolve()
    old=root/'docs/evidence/ad-residual-intelligence-20261202/raw/API_LEDGER.json'
    baseline=old.read_bytes();assert hashlib.sha256(baseline).hexdigest()=='33fa1fa38ed9b760d3f611a5548306aa87115884679ab8bcf5a85d049a7edcac'
    sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts.glob('*.py')}
    product=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
    assert product=='88cafa3bc51ee094983bac1380478cda35bdc57a'
    if args.mode=='preflight':
        out.mkdir();(out/'API_LEDGER.json').write_bytes(baseline)
        from preflight_budget import main as budget_test
        proof=budget_test();(out/'BUDGET_PREFLIGHT.json').write_text(json.dumps(proof,indent=2),encoding='utf8')
    else:
        gate=json.loads((out/'PREFLIGHT_GATE.json').read_text())
        assert gate['status']=='PASS' and gate['script_hashes']==sources and gate['product_head']==product
        assert (out/'API_LEDGER.json').read_bytes()==baseline
        started=out/'LIVE_STARTED.json'
        with started.open('x',encoding='utf8') as f:json.dump(dict(approval='User approved exact three cases, incremental USD1.78725888; no repeats',sources=sources),f)
        state=json.loads(baseline)
        state.setdefault('approval_events',[]).append(dict(scope='2026-12-04 exact residual three',requests=54,generations=27,
            incremental_usd='1.78725888',input_each=16384,output_each=8192,old_halt=state['halt'],original401_preserved=True))
        state['halt']=None
        (out/'API_LEDGER.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf8')
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT') if k in os.environ}
    env.update(NOIE_VERIFICATION_OUTPUT=str(out),NOIE_APPROVED_THREE_LIVE='1' if args.mode=='live' else '0',
        DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
    command=[sys.executable,'-B','-c',
        "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')",
        site.getusersitepackages(),str(scripts/'run_three.py'),args.mode]
    with (out/('stdout_'+args.mode+'.txt')).open('x',encoding='utf8') as stdout,(out/('stderr_'+args.mode+'.txt')).open('x',encoding='utf8') as stderr:
        result=subprocess.run(command,env=env,stdout=stdout,stderr=stderr,timeout=1500 if args.mode=='live' else 180)
    (out/('PROCESS_'+args.mode+'.json')).write_text(json.dumps(dict(exit=result.returncode,paid_mode=args.mode=='live')),encoding='utf8')
    if result.returncode:
        print(json.dumps(dict(mode=args.mode,exit=result.returncode,output=str(out))))
        return result.returncode
    if args.mode=='preflight':
        record=json.loads((out/'RESULTS_preflight.json').read_text(encoding='utf8'))
        assert record['preflight'].startswith('PASS') and (out/'API_LEDGER.json').read_bytes()==baseline
        (out/'PREFLIGHT_GATE.json').write_text(json.dumps(dict(status='PASS',script_hashes=sources,product_head=product,
            ledger_unchanged=True,new_api=0),indent=2),encoding='utf8')
    print(json.dumps(dict(mode=args.mode,exit=0,output=str(out))))
    return 0


if __name__=='__main__':raise SystemExit(main())
