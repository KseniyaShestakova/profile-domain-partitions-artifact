"""Render the verified CC comparison, preserving full-precision CSV inputs."""
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
from collections import Counter
from xml.sax.saxutils import escape
import csv, hashlib, json
import numpy as np
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from pypdf import PdfReader

ROOT=Path('/Users/kseniya/projects/cardinality_experiments_preview')
SOURCE=ROOT/'full_scale_benchmark/results/profile_voptimal_cc_20261124'
DEST=ROOT/'output/pdf/profile_voptimal_conditional_comparison.pdf'
VALIDATION=json.loads((SOURCE/'validation.json').read_text())
assert VALIDATION['status']=='passed' and VALIDATION['runs']==42
DATASETS=['stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds']
STRATEGIES=['degree_preserved','serial_voptimal','voptimal_degrees','voptimal_degrees_pc1','voptimal_profiles','voptimal_profiles_pc1']
titles=dict(zip(DATASETS,['STATS-CEB','IMDb 1%','IMDb full','Financial','TPC-H - scale factor 0,010','TPC-H - scale factor 0,100','TPC-DS']))
records={(d,s):json.loads((SOURCE/d/s/'result.json').read_text()) for d in DATASETS for s in STRATEGIES}
csv_rows={(r['dataset'],r['strategy']):r for r in csv.DictReader((SOURCE/'comparison.csv').open())}
p99={key:float(np.quantile([row['qerror'] for row in record['rows']],0.99))
     for key,record in records.items()}
assert all(len(record['rows'])==record['summary']['total'] and
           all(row['error'] is None for row in record['rows']) for record in records.values())
def fmt(value):
    return format(Decimal(str(value)).quantize(Decimal('0.001'),rounding=ROUND_HALF_UP),'f').replace('.',',')
navy=colors.HexColor('#17354C');muted=colors.HexColor('#516372')
styles={
 'title':ParagraphStyle('title',fontName='Helvetica-Bold',fontSize=27,leading=32,textColor=navy,spaceAfter=13),
 'heading':ParagraphStyle('heading',fontName='Helvetica-Bold',fontSize=21,leading=26,textColor=navy,spaceAfter=8),
 'body':ParagraphStyle('body',fontName='Helvetica',fontSize=11,leading=16,textColor=navy,spaceAfter=12),
 'small':ParagraphStyle('small',fontName='Helvetica',fontSize=9,leading=13,textColor=muted),
 'cell':ParagraphStyle('cell',fontName='Helvetica',fontSize=8.4,leading=11,textColor=navy),
 'num':ParagraphStyle('num',fontName='Helvetica',fontSize=8.4,leading=11,alignment=TA_RIGHT,textColor=navy),
 'header':ParagraphStyle('header',fontName='Helvetica-Bold',fontSize=8,leading=10,alignment=TA_RIGHT,textColor=colors.white),
}
def p(value,style='body'):
    return Paragraph(escape(str(value)).replace('\n','<br/>'),styles[style])
def table(headers,rows,widths):
    data=[[p(v,'header') for v in headers]]+[[p(v,'cell' if i==0 else 'num') for i,v in enumerate(row)] for row in rows]
    t=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([
      ('BACKGROUND',(0,0),(-1,0),navy),('VALIGN',(0,0),(-1,-1),'MIDDLE'),
      ('TOPPADDING',(0,0),(-1,0),9),('BOTTOMPADDING',(0,0),(-1,0),9),
      ('TOPPADDING',(0,1),(-1,-1),8),('BOTTOMPADDING',(0,1),(-1,-1),8),
      ('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3),
      ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F4F7F9')]),
      ('BACKGROUND',(0,1),(-1,1),colors.HexColor('#E5F0F5')),
      ('LINEBELOW',(0,3),(-1,3),.8,colors.HexColor('#B1C7D2')),
      ('LINEBELOW',(0,-1),(-1,-1),.6,colors.HexColor('#B1C7D2'))]))
    return t
PAGE=landscape(A4)
doc=SimpleDocTemplate(str(DEST),pagesize=PAGE,leftMargin=32,rightMargin=32,topMargin=38,bottomMargin=36,
    title='Profile-aware V-optimal with conditional counts',author='Cardinality estimation experiments')
