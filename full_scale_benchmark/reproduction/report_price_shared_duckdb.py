"""Verify new original PRICE evidence, preserve other overrides, publish five metrics."""
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import numpy as np

from repro_paths import ROOT, location, artifact_path, executable, settings, portable_path, configure
configure()

sys.path.insert(0, str(ROOT / 'full_scale_benchmark'))
from write_paper_results import executions
from report_cc_baselines import native_reference_fingerprint
from price_common_subset import fingerprint

R = location('results')
RUN = location('shared_price')


from price_policy import latency_quantiles


def main():
    manifest = json.loads(location('selected_sources').read_text())
    override_path = location('overrides')
    overrides = json.loads(override_path.read_text())
    before = json.loads(override_path.read_text())
    report = dict(protocol='Original PRICE checkpoint, fixed published metadata, unchanged original statistics/features/model; shared DP optimizer and DuckDB. Online PostgreSQL estimated inputs included in latency; no oracle singletons. Historical CC sources retained; cross-cohort speed-ups are descriptive.',
        timeout_seconds=300, censoring='Use 300 for all workload aggregates and paired ratios; display > 5min when a latency quantile selects a censored query; no retries.', datasets={})
    lines = [report['protocol'], report['censoring'], '']
    for ds, n in [('stats', 146), ('imdb_full', 70)]:
        path = RUN / ds / 'price/result.json'
        d = json.loads(path.read_text())
        assert d['status'] == 'complete', (ds, d['status'])
        assert len(d['rows']) == n
        cc_meta = overrides.get(ds, {}).get('conditional', {}).get('source', manifest[ds]['sources']['conditional'])
        cc_path = artifact_path(cc_meta['source'])
        assert hashlib.sha256(cc_path.read_bytes()).hexdigest() == cc_meta['sha256']
        cc = json.loads(cc_path.read_text())
        ref = {r['index']: r for r in cc['rows']}
        for row in d['rows']:
            assert (row['sql'], row['truth']) == (ref[row['index']]['sql'], ref[row['index']]['truth'])
            assert row['error'] is None and row['estimate'] is not None
            assert fingerprint(row['feature_sql']) == native_reference_fingerprint(row['sql'], ds), (ds, row['index'], 'PRICE SQL/filter transport mismatch')
            assert math.isclose(row['qerror'], max(max(row['estimate'], 1)/max(row['truth'], 1), max(row['truth'], 1)/max(row['estimate'], 1)), rel_tol=1e-12)
        original = ROOT / 'full_scale_benchmark/vendor/PRICE'
        source = path.parent / 'original_source'
        checked = []
        for folder in ('setup', 'model', 'utils'):
            for file in (source / folder).rglob('*.py'):
                rel = file.relative_to(source)
                assert file.read_bytes() == (original / rel).read_bytes(), rel
                checked.append(str(rel))
        name = 'imdb' if ds == 'imdb_full' else ds
        meta = Path('datas/statistics/test') / name / 'abbrev_col_type.pkl'
        assert (source / meta).read_bytes() == (original / meta).read_bytes()
        for f, info in d['metrics']['state_files'].items():
            file = artifact_path(f)
            assert file.stat().st_size == info['bytes']
            assert hashlib.sha256(file.read_bytes()).hexdigest() == info['sha256']
        times, cc_times = executions(d), executions(cc)
        assert len(times) == n and len(cc_times) == n
        censored = [r['index'] for r in d['rows'] if any(e['status']=='timeout' for e in r['end_to_end'])]
        metrics = dict(method='price', track='original_shared_duckdb',
            ce_ms=1000*statistics.median(r['estimation_seconds'] for r in d['rows']),
            preprocessing_seconds=d['metrics']['adapter_build_wall_seconds'],
            state_mib=d['metrics']['serialized_state_bytes']/2**20,
            state_bytes=d['metrics']['serialized_state_bytes'],
            q50=float(np.quantile([r['qerror'] for r in d['rows']], .5)),
            q95=float(np.quantile([r['qerror'] for r in d['rows']], .95)),
            e2e_ms=1000*statistics.mean(times.values()), ce_coverage=n, e2e_coverage=n,
            censored_queries=len(censored), completed_queries=n-len(censored))
        timing_quantiles = latency_quantiles(times, censored)
        ce_ratios = [r['estimation_seconds']/ref[r['index']]['estimation_seconds'] for r in d['rows']]
        ratios = [times[i]/cc_times[i] for i in sorted(times)]
        speeds = dict(ce_geometric_mean=math.exp(statistics.mean(map(math.log, ce_ratios))),
            e2e_geometric_mean=math.exp(statistics.mean(map(math.log, ratios))),
            e2e_median=float(np.median(ratios)), e2e_p95=float(np.quantile(ratios, .95)), matched=n,
            censored_pairs=len(censored), is_lower_bound=bool(censored))
        result = dict(metrics=metrics, e2e_latency_seconds=timing_quantiles, timeout_indices=censored,
            e2e_300_capped_mean_seconds=statistics.mean(times.values()), cc_speedups=speeds,
            source=portable_path(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            unchanged_upstream_python_files_verified=len(checked), published_column_metadata_verified=True,
            cc_source=cc_meta, unsupported_subplans=sum(len(e.get('unsupported_subplans', [])) for r in d['rows'] for e in r['end_to_end']))
        report['datasets'][ds] = result
        overrides.setdefault(ds, {})['price'] = dict(source=dict(dataset=ds, method='price', track='original_shared_duckdb', source=result['source'], sha256=result['sha256'], notes=report['protocol']), metrics=metrics)
        lines += [ds, json.dumps(result, indent=2), '']
    for ds, methods in before.items():
        for method, data in methods.items():
            if method != 'price':
                assert overrides[ds][method] == data
    override_path.write_text(json.dumps(overrides, indent=2) + '\n')
    (RUN / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    (RUN / 'report.txt').write_text('\n'.join(lines))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
