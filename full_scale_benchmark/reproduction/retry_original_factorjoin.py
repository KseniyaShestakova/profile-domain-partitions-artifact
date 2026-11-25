"""Try original documented bucket strategies after greedy construction fails."""
from pathlib import Path
import json,os,subprocess,sys
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'full_scale_benchmark/results/original_matrix_20261112'
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
for ds in ('tpch_0.01','financial','tpch_0.1','tpcds'):
 for strategy in ('fixed_start_key','naive'):
  output=base/('factorjoin_'+strategy)
  result=output/ds/'factorjoin/result.json'
  if result.exists():
   if json.loads(result.read_text()).get('summary',{}).get('succeeded',0)>0:break
   continue
  with (base/(ds+'_factorjoin_'+strategy+'.log')).open('w') as log:
   subprocess.run([sys.executable,str(ROOT/'full_scale_benchmark/reproduction/original_transfer.py'),ds,'factorjoin','--output',str(output)],env=dict(os.environ,ORIGINAL_FACTORJOIN_BUCKET=strategy),stdout=log,stderr=subprocess.STDOUT)
  if result.exists() and json.loads(result.read_text()).get('summary',{}).get('succeeded',0)>0:break
 successes=[p for p in base.glob(f'factorjoin_*/{ds}/factorjoin/result.json') if json.loads(p.read_text()).get('summary',{}).get('succeeded',0)>0]
 if successes:continue
 output=base/'factorjoin_small_bins';result=output/ds/'factorjoin/result.json'
 if result.exists():continue
 # The original small-domain branch fails when a domain is no larger than
 # the requested bin count. Choose a supported parameter from input domains,
 # without using query truths or measured accuracy.
 from common import full
 import gc
 loaded=full.bench.study.load(ds);tables,domains=loaded[:2]
 sizes=[int(tables[t][c].nunique()) for roles in domains.values() for t,c in roles]
 bins=max(1,min(200,min(n for n in sizes if n>0)-1))
 del tables,domains,loaded;gc.collect()
 with (base/(ds+'_factorjoin_small_bins.log')).open('w') as log:
  subprocess.run([sys.executable,str(ROOT/'full_scale_benchmark/reproduction/original_transfer.py'),ds,'factorjoin','--output',str(output)],env=dict(os.environ,ORIGINAL_FACTORJOIN_BUCKET='greedy',ORIGINAL_FACTORJOIN_BINS=str(bins)),stdout=log,stderr=subprocess.STDOUT)
