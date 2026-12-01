"""Plot measured EC2 full-query CE latency versus geometric-mean q-error."""
import argparse,json,math,os,tempfile
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR',str(Path(tempfile.gettempdir())/'ce-tradeoff-matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--data',type=Path,default=Path(__file__).with_name('server_results.json'))
parser.add_argument('--output',type=Path,default=Path(__file__).with_name('generated'))
parser.add_argument('--font-dir',type=Path,help='Directory containing Linux Libertine TTF/OTF files (searched recursively)')
args=parser.parse_args()
font_dirs=[Path.home()/'Library/Fonts']
if args.font_dir:font_dirs.insert(0,args.font_dir)
for directory in font_dirs:
 if directory.is_dir():
  for font in sorted(directory.rglob('*')):
   if font.suffix.lower() in ('.ttf','.otf'):
    font_manager.fontManager.addfont(str(font))
for weight in ['normal','bold']:
 try:font_manager.findfont(font_manager.FontProperties(family='Linux Libertine',weight=weight),fallback_to_default=False)
 except ValueError:parser.error('Linux Libertine is required. Install the font or supply --font-dir; no substitute font is used.')
from matplotlib.lines import Line2D
from matplotlib.transforms import Bbox
ROOT=Path(__file__).resolve().parent
DATA=args.data
OUT=args.output
OUT.mkdir(parents=True,exist_ok=True)
METHODS=[('conditional','PP'),('factorjoin','FactorJoin 200-bin greedy'),('factorjoin_stats100','FactorJoin 100-bin greedy'),('factorjoin_fixed_start_key','FactorJoin 200-bin fixed_start_key'),('factorjoin_job_sampling','FactorJoin sampling'),('tkhist','TkHist'),('bayescard','BayesCard'),('duckdb','Native DuckDB'),('postgres','PostgreSQL 16.15'),('postgres19','PostgreSQL 19'),('deepdb','DeepDB RDC'),('deepdb_python','DeepDB RDC (Python)'),('deepdb_relationship','DeepDB relationship'),('price','PRICE'),('wanderjoin','WanderJoin (10 ms budget)'),('lpbound','LpBound')]
METHOD_IDS={m:i for i,(m,_) in enumerate(METHODS,1)}
DS=[('stats','STATS-CEB',146),('imdb_full','IMDb-JOB-light',70),('financial','Financial',106),('skew','SKEW',64)]
rows=json.loads(DATA.read_text())['rows']
for row in rows:
 if row['dataset']=='imdb_full' and row['method']=='factorjoin':
  row['method']='factorjoin_fixed_start_key'
