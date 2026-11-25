"""Bounded local integration checks; never starts the main campaign."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import sys
from freeze import ROOT,HERE,sha
from recipes import recipe
from runner import monitor,save


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--python',type=Path,required=True)
    p.add_argument('--build',type=Path,required=True)
    p.add_argument('--job',action='append',required=True)
    p.add_argument('--limit',type=int,default=3)
    a=p.parse_args()
    if not 1<=a.limit<=5:p.error('Validation is limited to 1–5 queries per job')
    out=a.output.resolve()
    if out.exists():raise FileExistsError(out)
    out.mkdir(parents=True)
    manifest=json.loads((HERE/'manifest.json').read_text())
    os.environ.update(CARDEST_SERVER_MANIFEST=str(HERE/'manifest.json'),CARDEST_BUILD_DIR=str(a.build.resolve()),PYTHONHASHSEED='0')
    for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[key]='1'
    report=[]
    for name in a.job:
        job=next(j for j in manifest['jobs'] if j['id']==name)
        attempt=out/name;attempt.mkdir()
        # Full input/training workload is retained; only evaluation is shortened.
        job=json.loads(json.dumps(job));job['configuration']['execution_repeats']=1
        save(attempt/'configuration.json',job)
        commands,env=recipe(ROOT,job,attempt)
        if len(commands)!=1 or Path(commands[0][1]).name not in ('run_one.py','original_transfer.py'):
            raise ValueError('No bounded validation recipe for '+name)
        argv=[str(a.python.absolute()),str(HERE/'worker.py'),str(attempt/'configuration.json'),*commands[0][1:],'--limit',str(a.limit)]
        row=dict(id=name,limit=a.limit,reference_result=job['reference_result'])
        try:
            measured=monitor(['env',*[k+'='+v for k,v in env.items()],*argv],attempt/'execution.log',attempt/'resources.jsonl',attempt/'evaluation',180,150)
            row['process']=measured
            paths=list((attempt/'evaluation').rglob('result.json'))
            if len(paths)!=1:raise ValueError('Expected one saved result')
            result=json.loads(paths[0].read_text());reference=json.loads((ROOT/job['reference_result']).read_text())
            row.update(result=str(paths[0].relative_to(out)),status=result['status'],comparisons=[])
            for fresh,old in zip(result['rows'],reference['rows']):
                assert all(fresh[k]==old[k] for k in ('index','sql','truth'))
                x,y=fresh.get('estimate'),old.get('estimate')
                row['comparisons'].append(dict(index=fresh['index'],fresh=x,historical=y,
                    matches=(x==y if x is None or y is None else math.isclose(x,y,rel_tol=1e-8,abs_tol=1e-8)),
                    e2e_success=all(e.get('status')=='ok' for e in fresh.get('end_to_end',[])) and bool(fresh.get('end_to_end'))))
            row['complete_subset']=len(result['rows'])==a.limit and measured['exit_code']==0
            row['all_estimates_match']=row['complete_subset'] and all(x['matches'] for x in row['comparisons'])
        except Exception as e:row.update(status='validation_failed',error=repr(e))
        report.append(row);save(out/'validation.json',dict(kind='partial_local_checks',full_rerun=False,jobs=report))
        print(name,row.get('status'),'matches=',row.get('all_estimates_match'),flush=True)

if __name__=='__main__':main()
