"""Eight server-result heatmaps: CC E2E and execution speed-ups."""
import argparse,json,math,os,tempfile
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR',str(Path(tempfile.gettempdir())/'ce-tradeoff-matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager,colors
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
outputs=[]
for ds,title in DS:
 for kind,label in [('e2e','E2E'),('execution','Execution only')]:
  selected=[]
  for r in data['all_query_rows']:
   if r['dataset']!=ds or r['method'] in ('conditional','serial_voptimal'):continue
   c=changed[ds,r['method']]
   if kind=='e2e' and (r['method']=='oracle' or r['e2e_speedup'] is None):continue
   if kind=='execution' and c['changed_queries']==0:continue
   selected.append((r,c))
  values=[]
  for r,c in selected:
   d=c[kind];values.append([r[kind+'_speedup']['geomean'],d['speedup']['geomean'] if d and d['speedup'] else np.nan,r[kind+'_speedup']['p95']])
  values=np.array(values);n=len(selected)
  fig,ax=plt.subplots(figsize=(13.5,2.8+.66*n))
  fig.subplots_adjust(left=.47,right=.88,bottom=.06,top=1-1.75/(2.8+.66*n))
  norm=colors.TwoSlopeNorm(vmin=-1,vcenter=0,vmax=9 if kind=='e2e' else 3)
  im=ax.imshow(np.ma.masked_invalid(np.log2(values)),aspect='auto',cmap=cmap,norm=norm,interpolation='nearest')
  ax.set_title(f'{title} · {label}',fontsize=34,fontweight='bold',loc='left',pad=23)
  ax.set_xticks(range(3),['GM\nall queries','GM\nplans differ','P95\nall queries'],fontsize=23)
  ax.xaxis.tick_top();ax.tick_params(axis='both',which='both',length=0)
  ax.tick_params(axis='x',pad=16)
  ax.set_yticks(range(n),[r['label'] for r,c in selected],fontsize=23)
  ax.tick_params(axis='y',pad=15)
  ax.set_xticks(np.arange(-.5,3,1),minor=True);ax.set_yticks(np.arange(-.5,n,1),minor=True)
  ax.grid(which='minor',color='white',linewidth=2.5)
  for spine in ax.spines.values():spine.set_visible(False)
  for i,(r,c) in enumerate(selected):
   for j in range(3):
    v=values[i,j]
    if not np.isfinite(v):ax.text(j,i,'all plans\ncoincide',ha='center',va='center',fontsize=18,color='#59616c');continue
    rgba=cmap(norm(math.log2(v)));luma=.2126*rgba[0]+.7152*rgba[1]+.0722*rgba[2]
    ink='white' if luma<.48 else '#111827'
    if j==1:
     ax.text(j,i-.12,f'{v:.3f}×',ha='center',va='center',fontsize=26,fontweight='bold',color=ink)
     ax.text(j,i+.24,f'n = {c["changed_queries"]}',ha='center',va='center',fontsize=16,color=ink)
    else:ax.text(j,i,f'{v:.3f}×',ha='center',va='center',fontsize=26,fontweight='bold',color=ink)
  cb=fig.colorbar(im,ax=ax,fraction=.055,pad=.05)
  ticks=[-1,0,1,2,3,5,7,9] if kind=='e2e' else [-1,0,1,2,3]
  cb.set_ticks(ticks,labels=[f'{2**v:g}×' for v in ticks]);cb.ax.tick_params(labelsize=19)
  cb.set_label('CC speed-up',fontsize=24,labelpad=12);cb.outline.set_visible(False)
  stem=f'cc_{kind}_speedups_{ds}'
  for ext in ('png','pdf','svg'):fig.savefig(a.output/f'{stem}.{ext}',dpi=180,facecolor='white',bbox_inches='tight',pad_inches=.18)
  plt.close(fig)
  outputs.append(dict(dataset=ds,kind=kind,methods=[r['method'] for r,c in selected],different_plan_counts=[c['changed_queries'] for r,c in selected],filename=stem,values=[[None if not np.isfinite(v) else float(v) for v in row] for row in values]))
(a.output/'plotted_values.json').write_text(json.dumps(dict(columns=['geomean_all_queries','geomean_different_plans','p95_all_queries'],speedup='baseline/CC; >1 favors CC',zero_difference_policy='Execution rows omitted; E2E different-plan cells unavailable (gray).',serial_voptimal='Excluded to preserve the prior figure selection.',color_scale='Log2 speed-up, diverging at 1; common limits across datasets within each timing scope.',plots=outputs),indent=2,allow_nan=False)+'\n')
print(a.output)
