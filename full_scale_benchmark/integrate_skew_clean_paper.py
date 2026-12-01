"""Add the saved SKEW configuration to Tables 1/3 without rerunning experiments."""
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
RESULTS=ROOT/'skew2_study/results_20261126'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def quantile(values,p):
    values=sorted(values);position=(len(values)-1)*p;lower=math.floor(position);upper=math.ceil(position)
    return values[lower]+(values[upper]-values[lower])*(position-lower)
def fmt(value):
    return f'{value:.3f}' if value<10 else f'{value:.2f}' if value<10000 else f'{value:.0f}'


def apply():
    backup=OUT/'before_skew_20261126'
    if not backup.exists():
        backup.mkdir()
        for name in ['main.tex','accuracy_tables.tex','README.md']:
            shutil.copy2(OUT/name,backup/name)
        shutil.copy2(OUT.parent/'profile_partitions_clean.pdf',backup/'paper.pdf')
    manifest=read(ROOT/'datasets/SKEW/manifest.json')
    assert (manifest['seed'],manifest['rho'],manifest['beta'])==(17,.95,.5)
    report=read(RESULTS/'statistics.json');assert report['final']
    models={r['method']:Path(r['path']) for r in report['models'] if r['case']==4}
    selected=[('spectral_cc','CC',None),('serial_voptimal_cc','Serial V-optimal (F,F)',None),
        ('factorjoin','FactorJoin (greedy200)',None),('factorjoin_optimized','FactorJoin optimized (greedy100)',None),
        ('tkhist','TKHist',None),('bayescard','BayesCard',None),('duckdb','DuckDB',None),
        ('deepdb','DeepDB (rel.)',None),('price',r'PRICE$^{\dagger}$',None),
        ('wanderjoin','Wander Join (1 ms)',1),('wanderjoin','Wander Join (10 ms)',10),
        ('wanderjoin','Wander Join (100 ms)',100),('lpbound','LpBound',None)]
    lines=[];audit_rows=[];sources={}
    for method,label,budget in selected:
        path=models[method];sources[str(path.relative_to(ROOT))]=sha(path);raw=read(path)
        assert raw['status']=='complete' or method=='price' and raw['status']=='partial'
        assert (raw['seed'],raw['rho'],raw['beta'])==(17,.95,.5)
        chosen=[r for r in raw['rows'] if r['budget_ms']==budget]
        assert len(chosen)==64
        for row in chosen:
            old=manifest['rows'][row['query']]
            assert (row['truth'],row['sql'])==(old['truth'],old['sql'])
        good=[r for r in chosen if not r['error'] and len(r['observations'])==3]
        lat=[statistics.median(o['sql_to_estimate_seconds'] for o in r['observations'])*1000 for r in good]
        errors=[]
        for row in good:
            for o in row['observations']:
                a,b=max(o['estimate'],1),max(row['truth'],1)
                q=max(a/b,b/a);assert math.isclose(q,o['qerror'],rel_tol=1e-12)
                errors.append(q)
        values=[statistics.mean(lat),statistics.median(lat),statistics.median(errors),quantile(errors,.95),quantile(errors,.99)]
        saved=next(r for r in report['rows'] if r['case']==4 and r['family']=='all' and r['method']==method
                   and r['budget_ms']==budget and r['policy']=='single_call')
        keys=['latency_sql_ms_mean','latency_sql_ms_median','qerror_median','qerror_p95','qerror_p99']
        assert all(math.isclose(v,saved[k],rel_tol=1e-12) for k,v in zip(keys,values))
        assert len(good)==(62 if method=='price' else 64)
        lines.append(label+' & '+' & '.join(fmt(v) for v in values)+r' \\')
        audit_rows.append(dict(method=method,label=label,budget_ms=budget,coverage=len(good),values=dict(zip(keys,values))))
    lines.insert(7,r'PostgreSQL & -- & -- & -- & -- & -- \\')
    panel='\n'.join([
        '% SKEW_ACCURACY_START',r'\clearpage',r'\begin{table*}[p]\centering\small',r'\ContinuedFloat',
        r'\caption{Full-query estimation latency and q-error (continued): SKEW, seed 17, $\rho=0.95$, $\beta=0.5$. '
        r'CE includes the common SQL frontend and backend estimation; each query uses the median of three calls after one warmup. '
        r'Q-error quantiles pool the three observations per successful query. This is a separate timing cohort. '
        r'All measured rows cover 64/64 queries except PRICE$^{\dagger}$ (62/64); PostgreSQL was not measured. '
        r'SKEW has no E2E results in Table~\ref{tab:e2e}.}\label{tab:accuracy-skew}',
        r'\fitwidth{\textwidth}{\begin{tabular}{lrrrrr}\toprule',
        r' & \multicolumn{2}{c}{CE (ms)} & \multicolumn{3}{c}{q-error}\\',
        r'Method & Mean & Median & P50 & P95 & P99\\\midrule',
        r'\multicolumn{6}{l}{\textbf{SKEW (64 queries)}}\\*',r'\midrule',*lines,
        r'\bottomrule\end{tabular}}\par\medskip',
        r'\begin{minipage}{0.96\textwidth}\footnotesize '
        r'$\dagger$ The original PRICE feature pipeline rejects two upper-end range predicates; its quantiles use the other 62 queries. '
        r'FactorJoin optimized uses greedy100 and query-local parser/BN/intermediate-factor reuse; each call estimates only the full query '
        r'and includes cache setup/teardown. All estimates match uncached inference on the same greedy100 model. '
        r'The original greedy200 row is retained; these configurations differ in bin budget as well as inference setup. '
        r'Wander Join rows are single calls at the indicated walk budgets, without a median-of-three ensemble. '
        r'Model construction/loading and validation are excluded.\end{minipage}',
        r'\end{table*}',r'\clearpage', '% SKEW_ACCURACY_END'])+'\n'
    accuracy=(OUT/'accuracy_tables.tex').read_text()
    if '% SKEW_ACCURACY_START' in accuracy:
        prefix,rest=accuracy.split('% SKEW_ACCURACY_START',1)
        accuracy=prefix+panel+rest.split('% SKEW_ACCURACY_END',1)[1].lstrip('\n')
    else:accuracy=accuracy.rstrip()+'\n'+panel
    assert [l for l in accuracy.split('% SKEW_ACCURACY_START')[0].splitlines() if ' & ' in l]==[
        l for l in (backup/'accuracy_tables.tex').read_text().splitlines() if ' & ' in l]
    (OUT/'accuracy_tables.tex').write_text(accuracy)
    main=(OUT/'main.tex').read_text()
    main=main.replace('Table~\\ref{tab:data} summarizes the three real-data configurations.',
                      'Table~\\ref{tab:data} summarizes three real-data configurations and the synthetic SKEW workload (Section~\\ref{sec:skew}).')
    main=main.replace('Retained real-data projections. TPC projections', 'Retained real-data projections and the synthetic SKEW workload. TPC projections')
    payload=manifest['physical_rows']*len(manifest['columns'])*8/2**20
    data_row=f'SKEW & 3 & 183,285 & {payload:.2f} & 64 & $=,<,\\ge$ '+r'\\'
    if data_row not in main:main=main.replace('% DATASET_ROWS_END',data_row+'\n% DATASET_ROWS_END')
    if r'\input{skew_generation.tex}' not in main:
        main=main.replace(r'\subsection{Baselines and Configuration Fidelity}',
                          '\\input{skew_generation.tex}\n\n'+r'\subsection{Baselines and Configuration Fidelity}')
    main=main.replace('Table~\\ref{tab:accuracy} reports the included methods on real data;',
        'Table~\\ref{tab:accuracy} reports the included methods on real data and, in its continued SKEW panel, on synthetic data;')
    main=main.replace('CC completes CE and E2E for all 548 reported query instances,',
                      'In the historical real/TPC cohorts, CC completes CE and E2E for all 548 query instances,')
    if '% SKEW_PROTOCOL_START' not in main:
        anchor='Wander Join can attain strong accuracy at its much larger online budget.'
        protocol=(r'% SKEW_PROTOCOL_START'+'\n'+
            r'The SKEW panel uses the saved 26 November 2026 full-query cohort and reports SQL-to-estimate latency, including the same SQL frontend for every method. '
            r'All 64 CC estimates match independent factor evaluation; the learned-baseline bridge SQL matches the exact target answers. '
            r'CC and Serial V-optimal retain 64 blocks and at most 8,192 fallback rows/table, under the same per-case Block byte cap. '
            r'No SKEW preprocessing or E2E measurements are added to Tables~\ref{tab:prep} and~\ref{tab:e2e}; standalone PostgreSQL has no SKEW measurement. '
            r'SKEW is a single fixed seed, and its 62-query PRICE subset does not support a whole-workload ranking.'+'\n'+
            r'% SKEW_PROTOCOL_END'+'\n\n')
        main=main.replace(anchor,protocol+anchor)
    (OUT/'main.tex').write_text(main)
    audit=dict(status='source_values_verified',dataset='SKEW',seed=17,rho=.95,beta=.5,
        dataset_manifest_sha256=sha(ROOT/'datasets/SKEW/manifest.json'),payload_mib=payload,
        data_row=data_row,accuracy_rows=audit_rows,source_hashes=sources,
        original_accuracy_numeric_rows_unchanged=True,benchmark_rerun=False,
        files={name:sha(OUT/name) for name in ['main.tex','accuracy_tables.tex','skew_generation.tex']})
    (OUT/'skew_integration_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print('SKEW integrated: Table 1 metadata; continued Table 3, 13 measured rows plus PostgreSQL unmeasured; generation subsection')


if __name__=='__main__':apply()