plt.rcParams.update({'font.family':'Linux Libertine','font.size':28,'axes.titlesize':36,'axes.labelsize':42,'xtick.labelsize':36,'ytick.labelsize':36,'mathtext.fontset':'custom','mathtext.rm':'Linux Libertine','mathtext.it':'Linux Libertine:italic','mathtext.bf':'Linux Libertine:bold','pdf.fonttype':42,'svg.fonttype':'none'})
colors=plt.get_cmap('tab20').colors
style={m:(('#c62828' if m=='conditional' else colors[(i+1)%20]), ('*' if m=='conditional' else ['o','s','^','D','v','P','X'][i%7])) for i,(m,_) in enumerate(METHODS)}
def panel(fig,ax,ds,title,n):
 data={r['method']:r for r in rows if r['dataset']==ds and r.get('coverage',0)>0}
 ax.set_xscale('log');ax.set_yscale('log')
 ax.grid(True,which='major',color='#d6dbe1',linewidth=.7);ax.grid(True,which='minor',color='#edf0f4',linewidth=.45)
 ax.set_axisbelow(True)
 xs=[r['mean_ce_ms'] for r in data.values()];ys=[r['geomean_qerror'] for r in data.values()]
 ax.set_xlim(min(xs)/1.65,max(xs)*1.8);ax.set_ylim(.90,max(ys)*1.8)
 ax.axhline(1,color='#9aa1aa',ls='--',lw=.8)
 ax.set_xlabel('Mean CE latency (ms)',labelpad=12)
 ax.set_ylabel('Geom. mean q-error',labelpad=12)
 ax.set_title(f'{title} · {n} queries',loc='left',pad=20,fontweight='bold')
 handles=[];points=[]
 for m,name in METHODS:
  if m not in data:continue
  idx=METHOD_IDS[m]
  r=data[m];c,mk=style[m];x,y=r['mean_ce_ms'],r['geomean_qerror']
  ax.scatter(x,y,s=1600 if m=='conditional' else 900,c=[c],marker=mk,edgecolors='white',linewidths=.8,zorder=4)
  handles.append(Line2D([],[],marker=mk,color='none',markerfacecolor=c,markeredgecolor='white',markersize=16 if m=='conditional' else 12,label=f'{idx:02d}  {name}'))
  points.append((idx,x,y,c))
 fig.canvas.draw();renderer=fig.canvas.get_renderer();occupied=[]
 pointboxes=[]
 for idx,x,y,c in points:
  radius=math.sqrt(1600 if idx==METHOD_IDS['conditional'] else 900)*fig.dpi/72*.60
  px,py=ax.transData.transform((x,y))
  pointboxes.append(Bbox.from_bounds(px-radius,py-radius,2*radius,2*radius))
 # Position numeric keys around clustered points, avoiding existing labels and markers.
 for idx,x,y,c in points:
  candidates=[]
  for radius in [32,38,46,56,68,82]:
   for deg in [45,135,-45,-135,0,180,90,-90]:
    dx=radius*math.cos(math.radians(deg));dy=radius*math.sin(math.radians(deg))
    ann=ax.annotate(f'{idx:02d}',(x,y),xytext=(dx,dy),textcoords='offset points',ha='center',va='center',fontsize=24,fontweight='bold',color=c,zorder=5)
    bb=ann.get_window_extent(renderer).expanded(1.14,1.2)
    score=sum(bb.overlaps(b) for b in occupied)*10000+sum(bb.overlaps(b) for b in pointboxes)*1000+radius
    if not ax.bbox.contains(bb.x0,bb.y0) or not ax.bbox.contains(bb.x1,bb.y1):score+=100000
    candidates.append((score,dx,dy));ann.remove()
  _,dx,dy=min(candidates)
  ann=ax.annotate(f'{idx:02d}',(x,y),xytext=(dx,dy),textcoords='offset points',ha='center',va='center',fontsize=24,fontweight='bold',color=c,zorder=5)
  occupied.append(ann.get_window_extent(renderer).expanded(1.12,1.18))
for ds,title,n in DS:
 fig,ax=plt.subplots(figsize=(10.5,8.5));fig.subplots_adjust(left=.23,right=.97,bottom=.23,top=.87)
 panel(fig,ax,ds,title,n)
 for ext in ['png','pdf','svg']:fig.savefig(OUT/f'ce_tradeoff_{ds}.{ext}',dpi=180,facecolor='white')
 plt.close(fig)
# Shared legend: global IDs, colors and markers are identical in every dataset.
fig=plt.figure(figsize=(48,4.4))
handles=[]
for m,name in METHODS:
 if m == "postgres": continue
 c,mk=style[m]
 name=name.replace('FactorJoin 200-bin greedy','FactorJoin\n200-bin greedy').replace('FactorJoin 100-bin greedy','FactorJoin\n100-bin greedy').replace('FactorJoin 200-bin fixed_start_key','FactorJoin 200-bin\nfixed_start_key').replace('FactorJoin sampling','FactorJoin\nsampling').replace('DeepDB relationship','DeepDB\nrelationship').replace('DeepDB RDC (Python)','DeepDB RDC\n(Python)').replace('WanderJoin (10 ms budget)','WanderJoin\n(10 ms budget)')
 handles.append(Line2D([],[],marker=mk,color='none',markerfacecolor=c,markeredgecolor='white',markersize=40 if m=='conditional' else 30,label=f'{METHOD_IDS[m]:02d}  {name}'))
# Matplotlib fills columns first; reorder so IDs read 01–08, then 09–16.
legend_handles=[handles[i] for col in range(8) for i in (col,col+8) if i < len(handles)]
fig.legend(handles=legend_handles,loc='center',ncol=8,frameon=False,fontsize=44,columnspacing=.45,handletextpad=.25,labelspacing=.75)
for ext in ['png','pdf','svg']:
 fig.savefig(OUT/f'ce_tradeoff_shared_legend.{ext}',dpi=180,facecolor='white',bbox_inches='tight',pad_inches=.14)
plt.close(fig)
(OUT/'ce_tradeoff_style.json').write_text(json.dumps(dict(font='Linux Libertine',title_pt=36,axis_label_pt=42,tick_label_pt=36,point_label_pt=24,legend_pt=44,marker_area_pt2=900,cc_marker_area_pt2=1600,methods=[dict(method=m,label=name,id=METHOD_IDS[m],marker=style[m][1],color=style[m][0]) for m,name in METHODS if m != "postgres"]),indent=2)+'\n')
print(OUT)
