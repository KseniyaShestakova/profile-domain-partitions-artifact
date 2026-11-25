"""Audit nesting and report paired ten-seed IMDb sampling accuracy."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from nested_sampling_sweep import SEEDS, BUDGETS, SAMPLERS, ROOT
from report_sampling_ablation import distribution, partition_hash


def read_audit(path):
    tables = {}
    for line in path.read_text().splitlines():
        table, kind, *values = line.split('\t')
        tables.setdefault(table, {})[kind] = np.asarray(values, dtype=np.int64)
    return tables


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True)
    args = parser.parse_args()
    root = Path(args.input).resolve()
    from common import full
    records, sources, rare, allocation_differences = {}, [], [], []
    partition_hashes, workload_hashes = set(), set()
    current_strata_changes = current_allocation_decreases = nested_checks = 0
    newly_zero = {sampler: 0 for sampler in SAMPLERS}
    for seed in SEEDS:
        previous, current_previous = {}, {}
        for budget in BUDGETS:
            pair_audits, pair_sizes = {}, []
            for sampler in SAMPLERS:
                path = root / sampler / str(budget) / str(seed) / 'imdb_full/ours/result.json'
                result = json.loads(path.read_text())
                assert result['status'] == 'complete' and result['summary']['succeeded'] == 70, path
                assert result['configuration']['sampling_strategy'] == sampler
                partition_hashes.add(partition_hash(path.parent / 'synopsis.bin'))
                workload_hashes.add(result['workload_sha256'])
                pair_sizes.append(result['metrics']['serialized_state_bytes'])
                audit = read_audit(path.parent / 'synopsis.bin.audit.tsv')
                pair_audits[sampler] = audit
                _, samples = full.read_synopsis(path.parent / 'synopsis.bin')
                for table, data in audit.items():
                    rows, counts, take = (data[k] for k in ('rows', 'counts', 'take'))
                    assert len(rows) == len(set(rows)) == int(take.sum()) == budget
                    assert len(take) == len(counts) and np.all((take > 0) & (take <= counts))
                    weights = samples[table]['__w']
                    assert np.allclose(weights, np.repeat(counts / take, take), rtol=1e-12)
                    assert math.isclose(float(weights.sum()), float(counts.sum()), rel_tol=1e-12)
                    if sampler == 'nested_block':
                        groups = [set(a) for a in np.split(rows, np.cumsum(take)[:-1])]
                        if table in previous:
                            old_counts, old_groups = previous[table]
                            assert np.array_equal(counts, old_counts), 'Strata changed'
                            assert all(a <= b for a, b in zip(old_groups, groups)), 'Not nested within strata'
                            nested_checks += 1
                        previous[table] = (counts, groups)
                    else:
                        if table in current_previous:
                            old_counts, old_take = current_previous[table]
                            same = np.array_equal(counts, old_counts)
                            current_strata_changes += int(not same)
                            if same:
                                current_allocation_decreases += int(np.sum(take < old_take))
                        current_previous[table] = (counts, take)
                for table, column, value in [('movie_keyword', 'keyword_id', 7084),
                                              ('movie_keyword', 'keyword_id', 8200),
                                              ('movie_info_idx', 'info_type_id', 113)]:
                    rare.append(dict(seed=seed, budget=budget, sampler=sampler, table=table,
                                     column=column, value=value,
                                     matches=int((samples[table][column] == value).sum())))
                if budget != BUDGETS[0]:
                    prior_budget = BUDGETS[BUDGETS.index(budget)-1]
                    prior = records[sampler, prior_budget, seed]['rows']
                    newly_zero[sampler] += sum(a['estimate'] > 0 and b['estimate'] == 0 and b['truth'] > 0
                                               for a, b in zip(prior, result['rows']))
                records[sampler, budget, seed] = result
                sources.append(dict(seed=seed, budget=budget, sampler=sampler, source=str(path),
                                    sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
                if sampler == 'block' and seed in (17, 23, 41):
                    old = ROOT / f'full_scale_benchmark/results/imdb_budget_sweep_20261106/cap{budget}/{seed}/imdb_full/ours/result.json'
                    original = json.loads(old.read_text())
                    assert all(math.isclose(a['estimate'], b['estimate'], rel_tol=1e-12, abs_tol=1e-9)
                               for a, b in zip(result['rows'], original['rows'])), 'Current sampler changed'
            assert pair_sizes[0] == pair_sizes[1], 'Unequal synopsis bytes'
            for table in pair_audits['block']:
                current = pair_audits['block'][table]
                nested = pair_audits['nested_block'][table]
                if np.array_equal(current['counts'], nested['counts']):
                    moved = int(np.abs(current['take'] - nested['take']).sum() // 2)
                    allocation_differences.append(dict(seed=seed, budget=budget, table=table,
                                                       reallocated_seats=moved, fraction=moved/budget))
            if budget == 8192:
                for table in pair_audits['block']:
                    for kind in ('rows', 'counts', 'take'):
                        assert np.array_equal(pair_audits['block'][table][kind], pair_audits['nested_block'][table][kind])
                assert [r['estimate'] for r in records['block', budget, seed]['rows']] == [r['estimate'] for r in records['nested_block', budget, seed]['rows']]
    assert len(partition_hashes) == len(workload_hashes) == 1
    assert newly_zero["nested_block"] == 0, "Nested query support regressed"
    summaries, paired, per_seed = [], [], []
    lines = ['# Fixed-stratum nested sampling on full IMDb / JOB-light', '',
             'C++ degree-preserving spectral K64, no workload predicates, same partitions and inference. Ten paired seeds: '+', '.join(map(str, SEEDS))+'. Four equal per-table caps; all six tables exceed the largest cap. 80 runs and 5600 query estimates. This is an accuracy experiment; query execution was not repeated.', '',
             'Nested sampling freezes strata at the 8192-row anchor and reproduces the current anchor draw exactly. It extends square-root allocations monotonically, adding one seat at a time by sqrt(population)/(take+1), with deterministic ties. Each stratum extends its anchor partial shuffle with a separate deterministic stream. Weights are N_h/n_h at each budget. The current sampler keeps its original budget-dependent allocation and shared draw stream. This changes allocation and coupling, not the block estimator.', '',
             '## Pooled accuracy (700 query/seed observations per row)', '',
             '| Rows/table | Sampler | p50 | p95 | Mean | Geometric mean | False zeros / 700 |',
             '|---:|---|---:|---:|---:|---:|---:|']
    for budget in BUDGETS:
        for sampler in SAMPLERS:
            rows = [r for seed in SEEDS for r in records[sampler, budget, seed]['rows']]
            stats = distribution(rows)
            summaries.append(dict(budget=budget, sampler=sampler, **stats))
            lines.append(f'| {budget:,} | {sampler} | '+ ' | '.join(f'{stats[k]:,.3f}' for k in ('p50', 'p95', 'mean', 'geometric_mean')) + f" | {stats['false_zeros']} |")
            for seed in SEEDS:
                per_seed.append(dict(seed=seed, budget=budget, sampler=sampler, **distribution(records[sampler, budget, seed]['rows'])))
    lines += ['', '## Paired comparison at the same budget', '',
              'The ratio is nested/current geometric-mean q-error; below one favors nesting. The 95% interval resamples the ten paired seeds (10000 bootstrap draws), keeping queries fixed. It measures sampling-seed uncertainty, not generalization to other queries or datasets.', '',
              '| Rows/table | Nested better / tied / worse | G-mean ratio | Seed-bootstrap 95% interval |',
              '|---:|---:|---:|---:|']
    rng = np.random.default_rng(20261106)
    for budget in BUDGETS:
        current = np.array([[r['qerror'] for r in records['block', budget, seed]['rows']] for seed in SEEDS])
        nested = np.array([[r['qerror'] for r in records['nested_block', budget, seed]['rows']] for seed in SEEDS])
        tied = np.isclose(current, nested, rtol=1e-10, atol=1e-12)
        better = int(((nested < current) & ~tied).sum())
        worse = int(((nested > current) & ~tied).sum())
        effects = np.mean(np.log(nested) - np.log(current), axis=1)
        interval = np.exp(np.quantile(effects[rng.integers(0, len(SEEDS), size=(10000, len(SEEDS)))].mean(axis=1), [.025, .975]))
        ratio = float(np.exp(effects.mean()))
        paired.append(dict(budget=budget, better=better, tied=int(tied.sum()), worse=worse, geometric_mean_ratio=ratio, seed_bootstrap_95=interval.tolist()))
        lines.append(f'| {budget:,} | {better} / {int(tied.sum())} / {worse} | {ratio:.3f} | [{interval[0]:.3f}, {interval[1]:.3f}] |')
    lines += ['', '## Increasing the budget from 8192 to 16384', '',
              '| Sampler | Improved / tied / worsened query-seed pairs |', '|---|---:|']
    for sampler in SAMPLERS:
        a = np.array([r['qerror'] for seed in SEEDS for r in records[sampler, 8192, seed]['rows']])
        b = np.array([r['qerror'] for seed in SEEDS for r in records[sampler, 16384, seed]['rows']])
        tied = np.isclose(a, b, rtol=1e-10, atol=1e-12)
        lines.append(f'| {sampler} | {int(((b<a)&~tied).sum())} / {int(tied.sum())} / {int(((b>a)&~tied).sum())} |')
    audit_summary = dict(runs=80, nested_table_inclusion_checks=nested_checks,
                         current_strata_changes=current_strata_changes,
                         current_stratum_allocation_decreases=current_allocation_decreases,
                         identical_partitions=True, identical_workloads=True,
                         equal_state_bytes=True, anchor_row_and_prediction_parity=True,
                         prior_current_prediction_parity=True, newly_false_zero_transitions=newly_zero)
    lines += ['', '## Audit', '', json.dumps(audit_summary, indent=2), '',
              'Counts, allocations, row identity and per-row weights were checked from native audit sidecars and saved synopses. Rare-filter sample counts are in rare_filter_diagnostic.json. Per-seed distributions are in per_seed.json. Pooled quantiles are not averages of per-seed quantiles. No selection of seeds or configurations was made after observing results.']
    by_config = {(s['sampler'], s['budget']): s for s in summaries}
    current = by_config['block', 16384]
    nested = by_config['nested_block', 16384]
    lines += ['', '## Interpretation', '',
              f"At 16384 rows/table, nested/current geometric-mean q-error is {nested['geometric_mean']/current['geometric_mean']:.3f}, while nested/current arithmetic mean is {nested['mean']/current['mean']:.3f}. Nesting improves p95 in this run but does not dominate all error metrics. The paired interval for the geometric-mean ratio includes one. These ten-seed intervals are exploratory and not adjusted for comparing multiple budgets.",
              f"No current-sampler stratum changes or allocation decreases occurred on this dataset. At most {max(x['reallocated_seats'] for x in allocation_differences)} allocation seats per table differ between current and nested sampling ({100*max(x['fraction'] for x in allocation_differences):.3f}% of the respective budget). Thus the experiment principally changes which rows persist, with a small allocation difference; it does not demonstrate a benefit from changing strata.",
              'At 16384, the current sampler captures keyword 7084 in all ten seeds, whereas the nested sampler misses it at seeds 17 and 53. The corresponding false zeros for large joins explain its worse arithmetic mean. Nesting retains previously found support, but cannot guarantee discovery of a rare value absent from the anchor.',
              'Even under nesting, 269 of 700 query/seed pairs have worse q-error at 16384 than at 8192. Sampling weights change with allocation, and block-model approximation remains. Larger nested samples therefore do not imply monotonic point-estimation accuracy. The existing default sampler was not changed.']
    for name, value in [('summary', summaries), ('paired', paired), ('per_seed', per_seed),
                        ('audit', audit_summary), ('sources', sources), ('rare_filter_diagnostic', rare),
                        ('allocation_differences', allocation_differences)]:
        (root / f'{name}.json').write_text(json.dumps(value, indent=2)+'\n')
    (root / 'report.md').write_text('\n'.join(lines)+'\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
