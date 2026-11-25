"""FLAT reconstruction with correlation-based table groups and Eq. (1).

Reuses the independent FSPN implementation, not the unavailable author pipeline.
"""
from dataclasses import dataclass
import numpy as np
from . import flat_reimplementation as base
from .flat_reimplementation import *

def fit_density(x,scope=None,depth=0,rdc_sample=1024,min_rows=None):
    min_rows=max(128,int(.01*len(x))) if min_rows is None else min_rows
    scope=tuple(range(x.shape[1])) if scope is None else tuple(scope)
    if len(scope)<=1 or len(x)<min_rows or depth>=4:return histogram(x,scope)
    variable=[c for c in scope if np.ptp(x[:,c])>0];constant=[c for c in scope if c not in variable]
    if constant:
        children=[histogram(x,[c]) for c in constant]
        if variable:children.append(fit_density(x,variable,depth+1,rdc_sample,min_rows))
        return Density('product',children)
    matrix=rdc(x[:,scope],sample=rdc_sample);groups=components(range(len(scope)),[(i,j) for i,j in itertools.combinations(range(len(scope)),2) if matrix[i,j]>=.3])
    if len(groups)>1:return Density('product',[fit_density(x,[scope[i] for i in g],depth+1,rdc_sample,min_rows) for g in groups])
    strong=components(range(len(scope)),[(i,j) for i,j in itertools.combinations(range(len(scope)),2) if matrix[i,j]>=.7]);h=max(strong,key=len)
    if len(h)>1:
        if len(h)==len(scope):return histogram(x,scope)
        target=[scope[i] for i in h];condition=[c for c in scope if c not in target];left=fit_density(x,condition,depth+1,rdc_sample,min_rows);regions=conditional_regions(x,target,condition,rdc_sample=rdc_sample)
        return Density('factorize',[left],bounds=[(a,b,histogram(x[ix],target)) for a,b,ix in regions])
    # Two-way row clustering for weakly dependent attributes (sum node).
    from sklearn.cluster import KMeans
    sample=x[:,scope];scale=np.maximum(sample.std(axis=0),1e-12);z=(sample-sample.mean(axis=0))/scale
    rng=np.random.default_rng(17);fit=z if len(z)<=4096 else z[rng.choice(len(z),4096,False)];km=KMeans(n_clusters=2,random_state=17,n_init=1,max_iter=30).fit(fit);labels=km.predict(z);groups=[np.flatnonzero(labels==i) for i in range(2)]
    if any(len(g)==0 for g in groups):return histogram(x,scope)
    return Density('sum',[fit_density(x[g],scope,depth+1,rdc_sample,min_rows) for g in groups],weights=[len(g)/len(x) for g in groups])


class TreeContext:
    def __init__(self,tables,names,edges):
        self.tables=tables;self.names=names;self.edges=edges;self.n={t:len(tables[t]) for t in names};self.adj={t:[] for t in names};self.codes={};self.width={};self.messages={};self.rowweights={}
        for a,b,ca,cb in edges:
            x,y,k=key_codes(tables,a,ca,b,cb);self.codes[a,b]=x;self.codes[b,a]=y;self.width[a,b]=self.width[b,a]=k;self.adj[a].append(b);self.adj[b].append(a)
    def view(self,names,sample=False):return TreeView(self,tuple(sorted(names)),sample)

