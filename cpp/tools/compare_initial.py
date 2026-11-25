"""Compare original and current implementations on the original STATS fixtures."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[key]='1'
import sys,json,time,re,csv,subprocess,argparse
from pathlib import Path
from build_paths import executable
import numpy as np
import benchmark_python as old
import native_api as native
ROOT=Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT/'partition_search'))
import real_objectives as current
parser=argparse.ArgumentParser()
parser.add_argument('--output',type=Path,default=ROOT/'cpp/benchmarks/initial_comparison')
OUT=parser.parse_args().output;OUT.mkdir(parents=True,exist_ok=True)
rows=json.loads((ROOT/'real_ce_benchmark/results.json').read_text())['rows']
configs={c['seed']:c for c in json.loads((ROOT/'small_scale_study/points.json').read_text())['configs'] if c['K']==256 and c['budget']==8192 and c['kind']=='stratified_types'}
compiled=[old.e.compile_query(r['sql']) for r in rows]
tables,sizes,_=old.e.prepare();tables={t:tables[t] for t in configs[17]['synopsis']['counts']}
results=[]
for seed in (17,29,43):
 sample,_=old.e.sample(tables,8192,'stratified_types',seed)
 expected=np.array([r['estimate'] for r in configs[seed]['rows']])
 timing={}
 for name,predict in [('initial_python',lambda c:old.e.predict(c,sample,sizes)[0]),('current_numpy',lambda c:current.predict(c,sample,sizes))]:
  measured=np.zeros((7,len(compiled)))
  for repeat in range(-2,7):
   for i in np.random.default_rng(20261031+repeat).permutation(len(compiled)):
    start=time.perf_counter();value=predict(compiled[i]);elapsed=time.perf_counter()-start
    assert np.isclose(value,expected[i],rtol=1e-8,atol=1e-6)
    if repeat>=0:measured[repeat,i]=elapsed
  timing[name]=np.median(measured,axis=0).tolist()
 path=ROOT/'cpp/fixtures'/f'queries_{seed}.txt'
 names=re.findall(r'^"((?:block|exact)_\d+)" [01] ',path.read_text(),re.M)
 indices=[i for i,n in enumerate(names) if n.startswith('block_')]
 actual,elapsed,setup,cache=native.inference(ROOT/'cpp/fixtures'/f'synopsis_{seed}.txt',path,len(names),7)
 assert np.allclose(actual[indices],expected,rtol=1e-8,atol=1e-6)
 timing['optimized_cpp']=np.median(elapsed[:,indices],axis=0).tolist()
 results.append({'seed':seed,'seconds_per_query':timing,'native_setup_seconds':setup,'passed':True})
 print(seed,{k:1000*np.median(v) for k,v in timing.items()},flush=True)
# Match the frequency sort/map operation from identical precollected counts.
partition_seconds=[]
with (ROOT/'cpp/fixtures/preprocessing.txt').open() as f:
 for d in range(int(f.readline())):
  n=int(f.readline());a=np.array([list(map(int,f.readline().split())) for _ in range(n)])
  times=[]
  for repeat in range(-1,7):
   start=time.perf_counter();mapping,counts=old.partition(a[:,0],a[:,1]);elapsed=time.perf_counter()-start
   assert np.array_equal(mapping.to_numpy(),a[:,2])
   if repeat>=0:times.append(elapsed)
  partition_seconds.append(float(np.median(times)))
subprocess.run([str(executable('cardest_benchmark')),str(ROOT/'cpp/fixtures'),str(OUT/'sparse.csv'),'inference'],check=True)
subprocess.run([str(executable('cardest_benchmark')),str(ROOT/'cpp/fixtures'),str(OUT/'preprocessing.csv'),'preprocessing'],check=True)
with (OUT/'sparse.csv').open() as f:sparse=list(csv.DictReader(f))
for r in results:
 r['seconds_per_query']['generic_cpp']=[float(np.median([float(x['seconds']) for x in sparse if int(x['seed'])==r['seed'] and int(x['query'])==i and x['stage']=='total'])) for i in range(len(compiled))]
with (OUT/'preprocessing.csv').open() as f:prep=list(csv.DictReader(f))
cpp_partition=sum(float(np.median([float(x['seconds']) for x in prep if x['stage']=='partition' and int(x['query'])==d])) for d in range(2))
summary={k:float(np.median([v for r in results for v in r['seconds_per_query'][k]])*1000) for k in results[0]['seconds_per_query']}
output={'scope':'Original STATS: K256, original stratified_types NumPy samples, seeds17/29/43, 146 queries each. Seven timing rounds after two warmups. Both Python paths and optimized C++ use prepared queries and cached block IDs. Generic C++ encodes keys during inference. Input loading and native setup excluded. Original predictor includes its existing minimum-hit diagnostic.',
 'inference_median_ms':summary,'frequency_partition_ms':{'initial_python':1000*sum(partition_seconds),'current_cpp':1000*cpp_partition},'runs':results}
(OUT/'results.json').write_text(json.dumps(output,indent=2));print(json.dumps({k:v for k,v in output.items() if k!='runs'},indent=2))
