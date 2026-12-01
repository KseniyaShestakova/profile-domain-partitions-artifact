"""Finish the saved CC job between serial workers, then release the main driver."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'full_scale_benchmark'),str(ROOT/'full_scale_benchmark/reproduction')]
import psutil
from native_duckdb.run_matrix import save,sha
from native_duckdb.recover_indexed import verify_preserved


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True)
    p.add_argument('--driver-pid',type=int,required=True)
    a=p.parse_args();root=a.campaign.resolve();target=root/'cc_checkpoint_resume'
    target.mkdir(exist_ok=False)
    record=dict(status='waiting_for_current_worker',driver_pid=a.driver_pid)
    save(target/'resume.json',record)
    driver=psutil.Process(a.driver_pid)
    if 'indexed_campaign.py' not in ' '.join(driver.cmdline()):raise ValueError('Unexpected driver')
    driver.suspend()
    try:
        # The current worker finishes normally while its waiting parent is
        # suspended. Ignore zombies: their native execution has ended.
        while any('indexed_worker.py' in ' '.join(c.cmdline())
                  for c in driver.children() if c.status()!=psutil.STATUS_ZOMBIE):
            time.sleep(2)
        manifest=json.loads((root/'pk/campaign.json').read_text())
        job=next(j for j in manifest['jobs'] if j['dataset']=='stats' and j['method']=='conditional')
        prior=Path(job['result']);before=json.loads(prior.read_text());digest=sha(prior)
        record.update(status='running',source=str(prior),source_sha256=digest,
                      saved_repetitions=sum(len(r.get('end_to_end',[])) for r in before['rows']))
        save(target/'resume.json',record)
        command=[sys.executable,str(ROOT/'full_scale_benchmark/native_duckdb/indexed_worker.py'),
                 '--dataset','stats','--method','conditional','--index-mode','pk',
                 '--library',manifest['library'],'--output',str(target),'--resume-result',str(prior)]
        with (target/'worker.log').open('w') as log:
            child=subprocess.run(command,cwd=ROOT,env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/cardest-pycache'),stdout=log,stderr=subprocess.STDOUT)
        new=target/'stats/conditional/result.json';after=json.loads(new.read_text())
        verify_preserved(before,after)
        if sha(prior)!=digest:raise AssertionError('Original evidence changed')
        record.update(status='complete' if after.get('stage')=='finished' and child.returncode==0 else 'failed_or_partial',
                      result=str(new),result_sha256=sha(new),exit_code=child.returncode,
                      all_saved_rows_and_repetitions_preserved=True,
                      successful_repetitions=sum(e['status']=='ok' for r in after['rows'] for e in r.get('end_to_end',[])))
        if after.get('stage')=='finished':
            save(root/'recovery_precompleted.json',{'pk/stats/conditional':dict(record,prior_sha256=digest)})
        save(target/'resume.json',record)
    except BaseException:
        record.update(status='failed',error=traceback.format_exc());save(target/'resume.json',record);raise
    finally:
        driver.resume()


if __name__=='__main__':main()
