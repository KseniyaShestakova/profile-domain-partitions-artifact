"""Compare the same 35 held-out JOB-light queries across recorded baselines."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from write_paper_results import NAMES, executions
from report_sampling_ablation import distribution


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    args = parser.parse_args()
    root = args.input.resolve()
    sources = json.loads((root/'workload_aware_sources.json').read_text())
    held = set(range(1, 70, 2))
    ref = next(s for s in sources if s['method']=='ours')
    ours = json.loads(Path(ref['source']).read_text())
    orows = {r['index']:r for r in ours['rows'] if r['index'] in held}
    ot = {i:t for i,t in executions(ours).items() if i in held}
    assert len(orows)==len(ot)==35
    results, speeds = [], []
    lines = ['# Workload-aware IMDb/JOB-light: held-out queries only', '',
        'Exactly 35 zero-based odd query indices (1,3,...,69); preprocessing uses filter contexts from even indices only. No model is retrained and no timings are rerun. Query templates/predicate values may overlap the training split. Ours: C++ degree-preserving spectral K64, workload-block sampling, 8192 rows/table, seed17.',
        'Preprocessing and synopsis storage remain database-level costs. CE is the median of per-query median CE latencies over the selected queries. E2E is the mean of per-query median E2E repetitions, restricted to successful complete repetitions. Our recorded E2E has one repetition; new original FactorJoin/LpBound have three. Historical timing comparisons are descriptive.', '',
        '| Method | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms | CE coverage | E2E coverage |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    def fmt(x): return '—' if x is None else f'{x:,.3f}'
    for source in sources:
        method = source['method']
        row = dict(method=method, source=source, ce_ms=None, preprocessing_seconds=source['metrics'][1],
                   state_mib=source['metrics'][2], q50=None, q95=None, e2e_ms=None,
                   ce_coverage=None, e2e_coverage=None)
        if source['source']:
            path=Path(source['source'])
            assert hashlib.sha256(path.read_bytes()).hexdigest()==source['sha256']
            data=json.loads(path.read_text())
            accuracy_only=source['track']=='accuracy_only_cached_pg'
            observations=data['datasets']['imdb']['rows'] if accuracy_only else data['rows']
            selected=[r for r in observations if r['index'] in held and r.get('estimate') is not None]
            assert {r['index'] for r in selected}==held
            for r in selected:
                assert r['truth']==orows[r['index']]['truth']
                if accuracy_only: assert r['sql_equivalence_verified']
                else: assert r['sql']==orows[r['index']]['sql']
                expected=max(max(r['estimate'],1)/max(r['truth'],1), max(r['truth'],1)/max(r['estimate'],1))
                assert math.isclose(expected,r['qerror'],rel_tol=1e-12)
            a=distribution(selected)
            row.update(q50=a['p50'],q95=a['p95'],accuracy=a,ce_coverage=len(selected))
            if not accuracy_only:
                et={i:t for i,t in executions(data).items() if i in held}
                row.update(ce_ms=1000*statistics.median(r['estimation_seconds'] for r in selected),
                           e2e_ms=1000*statistics.mean(et.values()) if et else None,
                           e2e_coverage=len(et),execution_repeats=data['configuration']['execution_repeats'])
                if method!='ours' and et:
                    ids=sorted(et.keys() & ot.keys())
                    ratios=[et[i]/ot[i] for i in ids]
                    speeds.append(dict(method=method,matched=len(ids),geometric_mean=math.exp(statistics.mean(map(math.log,ratios))),
                        median=float(np.median(ratios)),p95=float(np.quantile(ratios,.95)),
                        pairs=[dict(index=i,ours_seconds=ot[i],baseline_seconds=et[i],speedup=et[i]/ot[i]) for i in ids]))
        results.append(row)
        lines.append('| '+' | '.join([NAMES[method],*[fmt(row[k]) for k in ('ce_ms','preprocessing_seconds','state_mib','q50','q95','e2e_ms')],
            f"{row['ce_coverage']}/35" if row['ce_coverage'] is not None else 'Unavailable',
            f"{row['e2e_coverage']}/35" if row['e2e_coverage'] is not None else ('Not evaluated' if method=='price' else 'Unavailable')])+' |')
    lines += ['', '## E2E speed-ups: baseline / ours', '',
              '| Baseline | Matched queries | Geometric mean | Median | P95 |', '|---|---:|---:|---:|---:|']
    for s in speeds:
        lines.append('| '+' | '.join([NAMES[s['method']],f"{s['matched']}/35",*[fmt(s[k])+'×' for k in ('geometric_mean','median','p95')]])+' |')
    lines += ['', 'FactorJoin/LpBound use the new original-pipeline IMDb runs, not the earlier adaptations. LpBound timing includes its Python frontend and IPC; native LP-only timing is not substituted. BayesCard preprocessing excludes unavailable planner-metadata construction. Preprocessing ingestion boundaries differ as documented in report.md. PRICE uses published checkpoint/cached PG inputs; its q-errors use the common truths, not mismatching published snapshot labels. FLAT and SumRDF remain unavailable. The split holds out queries from our sampling-context construction, not necessarily from every baseline’s pretraining.']
    (root/'workload_aware_heldout_report.md').write_text('\n'.join(lines)+'\n')
    (root/'workload_aware_heldout.json').write_text(json.dumps(dict(indices=sorted(held),metrics=results,speedups=speeds),indent=2)+'\n')
    print('\n'.join(lines))


if __name__=='__main__':main()
