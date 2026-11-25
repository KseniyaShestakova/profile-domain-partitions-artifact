"""Five-metric comparison and explicitly paired CC speed-ups; no experiments."""
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
from decimal import Decimal
import numpy as np
import sqlglot
from sqlglot import exp

from repro_paths import ROOT, location, artifact_path, executable, settings, configure
configure()

sys.path[:0] = [str(ROOT / 'full_scale_benchmark'), str(Path(__file__).parent)]
from write_paper_results import DATASETS, NAMES, executions, num, table
from report_sampling_ablation import distribution
from price_common_subset import fingerprint

RESULTS = location('results')
OUT = location('paper_output')
LABELS = dict(NAMES, block='Ours: Block', workload_block='Ours: WA', conditional='Ours: CC', deepdb='DeepDB (RDC)', deepdb_interpreted='DeepDB (RDC, Python)')


def ratios(pairs):
    if not pairs:
        return None
    values = [p['ratio'] for p in pairs]
    return dict(matched=len(pairs), geometric_mean=math.exp(statistics.mean(map(math.log, values))),
                median=float(np.median(values)), p95=float(np.quantile(values, .95)), pairs=pairs)


def read_source(meta):
    path = artifact_path(meta['source'])
    if not path.is_absolute():
        path = ROOT / path
    assert hashlib.sha256(path.read_bytes()).hexdigest() == meta['sha256'], path
    return json.loads(path.read_text())


def native_reference_fingerprint(sql, dataset):
    if dataset != 'stats':
        return fingerprint(sql)
    tree = sqlglot.parse_one(sql)
    for predicate in tree.find_all(exp.Binary):
        if isinstance(predicate.this, exp.Column) and predicate.this.name.lower() in ('creationdate', 'date') and isinstance(predicate.expression, exp.Literal) and not predicate.expression.is_string:
            value = Decimal(predicate.expression.this) / Decimal(1000000) - Decimal(28800)
            predicate.set('expression', exp.Literal(this=format(value, 'f'), is_string=False))
    return fingerprint(tree.sql())


