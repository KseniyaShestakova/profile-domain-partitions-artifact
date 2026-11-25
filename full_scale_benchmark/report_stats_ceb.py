"""Report fresh STATS-CEB runs, retaining coverage and matched E2E ratios."""
import argparse
import json
from pathlib import Path
import numpy as np


def execution_times(result):
    times = {}
    for row in result['rows']:
        runs = row.get('end_to_end', [])
        required = result['configuration']['execution_repeats']
        if len(runs) == required and all(run['status'] == 'ok' for run in runs):
            times[row['index']] = float(np.median([run['total_seconds'] for run in runs]))
    return times


def fmt(value):
    return '—' if value is None else f'{value:.3f}'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    methods = ('ours', 'factorjoin', 'bayescard', 'duckdb', 'deepdb', 'flat',
               'sumrdf', 'price', 'wanderjoin', 'lpbound')
    results = {m: json.loads((args.output/'stats'/m/'result.json').read_text())
               for m in methods if (args.output/'stats'/m/'result.json').exists()}
    lines = ['# Verified STATS-CEB, November 4, 2026', '',
             'The eight CSV files, schema and original 146-query workload match the official '
             'upstream Git blobs. Saved SQL and truth labels match all 146 workload lines. '
             'See ../../stats_ceb_verification.json for provenance.', '',
             'Fresh model builds; serial estimator jobs; three timed inference calls and three '
             'execution repetitions, with a 60-second execution timeout per attempt. Our method '
             'uses C++ preprocessing and inference. E2E includes shared join-order search and '
             'DuckDB execution. Per-query execution medians are averaged only over queries '
             'with all three repetitions successful. Failed queries are excluded, not zero.', '',
             'State means serialized inference state, not isolated resident RAM. DuckDB full '
             'statistics construction time and isolated statistics size are unavailable. '
             'PRICE preprocessing excludes published neural pretraining. Budgets differ; '
             'baseline adaptations and unsupported cases remain as documented in the README.', '',
             '| Method | CE coverage | CE ms | Prep s | State MiB | Median / P95 q-error | E2E coverage | Average E2E ms | Status |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---|']
    for method, result in results.items():
        metrics, summary = result['metrics'], result['summary']
        prep = metrics.get('preprocessing_seconds')
        if method == 'ours' and metrics.get('preprocessing_stages'):
            prep = metrics['preprocessing_stages'][0]['total']
        if method == 'duckdb':
            prep = None
        size = metrics.get('serialized_state_bytes')
        times = execution_times(result)
        avg = 1000 * np.mean(list(times.values())) if times else None
        lines.append(f"| [{method}](stats/{method}/result.json) | {summary['succeeded']}/146 | "
                     f"{fmt(summary['median_estimation_ms'])} | {fmt(prep)} | "
                     f"{fmt(size / 2**20 if size is not None else None)} | "
                     f"{fmt(summary['median_qerror'])} / {fmt(summary['p95_qerror'])} | "
                     f"{len(times)}/146 | {fmt(avg)} | {result['status']} |")
    ours = execution_times(results['ours'])
    lines += ['', '## Matched-query E2E speed-ups', '',
              'Baseline time divided by our time; greater than one favors ours. Quantiles '
              'use linear interpolation. P95/P99 describe large improvements, not worst cases.', '',
              '| Baseline | Matched queries | Arithmetic mean | Geometric mean | Median | P95 | P99 |',
              '|---|---:|---:|---:|---:|---:|---:|']
    for method, result in results.items():
        if method == 'ours':
            continue
        other = execution_times(result)
        ratios = [other[i] / ours[i] for i in sorted(ours.keys() & other.keys())]
        values = ([np.mean(ratios), np.exp(np.mean(np.log(ratios))),
                   *np.quantile(ratios, [.5, .95, .99])] if ratios else [None] * 5)
        lines.append(f'| {method} | {len(ratios)} | ' + ' | '.join(map(fmt, values)) + ' |')
    lines += ['', '## Held-out query accuracy', '',
              'Profiles use even-index filters. Odd-index queries are held out, but may share '
              'predicate templates; this is not an unseen-template evaluation.', '',
              '| Method | Coverage | Median q-error | P95 q-error |', '|---|---:|---:|---:|']
    for method, result in results.items():
        errors = [r['qerror'] for r in result['rows'] if r['index'] % 2 and r.get('estimate') is not None]
        values = np.quantile(errors, [.5, .95]) if errors else [None, None]
        lines.append(f'| {method} | {len(errors)}/73 | {fmt(values[0])} | {fmt(values[1])} |')
    lines += ['', '## Failures', '']
    for method, result in results.items():
        errors = [result.get('error')]
        for row in result['rows']:
            errors.append(row.get('error'))
            errors.extend(r.get('error') for r in row.get('end_to_end', []))
        errors = sorted({e.strip().splitlines()[-1] for e in errors if e})
        if errors:
            lines.append(f'- {method}: ' + '; '.join(errors))
        shutdown = args.output/'stats'/method/'shutdown_note.json'
        if shutdown.exists():
            lines.append(f"- {method} process cleanup: {json.loads(shutdown.read_text())['reason']}")
    destination = args.output/'comparison.md'
    destination.write_text('\n'.join(lines) + '\n')
    print(destination)


if __name__ == '__main__':
    main()
