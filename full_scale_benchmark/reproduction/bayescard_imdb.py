"""Use original full-IMDb BayesCard models on verified common JOB-light SQL.

Retain the authors' ensemble planner and exact-jit inference. Cache database
planner metadata, never compiled queries or estimates. Query compilation is
inside the timed estimate call; the original paper also reports a narrower,
already-compiled inference time, which must be labelled separately.
"""
import argparse
import io
import json
from pathlib import Path
import pickle
import sys
import types

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import run_one
from adapters.learned import legacy_sql


class OriginalBayesCard:
    def __init__(self, tables, domains, training, directory, config, artifact):
        source = artifact / 'source'
        sys.path.insert(0, str(source))
        from Schemas.imdb.schema import gen_job_light_imdb_schema
        from Models.BN_ensemble_model import BN_ensemble
        from Evaluation import parse_query_imdb as parser
        schema = gen_job_light_imdb_schema('{}.csv')
        self.ensemble = BN_ensemble(schema)
        paths = [artifact / 'models' / (str(i) + '_chow-liu_1.pkl') for i in range(5)]
        for i, path in enumerate(paths):
            with path.open('rb') as stream:
                bn = pickle.load(stream)
            bn.infer_algo = 'exact-jit'
            bn.init_inference_method()
            self.ensemble.bns[i] = bn
        self.planner_path = source / 'Benchmark/IMDB/ensemble_loader.pkl'
        self.rdc_path = source / 'Benchmark/IMDB/pairwise_rdc.pkl'
        planner = parser.read_ensemble(str(self.planner_path), build_reverse_dict=True)
        # Clone only the function's IO environment. Its algorithmic code remains
        # byte-for-byte upstream; stream SQL instead of creating a temporary file.
        scope = dict(parser.prepare_join_queries.__globals__)
        scope['read_ensemble'] = lambda *a, **kw: planner
        import builtins
        scope['open'] = lambda path, *a, **kw: io.StringIO(self.statement) if path == '<online-query>' else builtins.open(path, *a, **kw)
        self.prepare = types.FunctionType(parser.prepare_join_queries.__code__, scope,
                                          parser.prepare_join_queries.__name__, parser.prepare_join_queries.__defaults__)
        stages = json.loads((artifact / 'manifest.json').read_text())['stages']
        stages = {s['name']: s for s in stages if s['status'] == 'exited_successfully'}
        self.metrics = dict(preprocessing_seconds=sum(stages[s]['wall_seconds'] for s in ('preprocess', 'train')),
            preprocessing_stages={s: stages[s]['wall_seconds'] for s in ('preprocess', 'train')},
            preprocessing_note='Original full-IMDb HDF5 preparation and 10-million-row relationship model training, including CLI overhead; source run attributed.',
            source_training_manifest=str(artifact / 'manifest.json'),
            published_planner_preprocessing_seconds=None,
            preprocessing_complete=False,
            published_planner_note='Original ensemble_loader.pkl and pairwise_rdc.pkl are reused; their construction cost is unavailable. Their storage is included.',
            serialized_state_bytes=sum(p.stat().st_size for p in paths + [self.planner_path, self.rdc_path]),
            state_size_kind='Five BN pickles plus required original ensemble planner and RDC metadata',
            implementation='Original BayesCard ensemble planner + exact-jit; database planner retained in memory, SQL compilation repeated online',
            workload='Verified common 70-query JOB-light; not bundled BayesCard query 69 typo (>200 instead of >2000)')

    def set_query_sql(self, statement, size):
        self.query_sql, self.query_size = statement, size

    def estimate(self, query):
        text = self.query_sql if getattr(self, 'query_size', None) == len(query[0]) else legacy_sql(query, [('title', 'id')])
        self.statement = text.rstrip().rstrip(';') + '\n'
        parsed, _ = self.prepare(str(self.planner_path), str(self.rdc_path), '<online-query>', False)
        decoded = self.ensemble.parse_query_all(parsed)
        return self.ensemble.cardinality(decoded[0])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact', type=Path, required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--skip-execution', action='store_true')
    p.add_argument('--execution-repeats', type=int, default=3)
    args = p.parse_args()
    run_one.adapter = lambda method: lambda *a: OriginalBayesCard(*a, artifact=args.artifact.resolve())
    settings = argparse.Namespace(dataset='imdb_full', method='bayescard', output=args.output,
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=60.,
        limit=args.limit, skip_execution=args.skip_execution, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000)
    raise SystemExit(run_one.run(settings))


if __name__ == '__main__':
    main()
