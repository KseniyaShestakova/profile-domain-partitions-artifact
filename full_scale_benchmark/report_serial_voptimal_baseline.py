"""Validate and append fresh Serial V-optimal baseline tables to the clean paper.

Preserves the original paper pages and their historical measurement cohorts.
Run with the bundled document Python after serial_voptimal_baseline.py finishes.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds')
LABELS = ('STATS-CEB', 'IMDb 1%', 'Full IMDb', 'Financial', 'TPC-H .01', 'TPC-H .1', 'TPC-DS 1')
COUNTS = (146, 70, 70, 106, 53, 53, 120)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stats(values):
    if not values:
        return dict(mean=None, median=None, p95=None)
    values = sorted(values)
    position = .95 * (len(values) - 1)
    lo = int(position)
    high = min(lo + 1, len(values) - 1)
    return dict(mean=statistics.mean(values), median=statistics.median(values),
                p95=values[lo] + (values[high] - values[lo]) * (position - lo))


def collect(root):
    summaries = []
    audits = []
    for dataset, label, count in zip(DATASETS, LABELS, COUNTS):
        path = root / dataset / 'ours/result.json'
        record = json.loads(path.read_text())
        config = record['configuration']
        assert config['partition_strategy'] == 'serial_voptimal'
        assert config['sampling_strategy'] == 'conditional_budget'
        assert config['seed'] == 17 and config['rows_per_table'] == 8192
        assert len(record['rows']) == count
        assert {r['index'] for r in record['rows']} == set(range(count))
        assert record['stage'] == 'finished'
        metrics = record['metrics']
        synopsis = path.parent / 'synopsis.bin'
        state = synopsis.stat().st_size + Path(str(synopsis) + '.counts').stat().st_size
        assert state == metrics['serialized_state_bytes'] <= config['synopsis_budget_bytes']
        good = [r for r in record['rows'] if r.get('error') is None and r.get('estimate') is not None]
        executed = [r for r in good if len(r.get('end_to_end', [])) == 3 and
                    all(e['status'] == 'ok' for e in r['end_to_end'])]
        phases = {}
        for name, key in [('plan', 'planning_and_estimation_seconds'), ('execution', 'execution_seconds'), ('e2e', 'total_seconds')]:
            phases[name] = stats([1000 * statistics.median(e[key] for e in r['end_to_end']) for r in executed])
        # Compare fresh native estimates/state with the independent SQL/NumPy
        # validation from the completed neighbouring campaign, never its timings.
        reference_path = ROOT / 'full_scale_benchmark/results/historical_partitions_conditional_20261124' / dataset / 'serial_voptimal/result.json'
        reference = json.loads(reference_path.read_text())
        assert reference['status'] == 'complete'
        assert record['workload_sha256'] == reference['workload_sha256']
        assert metrics['native_library_sha256'] == reference['environment']['native_library_sha256']
        assert sha(synopsis) == reference['synopsis_sha256']
        assert sha(str(synopsis) + '.counts') == reference['synopsis_counts_sha256']
        expected = {r['index']: r for r in reference['rows']}
        for row in good:
            old = expected[row['index']]
            assert old['reference_verified']
            assert row['sql'] == old['sql'] and row['truth'] == old['truth']
            assert math.isclose(row['estimate'], old['reference_estimate'], rel_tol=1e-8, abs_tol=1e-6)
            assert row['conditional_coverage'] == old['conditional_coverage']
        audits.append(dict(dataset=dataset, result_sha256=sha(path), synopsis_sha256=sha(synopsis),
                          counts_sha256=sha(str(synopsis) + '.counts'), reference_path=str(reference_path),
                          reference_sha256=sha(reference_path), verified_predictions=len(good),
                          identical_independently_verified_state=True))
        summaries.append(dict(dataset=dataset, label=label, count=count, status=record['status'],
            ce_coverage=len(good), e2e_coverage=len(executed),
            ce=stats([1000*r['estimation_seconds'] for r in good]),
            qerror=stats([r['qerror'] for r in good]),
            prep_native_s=metrics['preprocessing_seconds'], prep_adapter_s=metrics['adapter_build_wall_seconds'],
            state_bytes=state, budget_bytes=config['synopsis_budget_bytes'],
            conditional_atoms=sum(r['conditional_coverage']['summary_atoms'] for r in good),
            total_atoms=sum(r['conditional_coverage']['total_atoms'] for r in good),
            false_zeros=sum(r['truth'] > 0 and r['estimate'] == 0 for r in good), **phases))
    return summaries, audits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', required=True)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    root = Path(args.results).resolve()
    summaries, audits = collect(root)
    (root / 'baseline_summary.json').write_text(json.dumps(summaries, indent=2) + '\n')
    (root / 'validation.json').write_text(json.dumps(audits, indent=2) + '\n')
    columns = ['dataset', 'ce_queries', 'e2e_queries', 'total_queries', 'ce_mean_ms', 'ce_median_ms',
               'prep_native_s', 'prep_adapter_s', 'state_bytes', 'budget_bytes', 'mean_qerror',
               'median_qerror', 'p95_qerror', 'e2e_mean_ms', 'e2e_median_ms', 'e2e_p95_ms']
    with (root / 'comparison.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for s in summaries:
            writer.writerow(dict(dataset=s['dataset'], ce_queries=s['ce_coverage'], e2e_queries=s['e2e_coverage'],
                total_queries=s['count'], ce_mean_ms=s['ce']['mean'], ce_median_ms=s['ce']['median'],
                prep_native_s=s['prep_native_s'], prep_adapter_s=s['prep_adapter_s'], state_bytes=s['state_bytes'],
                budget_bytes=s['budget_bytes'], mean_qerror=s['qerror']['mean'], median_qerror=s['qerror']['median'],
                p95_qerror=s['qerror']['p95'], e2e_mean_ms=s['e2e']['mean'],
                e2e_median_ms=s['e2e']['median'], e2e_p95_ms=s['e2e']['p95']))
    lines = ['# Serial V-optimal (F,F) with conditional counts', '',
             'Fresh, serial measurements under the shared machine lock. K <= 64, 8192 fallback rows/table, '
             'seed 17, historical CC byte caps; one native build, three CE calls after warmup, three executions '
             'per query with 60-second caps. Preprocessing is the first native construction. '
             'Full adapter construction and phase timings are retained in baseline_summary.json. '
             'This is a new timing cohort; do not infer cross-cohort speed-ups.', '',
             '| Dataset | CE/E2E | CE median ms | Prep s | MiB | Mean q | Median q | P95 q | E2E mean ms |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for s in summaries:
        values = [s['label'], f"{s['ce_coverage']}/{s['e2e_coverage']}",
                  *[f'{v:.3f}' if v is not None else '--' for v in
                    (s['ce']['median'], s['prep_native_s'], s['state_bytes']/2**20,
                     s['qerror']['mean'], s['qerror']['median'], s['qerror']['p95'], s['e2e']['mean'])]]
        lines.append('| ' + ' | '.join(values) + ' |')
    lines += ['', 'Each fresh state is byte-identical to the independently SQL-validated conditional-count '
              'state from the preceding partition campaign. Every fresh prediction and atom-coverage count '
              'matches its independent hybrid-factor reference. See validation.json for hashes and provenance.', '',
              'The PDF supplement preserves the original manuscript pages. The original clean PDF remains '
              'in output/pdf/profile_partitions_clean.before_serial_voptimal_20261124.pdf. '
              'The server reproduction manifest continues to describe that original frozen paper; it is not silently refrozen.']
    (root / 'report.md').write_text('\n'.join(lines) + '\n')
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='BodyCompact', fontName='Times-Roman', fontSize=10, leading=12, spaceAfter=7, alignment=TA_LEFT))
    styles.add(ParagraphStyle(name='CaptionCompact', fontName='Times-Bold', fontSize=9, leading=11, spaceAfter=7))
    styles.add(ParagraphStyle(name='HeadingCompact', fontName='Times-Bold', fontSize=16, leading=19, spaceAfter=14))
    body = lambda text: Paragraph(text, styles['BodyCompact'])
    caption = lambda text: Paragraph(text, styles['CaptionCompact'])
    def table(rows, widths):
        t = Table(rows, colWidths=widths, repeatRows=1, hAlign='LEFT')
        t.setStyle(TableStyle([
            ('FONTNAME', (0,0), (-1,-1), 'Times-Roman'), ('FONTSIZE', (0,0), (-1,-1), 8),
            ('FONTNAME', (0,0), (-1,0), 'Times-Bold'), ('ALIGN',(1,0),(-1,-1),'RIGHT'),
            ('VALIGN',(0,0),(-1,-1),'MIDDLE'), ('TOPPADDING',(0,0),(-1,-1),5),
            ('BOTTOMPADDING',(0,0),(-1,-1),5), ('LEFTPADDING',(0,0),(-1,-1),3),
            ('RIGHTPADDING',(0,0),(-1,-1),3), ('LINEABOVE',(0,0),(-1,0),.7,colors.black),
            ('LINEBELOW',(0,0),(-1,0),.4,colors.black), ('LINEBELOW',(0,-1),(-1,-1),.7,colors.black)]))
        return t
    fmt = lambda x: '--' if x is None else f'{x:.3f}'
    story = [Paragraph('Serial V-optimal (F,F) baseline', styles['HeadingCompact']),
        body('Supplement to <i>Profile-Based Domain Partitions for Filtered Join Cardinality Estimation</i>. '
             'Fresh measurements: 24 November 2026. The preceding manuscript pages retain their original results. '
             'This supplement adds the frequency-serial baseline with the same conditional-count estimator backend.'),
        body('<b>Construction.</b> Pool occurrence counts for each shared join-key domain, sort keys by frequency, '
             'and minimize within-bucket frequency squared error with exact weighted one-dimensional dynamic programming. '
             'Use at most 64 nonempty blocks per domain. Equal-frequency ties are split deterministically if necessary. '
             'This replaces the domain partitioner inside our estimator; it is not a reproduction of a complete histogram-based system.'),
        body('<b>Sampling and conditional counts.</b> Seed 17; at most 8,192 block-stratified fallback rows per table. '
             'The existing data-only conditional-summary selection policy uses the same historical Block byte cap per dataset '
             'as the CC experiments. Unsupported atoms use weighted fallback samples. Partitions can alter sampled rows, '
             'summary selection and count coverage. Query answers and test predicates do not enter partition construction.'),
        caption('Table S1. Five-metric baseline: median full-query CE, native preprocessing, deployed state, '
                'q-error (median/P95), and mean E2E. Coverage gives successful CE/E2E queries; all workload queries are attempted.'),
    ]
    rows = [['Dataset', 'CE ms', 'Prep. s', 'MiB', 'q50', 'q95', 'E2E ms', 'CE/E2E']]
    for s in summaries:
        rows.append([s['label'], fmt(s['ce']['median']), fmt(s['prep_native_s']), fmt(s['state_bytes']/2**20),
                     fmt(s['qerror']['median']), fmt(s['qerror']['p95']), fmt(s['e2e']['mean']),
                     f"{s['ce_coverage']}/{s['e2e_coverage']}"])
    story += [table(rows, [89,49,53,53,47,47,65,65]), Spacer(1,12),
        body('<b>Timing scope.</b> Each dataset is freshly loaded and built, with one native construction. '
             'Preprocessing in Table S1 is the first native build, including conditional counts; it excludes source encoding, '
             'input/output and startup. Full adapter construction is reported in Table S3. '
             'CE is the median of three calls after one warmup per query, followed by aggregation across queries. '
             'It includes IR serialization, parsing, query preparation and inference. State charges the packed sample/maps '
             'file and conditional-count sidecar; it is not peak RAM.'),
        body('<b>Isolation and interpretation.</b> The full campaign holds the same exclusive machine lock as the neighbouring '
             'partition campaign and starts only after that campaign releases it. Native builds and prior evidence are unchanged. '
             'These timings form a new single-seed, single-machine cohort. Historical table values are retained; '
             'small cross-cohort latency differences do not establish speed-ups.'), PageBreak(),
        Paragraph('Shared-engine E2E and validation', styles['HeadingCompact']),
        body('The common left-deep dynamic-programming optimizer consumes estimates for connected subqueries. '
             'DuckDB executes the imposed order with join reordering and build/probe swapping disabled. '
             'Three executions per query use a 60-second execution cap each. Each successful count is checked against '
             'the canonical truth, and physical scan order is checked where scans survive simplification. '
             'For each phase, take the per-query median over executions, then aggregate across queries. '
             'E2E is measured planning plus execution; phase quantiles need not sum to E2E quantiles.'),
        caption('Table S2. Shared-engine phases in milliseconds: mean / median / P95 over successful queries.'),
    ]
    rows = [['Dataset','Plan+CE','Execution','E2E','n / total']]
    for s in summaries:
        values = [' / '.join(fmt(s[phase][k]) for k in ('mean','median','p95')) for phase in ('plan','execution','e2e')]
        rows.append([s['label'],*values,f"{s['e2e_coverage']} / {s['count']}"])
    story += [table(rows,[82,113,113,113,47]), Spacer(1,14),
        caption('Table S3. Construction and conditional-count coverage. Adapter time includes source encoding, '
                'native build, serialization and persistent-session loading; executor ingestion is excluded.'),
    ]
    rows = [['Dataset','Adapter s','State MiB','Cap MiB','CC atoms / atoms','False zeros']]
    for s in summaries:
        rows.append([s['label'],fmt(s['prep_adapter_s']),fmt(s['state_bytes']/2**20),fmt(s['budget_bytes']/2**20),
                     f"{s['conditional_atoms']} / {s['total_atoms']}",str(s['false_zeros'])])
    story += [table(rows,[89,75,70,70,104,60]), Spacer(1,14),
        body('<b>Accuracy checks.</b> Q-error floors both estimate and truth at one; P95 uses linear interpolation. '
             'Every fresh estimate and its conditional-count coverage are compared with the independent NumPy hybrid-factor '
             'reference from the completed partition campaign. Fresh sample/map and count files must match its independently '
             'SQL-validated state byte for byte. Source SQL, truths, workload hashes and native-library hashes must agree. '
             'Prior predictions and timings do not supply the fresh CE/E2E measurements.'),
        body('<b>Evidence.</b> Per-query estimates, raw CE and execution repetitions, selected plans, physical-order checks, '
             'native stages, state files and configuration are retained under '
             '<font name="Courier" size="8">full_scale_benchmark/results/<br/>serial_voptimal_baseline_20261124/</font>. '
             'The summary and validation JSON files record all aggregates, evidence hashes and reference checks. '
             'The original clean PDF is preserved alongside the updated document with the suffix '
             '<font name="Courier" size="8">before_serial_voptimal_20261124.pdf</font>.'),
    ]
    addendum = root / 'serial_voptimal_addendum.pdf'
    def footer(canvas, doc):
        canvas.setFont('Times-Roman',8)
        canvas.drawString(42,30,'Serial V-optimal (F,F) + conditional counts | 24 November 2026')
        canvas.drawRightString(570,30,'S' + str(doc.page))
    SimpleDocTemplate(str(addendum), pagesize=(612,792), rightMargin=42,leftMargin=42,
                      topMargin=42,bottomMargin=45).build(story,onFirstPage=footer,onLaterPages=footer)
    assert len(PdfReader(addendum).pages) == 2, 'Supplement overflow; inspect and fix layout'
    paper_input = json.loads((root / 'paper_input.json').read_text())
    original = Path(paper_input['backup'])
    assert sha(original) == paper_input['sha256']
    writer = PdfWriter()
    writer.append(original)
    writer.append(addendum)
    writer.add_metadata({'/Title':'Profile-Based Domain Partitions for Filtered Join Cardinality Estimation',
                         '/Subject':'Original clean paper with Serial V-optimal (F,F) conditional-count baseline supplement'})
    candidate = root / 'profile_partitions_clean.with_serial_voptimal.pdf'
    with candidate.open('wb') as stream:
        writer.write(stream)
    original_pdf, candidate_pdf = PdfReader(original), PdfReader(candidate)
    for before, after in zip(original_pdf.pages, candidate_pdf.pages):
        assert before.extract_text() == after.extract_text()
    assert len(candidate_pdf.pages) == len(original_pdf.pages) + 2
    if args.publish:
        target = Path(paper_input['path'])
        assert sha(target) == paper_input['sha256'], 'Paper changed in another chat; reconcile before publishing'
        target.write_bytes(candidate.read_bytes())
    print(json.dumps(dict(candidate=str(candidate),pages=len(candidate_pdf.pages),
                          ce_queries=sum(s['ce_coverage'] for s in summaries),
                          e2e_queries=sum(s['e2e_coverage'] for s in summaries), published=args.publish)))


if __name__ == '__main__':
    main()
