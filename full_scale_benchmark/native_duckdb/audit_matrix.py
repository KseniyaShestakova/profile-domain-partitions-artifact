"""Audit raw native evidence and preservation of historical result hashes."""
import argparse
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    a = p.parse_args()
    selected = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    preserved, issues, native = [], [], []
    for dataset in ('stats', 'financial', 'imdb_full'):
        for method, meta in selected[dataset]['sources'].items():
            if not meta.get('source'):
                continue
            path = Path(meta['source'])
            actual = sha(path)
            same = actual == meta['sha256']
            preserved.append(dict(dataset=dataset, method=method, source=str(path),
                                  expected_sha256=meta['sha256'], actual_sha256=actual, preserved=same))
            if not same:
                issues.append(dict(dataset=dataset, method=method, error='Historical result hash changed'))
    summary = json.loads((a.input / 'summary.json').read_text())
    for entry in summary:
        if not entry.get('result'):
            issues.append(dict(dataset=entry['dataset'], method=entry['method'], error='Missing native result artifact'))
            continue
        path = Path(entry['result'])
        data = json.loads(path.read_text())
        if data.get('status') == 'setup_failed':
            issues.append(dict(dataset=entry['dataset'], method=entry['method'], error='Native worker setup failed', detail=data.get('error')))
        counts = dict(dataset=entry['dataset'], method=entry['method'],
                      successful_repetitions=0, verified_operators=0, simplified_empty=0,
                      failed_repetitions=0, result=str(path), result_sha256=sha(path))
        reference = entry.get('historical_reference')
        if reference and Path(reference).exists() and entry['method'] != 'wanderjoin':
            original = {r['index']: r for r in json.loads(Path(reference).read_text())['rows']}
            compared, mismatches, missing = 0, [], []
            for row in data['rows']:
                prior = original.get(row['index'])
                if prior is not None and prior.get('estimate') is not None and row.get('estimate') is None:
                    missing.append(row['index'])
                if prior is None or prior.get('estimate') is None or row.get('estimate') is None:
                    continue
                compared += 1
                if not math.isclose(float(row['estimate']), float(prior['estimate']), rel_tol=1e-8, abs_tol=1e-6):
                    mismatches.append(dict(index=row['index'], historical=prior['estimate'], current=row['estimate']))
            counts['standalone_prediction_parity'] = dict(compared=compared, mismatches=mismatches,
                missing_previously_successful=missing,
                tolerance=dict(relative=1e-8, absolute=1e-6),
                note='Full-query saved-model parity only; progressive sampling subplans use original same-context audits instead of isolated-query equality')
            if mismatches:
                issues.append(dict(dataset=entry['dataset'], method=entry['method'],
                                   error='Reload changed standalone predictions', mismatches=mismatches))
            if missing:
                issues.append(dict(dataset=entry['dataset'], method=entry['method'], error='Standalone coverage regressed', indices=missing))
        elif entry['method'] == 'wanderjoin':
            counts['standalone_prediction_parity'] = dict(skipped='Stochastic fresh random walks; equality to archived draws is not expected')
        for row in data['rows']:
            for run in row.get('end_to_end', []):
                if run['status'] != 'ok':
                    counts['failed_repetitions'] += 1
                    error = run.get('error', '')
                    if any(text in error for text in ('Physical estimate mismatch', 'Missing injected cardinality',
                        'Wrong native query result', 'consumed no supplied estimates', 'Original full-context prefix audit failed')):
                        issues.append(dict(dataset=entry['dataset'], method=entry['method'], index=row['index'],
                                           error='Native integration verification failed', detail=error))
                    continue
                counts['successful_repetitions'] += 1
                if run.get('optimizer') not in ('native_duckdb_injected', 'native_duckdb_control'):
                    issues.append(dict(result=str(path), index=row['index'], error='Not native execution'))
                if run.get('native_engine', {}).get('disabled_optimizers') != '':
                    issues.append(dict(result=str(path), index=row['index'], error='Optimizer passes disabled'))
                if 'result_count' in run and int(run['result_count']) != int(row['truth']):
                    issues.append(dict(result=str(path), index=row['index'], error='Wrong result count'))
                if run['optimizer'] == 'native_duckdb_injected':
                    if not run.get('native_injection_trace') and not run.get('native_simplified_empty_result'):
                        issues.append(dict(result=str(path), index=row['index'], error='No consumed estimates'))
                    counts['verified_operators'] += len(run.get('physical_estimates_verified', []))
                counts['simplified_empty'] += bool(run.get('native_simplified_empty_result'))
        native.append(counts)
    audit = dict(status='passed' if not issues else 'failed', historical_results=preserved,
                 native_results=native, issues=issues,
                 coverage_note='Passed audit validates evidence and preservation; per-method failures remain explicit in summary.json')
    (a.input / 'validation.json').write_text(json.dumps(audit, indent=2) + '\n')
    print(audit['status'], 'historical results', len(preserved), 'native rows', len(native), 'issues', len(issues))
    raise SystemExit(bool(issues))


if __name__ == '__main__':
    main()
