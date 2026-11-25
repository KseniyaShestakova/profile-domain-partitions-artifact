"""Complete missing RDC cells serially; reuse all completed constructions."""
import json,os,subprocess,sys,time
from pathlib import Path
from repro_paths import ROOT,location,configure
configure()
base=ROOT/'full_scale_benchmark/results/deepdb_configurations_20261117';base.mkdir(exist_ok=True)
manifest=base/'checkpoint.json'
state=json.loads(manifest.read_text()) if manifest.exists() else dict(status='running',jobs=[])
snapshot=base/'selected_sources_before.json'
if not snapshot.exists():snapshot.write_bytes(location('selected_sources').read_bytes())
env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMBA_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',NUMEXPR_NUM_THREADS='1',LOKY_MAX_CPU_COUNT='1')
for ds in ('tpch_0.01','imdb_1pct','financial','tpch_0.1','tpcds'):
    if any(j['dataset']==ds and j['status'] in ('complete','failed','resource_limit') for j in state['jobs']):continue
    command=[sys.executable,str(ROOT/'full_scale_benchmark/reproduction/deepdb_rdc_transfer.py'),ds,'--output',str(base/'rdc')]
    record=dict(dataset=ds,configuration='rdc',status='running',command=command);state['jobs'].append(record)
    manifest.write_text(json.dumps(state,indent=2)+'\n');tick=time.perf_counter()
    with (base/(ds+'.log')).open('w') as log:run=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    record.update(status='complete' if run.returncode==0 else 'failed',returncode=run.returncode,wall_seconds=time.perf_counter()-tick)
    result=base/'rdc'/ds/'deepdb/result.json'
    if result.exists():
        saved=json.loads(result.read_text())
        record['measurement_status']=saved.get('status')
        if saved.get('status')=='complete' and saved.get('stage')=='finished':
            record['status']='complete'
            if run.returncode:record['shutdown_note']='Worker ended after complete measurements were saved; raw exit code retained.'
    manifest.write_text(json.dumps(state,indent=2)+'\n');print(ds,record['status'],record['wall_seconds'],flush=True)
state['status']='complete';manifest.write_text(json.dumps(state,indent=2)+'\n')
