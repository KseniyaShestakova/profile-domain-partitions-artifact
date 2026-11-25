"""Check source preservation, paired ratios, censoring and PDF layout; render QA pages."""
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
from pypdf import PdfReader

from repro_paths import ROOT, location, artifact_path, executable, settings, configure
configure()

R = location('results')
paper = json.loads(location('selected_sources').read_text())
comparison = json.loads(location('cc_comparison').read_text())
overrides = json.loads(location('overrides').read_text())
assert len(comparison['datasets']) == 7
assert sum(d['queries'] for d in comparison['datasets'].values()) == 618
checks = 0
for ds, entry in comparison['datasets'].items():
    for row in entry['rows']:
        e = row['e2e_speedup']
        if e:
            prior = paper[ds]['speedups'][row['method']]['conditional']
            assert e['matched'] == prior['matched']
            for k in ('geometric_mean', 'median', 'p95'):
                assert math.isclose(e[k], prior[k], rel_tol=1e-12), (ds, row['method'], k)
            checks += 1
        if row['method'] == 'conditional':
            assert row['ce_speedup']['geometric_mean'] == 1
            assert row['e2e_speedup']['geometric_mean'] == 1
for ds, methods in overrides.items():
    for method, override in methods.items():
        assert paper[ds]['sources'][method] == override['source']
        for k in ('ce_ms', 'preprocessing_seconds', 'state_mib', 'q50', 'q95', 'e2e_ms'):
            a, b = paper[ds]['metrics'][method].get(k), override['metrics'].get(k)
            if k == 'state_mib' and method in paper[ds].get('storage_evidence', {}):
                b = paper[ds]['storage_evidence'][method]['after_bytes'] / 2**20
            assert (a is None and b is None) or math.isclose(a, b, rel_tol=1e-10), (ds, method, k)
stats = comparison['datasets']['stats']['native_price_cc_ratio']
imdb = comparison['datasets']['imdb_full']['native_price_cc_ratio']
assert stats['matched'] == 146
assert imdb['matched'] == 64 and imdb['excluded_snapshot_indices'] == [11, 13, 25, 27, 29, 49]
native = json.loads((location('native_price') / 'summary.json').read_text())['datasets']['stats']
assert native['aggregation_query_count'] == 146
if settings()['validation']['require_historical_native_indices']:
    assert stats['censored_pairs'] == 3 and stats['is_lower_bound']
    assert native['timeout_indices'] == [57, 119, 121]
    assert native['quantiles']['99']['display'] == '> 5min'
    assert native['quantiles']['100']['display'] == '> 5min'
for value in native['quantiles'].values():
    if value['censored']:
        assert value['seconds'] == 300 and value['display'] == '> 5min'
assert all(p['price_seconds'] == 300 for p in stats['pairs'] if p['censored'])
shared = json.loads((location('shared_price') / 'summary.json').read_text())
parity = json.loads((location('shared_price') / 'inference_parity_audit.json').read_text())
assert parity['status'] == 'passed'
for ds, n in [('stats', 146), ('imdb_full', 70)]:
    s = shared['datasets'][ds]
    assert s['metrics']['ce_coverage'] == s['metrics']['e2e_coverage'] == s['cc_speedups']['matched'] == n
    assert paper[ds]['sources']['price']['track'] == 'original_shared_duckdb'
    assert s['published_column_metadata_verified'] and s['unchanged_upstream_python_files_verified'] > 10
    assert s['unsupported_subplans'] == 0
    row = next(r for r in comparison['datasets'][ds]['rows'] if r['method']=='price')
    # A retained PRICE summary can describe an earlier CC timing cohort. Current
    # ratios were checked against the current manifest above; compare the saved
    # summary only when its explicitly recorded CC source is still selected.
    if s['cc_source']['sha256'] == paper[ds]['sources']['conditional']['sha256']:
        assert math.isclose(row['ce_speedup']['geometric_mean'], s['cc_speedups']['ce_geometric_mean'], rel_tol=1e-12)
        assert math.isclose(row['e2e_speedup']['geometric_mean'], s['cc_speedups']['e2e_geometric_mean'], rel_tol=1e-12)
pdf = location('paper_output') / 'block_point_estimation.pdf'
reader = PdfReader(pdf)
texts = [p.extract_text() or '' for p in reader.pages]
joined = re.sub(r'\s+', '', '\n'.join(texts))
assert '>5min' in joined
assert f"{stats['geometric_mean']:.3f}" in joined and f"{imdb['geometric_mean']:.3f}" in joined
for method in ('deepdb', 'factorjoin'):
    row = next(r for r in comparison['datasets']['stats']['rows'] if r['method']==method)
    assert f"{row['ce_speedup']['geometric_mean']:.3f}" in joined
assert joined.count('PRICEwiththesharedoptimizerandDuckDB.') == 2
log = (location('paper_output') / 'block_point_estimation.log').read_text()
assert 'Overfull' not in log
start = min(i for i, t in enumerate(texts, 1) if 'Experimental Results' in t)
end = max(i for i, t in enumerate(texts, 1) if 'CC-focused baseline comparisons' in t or 'Limits and Research Positioning' in t)
pages = list(range(start, min(len(reader.pages), end + 1) + 1))
render = executable('pdftoppm')
location('qa_output').mkdir(parents=True, exist_ok=True)
for number in pages:
    subprocess.run([str(render), '-f', str(number), '-l', str(number), '-singlefile', '-scale-to', '1400', '-png',
                    str(pdf), str(location('qa_output') / f'price-cc-final-{number}')], check=True)
validation = dict(status='numerical_and_layout_checks_passed', datasets=7, query_instances=618,
                  matched_cc_speedup_rows_checked=checks, override_sources_preserved=True,
                  native_price_pairs=dict(stats=146, imdb=64), stats_censored_indices=native['timeout_indices'],
                  original_price_shared_pairs=dict(stats=146, imdb_full=70), original_price_parity_verified=True,
                  pdf_pages=len(reader.pages), rendered_pages=pages,
                  pdf_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(), visual_qa='pending')
(R / 'cc_writeup_validation.json').write_text(json.dumps(validation, indent=2) + '\n')
print(json.dumps(validation, indent=2))
