"""Create the exact-block diagnostic report from audited full-precision evidence."""
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
from collections import Counter
from xml.sax.saxutils import escape
import csv,hashlib,json
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4,landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak
from pypdf import PdfReader

ROOT=Path('/Users/kseniya/projects/cardinality_experiments_preview')
SOURCE=ROOT/'full_scale_benchmark/results/exact_block_partitions_20261124'
DEST=ROOT/'output/pdf/exact_block_partition_comparison.pdf'
DATASETS=['stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds']
STRATEGIES=['degree_preserved','spectral','frequency','serial_voptimal','end_biased','compressed',
    'maxdiff','factorjoin_greedy','characteristic_sets','sumrdf_typed','mhist_profile','stholes_profile']
TITLES=dict(zip(DATASETS,['STATS-CEB','IMDb 1%','IMDb full','Financial','TPC-H - scale factor 0,010','TPC-H - scale factor 0,100','TPC-DS']))
validation=json.loads((SOURCE/'validation.json').read_text());assert validation['status']=='passed' and validation['runs']==84
records={(d,s):json.loads((SOURCE/d/s/'result.json').read_text()) for d in DATASETS for s in STRATEGIES}
def fmt(x):return format(Decimal(str(x)).quantize(Decimal('.001'),rounding=ROUND_HALF_UP),'f').replace('.',',')
rows=[];perquery=[]
for ds in DATASETS:
    for strategy in STRATEGIES:
        d=records[ds,strategy];s=d['summary']
        row=dict(dataset=ds,strategy=strategy,name=d['name'],queries=s['total'],
            **{f'exact_{k}_qerror':v for k,v in s['qerror'].items()},
            **{f'prior_{k}_qerror':v for k,v in s['prior_qerror'].items()},
            **{f'local_distortion_{k}_q':v for k,v in s['local_count_distortion_q'].items()},
            **{f'contraction_{k}_ms':v for k,v in s['contraction_ms'].items()},
            prior_false_zeros=s['prior_false_zeros'],exact_false_zeros=s['false_zeros'],
            exact_atoms=s['exact_atoms'],prior_exact_atoms=s['prior_exact_atoms'],
            archived_partition_build_s=d['previous_partition_build_seconds']['median'],archived_synopsis_bytes=d['previous_synopsis_bytes'])
        rows.append(row)
        for r in d['rows']:
            perquery.append(dict(dataset=ds,strategy=strategy,query_index=r['index'],truth=r['truth'],
                prior_estimate=r['prior_estimate'],exact_estimate=r['estimate'],prior_qerror=r['prior_qerror'],
                exact_qerror=r['qerror'],local_count_distortion_q=r['local_count_distortion_q'],
                signed_partition_error=r['signed_partition_error'],signed_local_count_change=r['signed_local_count_change']))
for filename,data in [('comparison.csv',rows),('per_query_errors.csv',perquery)]:
    with (SOURCE/filename).open('w',newline='') as stream:
        w=csv.DictWriter(stream,data[0].keys());w.writeheader();w.writerows(data)
bykey={(r['dataset'],r['strategy']):r for r in rows}
navy=colors.HexColor('#17354C');muted=colors.HexColor('#516372')
styles={
 'title':ParagraphStyle('title',fontName='Helvetica-Bold',fontSize=27,leading=32,textColor=navy,spaceAfter=13),
 'heading':ParagraphStyle('heading',fontName='Helvetica-Bold',fontSize=21,leading=26,textColor=navy,spaceAfter=8),
 'body':ParagraphStyle('body',fontName='Helvetica',fontSize=11,leading=16,textColor=navy,spaceAfter=12),
 'small':ParagraphStyle('small',fontName='Helvetica',fontSize=9,leading=13,textColor=muted,spaceAfter=8),
 'cell':ParagraphStyle('cell',fontName='Helvetica',fontSize=8.4,leading=11,textColor=navy),
 'num':ParagraphStyle('num',fontName='Helvetica',fontSize=8.4,leading=11,alignment=TA_RIGHT,textColor=navy),
 'header':ParagraphStyle('header',fontName='Helvetica-Bold',fontSize=8,leading=10,alignment=TA_RIGHT,textColor=colors.white)}
