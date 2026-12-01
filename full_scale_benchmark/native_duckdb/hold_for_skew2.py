"""Write the cross-chat handoff only after the last measured worker has exited."""
import hashlib
import json
from pathlib import Path
import shutil
import time
from datetime import datetime,timezone
import psutil

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'full_scale_benchmark/results'


def main():
    path=OUT/'skew2_coordination_20261126.json'
    state=json.loads(path.read_text())
    while True:
        try:
            worker=psutil.Process(state['active_worker_pid'])
            if worker.status()==psutil.STATUS_ZOMBIE:break
        except psutil.NoSuchProcess:break
        time.sleep(2)
    cohort=OUT/'native_duckdb_indexed_20261126'
    result=cohort/'pk_fk/stats/factorjoin_stats100/result.json'
    d=json.loads(result.read_text())
    checkpoint=OUT/('native_duckdb_skew2_hold_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    checkpoint.mkdir()
    hashes={}
    for p in [cohort/'queue.json',cohort/'priority_schedule.json',cohort/'recovery.json',
              cohort/'factorjoin_optimized_queue.json',cohort/'pk/campaign.json',cohort/'pk_fk/campaign.json',result]:
        target=checkpoint/p.relative_to(cohort)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
        hashes[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
    (checkpoint/'checkpoint.json').write_text(json.dumps(dict(source_hashes=hashes,
        active_result_status=d['status'],active_result_stage=d.get('stage'),resume_commands=state['resume_commands']),indent=2)+'\n')
    state.update(status='held_at_safe_boundary',checkpoint=str(checkpoint),
                 saved_repetitions=sum(len(x.get('end_to_end',[])) for x in d['rows']),
                 active_worker_exited=True,active_result_status=d['status'],
                 timestamp_utc=datetime.now(timezone.utc).isoformat(),
                 note='Priority dispatcher and recovery watcher remain SIGSTOP-held. No optimized FactorJoin work has started. Resume only after explicit SKEW-2 completion/resume message.')
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(state,indent=2)+'\n');temp.replace(path)


if __name__=='__main__':main()
