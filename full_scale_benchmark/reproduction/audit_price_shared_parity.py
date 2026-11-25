"""Compare the online adapter to original batched PRICE inference on fixed PG inputs."""
import contextlib
import argparse
import importlib.util
import io
import json
from pathlib import Path
import sys
import numpy as np

from repro_paths import ROOT, location, artifact_path, executable, settings, configure
configure()

HERE = ROOT / 'full_scale_benchmark'
RUN = location('shared_price')
sys.path[:0] = [str(HERE), str(HERE / 'vendor/PRICE')]
from adapters.price_original_shared import Estimator
import torch
from model.encoder import RegressionModel
from utils.model.padding import features_padding


class FixedInput:
    """Test-only PG input: never used for measured benchmark estimates."""
    value = 17.
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, statement): self.statement = statement
    def fetchone(self): return [[{'Plan': {'Node Type': 'Aggregate', 'Plans': [{'Node Type': 'Test', 'Plan Rows': self.value}]}}]]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=RUN)
    parser.add_argument('--datasets',nargs='+',default=['stats','imdb_full'])
    args=parser.parse_args()
    torch.set_num_threads(1)
    weights = torch.load(HERE / 'vendor/PRICE/results/model_params.pth', map_location='cpu')
    weights = {k.removeprefix('module.'):v for k,v in weights.items()}
    audit = dict(status='passed', description=__doc__, datasets={})
    for ds in args.datasets:
        folder = args.run / ds / 'price'
        d = json.loads((folder / 'result.json').read_text())
        source = folder / 'original_source'
        spec = importlib.util.spec_from_file_location('parity_' + ds, source / 'setup/features_tool.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        name='imdb' if ds in ('imdb_full','imdb_1pct') else 'tpc_h' if ds.startswith('tpch_') else ds
        feature = module.Sql2Feature(name, 40, 'test')
        observations = [r for r in d['rows'] if r.get('estimate') is not None]
        ids = sorted(set([0, 1, len(observations)-1, *range(0, len(observations), max(1,len(observations)//10))]))
        sample = [observations[i] for i in ids]
        with contextlib.redirect_stdout(io.StringIO()):
            extracted = [feature.create_sql_features(r['feature_sql']) for r in sample]
            dimensions = list(zip(*(r[1:] for r in extracted)))
            maxima = [max(x) for x in dimensions]
            data = [(*r[0][:3],torch.empty(0)) if r[-1]==0 else r[0] for r in extracted]
            inputs, masks = features_padding(40,4,43,data,*dimensions)
        model = RegressionModel(*maxima,40,4,43,512,1024,1,256,6,8,.2)
        model.load_state_dict(weights, strict=True)
        model.eval()
        pg_values = torch.tensor([[17.+i*1234.] for i in range(len(sample))], dtype=torch.float)
        with torch.no_grad():
            output = model(torch.stack(inputs).float(),torch.log(pg_values+1)+1,torch.stack(masks),*[torch.tensor(x,dtype=torch.float).view(-1,1) for x in dimensions])
        reference = np.maximum(0.,np.exp(output.numpy().reshape(-1)-1)-1)
        adapter = Estimator.__new__(Estimator)
        adapter.torch, adapter.features, adapter.padding, adapter.model = torch, feature, features_padding, model
        adapter.pg = FixedInput()
        pairs = []
        for j,row in enumerate(sample):
            adapter.pg.value = float(pg_values[j].item())
            adapter.statement = lambda query, statement=row['feature_sql']:statement
            n = extracted[j][3]
            query = ([(None,[],[],[]) for _ in range(n)], [], [])
            with contextlib.redirect_stdout(io.StringIO()):
                value = adapter.estimate(query)
            relative = abs(value-float(reference[j]))/max(1.,float(reference[j]))
            assert relative < 5e-5, (ds,row['index'],value,float(reference[j]),relative)
            pairs.append(dict(index=row['index'],pg_input=adapter.pg.value,online=value,original_batched=float(reference[j]),relative_difference=relative))
        audit['datasets'][ds] = dict(queries=len(sample), max_relative_difference=max(p['relative_difference'] for p in pairs),pairs=pairs)
    (args.run / 'inference_parity_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps({ds:{k:v for k,v in x.items() if k!='pairs'} for ds,x in audit['datasets'].items()},indent=2))


if __name__ == '__main__':
    main()
