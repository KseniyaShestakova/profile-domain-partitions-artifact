"""Integrate measured V-optimal rows into the clean paper's existing tables.

The frozen clean PDF supplies the original displayed rows, avoiding unrelated
changes from the evolving annotated manuscript's newer baseline selection.
"""
from pathlib import Path
import hashlib
import json
import math
import re
import shutil
import statistics
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'full_scale_benchmark/results/serial_voptimal_baseline_20261124'
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
SOURCE = ROOT / 'output/pdf/vldb_paper'
ORIGINAL = ROOT / 'output/pdf/profile_partitions_clean.before_serial_voptimal_20261124.pdf'
DATASETS = ('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds')
LABELS = ('STATS-CEB','IMDb 1%','Full IMDb','Financial','TPC-H .01','TPC-H .1','TPC-DS 1')
NAME = 'Serial V-optimal (F,F)'
summary = {s['dataset']:s for s in json.loads((RESULTS/'baseline_summary.json').read_text())}
paper = PdfReader(ORIGINAL)
OUT.mkdir(exist_ok=True)
for name in ('acmart.cls','pvldb.sty','ACM-Reference-Format.bst','references.bib','main.bbl'):
    shutil.copy2(SOURCE/name, OUT/name)


def fmt(value):
    if value is None: return '--'
    return f'{value:.3f}' if abs(value)<10 else f'{value:.2f}'


def tex(value):
    return value.replace('%',r'\%').replace('–','--')


def row(label, values):
    return ' & '.join([tex(label), *map(str,values)]) + r' \\'


def parse_groups(text, columns):
    groups = {d:[] for d in DATASETS}
    current = None
    for line in text.splitlines():
        for d,label in zip(DATASETS,LABELS):
            if line == label or (line.startswith(label) and 'queries)' in line):
                current = d
                break
        else:
            cells = line.rsplit(None,columns)
            numeric = r'(?:\d+(?:\.\d+)?(?:/\d+)?|n/e|–|--)'
            if current and len(cells)==columns+1 and all(re.fullmatch(numeric,c) for c in cells[1:]):
                groups[current].append((cells[0],cells[1:]))
    assert all(groups[d] for d in DATASETS)
    return groups


# Original Table 2, including its original DeepDB configuration selection.
page5 = paper.pages[4].extract_text()
prep_text = page5.split('Table 2:',1)[1].split('7.2 Q-Error',1)[0]
old_prep=[]
for line in prep_text.splitlines():
    cells=line.rsplit(None,14)
    if len(cells)==15 and re.match(r'^[\d.–]|^n/e',cells[1]):
        old_prep.append((cells[0],cells[1:]))
assert len(old_prep)==12, old_prep
prep=(SOURCE/'prep_tables.tex').read_text()
head=prep[:prep.index('\nBlock &')]
head=re.sub(r'\\caption\{.*?\}\\label',r'\\caption{Preprocessing (s) and compact serialized inference state (MiB) across all datasets. --: unknown/unavailable; n/e: no selected experiment. Original baseline configurations are retained. Serial V-optimal (F,F) uses conditional counts and reports the first native build; it is a new timing cohort.}\\label',head)
rows=[]
for label,values in old_prep:
    rows.append(row(label,values))
    if label=='CC':
        values=[]
        for d in DATASETS:
            s=summary[d];values += [fmt(s['prep_native_s']),fmt(s['state_bytes']/2**20)]
        rows.append(row(NAME,values))
(OUT/'prep_tables.tex').write_text(head+'\n'+'\n'.join(rows)+'\n'+r'\bottomrule\end{tabular}\end{table*}'+'\n')

# Original Table 3, with one new baseline row in every dataset group.
accuracy=parse_groups(paper.pages[6].extract_text(),4)
lines=[r'\begin{table*}[p]\centering\small\setlength{\tabcolsep}{2.5pt}',
       r'\caption{Full-query estimation latency (ms) and q-error, grouped by dataset. Each panel repeats the same columns. Quantiles use successful CE queries; datasets and methods may have different successful subsets. Serial V-optimal (F,F) uses conditional counts and completes all 618 queries.}\label{tab:accuracy}']