class TreeView:
    def __init__(self,context,names,sample):
        self.context=context;self.names=names;self.n=context.n;self.codes=context.codes;self.width=context.width;self.adj={t:[b for b in context.adj[t] if b in names] for t in names};self.edges=tuple(e for e in context.edges if e[0] in names and e[1] in names)
        self.root=min(names,key=lambda t:(-len(self.adj[t]),self.n[t],t));self.parent={self.root:None};self.order=[self.root]
        for a in self.order:
            for b in sorted(self.adj[a]):
                if b!=self.parent[a]:self.parent[b]=a;self.order.append(b)
        if len(self.order)!=len(names):raise UnsupportedJoin('Disconnected grouped join tree')
        self.candidates=[];self.masses=[]
        if len(names)==1:
            self.population=float(self.n[names[0]]);return
        for a in self.order:
            p=self.parent[a];w=self.weights(a,p);eligible=np.ones(self.n[a],bool)
            if p is not None:
                code=self.codes[a,p];other=self.codes[p,a];counts=np.bincount(other[other>=0],minlength=self.width[a,p]);eligible=code<0;valid=code>=0;eligible[valid]=counts[code[valid]]==0
            if sample:
                rows=np.flatnonzero(eligible).astype(np.int32);weights=w[rows] if not np.isscalar(w) else np.full(len(rows),w);self.candidates.append((a,rows,np.cumsum(weights)));self.masses.append(float(weights.sum()))
            else:self.masses.append(float(eligible.sum()) if np.isscalar(w) else float(w[eligible].sum()))
        self.population=math.fsum(self.masses)
    def branch(self,a,exclude):
        found={a};todo=[a]
        for x in todo:
            for b in self.adj[x]:
                if (x==a and b==exclude) or b in found:continue
                found.add(b);todo.append(b)
        return tuple(sorted(found))
    def weights(self,a,exclude):
        key=(self.branch(a,exclude),a,exclude)
        if key in self.context.rowweights:return self.context.rowweights[key]
        w=1.
        for b in self.adj[a]:
            if b==exclude:continue
            message=self.message(b,a);code=self.codes[a,b];v=np.ones(len(code));valid=code>=0;v[valid]=np.maximum(message[code[valid]],1.);w=w*v
        self.context.rowweights[key]=w;return w
    def message(self,a,b):
        key=(self.branch(a,b),a,b)
        if key in self.context.messages:return self.context.messages[key]
        code=self.codes[a,b];valid=code>=0;w=self.weights(a,b);m=np.bincount(code[valid],weights=None if np.isscalar(w) else w[valid],minlength=self.width[a,b]).astype(float);self.context.messages[key]=m;return m
    correction=base.JoinTree.correction
    def sample(self,n,rng):
        if len(self.names)==1:return {self.names[0]:rng.integers(0,self.n[self.names[0]],n,dtype=np.int32)}
        return base.JoinTree.sample(self,n,rng)

def sampled_attributes(tables,names,ids):
    columns=[];arrays=[];sentinels={};constants={};n=len(next(iter(ids.values())))
    for t in names:
        rows=ids[t];present=rows>=0
        for c in ['__present',*tables[t].columns]:
            if c=='__present':v=present.astype(float);sentinel=-1.
            else:
                raw=tables[t][c].to_numpy(dtype=float,na_value=np.nan);finite=raw[np.isfinite(raw)];lo=float(finite.min()) if len(finite) else 0.;hi=float(finite.max()) if len(finite) else 0.;sentinel=lo-max(1.,hi-lo+1.);v=np.full(n,sentinel);v[present]=raw[rows[present]];v[~np.isfinite(v)]=sentinel
            key=(t,c);sentinels[key]=sentinel
            if np.ptp(v)==0:constants[key]=float(v[0]);continue
            columns.append(key);arrays.append(v)
    return np.column_stack(arrays) if arrays else np.zeros((n,0)),columns,sentinels,constants

def edge_correlation(tables,edge,seed,cache):
    if edge in cache:return cache[edge]
    a,b,ca,cb=edge;tree=JoinTree(tables,(a,b),(edge,));ids=tree.sample(2048,np.random.default_rng(seed));arrays=[];sides=[]
    for t,keys in [(a,ca),(b,cb)]:
        ix=[];rows=ids[t];present=rows>=0
        for c in tables[t]:
            if c in keys:continue
            raw=tables[t][c].to_numpy(dtype=float,na_value=np.nan);v=np.full(len(rows),np.nan);v[present]=raw[rows[present]];finite=np.isfinite(v)
            if finite.sum()<32:continue
            v[~finite]=np.nanmedian(v)
            if np.ptp(v)==0:continue
            ix.append(len(arrays));arrays.append(v)
        sides.append(ix)
    score=0.
    if all(sides):
        matrix=rdc(np.column_stack(arrays),seed=seed,sample=1024);score=float(matrix[np.ix_(sides[0],sides[1])].max())
    cache[edge]=score;return score

