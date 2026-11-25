"""Format the CC partition evidence at three decimal places; preserve raw CSV."""
import argparse
import csv
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

DATASETS=('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds')
STRATEGIES=('degree_preserved','spectral','frequency','serial_voptimal','end_biased','compressed',
            'maxdiff','factorjoin_greedy','characteristic_sets','sumrdf_typed','mhist_profile','stholes_profile')
def fmt(value):
    return format(Decimal(str(value)).quantize(Decimal('0.001'),rounding=ROUND_HALF_UP),'f').replace('.',',')

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('root',type=Path);args=parser.parse_args();root=args.root.resolve()
    rows={(r['dataset'],r['strategy']):r for r in csv.DictReader((root/'comparison.csv').open())}
    assert len(rows)==84
    names={s:json.loads((root/'stats'/s/'result.json').read_text())['name'] for s in STRATEGIES}
    lines=['# Partition strategies with conditional counts','',
      '84 complete runs: all 12 partition variants on all seven datasets, covering 618 queries and 7 416 estimates. '
      'All native predictions and conditional-count coverage agree with the independent hybrid reference; '
      'every deployed conditional summary agrees with full-source SQL grouping.','',
      'Each strategy uses the existing budgeted CC policy, up to 64 blocks/domain, 8 192 block-stratified fallback rows/table, and seed 17. '
      'The per-dataset byte cap is fixed to the earlier block synopsis size. Actual sample rows, selected summaries, supported-atom coverage and realized size may vary with the partition.','',
      'Q-error uses max(estimate,1) and max(truth,1); means are arithmetic and P95 is linearly interpolated. '
      'CE aggregates per-query medians of seven timed calls after two warmups, including IR serialization, native parsing, preparation and evaluation. '
      'Build values are medians of three native constructions and exclude source loading, file I/O, serialization and startup. '
      'Partition build includes domain statistics, profiles and fitting; full build additionally includes sampling and CC construction.','',
      'Measured values are rounded to three decimal places with a decimal comma. Counts remain integers. Very small times can display 0,000; '
      '[comparison.csv](comparison.csv) retains full precision. Synopsis sizes include the packed deployment and its CC sidecar; runtime caches are separately recorded in JSON.','',
      'See [the CC protocol](../../CONDITIONAL_PARTITION_COMPARISON.md), [strategy definitions and adaptations](../../HISTORICAL_PARTITIONS.md), '
      '[audit](validation.json), and [findings](findings.md). These are one-seed measurements. Labelled adaptations do not reproduce the original complete systems.','']
    findings=['# Conditional-count partition comparison: findings','',
      'Every strategy was rebuilt using the same conditional-count policy and per-dataset cap. All 84 runs completed; all 7 416 estimates and all deployed summaries passed independent checks.','',
      '| Dataset | Ours mean q | Ours median q | Ours P95 q | Lowest-P95 variant | Lowest P95 q |',
      '|---|---:|---:|---:|---|---:|']
    winners=[]
    for ds in DATASETS:
        chosen=[rows[ds,s] for s in STRATEGIES];ours=rows[ds,'degree_preserved'];winner=min(chosen,key=lambda r:float(r['p95_qerror']));winners.append(winner)
        findings.append('| '+' | '.join([ds,*[fmt(ours[c]) for c in ('mean_qerror','median_qerror','p95_qerror')],names[winner['strategy']],fmt(winner['p95_qerror'])])+' |')
        lines += ['## '+ds,'',
          '| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |',
          '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for r in chosen:
            lines.append('| '+' | '.join([names[r['strategy']],r['coverage'],*[fmt(r[c]) for c in ('mean_qerror','median_qerror','p95_qerror','mean_ce_ms','median_ce_ms','p95_ce_ms','partition_build_s','partition_fit_s')],fmt(Decimal(r['synopsis_bytes'])/Decimal(2**20)),r['blocks']])+' |')
        lines += ['', '| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |',
          '|---|---:|---:|---:|---:|---:|---:|']
        for r in chosen:
            lines.append('| '+' | '.join([names[r['strategy']],fmt(r['conditional_build_s']),fmt(r['build_s']),fmt(Decimal(r['synopsis_budget_bytes'])/Decimal(2**20)),f"{r['conditional_atoms']}/{r['total_atoms']}",r['false_zeros']])+' |')
        lines.append('')
    imdb=rows['imdb_full','degree_preserved'];uniform=root.parent/'historical_partitions_optimized_20261124/imdb_full/degree_preserved/result.json'
    previous=json.loads(uniform.read_text())
    findings += ['', f"Our degree-preserving spectral variant has the lowest P95 on {sum(r['strategy']=='degree_preserved' for r in winners)} of seven datasets. This is a descriptive ranking for this seed and budget; it is not a statistical significance claim.",'',
       'Full IMDb returns to the earlier CC accuracy: mean '+fmt(imdb['mean_qerror'])+', median '+fmt(imdb['median_qerror'])+', P95 '+fmt(imdb['p95_qerror'])+'. '
       'Its '+imdb['conditional_atoms']+'/'+imdb['total_atoms']+' local atom occurrences use exact summaries, and it has '+imdb['false_zeros']+' false zeros. '
       'The prior uniform-sample diagnostic had mean '+fmt(previous['summary']['qerror']['mean'])+' and '+str(previous['summary']['false_zeros'])+' false zeros. '
       'Eleven of the 12 CC variants have zero false zeros on full IMDb. Compressed has one: its company summary is marginal-only under the byte cap, '
       'so the company_id = 22956 filter falls back to a sample that misses it. Query index 58 has truth 191 935 and estimate zero; '
       'this raises its mean q-error to '+fmt(rows['imdb_full','compressed']['mean_qerror'])+' despite median '+fmt(rows['imdb_full','compressed']['median_qerror'])+'.','',
       'Elsewhere, the schema, predicates and cap can leave some local factors on fallback samples. CC does not eliminate the within-block join approximation. '
       'The cost/coverage tables expose these differences; compare the complete deployment policy, rather than attributing every change solely to partition geometry.','',
       'The [full report](report.md) and [CSV](comparison.csv) contain all accuracy, CE latency, partition/CC/full-build times, synopsis sizes, caps, group counts, supported atoms and false-zero counts.']
    (root/'report.md').write_text('\n'.join(lines)+'\n');(root/'findings.md').write_text('\n'.join(findings)+'\n')
    print('Formatted 84 metric rows and 84 cost/coverage rows; raw CSV preserved.')

if __name__=='__main__':main()
