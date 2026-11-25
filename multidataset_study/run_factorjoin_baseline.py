"""Upstream FactorJoin with schema adapter and documented compatibility repairs.
Optional bin-zero inference repair is reported separately from upstream behavior.
"""
import os
for k in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import sys,json,time,pickle,traceback,statistics
R=Path(__file__).resolve().parent
sys.path.insert(0,str(R.parent/'certification_50pct/FactorJoin'))
import pandas as pd
from Evaluation.training import train_one_stats
import Join_scheme.data_prepare as dp
from Schemas.graph_representation import SchemaGraph,Table
# Upstream small-domain branch returns Bucket even when caller requests tuple.
# Compatibility repair preserves the bins and means without changing their values.
import Join_scheme.binning as binning
original_equal_freq=binning.equal_freq_binning
def equal_freq_compatible(*args,**kwargs):
 value=original_equal_freq(*args,**kwargs)
 return_bucket=kwargs.get('return_bucket',args[4] if len(args)>4 else True)
 if not return_bucket and isinstance(value,binning.Bucket):return value.bins,value.bin_means
 return value
binning.equal_freq_binning=equal_freq_compatible
name=sys.argv[1];d=R/'baseline_data'/name;m=json.loads((d/'manifest.json').read_text());out=R/'baseline_results';out.mkdir(exist_ok=True);models=out/(name+'_factorjoin_models');models.mkdir(exist_ok=True)
s=SchemaGraph()
for t,cols in m['columns'].items():s.add_table(Table(t,attributes=cols,table_size=m['table_rows'][t],primary_key=[r[3] for r in m['relationships'] if r[2]==t] or [],csv_file_location=str(d/(t+'.csv'))))
for r in m['relationships']:s.add_relationship(*r)
dp.gen_job_light_imdb_schema=lambda path:s
frames={t:pd.read_csv(d/(t+'.csv')).rename(columns={c:t+'.'+c for c in cols}) for t,cols in m['columns'].items()}
res=dict(dataset=name,method='FactorJoin',config=dict(bins=200,dimensions=2,bucket_method='greedy',seed=0),rows=[])
repair='--repair-bin-zero' in sys.argv
if repair:res['config']['repair_bin_zero']=True
p=out/(name+('_factorjoin_repaired.json' if repair else '_factorjoin.json'));start=time.perf_counter()
try:
 if not repair:train_one_stats('imdb-light',str(d),str(models),n_bins=200,n_dim_dist=2,seed=0,validate=False,actual_data=frames)
 res['training_seconds']=None if repair else time.perf_counter()-start
 model=models/'model_imdb-light_greedy_200.pkl';res['model_bytes']=model.stat().st_size;be=pickle.load(model.open('rb'))
 for t,bn in be.bns.items():
  if repair:
   for c in bn.id_attributes:
    assert frames[t][c].notna().all() and (frames[t][c]>=0).all(), 'repair only valid for nonnull keys'
    bn.id_exist_null[c]=False;bn.id_value_position[c]=bn.encoding[c]
  bn.init_inference_method()
 for q in m['queries']:
  row=dict(query=q['query'],sql=q['sql'],encoded_sql=q['encoded_sql'],truth=q['truth']);ts=[]
  try:
   for rep in range(3):
    tt=time.perf_counter();v=float(be.get_cardinality_bound_one(q['encoded_sql'].rstrip(';')));ts.append(time.perf_counter()-tt)
   row.update(estimate=v,seconds=statistics.median(ts),timings=ts,error=None)
  except Exception:row.update(estimate=None,error=traceback.format_exc())
  res['rows'].append(row);p.write_text(json.dumps(res,indent=2));print(name,q['query'],row.get('estimate'),row.get('error'),flush=True)
except Exception:res['training_error']=traceback.format_exc();res['training_seconds']=time.perf_counter()-start;print(res['training_error'],flush=True)
p.write_text(json.dumps(res,indent=2))

if res.get('training_error'):raise SystemExit(1)