@dataclass
class GroupDensity:
    names:tuple
    columns:list
    sentinels:dict
    constants:dict
    density:object
    regions:list
    population:float
    def weighted_probability(self,atoms,index):
        d=len(self.columns);l=np.full(d,-np.inf);u=np.full(d,np.inf);bycol={c:i for i,c in enumerate(self.columns)}
        for t,_,_,preds in atoms:
            for c,op,v in [('__present',np.equal,1.),*preds]:
                key=(t,c);v=float(v)
                if key in self.constants:
                    if (c!='__present' and self.constants[key]==self.sentinels[key]) or not op(self.constants[key],v):return 0.
                    continue
                j=bycol[key];l[j]=max(l[j],np.nextafter(self.sentinels[key],np.inf))
                if op is np.equal:l[j]=max(l[j],v);u[j]=min(u[j],v)
                elif op is np.greater:l[j]=max(l[j],np.nextafter(v,np.inf))
                elif op is np.greater_equal:l[j]=max(l[j],v)
                elif op is np.less:u[j]=min(u[j],np.nextafter(v,-np.inf))
                elif op is np.less_equal:u[j]=min(u[j],v)
                else:raise ValueError('Split != before probability evaluation')
        if np.any(l>u):return 0.
        cache={};return math.fsum(self.density.probability(np.maximum(l,lo),np.minimum(u,hi),cache)*means[index] for lo,hi,means in self.regions)

@dataclass
class GroupedModel:
    names:tuple
    edges:tuple
    groups:list
    masks:list
    outer_populations:list
    training_seconds:float
    sample_rows:int
    edge_scores:dict
    def estimate(self,atoms):
        selected={a[0] for a in atoms};mask=sum(1<<self.names.index(t) for t in selected)
        if mask not in self.masks:raise UnsupportedJoin('Disconnected subset in grouped template')
        index=self.masks.index(mask);pop=self.outer_populations[index];value=pop
        for group in self.groups:
            part=[a for a in atoms if a[0] in group.names]
            if part:value*=group.population/pop*group.weighted_probability(part,index)
        return max(0.,value)

def build_grouped_model(tables,names,edges,seed=17,n=100000,rdc_sample=1024,edge_cache=None):
    tick=time.perf_counter();edge_cache={} if edge_cache is None else edge_cache;scores={e:edge_correlation(tables,e,seed,edge_cache) for e in edges};partition=components(names,[e for e in edges if scores[e]>=.3]);print('GROUPS',names,partition,flush=True)
    context=TreeContext(tables,names,edges);masks=[];sets=[];views=[];populations=[]
    for mask in range(1,1<<len(names)):
        selected={t for i,t in enumerate(names) if mask&(1<<i)};links=[e for e in edges if e[0] in selected and e[1] in selected]
        if len(components(selected,links))!=1:continue
        included=set().union(*(set(g) for g in partition if set(g)&selected));view=context.view(included);masks.append(mask);sets.append(selected);views.append(view);populations.append(view.population)
    groups=[];rng=np.random.default_rng(seed)
    for ns in partition:
        local=context.view(ns,sample=True);ids=local.sample(n,rng);x,columns,sentinels,constants=sampled_attributes(tables,ns,ids);weights=np.zeros((n,len(masks)))
        for j,(selected,view) in enumerate(zip(sets,views)):
            part=set(ns)&selected
            if not part:continue
            w=local.correction(ids,part)
            for a in ns:
                for b in context.adj[a]:
                    if b in ns or b not in view.names:continue
                    row=ids[a];valid=row>=0;code=np.full(n,-1,np.int32);code[valid]=context.codes[a,b][row[valid]];valid=code>=0;m=view.message(b,a);count=np.zeros(n);count[valid]=m[code[valid]];w*=np.maximum(count,1.)
                    if a in selected and b in selected:w[count<=0]=0.
            weights[:,j]=w
        density=fit_density(x,rdc_sample=rdc_sample) if x.shape[1] else Histogram((),np.empty((1,0)),np.ones(1))
        joined=np.column_stack([x,np.log1p(weights)]);regions=conditional_regions(joined,list(range(x.shape[1],joined.shape[1])),list(range(x.shape[1])),rdc_sample=rdc_sample);fitted=[(lo[:x.shape[1]],hi[:x.shape[1]],weights[ix].mean(axis=0)) for lo,hi,ix in regions]
        groups.append(GroupDensity(ns,columns,sentinels,constants,density,fitted,local.population))
    return GroupedModel(names,edges,groups,masks,populations,time.perf_counter()-tick,n,{repr(e):v for e,v in scores.items()})

