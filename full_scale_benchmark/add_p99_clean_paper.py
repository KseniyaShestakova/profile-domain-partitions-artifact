"""Add P99 to the clean paper, retaining every existing displayed statistic.

Uses frozen manuscript sources and their original measurement cohorts. Runs no
experiments. Run before `tectonic main.tex` in the clean-source directory.
"""
from pathlib import Path
import hashlib
import json
import math
import re
import shutil
import statistics

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
BEFORE=OUT/'p99_before_20261124'
SELECTION=ROOT/'output/pdf/vldb_paper/conditional_paper_sources.json'
COMPARISON=ROOT/'output/pdf/vldb_paper/cc_baseline_comparison.json'
SERIAL=ROOT/'full_scale_benchmark/results/serial_voptimal_baseline_20261124'
DATASETS=('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds')
LABELS=dict(zip(DATASETS,('STATS-CEB',r'IMDb 1\%','Full IMDb','Financial','TPC-H .01','TPC-H .1','TPC-DS 1')))
METHODS={'Block':'block','WA':'workload_block','CC':'conditional','FactorJoin':'factorjoin',
    'BayesCard':'bayescard','DuckDB':'duckdb','DeepDB (RDC)':'deepdb',
    'DeepDB (Python)':'deepdb_interpreted','DeepDB (rel.)':'deepdb_relationship',
    'PRICE':'price','Wander Join':'wanderjoin','LpBound':'lpbound','TKHist':'tkhist'}

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def quantile(values,p):
    if not values:return None
    a=sorted(values);position=(len(a)-1)*p;i=int(position)
    return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(position-i)
def fmt(v):
    if v is None:return '--'
    if abs(v)>=10000:return f'{v:.0f}'
    return f'{v:.3f}' if abs(v)<10 else f'{v:.2f}'
def agrees(display,value):
    if value is None:return display=='--'
    text=re.sub(r'[^0-9.eE+-]','',display)
    if not text:return False
    # Existing clean tables round large values to whole numbers; preserve them.
    decimals=len(text.split('.')[1]) if '.' in text else 0
    return abs(float(text)-value)<=.501*10**(-decimals)+abs(value)*1e-12
def numeric_rows(text,count):
    dataset=None
    for line in text.splitlines():
        if line.startswith(r'\label{tab:accuracy-') or line.startswith(r'\label{tab:e2e-'):
            dataset=line.split('-',1)[1].split('}')[0]
        cells=line.removesuffix(r' \\').split(' & ')
        if len(cells)==count+1 and cells[0] in (*METHODS,'Serial V-optimal (F,F)'):
            assert dataset
            yield dataset,cells[0],cells[1:],line

