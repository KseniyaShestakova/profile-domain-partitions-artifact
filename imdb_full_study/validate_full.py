"""Independent full-source SQL checks of selected partition estimates."""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
import json
from pathlib import Path
import numpy as np
import pandas as pd
import importlib.util
module_spec=importlib.util.spec_from_file_location('full_imdb_study',Path(__file__).with_name('run.py'))
study=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(study)

root=Path(__file__).resolve().parent
results=json.loads((root/'results.json').read_text())
queries=json.loads((root/'queries.json').read_text())
keys=np.load(root/'keys.npy');checks=[]
for method in ('frequency','spectral','degree_preserved'):
    K=64;labels=np.load(root/f'{method}_{K}_labels.npy');sizes=np.bincount(labels)
    db=study.connect();db.register('keymap',pd.DataFrame(dict(key=keys,b=labels,n=sizes[labels])))
    for table in results['table_rows']:
        key='id' if table=='title' else 'movie_id'
        db.execute(f'CREATE TEMP VIEW sample_{table} AS SELECT t.*, m.b AS __b_{key}, m.n AS __n_{key}, 1.0 AS __w FROM {table} t JOIN keymap m ON t.{key}=m.key')
    config=next(c for c in results['configs'] if c['method']==method and c['K']==K and c['budget'] is None)
    for i in (0,35,69):
        sql=study.ref.base.engine.grouped(queries[i]['sql'],'block','sample_')
        actual=float(db.execute(sql).fetchone()[0]);expected=config['rows'][i]['estimate']
        assert np.isclose(actual,expected,rtol=1e-9,atol=1e-6),(method,i,actual,expected)
        checks.append(dict(method=method,K=K,query=i,sql_estimate=actual,estimate=expected))
        print(method,i,'passed',flush=True)
    db.close()
(root/'full_sql_validation.json').write_text(json.dumps(checks,indent=2))
