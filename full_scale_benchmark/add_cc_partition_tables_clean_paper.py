"""Integrate the audited 12-partitioner CC campaign into the clean manuscript.

Two logical tables, each continued across dataset panels. No new measurements.
"""
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
import csv,hashlib,json,math,re,shutil,statistics

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
DATA=ROOT/'full_scale_benchmark/results/historical_partitions_conditional_20261124'
DATASETS=('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds')
TITLES=('STATS-CEB',r'IMDb 1\%','Full IMDb','Financial','TPC-H .01','TPC-H .1','TPC-DS 1')
STRATEGIES=('degree_preserved','spectral','frequency','serial_voptimal','end_biased','compressed',
    'maxdiff','factorjoin_greedy','characteristic_sets','sumrdf_typed','mhist_profile','stholes_profile')
NAMES=('Ours: degree-preserving spectral','Ours: plain spectral','Ours: frequency + heavy keys',
    'Serial V-optimal (F,F)','End-biased (F,F)','Compressed (F,F)','MaxDiff (F,F)',
    'FactorJoin GBSA transfer','Characteristic role sets (adaptation)','SumRDF typed degrees (adaptation)',
    'MHIST-2 profile space (adaptation)','STHoles profile windows (adaptation)')
MAIN_START='% CC_PARTITION_COMPARISON_START'
MAIN_END='% CC_PARTITION_COMPARISON_END'
APP_START='% CC_PARTITION_APPENDIX_START'
APP_END='% CC_PARTITION_APPENDIX_END'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def quantile(values,p):
    a=sorted(values);position=p*(len(a)-1);i=int(position)
    return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(position-i)
def fmt(x):return format(Decimal(str(x)).quantize(Decimal('.001'),rounding=ROUND_HALF_UP),'f')
def tex(x):return x.replace('&',r'\&').replace('%',r'\%').replace('_',r'\_')
def remove_block(text,start,end):
    return re.sub(re.escape(start)+r'.*?'+re.escape(end)+r'\n?', '',text,flags=re.S)