story=[p('Profile-aware V-optimal\nwith conditional counts','title'),p('24 November 2026  |  Same CC policy and byte cap within each dataset','small'),Spacer(1,18),
 p('6 strategies  /  7 datasets  /  42 complete runs  /  3 708 verified estimates','body'),
 p('Every partitioner uses the existing budgeted conditional-count backend, with up to 64 blocks per domain and 8 192 block-stratified fallback rows per table (small tables retained in full), at seed 17. Unsupported tables, predicates or scopes use the weighted fallback sample.'),
 p('The byte cap for each dataset is the earlier block synopsis size. Partition choice can change the sample rows, summary selection, supported-atom coverage and actual size. This comparison holds the deployment policy fixed; it does not claim identical samples or summary coverage.'),
 p('All deployed joint counts, marginals and totals were verified by SQL grouping over full source data. Every estimate and its conditional-count coverage were checked against an independent NumPy hybrid reference. Native partition fitting and inference are fresh for every strategy.'),
 p('CE times include IR serialization, parsing, preparation and evaluation. Each query has two warmups and seven timed calls; the table aggregates per-query median times. Build times are medians of three constructions and exclude source loading, file I/O, serialization and process startup.'),
 p('Q-error floors estimate and truth at one; means are arithmetic, and P95 and P99 use linear interpolation over all per-query q-errors. P99 is calculated from the saved full-precision query results. Measured values are rounded to three decimals with a decimal comma. Very small times can display 0,000; original measurements remain unchanged. Counts remain integers.','small'),Spacer(1,8),
 p('Four new vector V-optimal variants cross degree-only versus degree-plus-profile features with frequency versus centered-PC1 ordering. These are our adaptations. See PROFILE_VOPTIMAL_COMPARISON.md for the construction and limitations. Single-seed results do not measure sampling robustness.','small')]
story += [PageBreak(),p('What changed in V-optimal','heading'),
 p('Classical (F,F) uses one scalar: each key\'s pooled frequency across table roles. It sorts keys by that frequency and minimizes within-bucket frequency squared error.'),
 p('The adaptations instead minimize the sum of squared distances to each bucket centroid in a feature vector. Degrees-only uses separately normalized log degrees and raw degrees for each table role. Profiles variants add normalized square-root attribute distributions. The normalization matches the spectral baseline\'s inputs; all features are retained in the vector loss.'),
 p('Frequency ordering keeps classical pooled-frequency order. PC1 ordering sorts the same vectors by their first centered principal component. PCA supplies only the ordering: the loss still uses the full vector. Our spectral baseline uses rank-16 uncentered SVD features plus raw degrees, followed by clustering.'),
 p('For at most 512 keys, every boundary is searched. Larger domains use 512 microbins: 255 uniform-rank cuts and the 256 largest remaining adjacent feature gaps. Every key contributes to exact prefix sums; no key subsample is used. Dynamic programming searches all candidate transitions.'),
 p('The result is optimal for the chosen order and candidate cuts, not globally optimal multidimensional clustering. Both restrictions can limit accuracy. Feature squared error also differs from query q-error, so extra features do not guarantee better CE.'),
 p('Data-only partitions use no test predicates or true cardinalities. Counts, estimation backend, per-dataset byte cap, sample cap and seed are held to the same policy. The historical reports and binaries remain unchanged. The full-map validation dump is excluded from build time and deployed synopsis size.','small')]