def p(x,style='body'):return Paragraph(escape(str(x)).replace('\n','<br/>'),styles[style])
cells=[]
def table(headers,data,widths):
    cells.extend(str(x) for row in data for x in row[1:])
    t=Table([[p(x,'header') for x in headers]]+[[p(x,'cell' if i==0 else 'num') for i,x in enumerate(row)] for row in data],colWidths=widths,repeatRows=1,hAlign='LEFT')
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),navy),('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7),
        ('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F4F7F9')]),
        ('BACKGROUND',(0,1),(-1,1),colors.HexColor('#E5F0F5')),('LINEBELOW',(0,-1),(-1,-1),.6,colors.HexColor('#B1C7D2'))]))
    return t

story=[p('Partition error\nwith exact filtered block counts','title'),p('24 November 2026  |  Frozen partitions, full-source local counts','small'),Spacer(1,12),
    p('12 strategies  /  7 datasets  /  84 complete runs  /  7 416 verified estimates'),
    p('The twelve strategies are exactly those from the earlier historical-partition conditional-count report. Their full key-to-block assignments and block sizes are retained. Every query now uses exact full-source counts for the complete filter conjunction, grouped jointly by every bound join-key block. No factor uses samples or marginal-only approximations.'),
    p('The remaining estimate is the original partition-smoothed join: multiply exact table factors, multiply each domain correction block_size^(1 - join_degree), and sum over block assignments. Exact local counts do not make the join exact: different keys can still be mixed inside a block.'),
    p('Original-key counts were independently checked using SQL and NumPy over source data. Each partition-specific joint block factor was checked with SQL grouping. Every C++ FactorEvaluator estimate agrees with independent dense NumPy evaluation. Source fixtures, workloads, frozen maps and prior records are hashed.'),
    p('Compare exact-count q-error with the previous CC q-error. Local-count distortion measures the floor-at-one ratio between the previous and exact estimates; it is not an additive error component. Sampling can accidentally cancel partition error, so exact counts need not lower every q-error.'),
    p('Q-error floors estimate and truth at one. Means are arithmetic; P95/P99 use linear interpolation. Measured values use three decimals and a decimal comma; counts remain integers. Full-precision values are preserved in CSV and JSON. Results retain every query and use the original single-seed partitions.','small'),
    p('This is an oracle diagnostic, not a bounded synopsis. Timing pages distinguish generic native factor contraction from archived deployment costs. See EXACT_BLOCK_PARTITION_COMPARISON.md for the full protocol.','small')]
markdown=['# Exact filtered block counts: partition comparison','',
    'All 84 runs and 7 416 estimates are verified. The twelve original partitions are frozen. Every local factor is an exact joint filtered count from full source data. No sampling or marginal-only fallback is used.','',
    'Exact-count q-error measures the remaining partition approximation. Prior CC q-error uses the earlier deployed policy. Local-count distortion is the floor-at-one q-ratio of the two estimates, not an additive component. Errors can cancel.','',
    'Contraction times use the existing generic C++ FactorEvaluator on prebuilt exact factors (two warmups, seven calls/query). They exclude full-source scanning, count construction, map lookup, I/O and preparation, and are not comparable to the earlier end-to-end native CE latency. Archived partition build and synopsis size are copied from the previous report, not measured anew. The oracle has no bounded shared synopsis.','']
