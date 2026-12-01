"""Checkpoint the held dispatchers once their last measured worker exits."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import shutil
import time
import psutil

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'full_scale_benchmark/results'


def main():
    path=OUT/'skew2_optimized_coordination_20261126.json'
    state=json.loads(path.read_text())
    while True:
        live=False
        for pid in state['active_worker_pids']:
            try:live=live or psutil.Process(pid).status()!=psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:pass
        if not live:break
        time.sleep(2)
    cohort=OUT/'native_duckdb_indexed_20261126'
    checkpoint=OUT/('native_duckdb_skew2_optimized_hold_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    checkpoint.mkdir()
    sources=[cohort/name for name in ('queue.json','priority_schedule.json','recovery.json','factorjoin_optimized_queue.json')]
    for mode in ('pk','pk_fk'):
        manifest=cohort/mode/'campaign.json'
        if not manifest.exists():continue
        sources.append(manifest)
        for job in json.loads(manifest.read_text())['jobs']:
            p=Path(job['result'])
            if p.exists():sources.append(p)
    hashes={}
    for p in sources:
        target=checkpoint/p.relative_to(cohort)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
        hashes[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
    (checkpoint/'checkpoint.json').write_text(json.dumps(dict(source_hashes=hashes,resume_commands=state['resume_commands']),indent=2)+'\n')
    state.update(status='held_at_safe_boundary',checkpoint=str(checkpoint),
                 observed_processes=[dict(pid=p,status=psutil.Process(p).status()) for p in state['held_processes']],
                 active_workers_exited=True,timestamp_utc=datetime.now(timezone.utc).isoformat(),
                 note='All dispatchers/watchers held; no model/training/measurement job remains active. Resume only after explicit SKEW-2 optimized supplement completion message.')
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(state,indent=2)+'\n');temp.replace(path)


if __name__=='__main__':main()