all_numeric=[]
markdown=['# Profile-aware V-optimal with conditional counts', '', 'See PROFILE_VOPTIMAL_COMPARISON.md for feature construction, candidate cuts and controlled deployment policy.', '']
for dataset in DATASETS:
    first=records[dataset,'degree_preserved'];count=first['summary']['total']
    story += [PageBreak(),p(titles[dataset]+' - accuracy and latency','heading'),
        p(f'{count} queries  |  6 partition strategies  |  Budgeted conditional counts and stratified fallback','small'),Spacer(1,15)]
    rows=[]
    for strategy in STRATEGIES:
        d=records[dataset,strategy];r=csv_rows[dataset,strategy]
        row=[d['name'],r['coverage'],*[fmt(r[c]) for c in ('mean_qerror','median_qerror','p95_qerror')],fmt(p99[dataset,strategy]),*[fmt(r[c]) for c in ('mean_ce_ms','median_ce_ms','p95_ce_ms','partition_build_s','partition_fit_s')],fmt(Decimal(r['synopsis_bytes'])/Decimal(2**20)),r['blocks']]
        rows.append(row);all_numeric.extend(row[1:])
    markdown += ['## '+dataset, '', '| Strategy | Coverage | Mean q | Median q | P95 q | P99 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |', '|'+ '|'.join(['---']*13)+'|'] + ['| '+' | '.join(row)+' |' for row in rows] + ['']
    story += [table(['Strategy','Coverage','Mean\nq-error','Median\nq-error','P95\nq-error','P99\nq-error','CE mean\n(ms)','CE median\n(ms)','CE P95\n(ms)','Partition\nbuild (s)','Fit\n(s)','Synopsis\n(MiB)','Blocks'],rows,[180,43]+[48]*10+[70]),Spacer(1,13),
        p('Blocks are listed in domain order: '+', '.join(first['partitions'])+'. Partition build includes statistics, profiles and fitting. Synopsis size includes the deployed fallback samples, partial key maps and conditional-count sidecar.','small')]
    story += [PageBreak(),p(titles[dataset]+' - CC cost and coverage','heading'),
        p('Same byte cap and selection policy for every partition strategy','small'),Spacer(1,15)]
    rows=[]
    for strategy in STRATEGIES:
        d=records[dataset,strategy];r=csv_rows[dataset,strategy]
        row=[d['name'],fmt(r['conditional_build_s']),fmt(r['build_s']),fmt(Decimal(r['synopsis_budget_bytes'])/Decimal(2**20)),f"{r['conditional_atoms']}/{r['total_atoms']}",r['false_zeros']]
        rows.append(row);all_numeric.extend(row[1:])
    markdown += ['| Strategy | CC build s | Full build s | Cap MiB | CC atoms / all atoms | False zeros |', '|'+ '|'.join(['---']*6)+'|'] + ['| '+' | '.join(str(v) for v in row)+' |' for row in rows] + ['']
    story += [table(['Strategy','CC build\n(s)','Full synopsis\nbuild (s)','Byte cap\n(MiB)','CC atoms /\nall atoms','False zeros'],rows,[250,90,115,90,138,90]),Spacer(1,13),
        p('CC coverage counts table-atom occurrences across the complete query workload; the remaining occurrences use sampled factors. It is not the fraction of fully exact join answers. Exact local counts still feed the same partition-smoothed join estimator. A false zero is an estimate of zero for a query with positive true cardinality.','small')]
# Descriptive summary keeps classical, adapted and spectral accuracy separate.
findings=['# Profile-aware V-optimal: findings', '',
    'All 42 runs and 3 708 estimates passed independent checks. Same CC policy, seed and per-dataset cap; sample rows and coverage can vary.', '',
    '| Dataset | Spectral mean q | Classical mean q | Lowest-mean adaptation | Adapted mean q | Adapted P95 q | Spectral P95 q |',
    '|---|---:|---:|---|---:|---:|---:|']
summary_rows=[];mean_wins=0;p95_wins=0;classical_wins=0
for ds in DATASETS:
    base=csv_rows[ds,'degree_preserved'];classic=csv_rows[ds,'serial_voptimal']
    best=min((csv_rows[ds,s] for s in STRATEGIES[2:]),key=lambda r:float(r['mean_qerror']))
    label=records[ds,best['strategy']]['name'].replace('Vector V-optimal: ','')
    row=[titles[ds],fmt(base['mean_qerror']),fmt(classic['mean_qerror']),label,fmt(best['mean_qerror']),fmt(best['p95_qerror']),fmt(base['p95_qerror'])]
    summary_rows.append(row);findings.append('| '+' | '.join(row)+' |')
    mean_wins+=float(best['mean_qerror'])<float(base['mean_qerror'])
    p95_wins+=min(float(csv_rows[ds,s]['p95_qerror']) for s in STRATEGIES[2:])<float(base['p95_qerror'])
    classical_wins+=float(best['mean_qerror'])<float(classic['mean_qerror'])