def generate():
    backup=OUT/'before_cc_partition_tables_20261125';backup.mkdir(exist_ok=True)
    for name in ('main.tex','references.bib'):
        if not (backup/name).exists():shutil.copy2(OUT/name,backup/name)
    pdf_backup=ROOT/'output/pdf/profile_partitions_clean.before_cc_partition_tables_20261125.pdf'
    if not pdf_backup.exists():shutil.copy2(ROOT/'output/pdf/profile_partitions_clean.pdf',pdf_backup)
    previous_validation=json.loads((DATA/'validation.json').read_text())
    assert previous_validation['status']=='passed' and previous_validation['runs']==84
    expected_hashes={(r['dataset'],r['strategy']):r['result_sha256'] for r in previous_validation['checks']}
    csv_rows={(r['dataset'],r['strategy']):r for r in csv.DictReader((DATA/'comparison.csv').open())}
    records={};rows=[];cells=[];sources={}
    for ds in DATASETS:
        for strategy,name in zip(STRATEGIES,NAMES):
            path=DATA/ds/strategy/'result.json';digest=sha(path);assert digest==expected_hashes[ds,strategy]
            d=json.loads(path.read_text());assert d['status']=='complete' and d['name']==name
            records[ds,strategy]=d;sources[str(path.relative_to(ROOT))]=digest
            good=d['rows'];assert len(good)==d['summary']['total']==d['summary']['succeeded']
            assert all(r.get('error') is None and r['reference_verified'] for r in good)
            for r in good:
                a,b=max(float(r['estimate']),1),max(float(r['truth']),1)
                assert r['qerror']==max(a/b,b/a)
                assert len(r['ce_seconds'])==7
            q=[r['qerror'] for r in good];ce=[statistics.median(r['ce_seconds'])*1000 for r in good]
            builds=d['native_builds'];assert len(builds)==3
            row=dict(dataset=ds,strategy=strategy,name=name,queries=len(q),
                mean_ce_ms=statistics.mean(ce),mean_qerror=statistics.mean(q),
                median_qerror=statistics.median(q),p95_qerror=quantile(q,.95),p99_qerror=quantile(q,.99),
                partition_build_s=statistics.median(sum(b.get(k,0.) for k in ('domain_statistics','profiles','partition_fit')) for b in builds),
                conditional_build_s=statistics.median(b['conditional_counts'] for b in builds),
                synopsis_build_s=statistics.median(b['total'] for b in builds),
                synopsis_bytes=d['synopsis_bytes'],synopsis_mib=d['synopsis_bytes']/2**20,
                synopsis_cap_bytes=d['configuration']['synopsis_budget_bytes'])
            prior=csv_rows[ds,strategy]
            for key in ('mean_ce_ms','mean_qerror','median_qerror','p95_qerror','partition_build_s','conditional_build_s'):
                assert math.isclose(row[key],float(prior[key]),rel_tol=1e-12,abs_tol=1e-12),(ds,strategy,key)
            assert math.isclose(row['synopsis_build_s'],float(prior['build_s']),rel_tol=1e-12)
            assert row['synopsis_bytes']==int(prior['synopsis_bytes'])<=row['synopsis_cap_bytes']
            packed=path.parent/'synopsis.bin'
            assert packed.stat().st_size+Path(str(packed)+'.counts').stat().st_size==row['synopsis_bytes']
            assert d['configuration']==dict(block_cap=64,rows_per_table=8192,seed=17,sampling='conditional_budget',
                synopsis_budget_bytes=row['synopsis_cap_bytes'],ce_repeats=7,build_repeats=2)
            rows.append(row)
    bykey={(r['dataset'],r['strategy']):r for r in rows}
    def statistic(row,field,table):
        value=row[field];display=fmt(value)
        cells.append(dict(table=table,dataset=row['dataset'],strategy=row['strategy'],metric=field,
            value=value,formatted=display))
        return display
    performance=[];cost=[]
    # Continued tables use four datasets, then three, at the manuscript's
    # standard footnote table size. Width is capped without font enlargement.
    for page,datasets in enumerate((DATASETS[:4],DATASETS[4:])):
        for lines,kind,columns in ((performance,'accuracy',6),(cost,'cost',5)):
            if page:lines.append(r'\clearpage')
            lines.append(r'\begin{table*}[p]\centering\footnotesize\setlength{\tabcolsep}{4pt}')
            if page:lines.append(r'\ContinuedFloat')
            if kind=='accuracy':
                caption=('Twelve partition strategies inside the same budgeted conditional-count (CC) estimator: '
                    'mean CE latency (ms) and mean/median/P95/P99 q-error. Every strategy completes every query in each dataset. '
                    'CE averages per-query median times from seven timed calls after two warmups. '
                    'This is a separate timing cohort from the earlier main-baseline and WA-ablation tables.')
                label='tab:cc-partition-accuracy';spec='lrrrrr'
                headers=[r' & & \multicolumn{4}{c}{q-error}\\',r'Partition strategy & Mean CE (ms) & Mean & Median & P95 & P99\\\midrule']
            else:
                caption=('Construction cost and deployed synopsis size for the twelve CC partition strategies. '
                    'Times (s) are medians of three native constructions; source loading, process startup, I/O and serialization are excluded. '
                    'State is the packed synopsis plus conditional-count sidecar (MiB), not process RSS or peak construction memory.')
                label='tab:cc-partition-cost';spec='lrrrr'
                headers=[r'Partition strategy & Partition build (s) & CC build (s) & Full synopsis build (s) & State (MiB)\\\midrule']
            lines.append(r'\caption{'+caption+(' (continued)' if page else '')+'}')
            if not page:lines.append(r'\label{'+label+'}')
            lines += [r'\fitwidth{\textwidth}{\begin{tabular}{'+spec+r'}\toprule',*headers]
            for i,ds in enumerate(datasets):
                if i:lines.append(r'\midrule')
                r=bykey[ds,STRATEGIES[0]];title=TITLES[DATASETS.index(ds)]+f" ({r['queries']} queries)"
                if kind=='cost':title+=f"; cap {fmt(r['synopsis_cap_bytes']/2**20)} MiB"
                lines += [r'\multicolumn{'+str(columns)+r'}{l}{\textbf{'+title+r'}}\\*',r'\midrule']
                fields=('mean_ce_ms','mean_qerror','median_qerror','p95_qerror','p99_qerror') if kind=='accuracy' else ('partition_build_s','conditional_build_s','synopsis_build_s','synopsis_mib')
                for strategy in STRATEGIES:
                    row=bykey[ds,strategy]
                    lines.append(' & '.join([tex(row['name']),*[statistic(row,f,kind) for f in fields]])+r' \\')
            lines.append(r'\bottomrule\end{tabular}}\end{table*}')
    (OUT/'cc_partition_accuracy_tables.tex').write_text('\n'.join(performance)+'\n')
    (OUT/'cc_partition_cost_tables.tex').write_text('\n'.join(cost)+'\n')
    with (OUT/'cc_partition_comparison.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,rows[0].keys());writer.writeheader();writer.writerows(rows)

    main=(OUT/'main.tex').read_text().replace(r'\balance\enlargethispage{3pt}',r'\balance').replace(r'\balance\setlength{\bibsep}{1pt}',r'\balance')
    main=remove_block(remove_block(main,MAIN_START,MAIN_END),APP_START,APP_END)
    section=(MAIN_START+'\n'+r'\subsection{Partition Strategies with Conditional Counts}'+'\n'
        r'Tables~\ref{tab:cc-partition-accuracy} and~\ref{tab:cc-partition-cost} in Appendix~\ref{app:cc-partitions} '
        'compare twelve partitioners inside CC on all seven workloads (84 runs, 7,416 estimates). '
        'All use at most 64 blocks/domain, 8,192 block-stratified fallback rows/table, seed 17, and the same per-dataset byte cap. '
        'Partitions can change sampled rows and retained summaries, so these are complete fixed-policy pipeline comparisons. '
        'No test predicates or answer labels enter construction.\n\n'
        'The tables separately report mean CE latency and mean, median, P95 and P99 q-error, versus construction times and deployed state. '
        'The 24 November 2026 cohort uses three builds and seven timed CE calls/query. Source-SQL counts and independent estimates '
        'were verified. Timings retain this separate cohort; results are descriptive single-seed measurements.\n'+MAIN_END+'\n')
    anchor=r'\subsection{End-to-End Evaluation}';assert anchor in main
    main=main.replace(anchor,section+'\n'+anchor,1)
    appendix=(APP_START+'\n'+r'\clearpage'+'\n'+r'\section{Detailed CC Partition Comparison}\label{app:cc-partitions}'+'\n'
        r'Frequency-serial V-optimal, end-biased, compressed and MaxDiff constructions~\cite{histograms1996} '
        'use pooled domain occurrence counts. The FactorJoin GBSA transfer~\\cite{factorjoin} uses per-role degree distributions. '
        r'Characteristic role sets~\cite{characteristicsets2011} group keys by the table/column roles in which they occur; '
        r'the SumRDF typed-degree adaptation~\cite{sumrdf} groups by discretized per-role degree signatures. '
        r'MHIST-2~\cite{mhist1997} and STHoles-style~\cite{stholes2001} adaptations partition per-key degree/attribute-profile space. '
        'MHIST uses recursive axis splits; STHoles-style uses nested profile windows generated without benchmark-query feedback. '
        'These labelled adaptations replace only the key-domain partitioner and do not reproduce the original complete systems. '
        'Each domain has at most 64 nonempty blocks; structural signatures can use fewer.\n\n'
        'Mean CE latency averages the per-query medians of seven timed calls after two warmups. It includes IR serialization, '
        'native parsing, preparation and evaluation, and excludes loading the synopsis. Q-error uses the paper\'s floor-at-one '
        'convention; P95/P99 use linear interpolation. All queries and outliers are retained.\n\n'
        'Partition build includes domain statistics, profiles where used, and fitting. Full synopsis construction additionally '
        'includes sampling, materialization and conditional-count construction. Reported state includes fallback samples, '
        'partial key maps and the CC sidecar; runtime caches and process RSS are not included. The byte cap is shared within '
        'a dataset, while actual realized sizes may differ. Values are rounded to three decimals; a displayed 0.000 time '
        'denotes a positive measurement below display precision. Source hashes and unrounded measurements are retained with the artifact.\n'
        r'\input{cc_partition_accuracy_tables.tex}'+'\n'+r'\clearpage'+'\n'
        r'\input{cc_partition_cost_tables.tex}'+'\n'+APP_END+'\n')
    anchor=r'\clearpage'+'\n'+r'\balance';assert anchor in main
    main=main.replace(anchor,appendix+'\n'+anchor,1)
    main=main.replace(r'\balance',r'\balance\setlength{\bibsep}{1pt}',1)
    (OUT/'main.tex').write_text(main)
    bib=(OUT/'references.bib').read_text()
    entries={
      'histograms1996':r'''@inproceedings{histograms1996,
 author={Viswanath Poosala and Yannis E. Ioannidis and Peter J. Haas and Eugene J. Shekita},
 title={Improved Histograms for Selectivity Estimation of Range Predicates},
 booktitle={Proceedings of ACM SIGMOD}, year={1996},
 url={https://www.cs.cmu.edu/~natassa/courses/15-721/papers/p294-poosala.pdf}}
''',
      'mhist1997':r'''@inproceedings{mhist1997,
 author={Viswanath Poosala and Yannis E. Ioannidis},
 title={Selectivity Estimation Without the Attribute Value Independence Assumption},
 booktitle={Proceedings of VLDB}, year={1997},
 url={https://www.vldb.org/conf/1997/P486.PDF}}
''',
      'stholes2001':r'''@inproceedings{stholes2001,
 author={Nicolas Bruno and Surajit Chaudhuri and Luis Gravano},
 title={{STHoles}: A Multidimensional Workload-Aware Histogram},
 booktitle={Proceedings of ACM SIGMOD}, year={2001},
 url={https://www.cs.columbia.edu/~gravano/Papers/2001/sigmod01b.pdf}}
''',
      'characteristicsets2011':r'''@misc{characteristicsets2011,
 author={Thomas Neumann and Guido Moerkotte},
 title={Characteristic Sets: Accurate Cardinality Estimation for {RDF} Queries with Multiple Joins},
 year={2011}, url={https://www.csd.uoc.gr/~hy561/papers/storageaccess/optimization/Characteristic%20Sets.pdf}}
'''}
    for key,entry in entries.items():
        if '{'+key+',' not in bib:bib+='\n'+entry
    (OUT/'references.bib').write_text(bib)
    audit=dict(status='source_values_verified',datasets=7,strategies=list(STRATEGIES),runs=84,query_estimates=7416,
        source_validation_sha256=sha(DATA/'validation.json'),source_csv_sha256=sha(DATA/'comparison.csv'),
        sources=sources,cells=cells,rows=rows,accuracy_rows=84,cost_rows=84,
        original_pdf_sha256=sha(pdf_backup),size_semantics='packed serialized synopsis plus CC sidecar; not RSS',
        construction_statistic='median of three native builds',ce_statistic='mean of per-query medians of seven calls after two warmups',
        no_experiments_run=True)
    (OUT/'cc_partition_tables_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print('Added two continued CC partition tables:',len(rows),'rows each;',len(cells),'numeric cells.')
    if (OUT/'partition_display_policy.json').exists():
        from apply_partition_table_display import apply
        apply()

if __name__=='__main__':generate()
