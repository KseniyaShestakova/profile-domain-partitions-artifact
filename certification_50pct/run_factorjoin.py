import os
for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']: os.environ[k]='1'
from pathlib import Path
import sys,time,json,pickle,traceback
R=Path(__file__).resolve().parent
sys.path.insert(0,str(R/'FactorJoin'))
import pandas as pd
from Schemas.stats.schema import gen_stats_light_schema
from Evaluation.training import train_one_stats
data=R/'fj-data';data.mkdir(exist_ok=True)
for t in gen_stats_light_schema(str(data/'{}.csv')).tables:
    df=pd.read_csv(R.parent/'real_ce_benchmark/data'/f'{t.table_name}.csv')[t.attributes]
    for col in df:
        if 'Date' in col:
            df[col]=(pd.to_datetime(df[col])-pd.Timestamp('2010-07-19')).dt.total_seconds()
    df.to_csv(data/f'{t.table_name}.csv',index=False)
models=R/'fj-models';models.mkdir(exist_ok=True)
model=models/'model_stats_greedy_200.pkl'
start=time.perf_counter()
if not model.exists(): train_one_stats('stats',str(data),str(models),n_dim_dist=2,n_bins=200,bucket_method='greedy',seed=0,validate=False)
training=time.perf_counter()-start
be=pickle.load(model.open('rb'))
for bn in be.bns.values(): bn.init_inference_method()
rows=[]
for i,r in enumerate(json.loads((R.parent/'real_ce_benchmark/results.json').read_text())['rows']):
    tt=time.perf_counter()
    try: p=float(be.get_cardinality_bound_one(r['sql'].rstrip().rstrip(';'))); error=None
    except Exception: p=None;error=traceback.format_exc()
    rows.append(dict(query=i,sql=r['sql'],truth=r['truth'],estimate=p,seconds=time.perf_counter()-tt,error=error))
    (R/'factorjoin_results.json').write_text(json.dumps(dict(training_seconds=training,model_bytes=model.stat().st_size,config=dict(bins=200,dimensions=2,method='greedy',seed=0),rows=rows),indent=2))
    print('query',i,p,flush=True)
