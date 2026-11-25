"""Generate the TKHist supplement for both manuscripts from audited raw rows."""
import argparse
import collections
import csv
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from common import DATASETS,qerror
from adapters.tkhist import save_json
import numpy as np

LABELS=dict(zip(DATASETS,['STATS-CEB',r'IMDb 1\%','IMDb full','Financial','TPC-H 0.01','TPC-H 0.1','TPC-DS']))
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def quantiles(values):return [float(np.quantile(values,p)) for p in (.5,.95)] if values else [None,None]
def fmt(x):return '--' if x is None else (f'{x:.2e}' if abs(x)>=10000 else f'{x:.3f}')
def identity(r):return r['index'],r['sql'],r['truth']
def times(rows):return {identity(r):statistics.median(e['total_seconds'] for e in r['end_to_end']) for r in rows if r.get('end_to_end') and all(e['status']=='ok' for e in r['end_to_end'])}

def generate(output):
    audit=json.loads((output/'validation.json').read_text());assert audit['status']=='passed'
    selection=ROOT/'output/pdf/vldb_paper/conditional_paper_sources.json'
    selected=json.loads(selection.read_text());rows=[]
    for name in DATASETS:
        path=output/name/'tkhist/result.json';d=json.loads(path.read_text())
        assert digest(path)==next(x for x in audit['datasets'] if x['dataset']==name)['result_sha256']
        good={identity(r):r for r in d['rows'] if r['estimate'] is not None}
        row=dict(dataset=name,query_count=d['total_query_count'],coverage=d['coverage'],qerror=quantiles([r['qerror'] for r in good.values()]),
                 preprocessing_seconds=d['metrics']['preprocessing_seconds'],synopsis_mib=d['metrics']['serialized_state_bytes']/2**20,
                 ce_median_ms=statistics.median(r['estimation_seconds'] for r in good.values())*1000 if good else None,
                 e2e_mean_ms=statistics.mean(times(d['rows']).values())*1000 if times(d['rows']) else None,
                 failures=dict(collections.Counter(r['error'].splitlines()[-1] for r in d['rows'] if r['error'])),construction_failures=d['construction_failures'],
                 source=str(path.relative_to(ROOT)),sha256=digest(path),paired={})
        for method in ('block','workload_block','conditional'):
            source=selected[name]['sources'][method];prior=Path(source['source'])
            if not prior.exists():prior=ROOT/str(prior).split('/cardinality_experiments_preview/')[-1]
            prior=prior.resolve()
            assert digest(prior)==source['sha256']
            other=json.loads(prior.read_text());matches=[r for r in other['rows'] if identity(r) in good and r['estimate'] is not None]
            assert len(matches)==len(good),'Compare on identical successful subset'
            left,right=times(d['rows']),times(other['rows']);ratios=[left[k]/right[k] for k in left.keys()&right.keys() if right[k]>0]
            row['paired'][method]=dict(source=str(prior.relative_to(ROOT)),sha256=digest(prior),queries=len(matches),qerror=quantiles([qerror(r['estimate'],r['truth']) for r in matches]),
                matched_e2e=len(ratios),e2e_speedup_gmean=math.exp(statistics.mean(math.log(x) for x in ratios)) if ratios else None)
        rows.append(row)
    save_json(output/'comparison.json',dict(accuracy_subset='Identical TKHist-successful SQL/truth pairs for each dataset',timing_cohort='TKHist newly measured; ours retained historical, descriptive cross-cohort ratios',source_selection_sha256=digest(selection),rows=rows))
    flat=[]
    for r in rows:
        entry=dict(dataset=r['dataset'],queries=r['query_count'],ce=r['coverage']['ce'],e2e=r['coverage']['e2e'],
            preprocessing_seconds=r['preprocessing_seconds'],synopsis_mib=r['synopsis_mib'],ce_median_ms=r['ce_median_ms'],
            e2e_mean_of_query_medians_ms=r['e2e_mean_ms'],tkhist_q50=r['qerror'][0],tkhist_q95=r['qerror'][1])
        for method,paired in r['paired'].items():
            entry.update({method+'_q50':paired['qerror'][0],method+'_q95':paired['qerror'][1],
                method+'_e2e_matched':paired['matched_e2e'],method+'_e2e_speedup_gmean':paired['e2e_speedup_gmean']})
        flat.append(entry)
    with (output/'comparison.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(flat[0]));writer.writeheader();writer.writerows(flat)
    full_row=next(r for r in rows if r['dataset']=='imdb_full')
    full_accuracy=('On full IMDb, TKHist gives P50/P95 q-errors '+ '/'.join(map(fmt,full_row['qerror']))+
        ', compared with '+ '/'.join(map(fmt,full_row['paired']['block']['qerror']))+' for Block, '+
        '/'.join(map(fmt,full_row['paired']['workload_block']['qerror']))+' for WA, and '+
        '/'.join(map(fmt,full_row['paired']['conditional']['qerror']))+
        ' for CC. The tail favors TKHist over Block, and WA/CC over TKHist. Storage and predicate metadata differ across these configurations.')
    tpch_row=next(r for r in rows if r['dataset']=='tpch_0.1')
    full_accuracy+=(' On TPC-H 0.1, TKHist gives '+ '/'.join(map(fmt,tpch_row['qerror']))+
        ', versus '+ '/'.join(map(fmt,tpch_row['paired']['conditional']['qerror']))+' for CC.')
    ds_row=next(r for r in rows if r['dataset']=='tpcds')
    coverage_note=(f"TPC-DS completes {ds_row['coverage']['ce']}/{ds_row['query_count']} queries. "
        'The original fitting code fails for the store-key histograms of store sales and store returns: its arrays have lengths 199 and 120. '
        'The 16 affected queries remain failures. The other six configurations have full CE and E2E coverage. '
        'The matched accuracy table therefore uses 104 queries on TPC-DS and the complete workloads elsewhere.')
    tex=[r'\subsection{TKHist Histogram Comparison}',
         r'TKHist~\cite{tkhist} retains frequent keys within equi-width bins and corrects dominant keys using filter attributes. We evaluate the author implementation at commit \texttt{db211d21}, with supplied-schema and compiled-predicate transport. We use 200 grid edges (199 intervals), top-$k=10$, 4,000 dominant keys per training path (the three published STATS paths, the published IMDb movie path, and one maximal single-role-per-table path per domain on transferred schemas), and the upstream non-CDF filter histograms. These settings are fixed across datasets without tuning against answer labels. The configurations are not matched by synopsis bytes.',
         r'The published query driver uses a hard-coded divisor of 91,976 for two join domains and exits for more domains. We mark queries with more than two domains or without a unique bridge unsupported. For two domains, we retain the original product formula and supply the bridge table row count instead of the STATS-specific constant. Predicate compilation bypasses the hard-coded SQL timestamp conversion while retaining the original histogram and correction operators. Correction retains the upstream recognition of \texttt{Id}/\texttt{id}; no new multi-domain join model is supplied. Thus this is an author-operator schema transfer, not a full reproduction of all paper claims.',
         r'All seven configurations and 618 original SQL/truth pairs are attempted. Each supported query has one CE warmup, three timed CE calls, and three executions through the common left-deep optimizer with a 60-second execution cap. Plan+CE includes subplan inference. Preprocessing covers histogram/correction construction; source loading and executor creation are separate. Synopsis bytes serialize the inference state. Table~\ref{tab:tkhist-cost} reports coverage explicitly; failed estimates do not enter quantiles.',
         full_accuracy,
         coverage_note,
         r'\begin{table*}[t]\centering\small',
         r'\caption{TKHist supplied-schema measurements. CE/E2E coverage is relative to the full workload. Times are seconds for construction and milliseconds for CE/E2E; E2E is the mean of per-query median repetitions on successful queries.}\label{tab:tkhist-cost}',
         r'\begin{tabular}{lrrrrrrr}\toprule Dataset & CE & E2E & Build (s) & MiB & CE P50 (ms) & E2E mean (ms) & Q P50/P95\\\midrule']
    for r in rows:
        tex.append(f"{LABELS[r['dataset']]} & {r['coverage']['ce']}/{r['query_count']} & {r['coverage']['e2e']}/{r['query_count']} & {fmt(r['preprocessing_seconds'])} & {fmt(r['synopsis_mib'])} & {fmt(r['ce_median_ms'])} & {fmt(r['e2e_mean_ms'])} & {'/'.join(map(fmt,r['qerror']))}" + r" \\")
    tex += [r'\bottomrule\end{tabular}\end{table*}',r'\begin{table*}[t]\centering\small',
            r'\caption{Matched-subset q-error P50/P95: every method is evaluated on exactly the TKHist-successful queries. Parenthesized $n$ is the subset size, not full-workload coverage.}\label{tab:tkhist-paired}',
            r'\begin{tabular}{lrrrr}\toprule Dataset ($n$) & TKHist & Block & WA & CC\\\midrule']
    for r in rows:
        fields=[r['qerror']]+[r['paired'][m]['qerror'] for m in ('block','workload_block','conditional')]
        tex.append(f"{LABELS[r['dataset']]} ({r['coverage']['ce']}) & "+' & '.join('/'.join(map(fmt,q)) for q in fields)+r' \\')
    tex += [r'\bottomrule\end{tabular}\end{table*}',
            r'These subsets do not establish a whole-workload TKHist ranking. Our other tables retain their original complete-workload results. TKHist uses the original Python operators; our implementation is C++. TKHist timings are a new measurement cohort; comparisons with retained Block/WA/CC timings are descriptive rather than controlled simultaneous speed-up claims. The raw comparison records retain paired E2E counts and ratios, construction failures, every unsupported query, checksums, and native-driver/transport parity checks.']
    text='\n\n'.join(tex)+'\n'
    # Keep the two compact tables together on the technical draft's float page.
    writeup_text=text.replace(r'\bottomrule\end{tabular}\end{table*}'+'\n\n'+r'\begin{table*}[t]\centering\small',
        r'\bottomrule\end{tabular}'+'\n\n'+r'\vspace{1.5em}',1)
    (ROOT/'output/pdf/block_point_tkhist.tex').write_text(writeup_text)
    (ROOT/'output/pdf/vldb_paper/tkhist_comparison.tex').write_text(text)
    md=['# TKHist comparison','','Author operators at '+audit['upstream_commit']+'. Supplied-schema transport; more than two domains / ambiguous bridges unsupported. Matched accuracy subsets; new TKHist timing cohort. See full_scale_benchmark/TKHIST.md and validation.json.','', '| Dataset | CE | E2E | TKHist q50/q95 | CC matched q50/q95 |','|---|---:|---:|---:|---:|']
    for r in rows:md.append('| '+' | '.join([r['dataset'],f"{r['coverage']['ce']}/{r['query_count']}",str(r['coverage']['e2e']),'/'.join(map(fmt,r['qerror'])),'/'.join(map(fmt,r['paired']['conditional']['qerror']))])+' |')
    md += ['',full_accuracy,'',coverage_note]
    (output/'report.md').write_text('\n'.join(md)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();generate(a.output.resolve())