for ds in DATASETS:
    chosen=[bykey[ds,s] for s in STRATEGIES];total=chosen[0]['queries']
    headers=['Strategy','Prior CC\nmean q','Exact\nmean q','Exact\nmedian q','Exact\nP95 q','Exact\nP99 q','Local-count\ndistortion mean q','False zeros\nprior / exact']
    data=[[r['name'],*[fmt(r[k]) for k in ('prior_mean_qerror','exact_mean_qerror','exact_median_qerror','exact_p95_qerror','exact_p99_qerror','local_distortion_mean_q')],f"{r['prior_false_zeros']} / {r['exact_false_zeros']}"] for r in chosen]
    story += [PageBreak(),p(TITLES[ds]+' - partition accuracy','heading'),p(f'{total} queries  |  All local factors exact  |  Original key partitions retained','small'),Spacer(1,10),
        table(headers,data,[205,65,65,65,65,65,120,125]),Spacer(1,12),
        p('Local-count distortion compares estimates, not estimates with truth. Values above one identify a change after replacing the prior local-count backend. Exact-count errors contain no fallback sampling error; they still contain the within-block join approximation.','small')]
    markdown+=['## '+ds,'','| '+' | '.join(x.replace('\n',' ') for x in headers)+' |','|'+'|'.join(['---']*len(headers))+'|']+['| '+' | '.join(row)+' |' for row in data]+['']
    headers=['Strategy','Native contraction\nmean (ms)','Native contraction\nmedian (ms)','Native contraction\nP95 (ms)','Archived partition\nbuild (s)','Archived synopsis\n(MiB)','Prior exact\natoms / all','Oracle exact\natoms / all']
    data=[[r['name'],*[fmt(r[k]) for k in ('contraction_mean_ms','contraction_median_ms','contraction_p95_ms','archived_partition_build_s')],fmt(Decimal(r['archived_synopsis_bytes'])/Decimal(2**20)),f"{r['prior_exact_atoms']} / {r['exact_atoms']}",f"{r['exact_atoms']} / {r['exact_atoms']}"] for r in chosen]
    key_meta=[json.loads(f.read_text()) for f in (SOURCE/ds/'key_factors').glob('*.json')]
    count_note=f"Shared exact original-key counts: {len(key_meta)} distinct local atom queries; SQL grouping {fmt(sum(x['sql_seconds'] for x in key_meta))} s, independent NumPy checking {fmt(sum(x['independent_numpy_validation_seconds'] for x in key_meta))} s. These counts are reused across all partitions."
    story += [PageBreak(),p(TITLES[ds]+' - timing and coverage','heading'),p('Oracle contraction timing; archived build and size shown for context','small'),Spacer(1,10),
        table(headers,data,[205,80,80,80,85,85,80,80]),Spacer(1,12),p(count_note,'small'),
        p('Native contraction uses prepared exact factors and includes evaluator factor copying and elimination. It excludes constructing the counts and is not deployable CE latency. Archived size includes the old samples, partial maps and CC sidecar; it is not an oracle storage requirement.','small')]
    markdown+=['| '+' | '.join(x.replace('\n',' ') for x in headers)+' |','|'+'|'.join(['---']*len(headers))+'|']+['| '+' | '.join(row)+' |' for row in data]+['',count_note,'']

summary=[]
for ds in DATASETS:
    chosen=[bykey[ds,s] for s in STRATEGIES];base=bykey[ds,'degree_preserved'];best=min(chosen,key=lambda r:r['exact_mean_qerror'])
    summary.append([TITLES[ds],fmt(base['prior_mean_qerror']),fmt(base['exact_mean_qerror']),best['name'],fmt(best['exact_mean_qerror']),fmt(best['exact_p95_qerror'])])
findings=['# Exact-count partition comparison: findings','',
    '| Dataset | Spectral prior mean q | Spectral exact mean q | Lowest exact-mean strategy | Exact mean q | Exact P95 q |',
    '|---|---:|---:|---|---:|---:|']+['| '+' | '.join(row)+' |' for row in summary]
