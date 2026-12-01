"""Merged four-dataset execution-only heatmap from saved EC2 results."""
import argparse,json,math,os,tempfile
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR',str(Path(tempfile.gettempdir())/'ce-tradeoff-matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager,colors
from matplotlib.patches import Rectangle
import numpy as np
HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--data',type=Path,default=HERE/'server_results.json')
p.add_argument('--output',type=Path,default=HERE/'generated')
p.add_argument('--font-dir',type=Path)
a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
for folder in ([a.font_dir] if a.font_dir else [])+[Path.home()/'Library/Fonts']:
 if folder and folder.is_dir():
  for font in sorted(folder.rglob('*')):
   if font.suffix.lower() in ('.ttf','.otf'):font_manager.fontManager.addfont(str(font))
try:font_manager.findfont(font_manager.FontProperties(family='Linux Libertine'),fallback_to_default=False)
except ValueError:p.error('Install Linux Libertine or supply --font-dir; no substitute font is used.')
plt.rcParams.update({'font.family':'Linux Libertine','font.size':24,'pdf.fonttype':42,'svg.fonttype':'none','axes.unicode_minus':False})
data=json.loads(a.data.read_text());changed={(r['dataset'],r['method']):r for r in data['changed_plan_rows']}
DS=[('stats','STATS-CEB'),('imdb_full','IMDb-JOB-light'),('financial','Financial'),('skew','SKEW')]
cmap=colors.LinearSegmentedColormap.from_list('cc_speedup',['#b2182b','#ffffff','#16723d'])
cmap.set_bad('#e5e7eb')
# Common rows align the same baseline family across the four datasets.
# IMDb uses fixed_start_key for FactorJoin 200-bin, and interpreted DeepDB RDC.
METHODS=[('factorjoin','FactorJoin 200-bin'),('factorjoin_stats100','FactorJoin 100-bin greedy'),('factorjoin_job_sampling','FactorJoin sampling'),('tkhist','TkHist'),('bayescard','BayesCard'),('duckdb','Native DuckDB'),('postgres19','PostgreSQL 19'),('deepdb','DeepDB RDC'),('deepdb_relationship','DeepDB relationship'),('price','PRICE'),('wanderjoin','WanderJoin (10 ms)'),('lpbound','LpBound'),('oracle','True-cardinality oracle')]
lookup={}
for r in data['all_query_rows']:
 key='deepdb' if r['method']=='deepdb_python' else r['method']
 if r['execution_speedup'] is not None:lookup[r['dataset'],key]=r
values=np.full((len(METHODS),12),np.nan);counts={};records=[]
for i,(method,label) in enumerate(METHODS):
 for group,(ds,title) in enumerate(DS):
  r=lookup.get((ds,method))
  if not r:continue
  c=changed[ds,r['method']];d=c['execution'];base=3*group
  if c['changed_queries']==0:continue
  values[i,base]=r['execution_speedup']['geomean']
  values[i,base+1]=d['speedup']['geomean'] if d and d['speedup'] else np.nan
  values[i,base+2]=r['execution_speedup']['p95']
  counts[i,base+1]=c['changed_queries']
  records.append(dict(dataset=ds,row=method,source_method=r['method'],different_plan_queries=c['changed_queries'],values=[None if not np.isfinite(x) else float(x) for x in values[i,base:base+3]]))
fig,ax=plt.subplots(figsize=(31,12))
fig.subplots_adjust(left=.235,right=.947,bottom=.035,top=.80)
norm=colors.TwoSlopeNorm(vmin=-1,vcenter=0,vmax=3)
im=ax.imshow(np.ma.masked_invalid(np.log2(values)),aspect='auto',cmap=cmap,norm=norm,interpolation='nearest')
headers=['GM\nall queries','GM\nplans differ','P95\nall queries']*4
ax.set_xticks(range(12),headers,fontsize=23);ax.xaxis.tick_top();ax.tick_params(axis='x',pad=15)
ax.set_yticks(range(len(METHODS)),[label for m,label in METHODS],fontsize=32);ax.tick_params(axis='y',pad=17)
ax.tick_params(axis='both',which='both',length=0)
ax.set_xticks(np.arange(-.5,12,1),minor=True);ax.set_yticks(np.arange(-.5,len(METHODS),1),minor=True)
ax.grid(which='minor',color='white',linewidth=2.3)
for spine in ax.spines.values():spine.set_visible(False)
for group,(ds,title) in enumerate(DS):
 left=3*group-.5;right=left+3
 ax.text(3*group+1,1.18,title,transform=ax.get_xaxis_transform(),ha='center',va='bottom',fontsize=35,fontweight='bold',clip_on=False)
 ax.plot([left+.04,right-.04],[1.145,1.145],transform=ax.get_xaxis_transform(),color='#20252b',lw=2,clip_on=False)
