"""Evaluate original FactorJoin training on the common 146-query STATS-CEB.

Only SQL literal serialization bridges the common numeric IR and the authors'
timestamp parser. The model, schema, binning and inference are upstream code.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import pickle
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from common import OPS
import run_one


def original_sql(query):
    sources, predicates, seen = [], [], {}
    for i, (table, columns, axes, filters) in enumerate(query[0]):
        # The original parser's identifier regex accepts letters, not digits.
        if i >= 26:
            raise NotImplementedError('More than 26 aliases')
        alias = chr(ord('a') + i)
        sources.append(table + ' AS ' + alias)
        for column, axis in zip(columns, axes):
            ref = alias + '.' + column
            if axis in seen:
                predicates.append(ref + '=' + seen[axis])
            else:
                seen[axis] = ref
        for column, op, value in filters:
            if 'Date' in column:
                date = datetime.fromtimestamp(float(value) / 1e6, timezone.utc)
                literal = "'" + date.strftime('%Y-%m-%d %H:%M:%S') + "'::timestamp"
            else:
                literal = repr(float(value))
            predicates.append(alias + '.' + column + OPS[op] + literal)
    return 'SELECT COUNT(*) FROM ' + ', '.join(sources) + (' WHERE ' + ' AND '.join(predicates) if predicates else '')


class OriginalFactorJoin:
    def __init__(self, tables, domains, training, directory, config, artifact, model_name="model_stats_greedy_200.pkl",
                 implementation="Unmodified pinned FactorJoin; original STATS schema and greedy 200 bins, n_dim_dist=2"):
        sys.path.insert(0, str(artifact / 'source'))
        # Match the CLI import order; upstream modules contain a circular import.
        import Join_scheme.data_prepare
        path = artifact / 'models' / model_name
        with path.open('rb') as stream:
            self.model = pickle.load(stream)
        for bn in self.model.bns.values():
            bn.init_inference_method()
        manifest = json.loads((artifact / 'manifest.json').read_text())
        successful = {s['name']: s for s in manifest['stages'] if s['status'] == 'exited_successfully'}
        self.metrics = dict(
            preprocessing_seconds=sum(successful[s]['wall_seconds'] for s in ('preprocess', 'train')),
            preprocessing_stages={s: successful[s]['wall_seconds'] for s in ('preprocess', 'train')},
            preprocessing_note='Original CLI input preparation + binning/model training; includes imports and serialization. Measured in source run.',
            serialized_state_bytes=path.stat().st_size,
            state_size_kind='Original ensemble pickle',
            source_training_manifest=str(artifact / 'manifest.json'),
            implementation=implementation,
            optimizer_extension='Singleton estimates use the trained upstream single-table BN; unfiltered singleton uses its nrows.',
        )

    def estimate(self, query):
        statement = self.query_sql if getattr(self, 'query_size', None) == len(query[0]) else original_sql(query)
        if len(query[0]) == 1:
            table, _, _, filters = query[0][0]
            bn = self.model.bns[table]
            if not filters:
                return bn.nrows
            tables, table_queries, _, _ = self.model.parse_query_simple(statement)
            if tables is None:
                return 1.
            return bn.query(table_queries.get(table, {}))
        return self.model.get_cardinality_bound_one(statement)

    def set_query_sql(self, statement, size):
        # Preserve original SQL for full-query accuracy: this artifact is sensitive
        # to equivalent changes in equality orientation / condition order.
        self.query_sql, self.query_size = statement, size


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact', type=Path, required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--skip-execution', action='store_true')
    p.add_argument('--execution-repeats', type=int, default=3)
    args = p.parse_args()
    artifact = args.artifact.resolve()
    run_one.adapter = lambda method: lambda *a: OriginalFactorJoin(*a, artifact=artifact)
    settings = argparse.Namespace(dataset='stats', method='factorjoin', output=args.output,
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=60.,
        limit=args.limit, skip_execution=args.skip_execution, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000)
    raise SystemExit(run_one.run(settings))


if __name__ == '__main__':
    main()