def main():
    BEFORE.mkdir(exist_ok=True)
    for name in ('main.tex','accuracy_tables.tex','e2e_tables.tex','prep_tables.tex'):
        if not (BEFORE/name).exists():shutil.copy2(OUT/name,BEFORE/name)
    original_pdf=ROOT/'output/pdf/profile_partitions_clean.pdf'
    pdf_backup=ROOT/'output/pdf/profile_partitions_clean.before_p99_20261124.pdf'
    if not pdf_backup.exists():shutil.copy2(original_pdf,pdf_backup)
    selection=json.loads(SELECTION.read_text());report=json.loads(COMPARISON.read_text())
    serial_ratios={d['dataset']:d for d in json.loads((OUT/'serial_voptimal_e2e_ratios.json').read_text())}
    tk_root=ROOT/'full_scale_benchmark/results/tkhist_authorpaths_20261123'
    tk_comparison={r['dataset']:r for r in json.loads((tk_root/'comparison.json').read_text())['rows']}
    assert json.loads((tk_root/'validation.json').read_text())['status']=='passed'
    records={};sources={};audit=[];tk_ratios={};tk_coverage={}
    def record(ds,label):
        identity=ds,label
        if identity in records:return records[identity]
        if label=='Serial V-optimal (F,F)':path=SERIAL/ds/'ours/result.json'
        elif label=='TKHist':
            path=ROOT/'full_scale_benchmark/results/tkhist_authorpaths_20261123'/ds/'tkhist/result.json'
            assert sha(path)==tk_comparison[ds]['sha256']
        else:
            meta=selection[ds]['sources'][METHODS[label]];path=Path(meta['source'])
            if not path.is_absolute():path=ROOT/path
            assert sha(path)==meta['sha256'],path
        records[identity]=json.loads(path.read_text());sources[str(path.relative_to(ROOT))]=sha(path)
        return records[identity]
    def qvalues(ds,label):
        rec=record(ds,label)
        return [max(max(float(r['estimate']),1)/max(float(r['truth']),1),
                    max(float(r['truth']),1)/max(float(r['estimate']),1))
                for r in rec['rows'] if r.get('estimate') is not None]
    def note(table,ds,label,metric,values):
        value=quantile(values,.99)
        audit.append(dict(table=table,dataset=ds,method=label,metric=metric,
            successful_values=len(values),p99=value,formatted=fmt(value)))
        return fmt(value)

    def phase_values(rec):
        phases=[[],[],[]];per_query={};repeats=rec.get('configuration',{}).get('execution_repeats',1)
        for r in rec['rows']:
            runs=r.get('end_to_end',[])
            if len(runs)==repeats and all(e.get('status')=='ok' for e in runs):
                for j,key in enumerate(('planning_and_estimation_seconds','execution_seconds','total_seconds')):
                    values=[e[key]*1000 for e in runs if e.get(key) is not None]
                    if len(values)==repeats:phases[j].append(statistics.median(values))
                per_query[r['index']]=statistics.median(e['total_seconds'] for e in runs)
        return phases,per_query
    for ds in DATASETS:
        tk=record(ds,'TKHist');cc=record(ds,'CC')
        assert tk['status']=='complete'
        assert [(r['index'],r['sql'],r['truth']) for r in tk['rows']]==[(r['index'],r['sql'],r['truth']) for r in cc['rows']]
        _,a=phase_values(tk);_,b=phase_values(cc)
        common=sorted(set(a)&set(b));tk_ratios[ds]=[a[i]/b[i] for i in common]
        tk_coverage[ds]=dict(ce=sum(r.get('estimate') is not None for r in tk['rows']),e2e=len(a),pairs=len(common),total=tk['total_query_count'])
    prep=(BEFORE/'prep_tables.tex').read_text()
    prep_match=re.search(r'^FactorJoin & .+?\\\\$',prep,re.M);assert prep_match
    prep_values=[]
    for ds in DATASETS:
        mt=record(ds,'TKHist')['metrics'];prep_values += [fmt(mt['preprocessing_seconds']),fmt(mt['serialized_state_bytes']/2**20)]
    prep=prep.replace(prep_match.group(),prep_match.group()+'\n'+' & '.join(['TKHist',*prep_values])+r' \\')
    prep=prep.replace('Original baseline configurations are retained.', 'Original baseline configurations are retained. TKHist uses the saved author-operator schema transfer; TPC-DS state supports 104/120 queries.')
    (OUT/'prep_tables.tex').write_text(prep)

    # Table 3: preserve its original rows and all existing numbers.
    text=(BEFORE/'accuracy_tables.tex').read_text()
    for ds,label,cells,line in list(numeric_rows(text,4)):
        if label!='FactorJoin':continue
        tk=record(ds,'TKHist');q=qvalues(ds,'TKHist');times=[r['estimation_seconds']*1000 for r in tk['rows'] if r.get('estimate') is not None and r.get('estimation_seconds') is not None]
        values=[fmt(statistics.mean(times)),fmt(statistics.median(times)),fmt(quantile(q,.5)),fmt(quantile(q,.95))]
        text=text.replace(line,line+'\n'+' & '.join(['TKHist',*values])+r' \\')
    text=text.replace('Serial V-optimal (F,F) uses conditional counts and completes all 618 queries.', 'Serial V-optimal (F,F) uses conditional counts and completes all 618 queries. TKHist completes all queries except on TPC-DS (104/120); its quantiles there use that successful subset.')
    for ds,label,cells,line in numeric_rows(text,4):
        values=qvalues(ds,label)
        assert agrees(cells[2],quantile(values,.5)) and agrees(cells[3],quantile(values,.95)),(ds,label,cells)
        new=' & '.join([label,*cells,note('accuracy',ds,label,'qerror',values)])+r' \\'
        text=text.replace(line,new)
    text=text.replace(r'\centering\small\setlength{\tabcolsep}{2.5pt}',r'\centering\small\setlength{\tabcolsep}{2pt}')
    text=text.replace(r'\begin{tabular}[t]{lrrrr}',r'\resizebox{\linewidth}{!}{\begin{tabular}[t]{lrrrrr}')
    text=text.replace(r'\multicolumn{2}{c}{q-error}',r'\multicolumn{3}{c}{q-error}')
    text=text.replace(r'Method & Mean & Median & P50 & P95',r'Method & Mean & Median & P50 & P95 & P99')
    text=text.replace(r'\multicolumn{5}',r'\multicolumn{6}')
    text=text.replace(r'\bottomrule\end{tabular}\end{minipage}',r'\bottomrule\end{tabular}}\end{minipage}')
    text=text.replace('Quantiles use successful CE queries;','P50/P95/P99 q-error quantiles use successful CE queries;')
    text=text.replace(r'\begin{table*}[p]',r'\begin{table*}[p]\renewcommand{\arraystretch}{0.95}')
    (OUT/'accuracy_tables.tex').write_text(text)

    # Table 4: each of its six configurations gains one P99 column.
    main=(BEFORE/'main.tex').read_text()
    start=main.index(r'\begin{table*}[t]\centering\footnotesize',main.index(r'\subsection{Partition Ablation'))
    end=main.index(r'\end{table*}',start)+len(r'\end{table*}')
    block=main[start:end]
    for ds in DATASETS:
        match=re.search('^'+re.escape(LABELS[ds])+r' & (.+?)\\\\$',block,re.M);assert match,ds
        cells=[c.strip() for c in match.group(1).split(' & ')];assert len(cells)==12
        new=[]
        for i,strategy in enumerate(('frequency','spectral','degree_preserved','heavy','rank32','serial_voptimal')):
            if strategy=='serial_voptimal':values=qvalues(ds,'Serial V-optimal (F,F)')
            else:
                path=ROOT/'full_scale_benchmark/results/lpbound_report_regeneration_20261113_final/partition_reference'/strategy/ds/'ours/result.json'
                rec=json.loads(path.read_text());sources[str(path.relative_to(ROOT))]=sha(path)
                values=[r['qerror'] for r in rec['rows'] if r.get('estimate') is not None]
            assert agrees(cells[2*i],quantile(values,.5)) and agrees(cells[2*i+1],quantile(values,.95)),(ds,strategy)
            new += [cells[2*i],cells[2*i+1],note('ablation',ds,strategy,'qerror',values)]
        block=block[:match.start()]+LABELS[ds]+' & '+' & '.join(new)+r' \\'+block[match.end():]
    block=block.replace('median/P95 q-error','median/P95/P99 q-error')
    block=block.replace(r'\begin{tabular}{lrrrrrrrrrrrr}',r'\resizebox{\textwidth}{!}{\begin{tabular}{l'+18*'r'+'}')
    block=block.replace(r'\multicolumn{2}',r'\multicolumn{3}')
    block=block.replace('P50 & P95','P50 & P95 & P99')
    block=block.replace(r'\end{tabular}\end{table*}',r'\end{tabular}}\end{table*}')
    main=main[:start]+block+main[end:]

    # Table 5: retain every old displayed phase and ratio, add their P99s.
    # Split absolute timings and ratios so the expanded table stays readable.
    original=(BEFORE/'e2e_tables.tex').read_text();groups={ds:[] for ds in DATASETS}
    for ds,label,cells,line in list(numeric_rows(original,13)):
        if label!='FactorJoin':continue
        tk=record(ds,'TKHist');phases,per_query=phase_values(tk);ratios=tk_ratios[ds]
        values=[fmt(x) for phase in phases for x in (statistics.mean(phase),quantile(phase,.5),quantile(phase,.95))]
        values += [fmt(math.exp(statistics.mean(math.log(v) for v in ratios))),fmt(quantile(ratios,.5)),fmt(quantile(ratios,.95)),f'{len(per_query)}/{len(ratios)}']
        original=original.replace(line,line+'\n'+' & '.join(['TKHist',*values])+r' \\')
    for ds,label,cells,line in numeric_rows(original,13):
        rec=record(ds,label);phases=[[],[],[]];repeats=rec.get('configuration',{}).get('execution_repeats',1);censored=False;count=0
        for r in rec['rows']:
            runs=r.get('end_to_end',[])
            timeout=rec.get('track')=='original_shared_duckdb' and any(e.get('status')=='timeout' and e.get('censored') for e in runs)
            if timeout:phases[2].append(300000.);censored=True;count+=1
            elif len(runs)==repeats and all(e.get('status')=='ok' for e in runs):
                count+=1
                for j,key in enumerate(('planning_and_estimation_seconds','execution_seconds','total_seconds')):
                    values=[e[key]*1000 for e in runs if e.get(key) is not None]
                    if len(values)==repeats:phases[j].append(statistics.median(values))
        absolute=[]
        for j,(phase,values) in enumerate(zip(('plan_ce_ms','execution_ms','e2e_ms'),phases)):
            old=cells[3*j:3*j+3]
            if not (censored and j<2):
                assert all(agrees(v,x) for v,x in zip(old,[statistics.mean(values) if values else None,quantile(values,.5),quantile(values,.95)])),(ds,label,phase,old)
            p99=note('e2e',ds,label,phase,values) if not (censored and j<2) else '--'
            if censored and j==2:p99=r'$\geq$'+p99
            absolute+=old+[p99]
        if label=='Serial V-optimal (F,F)':ratios=serial_ratios[ds]['ratios']
        elif label=='TKHist':ratios=tk_ratios[ds]
        else:
            rr=next(x for x in report['datasets'][ds]['rows'] if x['method']==METHODS[label])
            speed=rr.get('e2e_speedup');ratios=[r['ratio'] for r in speed['pairs']] if speed else []
        for old,x in zip(cells[9:12],[math.exp(statistics.mean(math.log(v) for v in ratios)) if ratios else None,quantile(ratios,.5),quantile(ratios,.95)]):
            assert agrees(old,x),(ds,label,old,x)
        ratio_p99=note('e2e',ds,label,'paired_e2e_ratio',ratios)
        if 'geq' in cells[11]:ratio_p99=r'$\geq$'+ratio_p99
        assert cells[12].split('/')[0]==str(count),(ds,label,count,cells[12])
        groups[ds].append((label,absolute,cells[9:12]+[ratio_p99,cells[12]]))
    lines=[]
    caption=('Shared-engine timings (ms): mean/median/P95/P99 across queries, followed by paired comparator/CC E2E ratios '
        '(geometric mean/median/P95/P99). Plan+CE includes search and intermediate estimates. '
        '$n$/pairs gives timing and matched-ratio coverage. TKHist TPC-DS uses its 104 successful queries. Serial V-optimal (F,F) uses conditional counts; cross-cohort ratios are descriptive.')
    # Two datasets per page: an absolute-time panel and a compact ratio panel.
    for page in range(4):
        if page:lines.append(r'\clearpage')
        lines.append(r'\begin{table*}[p]\centering\footnotesize\setlength{\tabcolsep}{1.5pt}')
        if page:lines.append(r'\ContinuedFloat')
        lines.append(r'\caption{'+caption+(' (continued)' if page else '')+'}')
        if not page:lines.append(r'\label{tab:e2e}')
        for ds in DATASETS[page*2:page*2+2]:
            n=record(ds,'CC')['total_query_count']
            lines += [r'\textbf{'+LABELS[ds]+f' ({n} queries)'+r'}\par\smallskip',rf'\label{{tab:e2e-{ds}}}',
                r'\resizebox{\textwidth}{!}{\begin{tabular}{lrrrrrrrrrrrr}\toprule',
                r' & \multicolumn{4}{c}{Plan+CE (ms)} & \multicolumn{4}{c}{Execution (ms)} & \multicolumn{4}{c}{E2E (ms)}\\',
                r'Method & Mean & P50 & P95 & P99 & Mean & P50 & P95 & P99 & Mean & P50 & P95 & P99\\\midrule']
            lines += [' & '.join([label,*absolute])+r' \\' for label,absolute,ratio in groups[ds]]
            lines += [r'\bottomrule\end{tabular}}\par\smallskip',r'\begin{tabular}{lrrrrr}\toprule',
                r'Method & \multicolumn{4}{c}{E2E / CC} & $n$/pairs\\',
                r' & GMean & P50 & P95 & P99 & \\\midrule']
            lines += [' & '.join([label,*ratio])+r' \\' for label,absolute,ratio in groups[ds]]
            lines += [r'\bottomrule\end{tabular}\par\medskip']
        lines.append(r'\end{table*}')
    (OUT/'e2e_tables.tex').write_text('\n'.join(lines)+'\n')

    # Prose that explicitly presents median/P95 pairs also becomes a triple.
    block99=fmt(quantile(qvalues('imdb_full','Block'),.99));wa99=fmt(quantile(qvalues('imdb_full','WA'),.99));cc99=fmt(quantile(qvalues('imdb_full','CC'),.99))
    main=main.replace('Block gives median/P95 q-errors 1.128/705.600, while WA and CC both give 1.072/1.826.',
        f'Block gives median/P95/P99 q-errors 1.128/705.600/{block99}, while WA and CC both give 1.072/1.826/{cc99}.')
    assert wa99==cc99
    stats99=fmt(quantile(qvalues('stats','CC'),.99));wa_stats99=fmt(quantile(qvalues('stats','WA'),.99))
    assert fmt(quantile(qvalues('stats','Block'),.99))==stats99
    main=main.replace('same displayed 1.153/3.244 accuracy, whereas WA gives 1.144/5.077.',
        f'same displayed median/P95/P99 q-errors 1.153/3.244/{stats99}, whereas WA gives 1.144/5.077/{wa_stats99}.')
    main=main.replace('geometric mean, median, and P95 are computed','geometric mean, median, P95, and P99 are computed')
    main=main.replace('Quantiles cover successful CE queries;','P50, P95, and P99 use linear interpolation over the saved per-query values. Quantiles cover successful CE queries;')
    main=main.replace('This layout puts absolute times and ratios on the same method row;','Each dataset has an absolute-time panel and a paired-ratio panel;')
    tk_description=(r'\paragraph{TKHist.} TKHist~\cite{tkhist} uses the author implementation at commit '
        r'\texttt{db211d21}, with supplied-schema and compiled-predicate transport. We retain 200 grid edges (199 intervals), '
        r'top-$k=10$, 4,000 dominant keys per published/supplied training path, and the upstream non-CDF filter histograms. '
        'These parameters are fixed across datasets without answer-label tuning and are not matched by synopsis bytes. '
        'The schema transfer supplies the bridge table population in the original two-domain formula instead of the '
        'STATS-specific constant 91,976; queries with more than two domains or without a unique bridge are unsupported. '
        'Original Python histogram and correction operators are retained. The saved campaign uses one CE warmup, '
        'three timed CE calls, and three shared-engine executions with a 60-second cap. Build time covers histogram/correction '
        'construction; source loading and executor creation are separate. This is an author-operator schema transfer, '
        'not a reproduction of every published-system claim. Timing comparisons use retained cohorts.\n\n')
    main=main.replace(r'\paragraph{Serial V-optimal (F,F).}',tk_description+r'\paragraph{Serial V-optimal (F,F).}')
    ids={r['index'] for r in record('tpcds','TKHist')['rows'] if r.get('estimate') is not None}
    def subset_triple(label):
        vals=[r['qerror'] for r in record('tpcds',label)['rows'] if r['index'] in ids]
        return '/'.join(fmt(quantile(vals,p)) for p in (.5,.95,.99))
    tk_full='/'.join(fmt(quantile(qvalues('imdb_full','TKHist'),p)) for p in (.5,.95,.99))
    tk_results=('TKHist gives full-IMDb P50/P95/P99 q-errors '+tk_full+'. On TPC-DS, it completes 104/120 CE and E2E queries. '
        'The original store-key histogram fitting fails for store sales and store returns (array lengths 199 and 120); '
        'the 16 affected queries remain failures. On the identical 104-query subset, TKHist and CC have P50/P95/P99 q-errors '
        +subset_triple('TKHist')+' and '+subset_triple('CC')+', respectively. The other six TKHist datasets have full coverage. '
        'Main-table quantiles retain each method\'s successful subset; partial coverage does not establish a full-workload ranking.\n\n')
    main=main.replace(r'\subsection{Partition Ablation and Filter Sensitivity}',tk_results+r'\subsection{Partition Ablation and Filter Sensitivity}')

    # Fit wide tables to the page, but never enlarge short tables: enlarging
    # their width also enlarges every row and can overflow the page height.
    main=main.replace(r'\newcommand{\ind}',r'\newsavebox{\paptablebox}'+'\n'+
        r'\newcommand{\fitwidth}[2]{\sbox{\paptablebox}{#2}\ifdim\wd\paptablebox>#1\resizebox{#1}{!}{\usebox{\paptablebox}}\else\usebox{\paptablebox}\fi}'+'\n'+r'\newcommand{\ind}')
    main=main.replace(r'\resizebox{\textwidth}{!}',r'\fitwidth{\textwidth}')
    for filename in ('accuracy_tables.tex','e2e_tables.tex'):
        path=OUT/filename;content=path.read_text()
        content=content.replace(r'\resizebox{\linewidth}{!}',r'\fitwidth{\linewidth}').replace(r'\resizebox{\textwidth}{!}',r'\fitwidth{\textwidth}')
        path.write_text(content)
    (OUT/'main.tex').write_text(main)
    assert all(line in (OUT/'prep_tables.tex').read_text() for line in (BEFORE/'prep_tables.tex').read_text().splitlines() if ' & ' in line)
    result=dict(original_pdf_sha256=sha(pdf_backup),source_selection_sha256=sha(SELECTION),
        comparison_sha256=sha(COMPARISON),quantile_method='linear interpolation at (n-1)*0.99',
        sources=sources,added_statistics=audit,preserved_all_existing_display_values=True,tkhist_coverage=tk_coverage,tkhist_paired_ratios=tk_ratios,
        successful_subsets_unchanged=True,no_benchmarks_run=True)
    (OUT/'p99_audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print('Added',len(audit),'P99 statistics from',len(sources),'preserved result records.')
    if (OUT/'cc_partition_tables_audit.json').exists():
        from add_cc_partition_tables_clean_paper import generate
        generate()
    if (OUT/'partition_display_policy.json').exists():
        from apply_partition_table_display import apply
        apply()

if __name__=='__main__':main()