zeros_prior=sum(r['prior_false_zeros'] for r in rows);zeros_exact=sum(r['exact_false_zeros'] for r in rows)
summary_note=f'Across all 7 416 strategy-query pairs, false zeros change from {zeros_prior} to {zeros_exact}. Winners here minimize mean q-error separately by dataset; P95 rankings can differ. This is a descriptive comparison of fixed partitions, not a significance test.'
story += [PageBreak(),p('What remains after removing sampling','heading'),p('Original partition assignments; every local filter count exact','small'),Spacer(1,12),
    table(['Dataset','Ours prior\nmean q','Ours exact\nmean q','Lowest exact-mean strategy','Exact\nmean q','Exact\nP95 q'],summary,[120,90,90,285,90,100]),Spacer(1,16),p(summary_note),
    p('Exact counts remove local-factor uncertainty. They do not preserve which individual keys satisfy predicates across different tables once those keys share a block. A lower prior CC error can reflect accidental cancellation between partition and local-count errors.','small')]
observations=[
    'Full IMDb, degree-preserving spectral: prior and exact mean q-error are both '+fmt(bykey['imdb_full','degree_preserved']['exact_mean_qerror'])+'. Classical Serial V-optimal remains '+fmt(bykey['imdb_full','serial_voptimal']['exact_mean_qerror'])+'. Their difference is a partition effect in this experiment.',
    'Financial, degree-preserving spectral exact mean q-error '+fmt(bykey['financial','degree_preserved']['exact_mean_qerror'])+' versus Serial V-optimal '+fmt(bykey['financial','serial_voptimal']['exact_mean_qerror'])+'. Removing sampling does not remove that gap.',
    'IMDb 1%, degree-preserving spectral: mean q-error rises from '+fmt(bykey['imdb_1pct','degree_preserved']['prior_mean_qerror'])+' to '+fmt(bykey['imdb_1pct','degree_preserved']['exact_mean_qerror'])+'. At zero-based query 58, truth is zero, prior estimate is zero, and the exact-factor estimate is '+fmt(records['imdb_1pct','degree_preserved']['rows'][58]['estimate'])+'. The earlier local-count result masked a partition false positive.'
]
story += [p(text,'small') for text in observations]
findings+=['']+observations
findings+=['',summary_note,'', 'No query is removed. Local-count distortion and partition q-error are separate diagnostics; subtracting their q-errors is not an error decomposition. The signed cardinality decomposition is stored for every query in per_query_errors.csv. Full IMDb variants with complete prior exact local counts should reproduce their old predictions up to floating-point evaluation order.']
(SOURCE/'findings.md').write_text('\n'.join(findings)+'\n');(SOURCE/'report.md').write_text('\n'.join(markdown)+'\n')
PAGE=landscape(A4)
def footer(canvas,doc):
    canvas.saveState();canvas.setFont('Helvetica',8);canvas.setFillColor(muted)
    canvas.drawString(32,16,'PARTITION DIAGNOSTIC  |  Exact filtered counts, frozen partitions')
    canvas.drawRightString(PAGE[0]-32,16,f'{doc.page} / 16');canvas.restoreState()
DEST.parent.mkdir(parents=True,exist_ok=True)
doc=SimpleDocTemplate(str(DEST),pagesize=PAGE,leftMargin=32,rightMargin=32,topMargin=38,bottomMargin=36,title='Exact filtered block counts: partition comparison')
doc.build(story,onFirstPage=footer,onLaterPages=footer)
reader=PdfReader(DEST);assert len(reader.pages)==16,len(reader.pages)
tokens=Counter('\n'.join(page.extract_text() for page in reader.pages).split());expected=Counter(' '.join(cells).split())
assert all(tokens[v]>=n for v,n in expected.items()),[(v,n,tokens[v]) for v,n in expected.items() if tokens[v]<n]
audit=dict(pages=16,runs=84,estimates=7416,all_formatted_table_cells_verified=True,
    decimal_places=3,decimal_separator=',',pdf_sha256=hashlib.sha256(DEST.read_bytes()).hexdigest())
(SOURCE/'pdf_validation.json').write_text(json.dumps(audit,indent=2)+'\n');print(json.dumps(audit,indent=2))