class Estimator(base.Estimator):
    def __init__(self,tables,domains,training,directory,config):
        self.models=[];self.topologies={};self.unsupported={};directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        from common import subset
        templates={};unique_cache={}
        for q in config['queries']:
            for mask in range(1,1<<len(q[0])):
                part=subset(q,mask);sig=signature(part)
                if sig in self.topologies or sig in self.unsupported:continue
                try:
                    ts=topology(part,tables,unique_cache);self.topologies[sig]=ts
                    for ns,es in ts:templates[(ns,es)]=None
                except UnsupportedJoin as exc:self.unsupported[sig]=str(exc)
        chosen=[]
        for ns,es in sorted(templates,key=lambda x:(-len(x[0]),x)):
            if not any(covers(a,b,ns,es) for a,b in chosen):chosen.append((ns,es))
        save_json(directory/'templates.json',dict(models=[dict(tables=a,edges=b) for a,b in chosen],supported_structures=len(self.topologies),unsupported_structures=self.unsupported));edge_cache={}
        for i,(ns,es) in enumerate(chosen):
            digest=hashlib.sha256(repr((ns,es)).encode()).hexdigest()[:16];path=directory/('model_'+digest+'.pkl')
            if path.exists():
                with path.open('rb') as f:model=pickle.load(f)
            else:
                model=build_grouped_model(tables,ns,es,config.get('seed',17),config.get('training_rows',100000),config.get('rdc_sample',1024),edge_cache);tmp=path.with_suffix('.tmp')
                with tmp.open('wb') as f:pickle.dump(model,f,pickle.HIGHEST_PROTOCOL)
                tmp.replace(path)
            self.models.append(model);print('MODEL',i+1,'/',len(chosen),ns,'groups',len(model.groups),model.training_seconds,flush=True);save_json(directory/'model_progress.json',dict(completed=len(self.models),expected=len(chosen)))
        self.metrics=dict(implementation='Independent FLAT reconstruction with correlation-based groups and Eq. (1); not original author implementation',preprocessing_seconds=sum(m.training_seconds for m in self.models),serialized_state_bytes=sum(p.stat().st_size for p in directory.glob('model_*.pkl')),state_size_kind='FSPN densities and conditional scattering expectation tables',models=len(self.models),training_rows=config.get('training_rows',100000),rdc_sample=config.get('rdc_sample',1024),settings=dict(table_group_rdc_threshold=.3,grouping='Pairwise non-join-attribute RDC on outer-join edge samples; connected-component merging',density_rdc_threshold=.3,strong_rdc_threshold=.7,histogram_bins='empirical discrete support',density_max_depth=4,conditional_max_depth=3),limitations=['Initial-edge correlation grouping, not iterative remeasurement after merging','Bounded grids and sparse empirical histograms; no original-system parity claim','Cyclic/self joins explicitly unsupported'])
        save_json(directory/'metrics.json',self.metrics)
