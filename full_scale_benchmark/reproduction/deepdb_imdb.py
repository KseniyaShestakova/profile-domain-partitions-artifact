"""Original RDC-trained DeepDB ensemble in the common JOB-light comparison."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import run_one
from adapters.learned import legacy_sql


class OriginalDeepDB:
    def __init__(self, tables, domains, training, directory, config, artifact, generated):
        sys.path.insert(0, str(artifact / 'source'))
        from ensemble_compilation.spn_ensemble import read_ensemble
        from evaluation.utils import parse_query
        from evaluation.cardinality_evaluation import GenCodeStats
        self.parse, self.GenCodeStats = parse_query, GenCodeStats
        model = artifact / 'models/ensemble_join_3_budget_5_10000000.pkl'
        self.ensemble = read_ensemble(str(model), build_reverse_dict=True)
        self.rdc = artifact / 'models/pairwise_rdc.pkl'
        if generated:
            self.ensemble.use_generated_code()
        manifest = json.loads((artifact / 'manifest.json').read_text())
        stages = {s['name']: s for s in manifest['stages'] if s['status'] == 'exited_successfully'}
        preprocessing = {s: stages[s]['wall_seconds'] for s in ('preprocess', 'rdc_samples', 'train')}
        binary_size = 0
        if generated:
            native = json.loads((artifact / 'generated_inference.json').read_text())
            for stage in native['stages']:
                if stage['stage'] in ('code_generation', 'compilation'):
                    preprocessing[stage['stage']] = stage['wall_seconds']
            binary_size = native['binary_bytes']
        self.metrics = dict(preprocessing_seconds=sum(preprocessing.values()),
            preprocessing_stages=preprocessing,
            preprocessing_note='Source training run, with exact COUNT queries executed by DuckDB; includes generation/compilation when selected.',
            source_training_manifest=str(artifact / 'manifest.json'),
            serialized_state_bytes=model.stat().st_size+self.rdc.stat().st_size+binary_size,
            state_size_kind='Original ensemble + RDC metadata + generated inference binary when selected',
            implementation='Original RDC-based DeepDB, max_variants=1, overlapping/indicator merging enabled, ' + ('generated C++ inference' if generated else 'interpreted inference'),
            generated_interpreted_parity=False,
            parity_note='Original generated/interpreted implementations differ on this trained model; each variant must retain its own measured accuracy.',
            timing_scope='SQL parsing, RDC selection, factor construction and evaluation; cross-call expectation cache cleared')

    def set_query_sql(self, text, size):
        self.query_sql, self.query_size = text, size

    def estimate(self, query):
        text = self.query_sql if getattr(self, 'query_size', None) == len(query[0]) else legacy_sql(query, [('title', 'id')])
        parsed = self.parse(text, self.ensemble.schema_graph)
        # Keep database/model state warm, but never reuse an earlier query's answers.
        self.ensemble.cached_expecation_vals.clear()
        _, _, value, _ = self.ensemble.cardinality(parsed,
            rdc_spn_selection=True, pairwise_rdc_path=str(self.rdc),
            merge_indicator_exp=True, max_variants=1, exploit_overlapping=True,
            return_factor_values=True, gen_code_stats=self.GenCodeStats())
        return value


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact', type=Path, required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--interpreted', action='store_true')
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--skip-execution', action='store_true')
    p.add_argument('--execution-repeats', type=int, default=3)
    args = p.parse_args()
    run_one.adapter = lambda method: lambda *a: OriginalDeepDB(*a, artifact=args.artifact.resolve(), generated=not args.interpreted)
    settings = argparse.Namespace(dataset='imdb_full', method='deepdb', output=args.output,
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=60.,
        limit=args.limit, skip_execution=args.skip_execution, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000)
    raise SystemExit(run_one.run(settings))


if __name__ == '__main__':
    main()
