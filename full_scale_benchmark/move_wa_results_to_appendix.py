"""Keep workload-aware sampling and its historical results in an appendix."""
from pathlib import Path
import hashlib,json,re,shutil

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
BEFORE=OUT/'before_wa_appendix_20261125'
DATASETS=('STATS-CEB',r'IMDb 1\%','Full IMDb','Financial','TPC-H .01','TPC-H .1','TPC-DS 1')
IDS=('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds')

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def block(text,label):
    anchor=text.index(r'\label{'+label+'}')
    a=text.rfind(r'\begin{table*}',0,anchor)
    b=text.index(r'\end{table*}',anchor)+len(r'\end{table*}')
    return text[a:b]

def table(caption,label,headers,rows,spec):
    return '\n'.join([r'\begin{table*}[!htbp]\centering\footnotesize\setlength{\tabcolsep}{3pt}',
        r'\caption{'+caption+r'}\label{'+label+'}',r'\fitwidth{\textwidth}{\begin{tabular}{'+spec+r'}\toprule',
        *headers,r'\midrule',*rows,r'\bottomrule\end{tabular}}\end{table*}'])+'\n'

def apply():
    # Immutable snapshot retains every original number, including all other methods.
    BEFORE.mkdir(exist_ok=True)
    for p in OUT.glob('*.tex'):
        if not (BEFORE/p.name).exists():shutil.copy2(p,BEFORE/p.name)
    pdf=ROOT/'output/pdf/profile_partitions_clean.pdf'
    backup=ROOT/'output/pdf/profile_partitions_clean.before_wa_appendix_20261125.pdf'
    if not backup.exists():shutil.copy2(pdf,backup)
    text=(OUT/'main.tex').read_text()
    if '% WA_APPENDIX_START' in text and not re.search(r'^WA & ',text,re.M):
        # Avoid rebuilding preserved tables from already-filtered inputs.
        if not any(re.search(r'^WA & ',(OUT/n).read_text(),re.M) for n in ('prep_tables.tex','accuracy_tables.tex','tpc_tables.tex','e2e_tables.tex')):
            return
    text=re.sub(r'% WA_APPENDIX_START.*?% WA_APPENDIX_END\s*','',text,flags=re.S)
    original=(BEFORE/'main.tex').read_text()
    sampling=original.split(r'\subsection{Workload-Aware Sampling}',1)[1].split(r'\subsection{Conditional Counts and Fallback}',1)[0]
    sampling=re.sub(r'\\draftcomment\{[^\n]*\}\n','',sampling)
    real_ab=block(original,'tab:ablation')
    real_ab=real_ab.replace(r'\begin{table*}[t]',r'\begin{table*}[!htbp]')
    tpc_original=(BEFORE/'tpc_tables.tex').read_text()
    tpc_ab=block(tpc_original,'tab:tpc-ablation')
    real_ab=real_ab.replace(r'Appendix~\ref{app:tpc-results}',r'this appendix')
    ab_discussion=original.split(r'Table~\ref{tab:ablation} compares',1)[1].split('\n\n',1)[0]
    ab_discussion=(r'Table~\ref{tab:ablation} compares'+ab_discussion).replace('five historical configurations','four historical configurations')
    prep=[]
    for name,ids in [('prep_tables.tex',DATASETS[:4]),('tpc_tables.tex',DATASETS[4:])]:
        row=re.search(r'^WA & (.*)$',(BEFORE/name).read_text(),re.M).group(1)
        vals=row.removesuffix(r' \\').split(' & ')
        prep.extend(f'{ds} & '+' & '.join(vals[2*i:2*i+2])+r' \\' for i,ds in enumerate(ids))
    accuracy=[]
    all_accuracy=(BEFORE/'accuracy_tables.tex').read_text()+tpc_original
    for ds,key in zip(DATASETS,IDS):
        tail=all_accuracy.split(r'\label{tab:accuracy-'+key+'}',1)[1]
        row=re.search(r'^WA & (.*)$',tail,re.M).group(1)
        accuracy.append(ds+' & '+row)
    e2e=(BEFORE/'e2e_tables.tex').read_text()
    timings=[];ratios=[]
    for ds,key in zip(DATASETS,IDS):
        tail=e2e.split(r'\label{tab:e2e-'+key+'}',1)[1]
        rows=re.findall(r'^WA & (.*)$',tail,re.M)
        timings.append(ds+' & '+rows[0]);ratios.append(ds+' & '+rows[1])
    intro=(r'\section{Workload-Aware Sampling and Historical Ablations}\label{app:wa}'+'\n'
        'This appendix retains the workload-aware (WA) variant and its historical results. '
        'The main experiments use data-only Block and conditional counts (CC). '
        'All relocated measurements are unchanged; no experiments were rerun.\n'
        +r'\subsection{Construction and Information Access}'+'\n'+sampling+'\n'
        'WA directly uses filters from the target workload. Block and CC do not use training predicates or target answer labels, although the retained schema projection is benchmark-specific. '
        'These variants do not receive identical information.\n\n'
        +r'\subsection{Accuracy, Latency, and Construction}'+'\n'
        +r'Tables~\ref{tab:wa-prep} and~\ref{tab:wa-accuracy} collect the WA rows removed from the mixed baseline tables. '
        'Serialized state excludes RSS and construction peaks; historical construction costs exclude the offline compaction pass. '
        'Full-query CE quantiles use the saved successful-query cohort.\n')
    appendix=intro+table('Workload-aware sampling: historical preprocessing time (s) and compact serialized inference state (MiB). Original build boundaries and timing cohorts are retained.',
        'tab:wa-prep',[r'Dataset & Prep. (s) & State (MiB) \\'],prep,'lrr')
    appendix+=table('Workload-aware sampling: full-query CE latency (ms) and P50/P95/P99 q-error on all seven datasets. Values are unchanged from the original baseline comparison.',
        'tab:wa-accuracy',[r' & \multicolumn{2}{c}{CE (ms)} & \multicolumn{3}{c}{q-error}\\',r'Dataset & Mean & Median & P50 & P95 & P99\\'],accuracy,'lrrrrr')
    appendix+=('\nOn full IMDb, WA and CC both give median/P95/P99 q-errors 1.072/1.826/15.68, compared with Block at 1.128/705.600/515962. '
        'Their median CE times are 0.075, 0.011, and 0.094 ms, respectively. Compact Block, WA, and CC occupy 1.733, 1.737, and 24.456 MiB. '
        'On STATS, WA gives 1.144/5.077/17.12, while Block and CC both give 1.153/3.244/13.57. Workload information does not uniformly improve tails.\n'
        +r'\clearpage'+'\n'+r'\subsection{Historical Partition-Plus-Sampling Ablation}'+'\n'+ab_discussion+'\n'+real_ab+'\n'+tpc_ab+'\n'
        +r'\clearpage'+'\n'+r'\subsection{Shared-Engine Timings}'+'\n'
        'Plan+CE includes optimizer search and intermediate estimates. Phase distributions need not add to E2E distributions. '
        'The ratios divide WA E2E by CC E2E on identical successful queries; values above one favor CC. Historical cross-cohort comparisons are descriptive.\n')
    appendix+=table('Workload-aware sampling: historical shared-engine timings (ms), with mean/P50/P95/P99 for each phase.',
        'tab:wa-e2e',[r' & \multicolumn{4}{c}{Plan+CE (ms)} & \multicolumn{4}{c}{Execution (ms)} & \multicolumn{4}{c}{E2E (ms)}\\',r'Dataset & Mean & P50 & P95 & P99 & Mean & P50 & P95 & P99 & Mean & P50 & P95 & P99\\'],timings,'l'+'r'*12)
    appendix+=table('Workload-aware sampling: paired WA/CC E2E ratios and successful timing/matched-query coverage. Ratios are aggregated per query, rather than computed from aggregate times.',
        'tab:wa-ratios',[r'Dataset & GMean & P50 & P95 & P99 & $n$/pairs\\'],ratios,'lrrrrr')
    appendix+=('\nWA uses target-workload filter information to preserve selected distinctions without retaining a large joint dictionary; it needs a representative training workload. '
        'CC supports arbitrary constants on retained attributes when an eligible summary exists, paying in deployed bytes and potentially construction memory. '
        'A predicate outside summary coverage uses samples. Selection depends on memory, schema support, and available workload information.\n')
    (OUT/'wa_appendix_tables.tex').write_text(appendix)
    # Remove the method description and entire WA-based ablation from the main body.
    text=re.sub(r'\\subsection\{Workload-Aware Sampling\}.*?(?=\\subsection\{Conditional Counts and Fallback\})','',text,flags=re.S)
    if r'\label{tab:ablation}' in text:
        text=text.replace(block(text,'tab:ablation'),'')
    text=re.sub(r'Table~\\ref\{tab:ablation\} compares.*?\n\n','',text,flags=re.S)
    text=text.replace(r'\subsection{Partition Ablation and Filter Sensitivity}',r'\subsection{Filter Sensitivity Diagnostic}')
    # Remove draft notes that now refer exclusively to the relocated variant.
    text='\n'.join(l for l in text.splitlines() if not (l.startswith(r'\draftcomment{') and re.search(r'workload.aware|workload awareness',l,re.I)))+'\n'
    text=text.replace('WA directly uses filters from this target workload. ','')
    text=text.replace('All three of our variants are included; they do not receive identical information.','The main comparison includes Block and CC. Supplementary sampling results are in Appendix~\\ref{app:wa}.')
    text=text.replace('compact Block, WA, and CC occupy 1.733, 1.737, and 24.456 MiB','compact Block and CC occupy 1.733 and 24.456 MiB')
    text=text.replace('while WA and CC both give 1.072/1.826/15.68. Their median CE times are 0.094, 0.075, and 0.011 ms.','while CC gives 1.072/1.826/15.68. Their median CE times are 0.094 and 0.011 ms.')
    text=text.replace(', whereas WA gives 1.144/5.077/17.12. Thus workload information does not uniformly improve tails.','. ')
    text=text.replace('13.57.  Increasing','13.57. Increasing')
    text=text.replace('Table~\\ref{tab:ablation} repeats PostgreSQL only as an external reference. ','')
    text=text.replace('WA uses target-workload filter information to preserve selected distinctions without retaining a large joint dictionary; it needs a representative training workload. ','')
    text=text.replace('Selection should reflect memory, schema support, and available workload information rather than assuming CC or WA always dominates.','Selection should reflect memory and schema support rather than assuming CC always dominates.')
    text=text.replace('In the native partition ablation, spectral variants improve several accuracy tails; different variants win on different datasets.','In the conditional-count partition comparison, degree-preserving spectral improves several accuracy tails; different partitioners win on different datasets.')
    text=text.replace(r'Tables~\ref{tab:tpc-data}--\ref{tab:tpc-ablation}',r'Tables~\ref{tab:tpc-data}--\ref{tab:tpc-accuracy}')
    # WA now has dedicated appendix tables, so remove its mixed-table rows everywhere.
    for name in ('prep_tables.tex','accuracy_tables.tex','e2e_tables.tex','tpc_tables.tex'):
        p=OUT/name;t=p.read_text()
        t=re.sub(r'^WA & .*\n','',t,flags=re.M)
        if name=='tpc_tables.tex' and r'\label{tab:tpc-ablation}' in t:t=t.replace(block(t,'tab:tpc-ablation'),'')
        p.write_text(t)
    p=OUT/'cc_partition_accuracy_tables.tex'
    p.write_text(p.read_text().replace('the earlier main-baseline and WA-ablation tables','the main-baseline and appendix ablation tables'))
    insertion='% WA_APPENDIX_START\n'+r'\clearpage'+'\n'+r'\onecolumn'+'\n'+r'\input{wa_appendix_tables.tex}'+'\n'+r'\clearpage'+'\n'+r'\twocolumn'+'\n% WA_APPENDIX_END\n\n'
    text=text.replace(r'\section{Detailed Shared-Engine Timings}',insertion+r'\section{Detailed Shared-Engine Timings}',1)
    (OUT/'main.tex').write_text(text)
    policy=dict(status='relocated',backup_sources={p.name:sha(p) for p in BEFORE.glob('*.tex')},datasets=list(IDS),
        moved_wa_rows=dict(preprocessing=2,accuracy=7,execution_and_ratios=14),moved_ablation_cells=126,
        no_measurements_changed=True,no_benchmarks_run=True)
    (OUT/'wa_appendix_policy.json').write_text(json.dumps(policy,indent=2)+'\n')
    print('Moved WA description, all WA results, and historical sampling ablations to dedicated appendix.')

if __name__=='__main__':apply()