for panel,ds in enumerate((DATASETS[:3],DATASETS[3:])):
    if panel: lines.append(r'\hfill')
    lines += [r'\begin{minipage}[t]{0.49\textwidth}\centering',r'\begin{tabular}[t]{lrrrr}\toprule',
              r' & \multicolumn{2}{c}{CE (ms)} & \multicolumn{2}{c}{q-error}\\',
              r'Method & Mean & Median & P50 & P95\\\midrule']
    for i,d in enumerate(ds):
        if i:lines.append(r'\midrule')
        label=LABELS[DATASETS.index(d)]
        lines += [r'\multicolumn{5}{l}{\textbf{'+tex(label)+r'}}\\*',r'\midrule',rf'\label{{tab:accuracy-{d}}}']
        for method,values in accuracy[d]:
            lines.append(row(method,values))
            if method=='CC':
                s=summary[d]
                lines.append(row(NAME,[fmt(v) for v in (s['ce']['mean'],s['ce']['median'],s['qerror']['median'],s['qerror']['p95'])]))
    lines += [r'\bottomrule\end{tabular}\end{minipage}%']
lines.append(r'\end{table*}')
(OUT/'accuracy_tables.tex').write_text('\n'.join(lines)+'\n')

# Original Table 5: retain every old displayed phase/ratio, add measured phases
# and matched-query ratios to the exact historical CC source used by this PDF.
e2e=parse_groups(paper.pages[7].extract_text().split('Table 5:',1)[1]+'\n'+paper.pages[8].extract_text(),13)
selection=json.loads((SOURCE/'conditional_paper_sources.json').read_text())
ratio_audit=[]
e2e_lines=[]
caption=('Shared-engine timings (ms): mean/median/P95 across queries, and paired comparator/CC E2E ratios (geometric mean/median/P95). '
         'Plan+CE includes search and intermediate estimates. $n$/pairs gives timing and matched-ratio coverage. '
         'Serial V-optimal (F,F) uses conditional counts; cross-cohort ratios are descriptive.')
header=[r'\begin{tabular}{lrrrrrrrrrrrrr}\toprule',
        r' & \multicolumn{3}{c}{Plan+CE (ms)} & \multicolumn{3}{c}{Execution (ms)} & \multicolumn{3}{c}{E2E (ms)} & \multicolumn{3}{c}{E2E / CC} & $n$/pairs \\',
        r'Method & Mean & P50 & P95 & Mean & P50 & P95 & Mean & P50 & P95 & GMean & P50 & P95 & \\\midrule']
def quantile95(values):
    values=sorted(values);p=.95*(len(values)-1);i=int(p)
    return values[i]+(values[min(i+1,len(values)-1)]-values[i])*(p-i)
for i,d in enumerate(DATASETS):
    if i in (0,4):
        if i:e2e_lines += [r'\bottomrule\end{tabular}\end{table*}',r'\clearpage']
        e2e_lines += [r'\begin{table*}[p]\centering\footnotesize\setlength{\tabcolsep}{1.2pt}']
        if i:e2e_lines.append(r'\ContinuedFloat')
        e2e_lines.append(r'\caption{'+caption+(' (continued)' if i else '')+'}')
        if not i:e2e_lines.append(r'\label{tab:e2e}')
        e2e_lines += header
    else:e2e_lines.append(r'\midrule')
    s=summary[d]
    e2e_lines += [r'\multicolumn{14}{l}{\textbf{'+tex(LABELS[i])+f"}} ({s['count']} queries)"+r'}\\*',r'\midrule',rf'\label{{tab:e2e-{d}}}']
    source=Path(selection[d]['sources']['conditional']['source'])
    raw=source.parts
    source=ROOT.joinpath(*raw[raw.index('full_scale_benchmark'):])
    assert hashlib.sha256(source.read_bytes()).hexdigest()==selection[d]['sources']['conditional']['sha256']
    cc=json.loads(source.read_text())
    fresh=json.loads((RESULTS/d/'ours/result.json').read_text())
    def times(record):
        return {r['index']:statistics.median(e['total_seconds'] for e in r['end_to_end'])
                for r in record['rows'] if r.get('end_to_end') and all(e['status']=='ok' for e in r['end_to_end'])}
    old_times,new_times=times(cc),times(fresh)
    assert len(old_times)==s['count'] and len(new_times)==s['count']
    ratios=[new_times[k]/old_times[k] for k in sorted(new_times)]
    ratio_stats=[math.exp(statistics.mean(math.log(v) for v in ratios)),statistics.median(ratios),quantile95(ratios)]
    ratio_audit.append(dict(dataset=d,cc_source=str(source),cc_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                            matched=len(ratios),ratios=ratios,geometric_mean=ratio_stats[0],median=ratio_stats[1],p95=ratio_stats[2]))
    for method,values in e2e[d]:
        e2e_lines.append(row(method,values))
        if method=='CC':
            phases=[s[phase][k] for phase in ('plan','execution','e2e') for k in ('mean','median','p95')]
            e2e_lines.append(row(NAME,[*[fmt(v) for v in phases+ratio_stats],f"{s['e2e_coverage']}/{len(ratios)}"]))
