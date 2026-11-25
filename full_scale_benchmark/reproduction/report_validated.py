"""Report validated original integrations without filling gaps with older adapters."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics

DATASETS = ['stats', 'imdb_full', 'imdb_1pct', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds']
METHODS = ['ours', 'factorjoin', 'bayescard', 'duckdb', 'deepdb', 'deepdb_interpreted', 'flat', 'sumrdf', 'price', 'wanderjoin', 'lpbound']


def quantile(values, fraction):
    values = sorted(values)
    if not values:
        return None
    position = fraction * (len(values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def e2e(row):
    runs = row.get('end_to_end', [])
    if not runs or any(r['status'] != 'ok' for r in runs):
        return None
    return statistics.median(r['total_seconds'] for r in runs)


def fmt(value):
    return '—' if value is None else f'{value:.3f}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', type=Path, nargs='+', help='Later roots take precedence; no implicit archived runs')
    parser.add_argument('--price-subset', type=Path, nargs='+', help='Verified subsets; later files replace the same dataset')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    records = {}
    for root in args.runs:
        paths = set(root.glob('*/*/result.json')) | set(root.glob('*/*/*/result.json'))
        for path in sorted(paths):
            record = json.loads(path.read_text())
            record['_source'] = str(path.resolve())
            method = record['method']
            if method == 'deepdb' and 'interpreted inference' in record.get('metrics', {}).get('implementation', ''):
                method = 'deepdb_interpreted'
            records[record['dataset'], method] = record
    price = {}
    for path in args.price_subset or []:
        payload = json.loads(path.read_text())
        for name, value in payload['datasets'].items():
            value['_statistics_kind'] = payload.get('statistics_kind', 'published')
            value['_source'] = str(path.resolve())
            price[name] = value
    lines = ['# Original-pipeline comparison', '',
        'Generated ' + datetime.now(timezone.utc).isoformat() + '. Only explicitly supplied runs appear below; unavailable cells are not zero.', '',
        'CE latency is the median online latency across queries. Q-error clamps estimate and truth at one. '
        'E2E is the arithmetic mean across successful queries of each query’s median repeated total time '
        '(shared join-order search, estimator calls, and DuckDB execution). Coverage is always shown. '
        'Speed-ups use paired successful queries only; values above one favor ours.', '',
        'Original-model preprocessing costs are attributed to their recorded construction runs, some of which '
        'overlapped setup work. They are not yet isolated preprocessing speed measurements. '
        'Serialized state is not resident memory and budgets are not matched. XDB storage includes source heaps '
        'and indexes; DuckDB isolated statistics and LpBound isolated synopsis sizes are unavailable. '
        'PRICE retains cached PostgreSQL inputs: only accuracy is compared here. '
        'DeepDB is the generated-code variant unless the result explicitly says otherwise. '
        'LpBound online time includes its Python frontend and solver, not only the native LP solve. '
        'Our preprocessing uses complete adapter construction wall time, including input conversion, '
        'native construction, synopsis serialization and session loading; raw native stage timings remain in JSON.', '',
        'BayesCard preprocessing marked * measures fresh HDF preparation and BN training only. '
        'It reuses the authors’ published ensemble-planner/RDC metadata, whose construction cost is unavailable; '
        'that metadata is included in measured state bytes. It is not a complete from-scratch preprocessing cost.', '',
        'These runs do not complete all methods on all datasets. FLAT lacks the original relational pipeline; '
        'SumRDF’s relational extension does not cover the filtered workloads. No unsupported query is given a substitute prediction. '
        'Our workload-aware profiles use even-index filters; all-query results include that training half. '
        'Held-out results below use odd indices. One E2E repetition is preliminary, not a stable performance estimate. '
        'For stochastic XDB, accuracy uses the final measured draw, not the best draw; all three measured estimates '
        'are retained in JSON. Its RNG is not controlled by the common harness seed.', '']
    for dataset in DATASETS:
        lines += ['## ' + ('STATS-CEB' if dataset == 'stats' else dataset), '',
            '| Method | CE coverage | CE ms | Prep s | State MiB | Q-error median / p95 | E2E coverage | Mean E2E s | Status |',
            '|---|---:|---:|---:|---:|---:|---:|---:|---|']
        for method in METHODS:
            record = records.get((dataset, method))
            if not record:
                subset = price.get('stats' if dataset == 'stats' else 'imdb' if dataset == 'imdb_full' else '') if method == 'price' else None
                if subset:
                    q = subset['qerror_quantiles_common_clamp_one']
                    note = ('rebuilt stats' if subset['_statistics_kind'] == 'source_override' else 'published stats') + ', cached PG inputs; accuracy only'
                    if subset['truth_snapshot_mismatches']:
                        note += '; ' + str(len(subset['truth_snapshot_mismatches'])) + ' truth snapshot mismatches'
                    lines.append(f"| [PRICE checkpoint]({subset['_source']}) | {subset['queries']} | — | — | — | {fmt(q['0.5'])} / {fmt(q['0.95'])} | — | — | {note} |")
                else:
                    lines.append(f'| {method} | — | — | — | — | — | — | — | not validated in this run |')
                continue
            metrics = record.get('metrics', {})
            rows = record.get('rows', [])
            good = [r for r in rows if r.get('estimate') is not None and r.get('error') is None]
            times = [t for r in rows if (t := e2e(r)) is not None]
            prep = metrics.get('preprocessing_seconds')
            if method == 'ours':
                prep = metrics.get('adapter_build_wall_seconds')
            if method == 'duckdb':
                prep = None
            size = metrics.get('serialized_state_bytes')
            total = record.get('total_query_count', len(rows))
            qerrors = [r['qerror'] for r in good]
            latency = [r['estimation_seconds'] * 1000 for r in good]
            status = record['status']
            if any(x['status'] != 'ok' for r in rows for x in r.get('end_to_end', [])):
                status += '; execution gaps'
            prep_text = fmt(prep) + ('*' if method == 'bayescard' and prep is not None else '')
            lines.append(f"| [{method}]({record['_source']}) | {len(good)}/{total} | {fmt(quantile(latency,.5))} | {prep_text} | {fmt(size/2**20 if size is not None else None)} | {fmt(quantile(qerrors,.5))} / {fmt(quantile(qerrors,.95))} | {len(times)}/{total} | {fmt(statistics.mean(times) if times else None)} | {status} |")
        ours = records.get((dataset, 'ours'))
        if ours:
            by_id = {r['index']: r for r in ours['rows']}
            lines += ['', '| Comparator | Paired E2E queries | Mean speed-up | Geomean | Median | p95 | p99 |', '|---|---:|---:|---:|---:|---:|---:|']
            for method in METHODS:
                other = records.get((dataset, method))
                if method == 'ours' or not other:
                    continue
                if other['workload_sha256'] != ours['workload_sha256']:
                    raise ValueError('Cannot pair different workloads: ' + dataset + '/' + method)
                ratios = []
                for row in other['rows']:
                    base = by_id.get(row['index'])
                    if base is None:
                        continue
                    if row['truth'] != base['truth']:
                        raise ValueError('Truth mismatch')
                    a, b = e2e(base), e2e(row)
                    if a is not None and b is not None and a > 0 and b > 0:
                        ratios.append(b/a)
                values = [statistics.mean(ratios), math.exp(statistics.mean(map(math.log, ratios))), quantile(ratios,.5), quantile(ratios,.95), quantile(ratios,.99)] if ratios else [None]*5
                lines.append('| ' + method + ' | ' + str(len(ratios)) + ' | ' + ' | '.join(map(fmt, values)) + ' |')
        lines += ['', '| Method | Odd-index CE coverage | Held-out median / p95 q-error |', '|---|---:|---:|']
        for method in METHODS:
            record = records.get((dataset, method))
            if record:
                qs = [r['qerror'] for r in record['rows'] if r['index'] % 2 == 1 and r.get('estimate') is not None and r.get('error') is None]
                lines.append(f'| {method} | {len(qs)}/{record.get("total_query_count",len(record["rows"]))//2} | {fmt(quantile(qs,.5))} / {fmt(quantile(qs,.95))} |')
        lines += ['']
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text('\n'.join(lines) + '\n')
    print(args.output.resolve())


if __name__ == '__main__':
    main()
