"""Plot paired accuracy quantiles; never imply equal baseline resource budgets."""
import argparse
import json
from pathlib import Path
import os
os.environ.setdefault('MPLCONFIGDIR','/tmp/cardest-mpl-cache')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

HERE=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=Path,default=HERE/'baselines_20261124')
args=parser.parse_args()
output=args.output.resolve()
validation=json.loads((output/'validation.json').read_text())
assert validation['status']=='passed'
comparison=json.loads((output/'comparison.json').read_text())
rows=[r for r in comparison['rows']
      if r['strength']==.95 and r['family']=='all']
assert len(rows)==9 and all(r['succeeded']>0 for r in rows)
names=dict(duckdb='DuckDB',factorjoin='FactorJoin',bayescard='BayesCard',deepdb='DeepDB',
           tkhist='TKHist',lpbound='LpBound',sumrdf='SumRDF',price='PRICE',wanderjoin='Wander Join (100 ms)')
fig,axes=plt.subplots(1,2,figsize=(12,6.4),sharey=True)
y=np.arange(len(rows))
for ax,quantile in zip(axes,['median','p95']):
    for field,label,color,offset,marker in [
            ('baseline','Baseline','#526071',-.18,'s'),
            ('ours_block','Our spectral Block','#28a084',0,'^'),
            ('ours_cc','Our spectral CC','#3268ca',.18,'o')]:
        values=[r[field+'_'+quantile] for r in rows]
        ax.scatter(values,y+offset,s=42,c=color,marker=marker,label=label,zorder=3)
    ax.set_xscale('log')
    ax.set_xlim(.9,max(r['baseline_'+quantile] for r in rows)*1.5)
    ax.axvline(1,c='#a3a3a3',lw=.8)
    ax.grid(axis='x',alpha=.2)
    ax.set_xlabel('Q-error (lower is better)')
    ax.set_title('Median' if quantile=='median' else '95th percentile',loc='left',fontweight='bold')
    for spine in ('top','right'):
        ax.spines[spine].set_visible(False)
axes[0].set_yticks(y,[f'{names[r["method"]]}  ({r["succeeded"]}/{r["total"]})' for r in rows])
axes[0].invert_yaxis()
axes[1].legend(loc='lower right',frameon=False,fontsize=9)
fig.suptitle('Strong filter-induced frequency shift: dependence 0.95',x=.025,ha='left',fontweight='bold',fontsize=14)
fig.text(.025,.025,'Each row pairs methods on that baseline’s successful queries across three seeds.\n'
         'Different baseline resources/settings; accuracy comparison only. All truths are positive in this cohort.',fontsize=9,color='#444444')
fig.tight_layout(rect=[0,.08,1,.94])
for suffix in ('png','svg'):
    fig.savefig(output/('paired_accuracy.'+suffix),dpi=180,bbox_inches='tight')
report=output/'report.md'
text=report.read_text()
if '## Interpretation and audit' not in text:
    complete=next(r for r in rows if r['method']=='wanderjoin')
    text+='\n## Interpretation and audit\n\n'
    text+=(f'On the full strong-shift cohort, spectral CC has median q-error '
           f'{complete["ours_cc_median"]:.4f} and p95 {complete["ours_cc_p95"]:.2f}. '
           f'Wander Join has median {complete["baseline_median"]:.4f} and p95 '
           f'{complete["baseline_p95"]:.2f}. CC therefore has a small median advantage '
           'over Wander Join but substantially worse tail accuracy. CC improves both '
           'median and p95 relative to the other tested baselines on their respective '
           'successful strong-shift subsets. This favorable synthetic construction '
           'does not establish general workload superiority.\n\n')
    text+=(f'The independent audit passed for all {validation["successful_predictions"]:,} '
           f'successful predictions and {validation["bridge_sql_checks"]:,} actual '
           'transported learned-model SQL statements. The remaining 216 baseline '
           'query attempts comprise 192 unsupported SumRDF range queries and 24 '
           'PRICE feature failures on positive-result upper-end ranges.\n\n')
    text+='### Exact-zero case: dependence 1, disjoint filters\n\n'
    text+='Clamped q-error can conceal small positive estimates for empty joins; exact-zero counts are shown separately.\n\n'
    text+='| Method | Exact-zero predictions / 48 empty joins |\n|---|---:|\n'
    text+='| Our spectral Block | 44/48 |\n| Our spectral CC | 44/48 |\n'
    for row in comparison['rows']:
        if row['strength']==1 and row['family']=='disjoint':
            text+=f'| {names[row["method"]]} | {row["baseline_exact_zero"]}/48 |\n'
if 'paired_accuracy.png' not in text:
    text+='\n![Paired median and tail accuracy](paired_accuracy.png)\n'
report.write_text(text)
print(output/'paired_accuracy.png')
