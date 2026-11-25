from pathlib import Path
import json,numpy as np,statistics as st,csv
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
R=Path(__file__).resolve().parent;F=R/'figures';F.mkdir(exist_ok=True)
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'figure.constrained_layout.use':True,'pdf.fonttype':42})
P=json.loads((R/'points.json').read_text());I=json.loads((R/'indexed.json').read_text());J=json.loads((R/'factorjoin.json').read_text());C=json.loads((R/'cycle_results.json').read_text())
configs=P['configs'];S={'points':[],'indexed':[],'cycles':[]}
def qerr(rows):return np.array([max(max(1,r['estimate'])/r['truth'],r['truth']/max(1,r['estimate'])) for r in rows])
def metrics(rr):
 q=qerr(rr);return dict(n=len(rr),q50=float(np.median(q)),q95=float(np.quantile(q,.95)),qmax=float(max(q)),within50=sum(abs(r['estimate']-r['truth'])<=.5*r['truth'] for r in rr),zero=sum(r['estimate']==0 for r in rr),median_ms=1000*float(np.median([r['seconds'] for r in rr])))
for c in configs:
 S['points'].append({k:c[k] for k in ['K','kind','budget','seed']}|metrics(c['rows'])|dict(bytes=c['synopsis']['bytes'],build_seconds=c['synopsis']['seconds'],actual_sample_rows=sum(x['sample'] for x in c['synopsis']['counts'].values())))
S['factorjoin']=metrics(J['rows']);S['duckdb']=metrics(P['native']['rows'])
colors={'uniform':'#d37a22','stratified_types':'#167e88','actual_key_sample':'#7d5196'}
labels={'uniform':'Uniform block','stratified_types':'Stratified block','actual_key_sample':'Actual-key sample'}
def save(name):plt.savefig(F/(name+'.pdf'));plt.close()
fig,ax=plt.subplots(1,2,figsize=(10,3.5))
for kind in ['uniform','stratified_types']:
 for K,style in [(64,'--'),(256,'-')]:
  rr=[r for r in S['points'] if r['kind']==kind and r['K']==K]
  for a,metric in zip(ax,['q50','q95']):
   for b in [1024,8192,32768]:
    x=[r['median_ms'] for r in rr if r['budget']==b];y=[r[metric] for r in rr if r['budget']==b]
    a.scatter(x,y,color=colors[kind],alpha=.35,s=18)
   a.plot([np.median([r['median_ms'] for r in rr if r['budget']==b]) for b in [1024,8192,32768]],[np.median([r[metric] for r in rr if r['budget']==b]) for b in [1024,8192,32768]],style,marker='o',color=colors[kind],label=f'{labels[kind]}, K={K}')
for a,key in zip(ax,['q50','q95']):
 a.scatter(S['factorjoin']['median_ms'],S['factorjoin'][key],marker='*',s=120,color='#222',label='FactorJoin (reused model)');a.set(xscale='log',yscale='log',xlabel='Median inference (ms)',ylabel=key.replace('q','q-error p'));a.grid(alpha=.2)
ax[0].legend(fontsize=7);save('accuracy_latency')
# CDF on full workload, representative seed explicitly chosen in advance.
fig,ax=plt.subplots(figsize=(8,3.5))
for kind in ['uniform','stratified_types','full']:
 c=next(c for c in configs if c['K']==256 and c['kind']==kind and c['seed']==17 and c['budget']==(None if kind=='full' else 8192));q=np.sort(qerr(c['rows']));ax.step(q,np.arange(1,len(q)+1)/len(q),where='post',label={'full':'Full-data block (scan)'}.get(kind,labels.get(kind)))
for label,rr in [('FactorJoin',J['rows']),('DuckDB',P['native']['rows'])]:q=np.sort(qerr(rr));ax.step(q,np.arange(1,len(q)+1)/len(q),where='post',label=label)
ax.set(xscale='log',xlabel='q-error (prediction floor = 1)',ylabel='Fraction of 146 queries');ax.legend(fontsize=8);ax.grid(alpha=.2);save('accuracy_cdf')
# Fair smoothing control, 89 stars, identical uniform samples.
fig,ax=plt.subplots(1,2,figsize=(9,3.4))
for kind in ['uniform','actual_key_sample']:
 for a,metric in zip(ax,['q50','zero']):
  ys=[]
  for b in [1024,8192,32768]:
   vals=[]
   for c in configs:
    if c['K']==256 and c['kind']==kind and c['budget']==b:vals.append(metrics([r for r in c['rows'] if r['axes']==1])[metric])
   ys.append(np.median(vals));a.scatter([b]*len(vals),vals,color=colors[kind],alpha=.4)
  a.plot([1024,8192,32768],ys,marker='o',label=labels[kind],color=colors[kind]);a.set_xscale('log');a.set_xlabel('Nominal sample cap per table')
ax[0].set(yscale='log',ylabel='Median q-error on 89 stars');ax[1].set_ylabel('Zero predictions on nonempty stars');ax[1].legend(fontsize=8);save('smoothing_control')
# Preparation and memory, excluding shared partition prep shown in raw metadata.
fig,ax=plt.subplots(1,2,figsize=(9,3.4))
for kind in ['uniform','stratified_types']:
 rr=[r for r in S['points'] if r['K']==256 and r['kind']==kind]
 for a,key in zip(ax,['bytes','build_seconds']):
  a.plot([1024,8192,32768],[np.median([r[key] for r in rr if r['budget']==b])/(1e6 if key=='bytes' else 1) for b in [1024,8192,32768]],marker='o',color=colors[kind],label=labels[kind]);a.set(xscale='log',xlabel='Nominal sample cap per table');a.grid(alpha=.2)
