"""Run the authors' advanced-branch STATS notebook pipeline, unchanged models.

Only local paths, a deterministic seed, and CSV timestamp/header transport differ.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pickle
import random
import sys
import time

for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS'):
    os.environ[key]='1'
os.environ['TZ']='UTC'
time.tzset()
ROOT=Path(__file__).resolve().parents[2]


def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);p.add_argument('--stage',choices=['prepare','train'],required=True);p.add_argument('--isolated-table-sets',action='store_true');a=p.parse_args()
    artifact=a.artifact.resolve();source=artifact/'source';sys.path.insert(0,str(source))
    import numpy as np
    import pandas as pd
    random.seed(17);np.random.seed(17)
    from DataPrepare.schemas import gen_stats_light_schema
    from DataPrepare.prepare_single_tables import prepare_all_tables
    from DataPrepare.join_data_preparation import JoinDataPreparator
    from Models.Bayescard_BN import Bayescard_BN,build_meta_info
    data=artifact/'data';hdf=artifact/'hdf';models=artifact/('models_isolated' if a.isolated_table_sets else 'models')
    for d in (data,hdf,models):d.mkdir(exist_ok=True)
    schema=gen_stats_light_schema(str(data/'{}.csv'))
    start=time.perf_counter();details=[]
    if a.stage=='prepare':
        for table in schema.tables:
            path=ROOT/'real_ce_benchmark/data'/f'{table.table_name}.csv'
            df=pd.read_csv(path)
            assert list(df.columns)==table.attributes,(table.table_name,df.columns,table.attributes)
            assert len(df)==table.table_size,(table.table_name,len(df),table.table_size)
            for col in df:
                if col.endswith('Date'):
                    values=pd.to_datetime(df[col]);df[col]=(values-pd.Timestamp('2010-07-19')).dt.total_seconds()
            df.to_csv(data/f'{table.table_name}.csv',header=False,index=False)
            details.append(dict(table=table.table_name,rows=len(df),source_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        prepare_all_tables(schema,str(hdf),csv_seperator=',',max_table_data=20000000)
    else:
        prep=JoinDataPreparator(str(hdf/'meta_data.pkl'),schema,max_table_data=20000000)
        for i,rel in enumerate(schema.relationships):
            t=time.perf_counter();relation=[rel.identifier]
            df,meta_types,null_values,full_join_est=prep.generate_n_samples(10000000,relationship_list=relation,post_sampling_factor=10)
            meta_info=build_meta_info(df.columns,null_values)
            options={'table_set':set()} if a.isolated_table_sets else {}
            bn=Bayescard_BN(schema,relation,**options,column_names=list(df.columns),full_join_size=len(df),table_meta_data=prep.table_meta_data,meta_types=meta_types,null_values=null_values,meta_info=meta_info)
            if a.isolated_table_sets:assert bn.table_set=={rel.start,rel.end}
            bn.build_from_data(df,algorithm='chow-liu',max_parents=1,ignore_cols=['Id'],sample_size=200000)
            path=models/f'{i}_chow-liu_1.pkl'
            with path.open('wb') as f:pickle.dump(bn,f,pickle.HIGHEST_PROTOCOL)
            details.append(dict(index=i,relationship=rel.identifier,training_rows=len(df),full_join_est=full_join_est,seconds=time.perf_counter()-t,bytes=path.stat().st_size))
            print(json.dumps(details[-1]),flush=True)
    result=dict(isolated_table_sets=a.isolated_table_sets,stage=a.stage,seconds=time.perf_counter()-start,details=details,source_commit='9a0b6abf3041cd43dc7db22353993287344496f3',seed=17,
        provenance=['Testing/stats_training.ipynb','Testing/stats_inference.ipynb','DataPrepare/schemas.py'],
        transport='Headerless CSV; dates encoded as seconds since 2010-07-19 UTC, matching upstream parser; source row counts and columns asserted.')
    (artifact/(a.stage+('_isolated' if a.isolated_table_sets else '')+'.json')).write_text(json.dumps(result,indent=2,default=float)+'\n')

if __name__=='__main__':main()