def main():
    source = location('selected_sources')
    paper = json.loads(source.read_text())
    native_root = location('native_price')
    native = json.loads((native_root / 'summary.json').read_text())
    report = dict(source=str(source), sha256=hashlib.sha256(source.read_bytes()).hexdigest(), datasets={},
                  metric_order=['CE latency', 'Preprocessing', 'Serialized state', 'Accuracy (q50/q95)', 'Query E2E'],
                  note='Shared-engine ratios pair identical successful queries. PRICE native executor/CC full shared-DuckDB E2E ratios are separate descriptive cross-engine ratios, not estimator speed-ups. Native timeouts contribute exactly300seconds; affected ratios are lower bounds. No new experiments.')
    text = ['CC versus all baselines: five metrics and paired speed-ups', '', report['note'],
            'Unknown values are --, never zero. Historical/adapted timings remain labelled. Original PRICE shared-DuckDB rows include online PG features and complete measured adapter preparation plus serialized inference state; pretrained neural training and isolated PG runtime overhead are excluded.', '']
    for ds, title, total in DATASETS:
        LABELS['deepdb'] = 'DeepDB (RDC, C++)' if ds == 'imdb_full' else 'DeepDB (RDC)'
        entry = paper[ds]
        records = {m: read_source(s) for m, s in entry['sources'].items() if s.get('source')}
        cc = records['conditional']
        cc_times = executions(cc)
        cc_rows = {r['index']: r for r in cc['rows']}
        rows, texrows = [], []
        text += [title.replace('\\%', '%'),
                 'Method | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms | CE/E2E coverage | CC CE speed-up (gmean,n) | CC E2E speed-up (gmean,n)']
        for method, metrics in entry['metrics'].items():
            meta = entry['sources'][method]
            original = records.get(method)
            cached = meta.get('track') == 'accuracy_only_cached_pg'
            ce_speed, e2e_speed = None, None
            if original and not cached:
                observations = {r['index']: r for r in original['rows'] if r.get('estimate') is not None}
                ids = sorted(observations.keys() & cc_rows.keys())
                pairs = []
                for i in ids:
                    r, target = observations[i], cc_rows[i]
                    assert (r['sql'], r['truth']) == (target['sql'], target['truth'])
                    if r.get('estimation_seconds', 0) > 0 and target.get('estimation_seconds', 0) > 0:
                        pairs.append(dict(index=i, ratio=r['estimation_seconds'] / target['estimation_seconds']))
                ce_speed = ratios(pairs)
                times = executions(original)
                e2e_speed = ratios([dict(index=i, ratio=times[i] / cc_times[i]) for i in sorted(times.keys() & cc_times.keys())])
                if e2e_speed and original.get('track') == 'original_shared_duckdb':
                    capped = [r['index'] for r in original['rows'] if any(e['status']=='timeout' for e in r.get('end_to_end', []))]
                    e2e_speed.update(censored_pairs=len(capped), is_lower_bound=bool(capped))
            row = dict(method=method, label=LABELS[method], track=meta.get('track', 'validated_cpp'), metrics=metrics,
                       ce_speedup=ce_speed, e2e_speedup=e2e_speed,
                       preprocessing_ratio=(metrics['preprocessing_seconds'] / entry['metrics']['conditional']['preprocessing_seconds']) if metrics.get('preprocessing_seconds') is not None else None,
                       state_ratio=(metrics['state_mib'] / entry['metrics']['conditional']['state_mib']) if metrics.get('state_mib') is not None else None)
            rows.append(row)
            speed = lambda s: '--' if not s else f"{s['geometric_mean']:.3f} ({s['matched']})"
            values = [num(metrics.get(k)) for k in ('ce_ms', 'preprocessing_seconds', 'state_mib', 'q50', 'q95', 'e2e_ms')]
            text.append(' | '.join([LABELS[method] + (' [adapted]' if meta.get('track') == 'older_adapted_fallback' else ''), *values,
                                    ('--' if metrics.get('ce_coverage') is None else str(metrics['ce_coverage'])) + '/' + ('--' if metrics.get('e2e_coverage') is None else str(metrics['e2e_coverage'])), speed(ce_speed), speed(e2e_speed)]))
            if ce_speed or e2e_speed:
                label = LABELS[method] + (r'$^{\dagger}$' if meta.get('track') == 'older_adapted_fallback' else '')
                prefix = r'$\geq$' if e2e_speed and e2e_speed.get('is_lower_bound') else ''
                texrows.append(' & '.join([label, str(ce_speed['matched']) if ce_speed else '--', num(ce_speed['geometric_mean']) if ce_speed else '--',
                                          str(e2e_speed['matched']) if e2e_speed else '--', prefix + num(e2e_speed['geometric_mean']) if e2e_speed else '--',
                                          prefix + num(e2e_speed['median']) if e2e_speed else '--', prefix + num(e2e_speed['p95']) if e2e_speed else '--']) + r' \\')
        native_comparison = None
        if ds in ('stats', 'imdb_full'):
            name = 'imdb' if ds == 'imdb_full' else ds
            n = native['datasets'][name]
            raw_path = native_root / name / 'result.json'
            raw = json.loads(raw_path.read_text())
            for row in raw['rows']:
                ref = cc_rows[row['index']]
                assert row['common_truth'] == ref['truth']
                assert fingerprint(row['sql']) == native_reference_fingerprint(ref['sql'], ds), (ds, row['index'], 'Different SQL')
            incompatible = set(n['native_vs_common_truth_indices'])
            excluded = sorted(incompatible)
            pairs = []
            for value in n['per_query_summary_values']:
                i = value['index']
                if i not in cc_times or i in incompatible:
                    continue
                pairs.append(dict(index=i, ratio=value['seconds'] / cc_times[i], censored=value['censored'],
                                  price_seconds=value['seconds'], cc_seconds=cc_times[i]))
            native_comparison = ratios(pairs)
            native_comparison.update(excluded_snapshot_indices=excluded, censored_pairs=sum(p['censored'] for p in pairs),
                                     scope='Native PostgreSQL executor-only PRICE / full shared DuckDB CC E2E; descriptive cross-engine ratio',
                                     is_lower_bound=any(p['censored'] for p in pairs), source=str(raw_path), sha256=hashlib.sha256(raw_path.read_bytes()).hexdigest())
            acc = distribution([dict(truth=r['common_truth'], estimate=r['full_query_estimate'],
                                     qerror=max(max(r['full_query_estimate'], 1) / max(r['common_truth'], 1), max(r['common_truth'], 1) / max(r['full_query_estimate'], 1))) for r in raw['rows']])
            native_metrics = dict(ce_ms=None, preprocessing_seconds=None, state_mib=None, q50=acc['p50'], q95=acc['p95'],
                                  e2e_ms=1000 * n['mean_executor_seconds'], ce_coverage=total, e2e_coverage=n['complete_queries'],
                                  summary_coverage=n['aggregation_query_count'], censored=n['censored_queries'], scope='native PostgreSQL executor, not shared E2E')
            text += ['PRICE native PostgreSQL [separate scope] | ' + ' | '.join([num(native_metrics.get(k)) for k in ('ce_ms', 'preprocessing_seconds', 'state_mib', 'q50', 'q95', 'e2e_ms')]),
                     f"Native PRICE / CC descriptive ratio: gmean={native_comparison['geometric_mean']:.3f}, median={native_comparison['median']:.3f}, p95={native_comparison['p95']:.3f}, matched={native_comparison['matched']}, capped pairs={native_comparison['censored_pairs']}, excluded different-count snapshots={excluded}."]
        else:
            native_metrics = None
        report['datasets'][ds] = dict(title=title, queries=total, rows=rows, native_price_metrics=native_metrics, native_price_cc_ratio=native_comparison)
        text.append('')
        fragment = table(title + ': CC-focused speed-ups on paired successful queries. Values are comparator/CC; '
                         'CE and E2E each use their stated matched query counts. Geometric means are computed from per-query ratios, not ratios of dataset means. Historical cohorts remain descriptive.',
                         'tab:cc-speed-' + ds, 'lrrrrrr', r'Comparator & CE $n$ & CE geom. & E2E $n$ & E2E geom. & E2E median & E2E P95', texrows)
        fragment.insert(6, r'\label{tab:speed-' + ds + '}')
        (OUT / ('block_point_cc_comparison_' + ds + '.tex')).write_text('\n'.join(fragment) + '\n')
    location('cc_comparison').write_text(json.dumps(report, indent=2) + '\n')
    (RESULTS / 'cc_baseline_comparison.txt').write_text('\n'.join(text) + '\n')
    paragraphs = [r'\paragraph{CC-focused baseline comparisons.} '
                  r'Tables~\ref{tab:cc-speed-stats} and~\ref{tab:cc-speed-imdb_full} show CE and E2E geometric-mean speed-ups with CC as the single denominator. Each metric pairs identical successful queries and reports its own coverage; the five-metric tables retain preprocessing, state and accuracy values for all baselines.']
    for ds, title in [('stats', 'STATS'), ('imdb_full', 'full IMDb')]:
        methods = {r['method']: r for r in report['datasets'][ds]['rows']}
        parts = []
        for m in ('factorjoin', 'bayescard', 'deepdb', 'price', 'wanderjoin'):
            r = methods.get(m)
            if r and r['ce_speedup'] and r['e2e_speedup']:
                parts.append(f"{LABELS[m]} {r['ce_speedup']['geometric_mean']:.3f}/{r['e2e_speedup']['geometric_mean']:.3f}")
        paragraphs.append(f"On {title}, CC's paired geometric-mean CE/E2E speed-ups are " + '; '.join(parts) + '. Cross-cohort ratios remain descriptive.\n')
    paragraphs.append(r'PRICE native PostgreSQL ratios are reported separately: offline predictions, exact singleton counts, different engines and executor-only versus full E2E timing prevent a controlled estimator comparison. The full-IMDb ratio uses only the 64 equal-count queries; the STATS ratio uses all 146 queries with three 300-second substitutions.\n')
    (OUT / 'block_point_cc_comparison_discussion.tex').write_text('\n'.join(paragraphs).replace(r'\n', '\n') + '\n')
    print('Verified all seven five-metric comparisons and paired CC ratios; native PRICE ratios labelled separately.')


if __name__ == '__main__':
    main()
