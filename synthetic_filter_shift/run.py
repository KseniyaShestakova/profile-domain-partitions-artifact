"""Controlled filter/key dependence sweep using the production native estimator.

No evaluation predicates or truth counts are supplied to preprocessing.
Run with the historical build (conditional-count support) and the common lock.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('CARDEST_BUILD_DIR', str(ROOT / 'cpp/build-historical'))
sys.path.insert(0, str(ROOT / 'full_scale_benchmark'))
from common import full, qerror, sql
from adapters.local import Ours
import duckdb
import numpy as np
import pandas as pd


def generate(seed, strength, keys):
    rng = np.random.default_rng(seed)
    # Identical base key frequencies at every dependence level. Random cohort
    # assignment prevents frequency rank or numeric adjacency revealing cohorts.
    degree = 24 + np.floor(256 / np.arange(1, keys + 1) ** .6).astype(int)
    cohort = rng.permutation(np.arange(keys) % 8)
    ids = np.repeat(np.arange(keys), degree)
    tables = {}
    for table in ('r', 's', 't'):
        noise = rng.integers(0, 8, len(ids))
        dependent = rng.random(len(ids)) < strength
        attr = np.where(dependent, cohort[ids], noise)
        tables[table] = pd.DataFrame({'k': ids, 'cohort': attr})
    return tables


def workload():
    # Same 48 queries at every strength and seed; equality and range filters,
    # two-/three-table joins, aligned and disjoint latent key populations.
    out = []
    for arity in (2, 3):
        for group in range(8):
            for family in ('aligned', 'disjoint', 'range'):
                atoms = []
                for i, table in enumerate(('r', 's', 't')[:arity]):
                    value = (group + i) % 8 if family == 'disjoint' else group
                    preds = [('cohort', np.equal, value)] if family != 'range' else [
                        ('cohort', np.greater_equal, group),
                        ('cohort', np.less, min(group + 2, 8))]
                    atoms.append((table, ['k'], [0], preds))
                out.append((family, (atoms, ['key'], [arity])))
    return out


def counts(frame, predicates, keys):
    mask = np.ones(len(frame), dtype=bool)
    for column, op, value in predicates:
        mask &= op(frame[column].to_numpy(), value)
    return np.bincount(frame.k.to_numpy()[mask], minlength=keys).astype(float)


def exact_block(factors, partition):
    keys, labels, sizes = partition
    product = np.ones(len(sizes))
    for factor in factors:
        product *= np.bincount(labels, weights=factor[keys], minlength=len(sizes))
    return float(np.sum(product / sizes.astype(float) ** (len(factors) - 1)))


def quantiles(values):
    return dict(zip(('median', 'p95', 'max'), map(float, np.quantile(values, [.5, .95, 1]))))


def run(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    queries = workload()
    result = dict(configuration=vars(args), scope='Synthetic accuracy stress test; no timing claims',
                  generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), runs=[])
    db = duckdb.connect()
    db.execute('SET threads=1')
    for seed in args.seeds:
        for strength in args.strengths:
            tables = generate(seed, strength, args.keys)
            domains = {'key': [(t, 'k') for t in tables]}
            directory = output / f'seed{seed}_dependence{strength:g}'
            directory.mkdir()
            for table, frame in tables.items():
                db.register(table, frame)
            base = {t: counts(frame, [], args.keys) for t, frame in tables.items()}
            rows = []
            for qi, (family, query) in enumerate(queries):
                factors = [counts(tables[t], preds, args.keys) for t, _, _, preds in query[0]]
                truth = int(np.prod(factors, axis=0).sum())
                # Independent SQL GROUP BY validation avoids materializing the
                # potentially huge join while preserving integer bag counts.
                subqueries = []
                for t, _, _, preds in query[0]:
                    where = ' AND '.join(f'cohort {"=" if op is np.equal else ">=" if op is np.greater_equal else "<"} {v}' for _, op, v in preds)
                    subqueries.append(f'(SELECT k, COUNT(*) AS n FROM {t} WHERE {where} GROUP BY k) AS {t}')
                check = 'SELECT COALESCE(SUM(' + '*'.join(t+'.n' for t, *_ in query[0]) + '),0) FROM ' + ' JOIN '.join(subqueries[:1])
                check += ''.join(' JOIN '+s+' USING(k)' for s in subqueries[1:])
                assert int(db.execute(check).fetchone()[0]) == truth
                # Give independence baseline *exact* marginal selectivities:
                # its remaining error isolates filter/key dependence.
                unfiltered = float(np.prod([base[t] for t, *_ in query[0]], axis=0).sum())
                selectivities = [f.sum()/base[t].sum() for f, (t, *_) in zip(factors, query[0])]
                estimate = unfiltered * float(np.prod(selectivities))
                shifts = [.5*float(np.abs(f/f.sum()-base[t]/base[t].sum()).sum())
                          for f, (t, *_) in zip(factors, query[0])]
                rows.append(dict(query=qi, family=family, sql=sql(query), truth=truth,
                                 selectivities=selectivities, tv_distances=shifts,
                                 estimates={'global_scaled_oracle': estimate}, qerrors={}))
            budget = None
            for name, partition, sampling in [('frequency_block', 'frequency', 'block'),
                    ('spectral_block', 'degree_preserved', 'block'),
                    ('spectral_cc', 'degree_preserved', 'conditional_budget')]:
                method_dir = directory / name
                method_dir.mkdir()
                config = dict(seed=seed, partition_strategy=partition, sampling_strategy=sampling,
                              rows_per_table=args.rows, synopsis_budget_bytes=budget)
                estimator = Ours(tables, domains, {}, method_dir, config)
                try:
                    if name == 'spectral_block':
                        budget = estimator.metrics['serialized_state_bytes']
                    if sampling == 'block':
                        maps, _ = full.read_synopsis(method_dir / 'synopsis.bin')
                    for row, (_, query) in zip(rows, queries):
                        row['estimates'][name] = estimator.estimate(query)
                        if sampling == 'block':
                            factors = [counts(tables[t], preds, args.keys) for t, _, _, preds in query[0]]
                            row['estimates'][name+'_full_counts'] = exact_block(factors, maps['key'])
                        else:
                            coverage = estimator.summary_coverage(query)
                            row.setdefault('coverage', {})[name] = coverage
                            if coverage['summary_atoms'] == coverage['total_atoms']:
                                np.testing.assert_allclose(row['estimates'][name],
                                    row['estimates']['spectral_block_full_counts'], rtol=1e-9, atol=1e-6)
                    (method_dir / 'metrics.json').write_text(json.dumps(estimator.metrics, indent=2)+'\n')
                finally:
                    estimator.close()
            for row in rows:
                row['qerrors'] = {m: qerror(v, row['truth']) for m, v in row['estimates'].items()}
            record = dict(seed=seed, strength=strength, table_rows={t:len(df) for t,df in tables.items()},
                          table_sha256={t:hashlib.sha256(df.to_numpy(dtype='<i8').tobytes()).hexdigest() for t,df in tables.items()},
                          validation=dict(sql_grouped_truth_parity=len(rows),
                              fully_covered_cc_numpy_parity=sum(r['coverage']['spectral_cc']['summary_atoms']==
                                  r['coverage']['spectral_cc']['total_atoms'] for r in rows)), rows=rows)
            result['runs'].append(record)
            (output / 'results.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
            print('Completed', seed, strength, flush=True)
    lines = ['# Synthetic filter distribution shift', '',
             'Fresh native C++ inference; 64-block partitions; no training queries. '
             'CC uses the same serialized-byte cap as spectral Block. '
             'Full-count controls remove sampling error but retain block smoothing. '
             'Global-scaled oracle uses exact unfiltered join size and exact marginal selectivities. '
             'TV compares normalized filtered/unfiltered join-key frequencies (0=same, 1=disjoint). '
             'Q-error clamps counts to at least one; zero-truth queries are reported separately. '
             'No performance or external-baseline claims.', '',
             '| Dependence | Family | Queries | Zero truths | Median TV | Method | Median q-error | p95 | Max |',
             '|---|---|---:|---:|---:|---|---:|---:|---:|']
    for strength in args.strengths:
        for family in ('aligned', 'disjoint', 'range'):
            rows = [r for run in result['runs'] if run['strength']==strength for r in run['rows'] if r['family']==family]
            for method in rows[0]['estimates']:
                q = quantiles([r['qerrors'][method] for r in rows])
                tv = np.median([v for r in rows for v in r['tv_distances']])
                lines.append(f'| {strength:g} | {family} | {len(rows)} | {sum(r["truth"]==0 for r in rows)} | {tv:.3f} | {method} | {q["median"]:.3g} | {q["p95"]:.3g} | {q["max"]:.3g} |')
    (output / 'report.md').write_text('\n'.join(lines)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--seeds', nargs='+', type=int, default=[17,29,43])
    parser.add_argument('--strengths', nargs='+', type=float, default=[0,.5,.95,1])
    parser.add_argument('--keys', type=int, default=2048)
    parser.add_argument('--rows', type=int, default=8192)
    args = parser.parse_args()
    if args.keys < 64 or args.rows < 1 or any(not 0 <= x <= 1 for x in args.strengths):
        parser.error('keys >= 64, rows >= 1 and strengths in [0,1] are required')
    run(args)
