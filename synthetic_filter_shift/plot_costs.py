"""Static accuracy/latency and retained-state plots from validated observations."""
import argparse
import json
import os
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR','/tmp/cardest-mpl-cache')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

HERE=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=Path,default=HERE/'costs_20261124_v2')
args=parser.parse_args();output=args.output.resolve()
validation=json.loads((output/'validation.json').read_text());assert validation['status']=='passed'
all_rows=json.loads((output/'comparison.json').read_text())['rows']
rows=[r for r in all_rows if r['strength']==.95]
lookup={(r['method'],r['budget_ms'],r['policy']):r for r in rows}
cc=lookup['spectral_cc',None,'single_call'];block=lookup['spectral_block',None,'single_call']
wj=[lookup['wanderjoin',budget,'single_call'] for budget in (1,10,100)]
ensembles=[lookup['wanderjoin',budget,'median_of_three'] for budget in (1,10,100)]
names=dict(spectral_block='Our spectral Block',spectral_cc='Our spectral CC',duckdb='DuckDB',
    factorjoin='FactorJoin',bayescard='BayesCard',deepdb='DeepDB',tkhist='TKHist',lpbound='LpBound',
    sumrdf='SumRDF',price='PRICE',wanderjoin='Wander Join')
fig,axes=plt.subplots(1,2,figsize=(13,6))
for ax,metric,title in zip(axes,['qerror_median','qerror_p95'],['Median error','95th-percentile error']):
    for native,color,marker in [(block,'#2c9b83','^'),(cc,'#3268ca','o')]:
        ax.scatter(native['sql_ms_median'],native[metric],s=65,color=color,marker=marker,zorder=5,label=names[native['method']])
        offset=(-4,12) if native is block else (-4,-20)
        ax.annotate('Block' if native is block else 'CC',(native['sql_ms_median'],native[metric]),
                    textcoords='offset points',xytext=offset,fontsize=9,color=color)
    for row in rows:
        if row['method'].startswith('spectral_') or row['method']=='wanderjoin' or row['succeeded']!=144:continue
        ax.scatter(row['sql_ms_median'],row[metric],s=30,marker='s',color='#67727d',zorder=3)
        offsets={'bayescard':(4,6),'deepdb':(-35,-15),'tkhist':(4,-15),'duckdb':(4,7),'factorjoin':(4,6),'lpbound':(4,6)}
        ax.annotate(names[row['method']],(row['sql_ms_median'],row[metric]),textcoords='offset points',
                    xytext=offsets.get(row['method'],(4,5)),fontsize=8,color='#4c565f')
    for group,style,label in [(wj,'-','Wander Join: one call'),(ensembles,'--','Wander Join: median of 3')]:
        ax.plot([r['sql_ms_median'] for r in group],[r[metric] for r in group],style,
                marker='o',color='#d38322',markerfacecolor='#d38322' if group is wj else 'white',
                markersize=5,label=label,zorder=4)
        if group is wj:
            for row in group:
                ax.annotate(f'{row["budget_ms"]} ms',(row['sql_ms_median'],row[metric]),
                    textcoords='offset points',xytext=(4,7),fontsize=8,color='#9b5810')
    ax.set_xscale('log');ax.set_yscale('log');ax.set_ylim(bottom=.85)
    ax.set_xlabel('Measured SQL-to-estimate latency (ms)')
    ax.set_ylabel('Q-error (lower is better)');ax.set_title(title,loc='left',fontweight='bold')
    ax.grid(alpha=.18)
    for spine in ('top','right'):ax.spines[spine].set_visible(False)
axes[0].legend(loc='upper right',fontsize=8,frameon=False)
fig.suptitle('Synthetic strong-shift accuracy–latency tradeoff',x=.025,ha='left',fontsize=15,fontweight='bold')
fig.text(.025,.025,'Dependence 0.95, three seeds, 144 common successful queries. Warm calls; identical SQL frontend.\n'
    'Wander Join labels are requested walk budgets; measured latency includes planning/initialization/transport. Partial-coverage baselines omitted.',fontsize=9,color='#444444')
fig.tight_layout(rect=[0,.1,1,.94])
for suffix in ('png','svg'):fig.savefig(output/f'accuracy_latency.{suffix}',dpi=180,bbox_inches='tight')

