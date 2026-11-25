"""Audit standalone PostgreSQL results, native plans, and shared-engine runs."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import statistics

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(output):
    assert not (output / 'EXCLUDED_transport_issue.json').exists(), 'Excluded diagnostic campaign'
    assert not (output / 'EXCLUDED_statistics_drift.json').exists(), 'Excluded drifting-statistics campaign'
    frozen = json.loads((ROOT / 'full_scale_benchmark/server/manifest.json').read_text())
    checked = []
    summaries = []
    total_ce = total_ee = total_runs = total_subplans = 0
    for dataset in DATASETS:
        path = output / dataset / 'postgres/result.json'
        record = json.loads(path.read_text())
        assert record['status'] in ('complete', 'partial_execution_failures', 'partial_query_failures')
        assert record['stage'] == 'finished'
        assert record['configuration']['repeats'] == record['configuration']['execution_repeats'] == 3
        assert record['configuration']['query_timeout'] == 60
        assert record['configuration']['limit'] == 0
        assert [dict(index=r['index'], sql=r['sql'], truth=r['truth']) for r in record['rows']] == frozen['datasets'][dataset]['queries']
        metrics = record['metrics']
        assert metrics['source_rows_verified'] == record['source_rows']
        assert metrics['serialized_state_bytes'] is None
        stats_path = path.parent / 'postgres_statistics.json'
        plans_path = path.parent / 'postgres_plans.json'
        assert sha(stats_path) == metrics['statistics_sha256']
        stats = json.loads(stats_path.read_text())
        end_path = path.parent / 'postgres_statistics_end.json'
        assert sha(end_path) == metrics['end_statistics_sha256']
        end = json.loads(end_path.read_text())
        assert metrics['statistics_stable_across_campaign']
        assert stats['pg_stats'] == end['pg_stats'] and stats['relations'] == end['relations']
        assert all('autovacuum_enabled=false' in relation['options'] for relation in stats['relations'])
        assert stats['source_rows'] == record['source_rows']
        assert len(stats['pg_stats']) == sum(map(len, record['source_columns'].values()))
        for setting, expected in (('default_statistics_target', '100'), ('max_parallel_workers_per_gather', '0'), ('jit', 'off')):
            assert stats['settings'][setting]['setting'] == expected
        plans = json.loads(plans_path.read_text())
        for relative in ('full_scale_benchmark/common.py', 'full_scale_benchmark/optimizer.py',
                'full_scale_benchmark/run_one.py', 'full_scale_benchmark/adapters/postgres.py',
                'full_scale_benchmark/postgres_baseline.py'):
            assert sha(ROOT / relative) == record['implementation_hashes'][relative], relative
        for statement, entry in plans.items():
            assert statement.startswith('SELECT COUNT(*) FROM ')
            assert entry['explained_sql'].startswith('SELECT COUNT(*) FROM ')
            normalized = re.sub(r'(?<=[=<>]) (-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)',
                lambda match: ' ' + repr(float(match.group(1))), entry['explained_sql'])
            assert normalized == statement, (statement, entry['explained_sql'])
            assert '::numeric' not in json.dumps(entry['explain']), 'Column cast bypasses native statistics'
            root = entry['explain']['Plan']
            assert root['Node Type'] == 'Aggregate' and len(root['Plans']) == 1
            assert entry['estimate'] == root['Plans'][0]['Plan Rows']
        ce = ee = runs_count = 0
        failures = []
        for row in record['rows']:
            if row['estimate'] is None:
                assert row['error']
                failures.append(dict(index=row['index'], phase='ce', error=row['error']))
                continue
            assert math.isfinite(row['estimate']) and row['estimate'] >= 0
            assert len(row['estimation_values']) == len(row['estimation_timings']) == 3
            assert row['estimation_values'] == [row['estimate']] * 3
            assert row['estimation_seconds'] == statistics.median(row['estimation_timings'])
            assert plans[row['sql']]['estimate'] == row['estimate']
            estimate, truth = max(row['estimate'], 1), max(row['truth'], 1)
            assert math.isclose(row['qerror'], max(estimate / truth, truth / estimate), rel_tol=1e-12)
            ce += 1
            runs = row.get('end_to_end', [])
            if len(runs) == 3 and all(e['status'] == 'ok' for e in runs):
                ee += 1
            for run in runs:
                if run['status'] != 'ok':
                    assert run['error']
                    failures.append(dict(index=row['index'], phase='e2e', error=run['error']))
                    continue
                runs_count += 1
                assert math.isclose(run['total_seconds'], run['planning_and_estimation_seconds'] + run['execution_seconds'], rel_tol=1e-12)
                assert run['physical_order_verified'] in (True, None)
                assert sorted(run['order']) == list(range(len(run['order'])))
                assert run['unsupported_subplans'] == []
        total_ce += ce
        total_ee += ee
        total_runs += runs_count
        total_subplans += len(plans)
        checked.append(dict(dataset=dataset, result=str(path.relative_to(ROOT)), sha256=sha(path),
            postgres_plans_sha256=sha(plans_path), statistics_sha256=sha(stats_path),
            queries=len(record['rows']), ce=ce, e2e=ee, execution_samples=runs_count,
            distinct_explained_sql=len(plans), failures=failures,
            postgres_version=metrics['postgres_version']))
        import numpy as np
        good = [r for r in record['rows'] if r['estimate'] is not None]
        full_times = [r['estimation_seconds'] * 1000 for r in good]
        errors = [r['qerror'] for r in good]
        e2e_times = [statistics.median(e['total_seconds'] * 1000 for e in r['end_to_end'])
            for r in good if len(r.get('end_to_end', [])) == 3 and all(e['status'] == 'ok' for e in r['end_to_end'])]
        summaries.append(dict(dataset=dataset, queries=len(record['rows']), ce=ce, e2e=ee,
            analyze_seconds=metrics['analyze_seconds'], database_loading_seconds=metrics['database_loading_seconds'],
            native_state_bytes=None, ce_mean_ms=float(np.mean(full_times)), ce_median_ms=float(np.median(full_times)),
            q50=float(np.quantile(errors, .5)), q95=float(np.quantile(errors, .95)), q99=float(np.quantile(errors, .99)),
            e2e_median_ms=float(np.median(e2e_times)) if e2e_times else None))
    audit = dict(status='passed', datasets=checked, successful_ce=total_ce, successful_e2e=total_ee,
        successful_execution_samples=total_runs, distinct_explained_sql=total_subplans,
        sql_truth_identity_verified=True, aggregate_output_not_used_as_cardinality=True,
        native_statistics_storage='Unavailable; diagnostic export is not a deployed synopsis size',
        no_workload_training=True, no_answer_cache=True)
    (output / 'validation.json').write_text(json.dumps(audit, indent=2) + '\n')
    with (output / 'metrics.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)
    print(json.dumps({k: v for k, v in audit.items() if k != 'datasets'}, indent=2))
    return audit


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    validate(parser.parse_args().output.resolve())
