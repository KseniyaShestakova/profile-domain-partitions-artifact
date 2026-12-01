"""Add the audited fixed-SKEW eleven-strategy comparison to manuscript Table 4."""
from decimal import Decimal,ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/profile_partitions_clean_source'
RESULTS=ROOT/'skew2_study/partitions_20261126'
START='% SKEW_PARTITION_ROWS_START';END='% SKEW_PARTITION_ROWS_END'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def fmt(value):return format(Decimal(str(value)).quantize(Decimal('.001'),rounding=ROUND_HALF_UP),'f')
def apply():
    audit=json.loads((RESULTS/'validation.json').read_text());assert audit['status']=='passed'
    rows=json.loads((RESULTS/'statistics.json').read_text())['rows']
    assert len(rows)==11 and audit['query_estimates']==704
    for check in audit['checks']:assert sha(RESULTS/check['strategy']/'result.json')==check['result_sha256']
    backup=OUT/'before_skew_partitions_20261126'
    if not backup.exists():
        backup.mkdir()
        for name in ['main.tex','cc_partition_accuracy_tables.tex','cc_partition_cost_tables.tex',
                     'accuracy_tables.tex','skew_generation.tex','README.md','main.aux']:
            shutil.copy2(OUT/name,backup/name)
        shutil.copy2(OUT.parent/'profile_partitions_clean.pdf',backup/'paper.pdf')
    table=(OUT/'cc_partition_accuracy_tables.tex').read_text()
    panel='\n'.join([START,r'\midrule',r'\multicolumn{6}{l}{\textbf{SKEW (64 queries)}}\\*',r'\midrule',
        *[' & '.join([r['name'],*[fmt(r[k]) for k in ['mean_ce_ms','mean_qerror','median_qerror','p95_qerror','p99_qerror']]])+r' \\' for r in rows],END])+'\n'
    if START in table:
        before,remaining=table.split(START,1);table=before+panel+remaining.split(END,1)[1].lstrip('\n')
    else:
        assert table.count(r'\bottomrule')==1
        table=table.replace(r'\bottomrule',panel+r'\bottomrule')
    table=table.replace('Real-data configurations; TPC results','Real-data configurations and SKEW; TPC results')
    original=(backup/'cc_partition_accuracy_tables.tex').read_text()
    stripped=table.split(START)[0]+table.split(END)[1].lstrip('\n')
    assert [l for l in stripped.splitlines() if ' & ' in l]==[l for l in original.splitlines() if ' & ' in l]
    (OUT/'cc_partition_accuracy_tables.tex').write_text(table)
    main=(OUT/'main.tex').read_text()
    original_sentence=('Tables~\\ref{tab:cc-partition-accuracy} and~\\ref{tab:cc-partition-cost} in this section compare eleven partitioners '
        'inside CC on three real-data workloads (33 runs, 3,542 estimates).')
    replacement=('Table~\\ref{tab:cc-partition-accuracy} compares eleven partitioners inside CC on three real-data workloads and SKEW '
        '(44 runs, 4,246 estimates). Table~\\ref{tab:cc-partition-cost} retains construction and state measurements for the three '
        'real-data workloads (33 runs).')
    assert original_sentence in main or 'Table~\\ref{tab:cc-partition-accuracy} compares eleven partitioners inside CC on three real-data workloads and SKEW' in main
    main=main.replace(original_sentence,replacement)
    marker='% SKEW_PARTITION_PROTOCOL_START'
    if marker not in main:
        anchor='% CC_PARTITION_COMPARISON_END';assert main.count(anchor)==1
        text=(marker+'\n'+
            r'SKEW adds a fresh 26 November 2026 cohort with the same eleven displayed strategies, unchanged compiled partitioners, '
            r'three native builds, two CE warmups and seven timed calls/query. All strategies share its 885,573-byte cap, derived '
            r'from the saved 8,192-row Spectral Block construction. Every deployed summary is checked against full-source SQL '
            r'and all 704 estimates and supported-atom counts against independent factor evaluation. '
            r'Table~\ref{tab:cc-partition-accuracy} includes IR serialization and native inference, excluding the common SQL frontend; '
            r'its q-error quantiles use one value per query. The SKEW panel of Table~\ref{tab:accuracy-skew} instead includes SQL parsing '
            r'and pools repeated observations, so its timing and percentile aggregation differ. '
            r'On SKEW, degree-preserving spectral gives mean/median/P95/P99 q-errors 1.336/1.009/4.073/5.988. '
            r'The other strategies have P95 at least 44.706 and P99 at least 182.447; mean CE is approximately 0.010 ms '
            r'for every strategy. This remains a fixed-seed pipeline comparison, not a multi-seed robustness result.'+'\n'+
            '% SKEW_PARTITION_PROTOCOL_END\n')
        main=main.replace(anchor,text+anchor)
    (OUT/'main.tex').write_text(main)
    assert sha(OUT/'cc_partition_cost_tables.tex')==sha(backup/'cc_partition_cost_tables.tex')
    assert sha(OUT/'accuracy_tables.tex')==sha(backup/'accuracy_tables.tex')
    result=dict(status='source_values_verified',strategies=11,new_rows=11,new_numeric_cells=55,new_query_estimates=704,
        validation_sha256=sha(RESULTS/'validation.json'),rows=rows,original_table4_numeric_rows_unchanged=True,
        table3_unchanged=True,table5_unchanged=True,source_hashes={c['strategy']:c['result_sha256'] for c in audit['checks']},
        updated_files={name:sha(OUT/name) for name in ['main.tex','cc_partition_accuracy_tables.tex']})
    (OUT/'skew_partition_integration_audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print('Added eleven SKEW rows to Table 4; previous rows and Tables 3/5 are unchanged')


if __name__=='__main__':apply()