conclusion=f'At least one adaptation improves mean q-error over classical V-optimal on {classical_wins} of 7 datasets, and over spectral on {mean_wins} of 7. At least one adaptation improves P95 over spectral on {p95_wins} of 7. These are per-dataset, post-hoc descriptive comparisons among four variants, not a claim about one universally best configuration.'
findings+=['',conclusion,'', 'The table chooses an adaptation by mean q-error separately for each dataset; it is not a deployable query-aware selection rule. Feature SSE, serial ordering, boundary coarsening, sampling and CC coverage all affect the results. Small timing differences and near-one q-errors should not be overinterpreted in a single-seed campaign.']
financial_notes=[]
for strategy in ('serial_voptimal','voptimal_profiles','voptimal_profiles_pc1'):
    d=records['financial',strategy]
    tail=sorted(d['rows'],key=lambda r:r['qerror'],reverse=True)[:2]
    financial_notes.append(d['name']+': '+ '; '.join('query '+str(r['index'])+', truth '+str(r['truth'])+', estimate '+fmt(r['estimate']) for r in tail))
findings+=['', 'Financial outliers (zero-based query indices): both queries 8 and 65 have true cardinality zero. Classical and profile-aware serial partitions return positive estimates, inflating the arithmetic mean; the spectral baseline returns zero for both.']+['- '+t for t in financial_notes]
(SOURCE/'findings.md').write_text('\n'.join(findings)+'\n')
story += [PageBreak(),p('Accuracy summary','heading'),p('Best adaptation by mean q-error, selected separately per dataset','small'),Spacer(1,15),
    table(['Dataset','Spectral mean q','Classical mean q','Adaptation','Adapted mean q','Adapted P95 q','Spectral P95 q'],summary_rows,[95,80,80,210,90,90,90]),Spacer(1,16),p(conclusion),
    p('Financial means are dominated by false positives for zero-answer queries 8 and 65. Spectral returns zero for both; classical and profile-aware serial variants return positive estimates. See findings.md for the per-query values.','small'),
    p('Selection in this summary is descriptive and post-hoc. Use the full per-strategy tables to compare a fixed configuration across datasets. Extra features can improve classical V-optimal while still lagging spectral clustering: they do not remove the serial-order constraint.','small')]
def footer(canvas,doc):
    canvas.saveState();canvas.setStrokeColor(colors.HexColor('#D8E3E9'));canvas.line(32,28,PAGE[0]-32,28)
    canvas.setFont('Helvetica',8);canvas.setFillColor(muted)
    canvas.drawString(32,16,'PARTITION COMPARISON  |  Conditional counts + stratified fallback, seed 17')
    canvas.drawRightString(PAGE[0]-32,16,f'{doc.page} / 17');canvas.restoreState()
doc.build(story,onFirstPage=footer,onLaterPages=footer)
(SOURCE/'report.md').write_text('\n'.join(markdown)+'\n')
reader=PdfReader(DEST);assert len(reader.pages)==17,len(reader.pages)
tokens=Counter('\n'.join(page.extract_text() for page in reader.pages).split())
expected=Counter(all_numeric)
assert all(tokens[v]>=n for v,n in expected.items()),[(v,n,tokens[v]) for v,n in expected.items() if tokens[v]<n]
audit=dict(pages=17,strategies=6,datasets=7,metric_rows=42,coverage_rows=42,
    all_formatted_cells_verified=True,p99_qerror_cells=42,p99_method='NumPy linear quantile over all saved per-query q-errors',decimal_places=3,decimal_separator=',',
    csv_sha256=hashlib.sha256((SOURCE/'comparison.csv').read_bytes()).hexdigest(),
    pdf_sha256=hashlib.sha256(DEST.read_bytes()).hexdigest())
(SOURCE/'pdf_validation.json').write_text(json.dumps(audit,indent=2)+'\n')
(SOURCE/'p99_qerror.json').write_text(json.dumps({dataset:{strategy:p99[dataset,strategy] for strategy in STRATEGIES} for dataset in DATASETS},indent=2)+'\n')
print(json.dumps(audit,indent=2))
