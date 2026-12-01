"""Integrate SKEW Tables 2/5/6 and standalone PostgreSQL in Table 3."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
RESULTS=ROOT/'skew2_study/results_20261126'
FREQUENCY=ROOT/'skew2_study/frequency_ten_seeds_20261127'
PARTITIONS=ROOT/'skew2_study/partitions_20261126'


def read(path):return json.loads(Path(path).read_text())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def fmt(v):return '--' if v is None else f'{v:.3f}' if abs(v)<10 else f'{v:.2f}' if abs(v)<10000 else f'{v:.0f}'
def fixed(v):return f'{v:.3f}' if abs(v)<10000 else f'{v:.0f}'
def replace_panel(text,start,end,panel):
    if start in text:
        a,b=text.split(start,1);return a+panel+b.split(end,1)[1].lstrip('\n')
    return text.replace(r'\bottomrule',panel+r'\bottomrule',1)


def apply():
    backup=OUT/'before_skew_costs_20261127'
    if not backup.exists():
        backup.mkdir()
        for name in ['main.tex','prep_tables.tex','accuracy_tables.tex','cc_partition_accuracy_tables.tex',
                     'cc_partition_cost_tables.tex','filtered_frequency_tables.tex','README.md','main.aux']:
            shutil.copy2(OUT/name,backup/name)
        shutil.copy2(OUT.parent/'profile_partitions_clean.pdf',backup/'paper.pdf')
        shutil.copy2(RESULTS/'statistics.json',backup/'statistics.before_postgres.json')
    pg_validation=read(RESULTS/'postgres_supplement_20261127/validation.json')
    assert pg_validation['status']=='passed'
    # Rebuild the report using its validated supplemental loader; all prior numerical rows must survive.
    subprocess.run([str(ROOT/'multidataset_study/bc-env/bin/python'),str(ROOT/'skew2_study/reporting.py')],cwd=ROOT,check=True)
    stats=read(RESULTS/'statistics.json')
    before_stats=read(backup/'statistics.before_postgres.json')
    assert [r for r in stats['rows'] if r['method']!='postgres']==before_stats['rows']
    models={m['method']:Path(m['path']) for m in stats['models'] if m['case']==4}
    sources={};values={}
    methods={'CC':'spectral_cc','Serial V-optimal (F,F)':'serial_voptimal_cc','FactorJoin':'factorjoin',
        'TKHist':'tkhist','BayesCard':'bayescard','DuckDB':'duckdb','PostgreSQL':'postgres',
        'PRICE':'price','Wander Join':'wanderjoin','LpBound':'lpbound','DeepDB (rel.)':'deepdb'}
    for label,method in methods.items():
        path=models[method];d=read(path);sources[str(path.relative_to(ROOT))]=sha(path)
        m=d['metrics'];values[label]=dict(preprocessing_seconds=m.get('preprocessing_seconds'),
            state_bytes=m.get('serialized_state_bytes'))
    opt=read(models['factorjoin_optimized'])['metrics']
    values['FactorJoin optimized (greedy100)']=dict(preprocessing_seconds=opt['preprocessing_seconds'],state_bytes=opt['serialized_state_bytes'])
    sources[str(models['factorjoin_optimized'].relative_to(ROOT))]=sha(models['factorjoin_optimized'])
    prep=(backup/'prep_tables.tex').read_text()
    lines=[]
    for line in prep.splitlines():
        if line.startswith('Method &'):
            line=line.removesuffix(r' \\')+r' & \multicolumn{2}{c}{SKEW} \\'
        elif line.startswith(' & Prep.'):
            line=line.replace(r' \\\midrule',r' & Prep. & MiB \\\midrule')
        elif ' & ' in line and line.endswith(r' \\'):
            label=line.split(' & ')[0]
            if label in values:
                v=values[label];size=v['state_bytes']
                pair=[fmt(v['preprocessing_seconds']),fmt(size/2**20) if size is not None else '--']
            else:pair=['n/e','n/e']
            line=line.removesuffix(r' \\')+' & '+' & '.join(pair)+r' \\'
        lines.append(line)
        if line.startswith('FactorJoin &'):
            v=values['FactorJoin optimized (greedy100)']
            lines.append('FactorJoin optimized (greedy100) & '+' & '.join(['n/e']*6+[fmt(v['preprocessing_seconds']),fmt(v['state_bytes']/2**20)])+r' \\')
    prep='\n'.join(lines)+'\n'
    prep=prep.replace('{lrrrrrr}', '{lrrrrrrrr}').replace('Real-data configurations; TPC configurations','Real-data configurations and SKEW; TPC configurations')
    note=(r'\par\smallskip\begin{minipage}{0.98\textwidth}\footnotesize '
        r'SKEW reuses the baseline campaign\textquotesingle s first saved native CC/Serial construction and the recorded external-adapter build boundaries. '
        r'PostgreSQL reports ANALYZE only; its catalog size and DuckDB\textquotesingle s isolated build/state are unavailable. '
        r'PRICE size includes its pretrained checkpoint, whose pretraining cost is unknown and excluded. '
        r'Wander Join size includes retained heap tables and indexes. Native CC state is the packed synopsis plus count sidecar. '
        r'Table~\ref{tab:cc-partition-cost} instead uses medians of three constructions from a separate cohort.\end{minipage}')
    prep=prep.replace(r'\end{table*}',note+r'\end{table*}')
    (OUT/'prep_tables.tex').write_text(prep)
    # Table 3: replace only its SKEW PostgreSQL row, preserving all other numeric cells.
    row=next(r for r in stats['rows'] if r['method']=='postgres' and r['family']=='all')
    pg_line='PostgreSQL & '+' & '.join(fmt(row[k]) for k in ['latency_sql_ms_mean','latency_sql_ms_median','qerror_median','qerror_p95','qerror_p99'])+r' \\'
    accuracy=(backup/'accuracy_tables.tex').read_text()
    head,tail=accuracy.split('% SKEW_ACCURACY_START',1)
    tail=tail.replace(r'PostgreSQL & -- & -- & -- & -- & -- \\',pg_line)
    tail=tail.replace('; PostgreSQL was not measured.', '. PostgreSQL uses a fresh 27 November 2026 statistics snapshot.')
    (OUT/'accuracy_tables.tex').write_text(head+'% SKEW_ACCURACY_START'+tail)
    # Table 5: three-build construction costs for exactly the Table 4 strategies.
    part_validation=read(PARTITIONS/'validation.json');assert part_validation['status']=='passed'
    parts=read(PARTITIONS/'statistics.json')['rows'];assert len(parts)==11
    for check in part_validation['checks']:assert sha(PARTITIONS/check['strategy']/'result.json')==check['result_sha256']
    panel='\n'.join(['% SKEW_COST_ROWS_START',r'\midrule',
        r'\multicolumn{5}{l}{\textbf{SKEW (64 queries); cap '+fixed(parts[0]['synopsis_cap_bytes']/2**20)+r' MiB}}\\*',r'\midrule',
        *[' & '.join([r['name'],*[fixed(r[k]) for k in ['partition_build_s','conditional_build_s','synopsis_build_s']],
                     fixed(r['synopsis_bytes']/2**20)])+r' \\' for r in parts],'% SKEW_COST_ROWS_END'])+'\n'
    costs=replace_panel((OUT/'cc_partition_cost_tables.tex').read_text(),'% SKEW_COST_ROWS_START','% SKEW_COST_ROWS_END',panel)
    costs=costs.replace('Real-data configurations; TPC results','Real-data configurations and SKEW; TPC results')
    (OUT/'cc_partition_cost_tables.tex').write_text(costs)
    # Table 6: means of ten paired per-run statistics, not pooled queries.
    frequency=read(FREQUENCY/'comparison.json');fv=read(FREQUENCY/'validation.json')
    assert frequency['status']=='complete' and fv['status']=='passed' and sha(FREQUENCY/'comparison.json')==fv['comparison_sha256']
    names=[('conditional','CC+sampling'),('block','Sampling only'),('block_matched','Sampling only (larger budget)')]
    keys=['build_seconds','state_mib','mean_ce_ms','q_mean','q_median','q_p95','q_p99']
    freq_panel='\n'.join(['% SKEW_FREQUENCY_ROWS_START',r'\midrule',r'\multicolumn{8}{l}{\textbf{SKEW (64 queries per run)}}\\*',r'\midrule',
        *[' & '.join([label,*[fixed(frequency['means'][method][k]) for k in keys]])+r' \\' for method,label in names],
        '% SKEW_FREQUENCY_ROWS_END'])+'\n'
    frequency_tex=replace_panel((OUT/'filtered_frequency_tables.tex').read_text(),'% SKEW_FREQUENCY_ROWS_START','% SKEW_FREQUENCY_ROWS_END',freq_panel)
    (OUT/'filtered_frequency_tables.tex').write_text(frequency_tex)
    main=(OUT/'main.tex').read_text()
    main=main.replace('separates construction time from serialized inference state on real data;',
                      'separates construction time from serialized inference state on real data and SKEW;')
    main=main.replace('Standalone PostgreSQL completes 548/548 full-query CE cases',
                      'In the historical real/TPC cohorts, standalone PostgreSQL completes 548/548 full-query CE cases')
    main=main.replace(r'No SKEW preprocessing or E2E measurements are added to Tables~\ref{tab:prep} and~\ref{tab:e2e}; standalone PostgreSQL has no SKEW measurement.',
        r'Table~\ref{tab:prep} adds saved SKEW preprocessing and state measurements; SKEW has no E2E measurements in Table~\ref{tab:e2e}. '
        r'Standalone PostgreSQL 16.15 adds a fresh 27 November 2026 cohort: statistics target 100, no indexes, key constraints or extended statistics, '
        r'parallelism and JIT disabled, and equivalent integer literals. All 64 actual explained SQL statements match exact grouped-join answers in PostgreSQL; '
        r'its explicit ANALYZE statistics remain fixed across measurement.')
    main=main.replace('Table~\\ref{tab:cc-partition-cost} retains construction and state measurements for the three real-data workloads (33 runs).',
        'Table~\\ref{tab:cc-partition-cost} reports construction and state measurements for the same four workloads (44 runs).')
    main=main.replace('for each of nine configurations: 90 measured synopses and 9,660 full-query estimates.',
        'for each of twelve configurations: 120 measured synopses and 11,580 full-query estimates.')
    marker='% SKEW_FREQUENCY_DISCUSSION_START'
    if marker not in main:
        discussion=(marker+'\n'+
            r'SKEW retains the fixed generated data (seed 17, $\rho=0.95$, $\beta=0.5$); only synopsis sampling varies over the same ten seeds '
            r'used for the other datasets. These are 30 constructed synopses (ten seeds times three configurations), not 30 datasets or query-trained models. '
            r'The larger sampler uses 8,568--8,569 rows/table and fills at least 99.98\% of each seed\textquotesingle s CC bytes. '
            r'Averaged mean/P99 q-error is 1.336/5.988 for CC, 1.568/8.894 for the original sampler and 1.740/12.973 for the larger sampler. '
            r'Sampling has slightly lower averaged P95 (3.863 and 3.889 versus 4.073); larger samples do not improve every realized error statistic. '
            r'Mean CE averaged across runs is 0.010 ms for CC versus 0.070 and 0.073 ms for the two samplers.'+'\n'+
            '% SKEW_FREQUENCY_DISCUSSION_END\n\n')
        main=main.replace(r'\subsection{Limits and Reproducibility}',discussion+r'\subsection{Limits and Reproducibility}')
    (OUT/'main.tex').write_text(main)
    # Existing numerical cells must be preserved in each expanded table.
    for name,start,end in [('cc_partition_cost_tables.tex','% SKEW_COST_ROWS_START','% SKEW_COST_ROWS_END'),
                           ('filtered_frequency_tables.tex','% SKEW_FREQUENCY_ROWS_START','% SKEW_FREQUENCY_ROWS_END')]:
        new=(OUT/name).read_text();original=(backup/name).read_text();stripped=new.split(start)[0]+new.split(end)[1].lstrip('\n')
        assert [l for l in stripped.splitlines() if ' & ' in l]==[l for l in original.splitlines() if ' & ' in l]
    assert sha(OUT/'cc_partition_accuracy_tables.tex')==sha(backup/'cc_partition_accuracy_tables.tex')
    audit=dict(status='source_values_verified',tables=[2,3,5,6],preprocessing=values,postgres_table3=row,
        partition_cost_rows=parts,frequency_means=frequency['means'],source_hashes=sources,
        postgres_validation_sha256=sha(RESULTS/'postgres_supplement_20261127/validation.json'),
        partition_validation_sha256=sha(PARTITIONS/'validation.json'),frequency_validation_sha256=sha(FREQUENCY/'validation.json'),
        original_numerical_rows_preserved=True,table4_unchanged=True)
    (OUT/'skew_costs_integration_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print('Integrated SKEW Tables 2/5/6 and PostgreSQL Table 3; all pre-existing numerical values retained')


if __name__=='__main__':apply()