for boundary in [2.5,5.5,8.5]:
 ax.plot([boundary,boundary],[0,1.235],transform=ax.get_xaxis_transform(),color='#20252b',lw=3.5,clip_on=False,zorder=6)
# Give an explicit reason for every gray block or cell.
blank_blocks=set()
for i,(method,label) in enumerate(METHODS):
 for group,(ds,title) in enumerate(DS):
  base=3*group
  if np.isfinite(values[i,base:base+3]).any():continue
  r=lookup.get((ds,method))
  reason='all plans coincide' if r and changed[ds,r['method']]['changed_queries']==0 else 'n/e'
  ax.add_patch(Rectangle((base-.5,i-.5),3,1,facecolor='#e5e7eb',edgecolor='white',linewidth=2.3,zorder=3))
  ax.text(base+1,i,reason,ha='center',va='center',fontsize=25,color='#59616c',zorder=4)
  blank_blocks.update((i,base+j) for j in range(3))
for i in range(values.shape[0]):
 for j in range(values.shape[1]):
  if (i,j) in blank_blocks:continue
  v=values[i,j]
  if not np.isfinite(v):
   ax.text(j,i,'all plans\ncoincide',ha='center',va='center',fontsize=19,color='#59616c');continue
  rgba=cmap(norm(math.log2(v)));luma=.2126*rgba[0]+.7152*rgba[1]+.0722*rgba[2]
  ink='white' if luma<.48 else '#111827'
  if j%3==1:
   ax.text(j,i-.12,f'{v:.2f}×',ha='center',va='center',fontsize=25,fontweight='bold',color=ink)
   ax.text(j,i+.24,f'n = {counts[i,j]}',ha='center',va='center',fontsize=16,color=ink)
  else:ax.text(j,i,f'{v:.2f}×',ha='center',va='center',fontsize=25,fontweight='bold',color=ink)
cb=fig.colorbar(im,ax=ax,fraction=.018,pad=.015)
ticks=[-1,0,1,2,3];cb.set_ticks(ticks,labels=[f'{2**v:.2f}×' for v in ticks]);cb.ax.tick_params(labelsize=29)
cb.set_label('PP execution speed-up',fontsize=33,labelpad=18);cb.outline.set_visible(False)
for ext in ['png','pdf','svg']:fig.savefig(a.output/f'cc_execution_speedups_all_datasets.{ext}',dpi=180,facecolor='white',bbox_inches='tight',pad_inches=.16)
plt.close(fig)
(a.output/'cc_execution_speedups_all_datasets_values.json').write_text(json.dumps(dict(columns_per_dataset=['geomean_all_queries','geomean_different_plans','p95_all_queries'],rows=records,notes=['Gray labels: n/e = not evaluated; all plans coincide = evaluated, but no physical plan differs from CC.','FactorJoin 200-bin: greedy for STATS, Financial and SKEW; fixed_start_key for IMDb.','DeepDB RDC uses the interpreted implementation on all four datasets; IMDb source method is deepdb_python.','Gray dataset blocks: unavailable baseline or no plans different from CC; those rows were omitted from the original per-dataset execution plots.','All values retain their original matched-query cohort and 120-second timeout policy. Oracle ratios use the fresh paired CC reference.']),indent=2,allow_nan=False)+'\n')
print(a.output/'cc_execution_speedups_all_datasets.pdf')
