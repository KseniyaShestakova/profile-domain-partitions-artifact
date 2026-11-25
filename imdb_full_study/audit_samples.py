"""Count sampled local-filter misses, separately from block-join misses."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):os.environ[key]='1'
import json,importlib.util
from pathlib import Path
import numpy as np
root=Path(__file__).resolve().parent
module_spec=importlib.util.spec_from_file_location('full_imdb_study',root/'run.py')
study=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(study)
db=study.connect();tables={t:db.execute('SELECT * FROM '+t).df() for t, in db.execute('SHOW TABLES').fetchall()};db.close()
queries=json.loads((root/'queries.json').read_text())
domains={'movie':[(t,'id' if t=='title' else 'movie_id') for t in sorted(tables)]}
compiled=study.ref.base.compile_queries(queries,domains);output=[]
for budget in (8192,32768):
    misses=[]
    for seed in study.spec.SEEDS:
        syn=study.spec.sample(tables,budget,seed)
        for i,(factors,_,_) in enumerate(compiled):
            empty=[]
            for table,keys,axes,preds in factors:
                a=syn[table];mask=np.ones(len(a['__w']),bool)
                for col,op,value in preds:mask&=op(a[col],value)
                if not mask.any():empty.append(table)
            if empty:misses.append(dict(seed=seed,query=i,truth=queries[i]['truth'],empty_atoms=empty))
    output.append(dict(budget=budget,local_filter_miss_count=len(misses),cases=misses))
    print(budget,'local-filter misses',len(misses),'of 420',flush=True)
(root/'sample_audit.json').write_text(json.dumps(output,indent=2))