e2e_lines.append(r'\bottomrule\end{tabular}\end{table*}')
(OUT/'e2e_tables.tex').write_text('\n'.join(e2e_lines)+'\n')
(OUT/'serial_voptimal_e2e_ratios.json').write_text(json.dumps(ratio_audit,indent=2)+'\n')

# Editable clean manuscript, isolated from the evolving annotated paper.
main=(SOURCE/'main.tex').read_text()
main=r'\def\hidecomments{1}'+'\n'+main
main=main.replace(r'\input{tkhist_comparison.tex}','') # not present in the requested frozen clean paper
start=main.index('Original upstream algorithms are preferred')
end=main.index('\n\nLpBound uses',start)
main=main[:start]+('Original upstream algorithms are preferred by configuration fidelity, not lowest observed error. '
    'Schema transfers retain upstream training/inference with supplied metadata and transport. FactorJoin uses greedy-200 '
    'on STATS, fixed-start-key-200 on full IMDb, and recorded fallback configurations elsewhere. Financial and TPC-DS '
    'require original-generator key-pair metadata views. BayesCard receives a fresh-set constructor argument; TPC-H '
    'declares numeric dates continuous and retains two empty-support inference failures per scale. Relationship-based '
    'DeepDB is distinct from RDC. Original relationship construction uses a one-million-row cap; populations are checked '
    'against full-outer counts. The retained STATS and full-IMDb RDC rows have an audited inner/full-outer normalization '
    'concern and cannot establish superiority over correctly normalized DeepDB. Full IMDb additionally reports interpreted '
    'RDC as DeepDB (Python). Completed historical cohorts are retained; cross-cohort timing ratios are descriptive.')+main[end:]
start=main.index('Table~\\ref{tab:prep} separates construction')
end=main.index('\n\n\\subsection{Q-Error',start)
main=main[:start]+('Table~\\ref{tab:prep} separates native construction time from serialized inference state. '
    'On full IMDb, compact Block, WA, and CC occupy 1.733, 1.737, and 24.456 MiB. '
    "CC's joint dictionaries dominate the difference. Its cap remains the historical 30.295 MiB Block size. "
    'Serial V-optimal (F,F) with CC occupies 30.167 MiB and respects this same cap. This is a fixed-policy comparison, '
    'not retuning under an equal realized state size. Serial V-optimal reports the first fresh native construction, '
    'including conditional counts, excluding source encoding, I/O and startup. Full adapter times and native stages '
    'are retained in its raw evidence. Build boundaries and timing cohorts differ across baselines; close differences '
    'do not establish controlled preprocessing speed-ups.')+main[end:]
marker=r'\subsection{Metrics and Reproduction Protocol}'
description=(r'\paragraph{Serial V-optimal (F,F).} '
    'We add a frequency-serial partition baseline inside the same conditional-count estimator. Keys in each shared '
    'domain are sorted by pooled occurrence frequency; exact weighted one-dimensional dynamic programming minimizes '
    'within-bucket frequency squared error. Equal-frequency ties are split deterministically when necessary. '
    'The partition cap is 64, fallback sampling is block-stratified with at most 8,192 rows/table, and seed is 17. '
    'Conditional summaries use the existing data-only selection policy and historical per-dataset CC byte caps. '
    'No test predicates or answer labels enter construction. The tables label this configuration '
    'Serial V-optimal (F,F); it uses CC throughout.\n\n')