ax[0].set_ylabel('Sample array payload (MB)');ax[1].set_ylabel('Sample construction (s)');ax[0].legend();save('preparation')
# Indexed certification grouped summaries.
for family in ['smooth','mixed','heterogeneous','rare_overlap']:
 for n in [2048,16384,131072]:
  for K in [32,128]:
   cc=[c for c in I['configs'] if c['family']==family and c['n']==n and c['K']==K]
   for eps in [.1,.5]:
    rr=[r for c in cc for r in c['rows'] if r['epsilon']==eps]
    S['indexed'].append(dict(family=family,n=n,K=K,epsilon=eps,median_speedup=float(np.median([r['speedup'] for r in rr])),median_ms=1e3*float(np.median([r['seconds'] for r in rr])),exact_ms=1e3*float(np.median([r['exact_seconds'] for r in rr])),mean_work=float(np.mean([r['visited_fraction'] for r in rr])),immediate=sum(r['visited_fraction']==0 for r in rr),zero_truth=sum(r['truth']==0 for r in rr),n_queries=len(rr),index_bytes=cc[0]['index_bytes'],summary_bytes=cc[0]['summary_bytes'],index_seconds=float(np.median([c['index_seconds'] for c in cc])),summary_seconds=float(np.median([c['summary_seconds'] for c in cc]))))
fig,ax=plt.subplots(1,2,figsize=(10,3.5))
for family in ['smooth','mixed','heterogeneous','rare_overlap']:
 rr=[r for r in S['indexed'] if r['family']==family and r['K']==32 and r['epsilon']==.5]
 ax[0].plot([r['n'] for r in rr],[r['median_speedup'] for r in rr],marker='o',label=family.replace('_',' '));ax[1].plot([r['n'] for r in rr],[r['mean_work'] for r in rr],marker='o',label=family.replace('_',' '))
ax[0].axhline(1,color='black',linestyle=':');ax[0].set(xscale='log',yscale='log',xlabel='Domain size',ylabel='Exact time / certified time');ax[1].set(xscale='log',xlabel='Domain size',ylabel='Mean fraction of keys refined');ax[0].legend(fontsize=8);save('indexed_scaling')
# Coverage by actual measured time budget, including actual zero outcomes.
fig,ax=plt.subplots(figsize=(8,3.5))
for family in ['smooth','mixed','heterogeneous','rare_overlap']:
 rr=[r for c in I['configs'] if c['family']==family and c['n']==131072 and c['K']==32 for r in c['rows'] if r['epsilon']==.5];x=np.sort([r['seconds']*1000 for r in rr]);ax.step(x,np.arange(1,len(x)+1)/len(x),where='post',label=family.replace('_',' '))
ax.set(xscale='log',xlabel='Measured online time (ms)',ylabel='Fraction certified within time');ax.legend();save('time_to_certificate')
# Structural learning/certificate ablation.
for fam in ['perfect_community','regular_community','regular_null','iid']:
 for method in ['degree','random','spectral_fit']:
  rr=[r for r in C['rows'] if r['family']==fam and r['method']==method and r['K']==2]
  S['cycles'].append(dict(family=fam,method=method,n=len(rr),relative_error=float(np.median([r['relative_error'] for r in rr])),cert50=sum(r['certificate']<=r['estimate']/3 for r in rr),boundary50=sum(r['boundary_certificate']<=r['estimate']/3 for r in rr),median_construction_ms=1e3*float(np.median([r['certificate_seconds'] for r in rr]))))
fig,ax=plt.subplots(1,2,figsize=(10,3.5));families=['perfect_community','regular_community','regular_null','iid'];x=np.arange(4)
for j,m in enumerate(['degree','random','spectral_fit']):
 rr=[next(r for r in S['cycles'] if r['family']==f and r['method']==m) for f in families]
 ax[0].bar(x+(j-1)*.25,[r['relative_error'] for r in rr],.25,label=m);ax[1].bar(x+(j-1)*.25,[r['cert50']/r['n'] for r in rr],.25,label=m)
for a in ax:a.set_xticks(x,['Perfect\ncommunity','Regular\ncommunity','Regular\nnull','IID']);a.grid(axis='y',alpha=.2)
ax[0].set_ylabel('Median relative point error');ax[1].set_ylabel('Fraction certified within 50%');ax[0].legend(fontsize=8);save('structural')
(R/'summary.json').write_text(json.dumps(S,indent=2))
# Machine-readable row table for real point estimates.
with (R/'point_rows.csv').open('w') as f:
 w=csv.writer(f);w.writerow(['K','method','budget','seed','query','truth','estimate','seconds'])
 for c in configs:
  for r in c['rows']:w.writerow([c['K'],c['kind'],c['budget'],c['seed'],r['query'],r['truth'],r['estimate'],r['seconds']])
print(json.dumps({'factorjoin':S['factorjoin'],'duckdb':S['duckdb'],'configurations':len(configs),'indexed_configurations':len(I['configs']),'cycle_rows':len(C['rows'])},indent=2))