size_rows=[r for r in rows if r['policy']=='single_call' and r['budget_ms'] in (None,100) and r['retained_bytes_median'] is not None]
size_rows.sort(key=lambda r:r['retained_bytes_median'])
fig2,ax=plt.subplots(figsize=(9,5.5))
values=[r['retained_bytes_median']/2**20 for r in size_rows]
colors=['#3268ca' if r['method']=='spectral_cc' else '#2c9b83' if r['method']=='spectral_block' else '#d38322' if r['method']=='wanderjoin' else '#83909c' for r in size_rows]
y=np.arange(len(size_rows));ax.barh(y,values,color=colors,height=.65)
ax.set_yticks(y,[names[r['method']] for r in size_rows]);ax.invert_yaxis();ax.set_xscale('log')
ax.set_xlim(min(values)*.8,max(values)*2)
for i,value in enumerate(values):ax.text(value*1.08,i,f'{value:.3g}',va='center',fontsize=9)
ax.set_xlabel('Serialized retained inference state (MiB; log scale)')
ax.set_title('Retained state at strong shifts',loc='left',fontweight='bold');ax.grid(axis='x',alpha=.2)
for spine in ('top','right'):ax.spines[spine].set_visible(False)
fig2.text(.025,.025,'Median across three models. XDB includes source heaps and all indexes. DuckDB isolated statistics: unavailable.\n'
    'PRICE includes checkpoint/exported statistics; PG runtime/catalog overhead unisolated. Serialized state is not RSS.',fontsize=8,color='#444444')
fig2.tight_layout(rect=[0,.1,1,1])
for suffix in ('png','svg'):fig2.savefig(output/f'retained_state.{suffix}',dpi=180,bbox_inches='tight')

report=output/'report.md';text=report.read_text()
if '## Measured tradeoff and audit' not in text:
    text+='\n## Measured tradeoff and audit\n\n'
    single=wj[-1];ensemble=ensembles[-1]
    text+=(f'At strong shifts, CC uses {cc["retained_bytes_median"]/2**20:.3f} MiB versus '
        f'{single["retained_bytes_median"]/2**20:.3f} MiB of XDB heap/index state '
        f'({single["retained_bytes_median"]/cc["retained_bytes_median"]:.1f}× as much for XDB). '
        f'CC median SQL-to-estimate latency is {cc["sql_ms_median"]:.3f} ms versus '
        f'{single["sql_ms_median"]:.2f} ms for one 100-ms-budget XDB call '
        f'({single["sql_ms_median"]/cc["sql_ms_median"]:.0f}× ratio of reported medians). '
        f'The actual median-of-three XDB policy takes {ensemble["sql_ms_median"]:.2f} ms. '
        f'CC has pooled-call median/p95 q-error {cc["qerror_median"]:.4f}/{cc["qerror_p95"]:.2f}; '
        f'100-ms XDB has {single["qerror_median"]:.4f}/{single["qerror_p95"]:.2f} for single calls and '
        f'{ensemble["qerror_median"]:.4f}/{ensemble["qerror_p95"]:.2f} for the median of three. '
        'The cost saving accompanies worse tail accuracy; there is no uniform accuracy dominance.\n\n')
    text+=('Several learned models are smaller than CC; the state-size plot makes that tradeoff explicit. '
           'Their accuracy and latency remain those of the measured default configurations.\n\n')
    text+=(f'The audit passed {validation["timed_observations"]:,} timed observations across '
        f'{validation["models"]} models, {validation["native_frozen_prediction_checks"]:,} native '
        f'prediction-parity checks and {validation["frontend_roundtrip_checks"]:,} SQL/IR roundtrip checks. '
        'The 192 unsupported SumRDF range queries and 24 PRICE feature failures remain explicit.\n')
    text+='\n### Positive joins estimated as zero\n\n'
    text+='These counts use single calls in the strong-shift cohort; they help explain large low-budget sampling errors.\n\n'
    text+='| Method / budget | Zero estimates on positive joins / calls |\n|---|---:|\n'
    for method,budget in [('spectral_cc',None),('wanderjoin',1),('wanderjoin',10),('wanderjoin',100)]:
        total=0;zeros=0
        for path in output.glob('case*/*/result.json'):
            record=json.loads(path.read_text())
            if record['strength']!=.95 or record['method']!=method:continue
            for row in record['rows']:
                if row['budget_ms']!=budget or row['truth']<=0 or row['error']:continue
                total+=len(row['observations']);zeros+=sum(o['estimate']==0 for o in row['observations'])
        text+=f'| {names[method]}'+(f' / {budget} ms' if budget else '')+f' | {zeros}/{total} |\n'
if 'accuracy_latency.png' not in text:
    text+='\n![Accuracy versus measured SQL latency](accuracy_latency.png)\n\n![Retained state](retained_state.png)\n'
report.write_text(text)
print(output/'accuracy_latency.png');print(output/'retained_state.png')
