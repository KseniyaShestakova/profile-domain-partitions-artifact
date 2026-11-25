"""Fresh STATS build using the upstream no-database normalization option."""
from pathlib import Path
import json, shutil, subprocess, sys, time
ROOT=Path(__file__).resolve().parents[2]
base=ROOT/'full_scale_benchmark/results/original_matrix_20261112'
a=base/'deepdb_stats';a.mkdir(exist_ok=True)
old=ROOT/'full_scale_benchmark/results/deepdb_stats_original_20261110'
if not (a/'source').exists():shutil.copytree(old/'source',a/'source')
manifest={'dataset':'stats','method':'deepdb','normalization':'upstream physical_db_name=None','status':'running','stages':[]}
def save(): (a/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
for stage in ('prepare','rdc_samples','train'):
 command=[sys.executable,str(ROOT/'full_scale_benchmark/reproduction/deepdb_stats_build.py'),'--artifact',str(a),'--stage',stage,'--estimated-join-size']
 tick=time.perf_counter()
 with (a/(stage+'.log')).open('w') as log:code=subprocess.call(command,stdout=log,stderr=subprocess.STDOUT)
 manifest['stages'].append({'stage':stage,'exit_code':code,'wall_seconds':time.perf_counter()-tick});save()
 if code:manifest['status']='failed';save();sys.exit(code)
with (a/'evaluation.log').open('w') as log:
 code=subprocess.call([sys.executable,str(ROOT/'full_scale_benchmark/reproduction/deepdb_stats.py'),'--artifact',str(a),'--output',str(base/'evaluation'),'--execution-repeats','3'],stdout=log,stderr=subprocess.STDOUT)
manifest['status']='complete' if code==0 else 'evaluation_failed';save();sys.exit(code)