main=main.replace(marker,description+marker)
marker='For paired queries, speed-up is'
protocol=('The Serial V-optimal campaign ran on 24 November 2026 after acquiring the shared exclusive machine lock. '
    'All seven datasets were freshly built and all 618 queries completed CE and E2E. CE uses one warmup and three '
    'timed calls; E2E uses three executions with a 60-second execution cap. Every estimate and conditional-count '
    'coverage value matches the independent hybrid-factor reference; the fresh state files match the independently '
    'SQL-validated state byte for byte. This is a new single-seed timing cohort. Raw results and validation are under '
    r'\texttt{full\_scale\_benchmark/}\allowbreak\texttt{results/}\allowbreak'
    r'\texttt{serial\_voptimal\_baseline\_20261124/}. '+'\n\n')
main=main.replace(marker,protocol+marker)
# Include the requested baseline in Table 4, clearly separating its CC backend.
start=main.index(r'\begin{table*}[t]\centering\small',main.index(r'\subsection{Partition Ablation'))
end=main.index(r'\end{table*}',start)+len(r'\end{table*}')
block=main[start:end]
block=block.replace(r'\centering\small',r'\centering\footnotesize\setlength{\tabcolsep}{2pt}')
block=block.replace('All use $K\\le64$, 8,192 rows/table, WA strata, seed 17.',
    'All use $K\\le64$, 8,192 fallback rows/table and seed 17. The five historical columns use WA strata; '
    'Serial V-optimal (F,F) uses CC with block-stratified fallback and is a separate complete-pipeline comparison.')
block=block.replace('{lrrrrrrrrrr}','{lrrrrrrrrrrrr}')
block=block.replace(r'\multicolumn{2}{c}{Rank 32}\\',r'\multicolumn{2}{c}{Rank 32} & \multicolumn{2}{c}{Serial V-optimal (F,F), CC}\\')
block=block.replace('Dataset & P50 & P95 & P50 & P95 & P50 & P95 & P50 & P95 & P50 & P95',
                    'Dataset & P50 & P95 & P50 & P95 & P50 & P95 & P50 & P95 & P50 & P95 & P50 & P95')
for d,label in zip(DATASETS,LABELS):
    pattern=r'^'+re.escape(tex(label))+r' & .+?\\\\$'
    match=re.search(pattern,block,re.M)
    assert match, label
    old=match.group();s=summary[d]
    new=old[:-2].rstrip()+' & '+fmt(s['qerror']['median'])+' & '+fmt(s['qerror']['p95'])+r' \\'
    block=block[:match.start()]+new+block[match.end():]
main=main[:start]+block+main[end:]
main=main.replace('Table~\\ref{tab:ablation} compares complete pipelines under a common configured budget.',
    'Table~\\ref{tab:ablation} compares complete partition-plus-count pipelines. Serial V-optimal uses CC, '
    'whereas the five historical configurations use WA, so their differences do not isolate partition construction.')
main=main.replace('four missing RDC configurations complete new measurements, while TPC-DS RDC is recorded as a resource-limited construction failure.',
                  'Serial V-optimal adds a fresh seven-dataset measurement cohort.')
(OUT/'main.tex').write_text(main)
(OUT/'README.md').write_text('# Clean paper with integrated Serial V-optimal baseline\n\n'
    'Build with `tectonic main.tex`. Tables 2, 3, 4 and 5 include Serial V-optimal (F,F) with CC. '
    'Table 1 describes datasets and has no estimator rows. Original baseline display values are read from the '
    'preserved clean PDF; no new experiment is run. Table 4 labels the CC/WA difference explicitly. '
    'E2E ratios are paired to the exact historical CC sources and are descriptive across cohorts.\n\n'
    'Regenerate these sources with `full_scale_benchmark/integrate_serial_voptimal_baseline.py` using the '
    'bundled document Python. Raw fresh evidence: `full_scale_benchmark/results/serial_voptimal_baseline_20261124`.\n')
(OUT/'integration_audit.json').write_text(json.dumps(dict(
    original_clean_pdf_sha256=hashlib.sha256(ORIGINAL.read_bytes()).hexdigest(),
    original_rows=dict(preprocessing=len(old_prep),accuracy={d:len(accuracy[d]) for d in DATASETS},e2e={d:len(e2e[d]) for d in DATASETS}),
    added_rows=dict(preprocessing=1,accuracy=7,e2e=7),partition_comparison_added_columns=2,
    raw_summary_sha256=hashlib.sha256((RESULTS/'baseline_summary.json').read_bytes()).hexdigest()),indent=2)+'\n')
print(OUT)
