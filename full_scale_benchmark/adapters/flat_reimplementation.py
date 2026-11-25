"""Independent FLAT reconstruction; never presented as the unavailable author system.

Section 5, fully merged template groups (table-group threshold zero): uniform
full-outer-join samples, FSPN attribute density, forced root factorization for
scattering coefficients, conditional-grid cached correction expectations.
Models are built for maximal structural templates, without filter literals or
answers. Empirical histograms and bounded conditional grids are declared knobs.
"""
from dataclasses import dataclass
from pathlib import Path
import itertools,json,math,pickle,time,hashlib
import numpy as np
import pandas as pd
from scipy.stats import rankdata

class UnsupportedJoin(NotImplementedError): pass

def components(nodes, edges):
    groups=[{x} for x in nodes]
    for a,b,*_ in edges:
        x=next(g for g in groups if a in g);y=next(g for g in groups if b in g)
        if x is not y:x.update(y);groups.remove(y)
    return sorted([tuple(sorted(g)) for g in groups])

def topology(query,tables,unique_cache=None):
    unique_cache={} if unique_cache is None else unique_cache
    atoms=query[0];names=[a[0] for a in atoms]
    if len(set(names))!=len(names):raise UnsupportedJoin('FLAT paper excludes self joins')
    roles={}
    for t,cols,axes,_ in atoms:
        for c,axis in zip(cols,axes):roles.setdefault(axis,{})[t]=c
    candidates=[]
    for a,b in itertools.combinations(sorted(names),2):
        shared=[(r[a],r[b]) for _,r in sorted(roles.items()) if a in r and b in r]
        if shared:
            ca,cb=zip(*shared)
            def is_unique(t,columns):
                key=(t,tuple(columns))
                if key not in unique_cache:
                    unique_cache[key]=tables[t][columns[0]].is_unique if len(columns)==1 else not tables[t][list(columns)].duplicated().any()
                return unique_cache[key]
            unique=int(is_unique(a,ca))+int(is_unique(b,cb))
            candidates.append((-len(shared),-unique,a,b,tuple(ca),tuple(cb)))
    selected=[];groups=[{x} for x in names]
    for _,_,a,b,ca,cb in sorted(candidates):
        x=next(g for g in groups if a in g);y=next(g for g in groups if b in g)
        if x is y:continue
        selected.append((a,b,ca,cb));x.update(y);groups.remove(y)
    for axis,r in roles.items():
        if len(r)<2:continue
        links=[e for e in selected if e[0] in r and e[1] in r and (r[e[0]],r[e[1]]) in list(zip(e[2],e[3]))]
        if len(components(r,links))!=1:raise UnsupportedJoin('Cyclic join constraints cannot be represented by the paper\'s join tree')
    return [(ns,tuple(e for e in selected if e[0] in ns)) for ns in components(names,selected)]

def key_codes(tables, a,ca,b,cb):
    # factorize both sides jointly; SQL NULL never matches another NULL.
    va=tables[a][list(ca)];vb=tables[b][list(cb)]
    if len(ca)==1:
        merged=np.concatenate([va.iloc[:,0].to_numpy(),vb.iloc[:,0].to_numpy()])
        codes,_=pd.factorize(merged,sort=False)
    else:
        merged=pd.concat([va.set_axis(range(len(ca)),axis=1),vb.set_axis(range(len(cb)),axis=1)],ignore_index=True)
        codes,_=pd.factorize(pd.MultiIndex.from_frame(merged),sort=False)
    codes=codes.astype(np.int32);na=len(va);x=codes[:na];y=codes[na:]
    x[va.isna().any(axis=1).to_numpy()]=-1;y[vb.isna().any(axis=1).to_numpy()]=-1
    return x,y,int(codes.max())+1

class JoinTree:
    """Exact unfiltered tree messages and uniform full-outer-join sampling."""
    def __init__(self,tables,names,edges):
        self.names=names;self.edges=edges;self.n={t:len(tables[t]) for t in names};self.adj={t:[] for t in names};self.codes={};self.width={};self.messages={};self.rowweights={}
        for a,b,ca,cb in edges:
            x,y,k=key_codes(tables,a,ca,b,cb);self.codes[a,b]=x;self.codes[b,a]=y;self.width[a,b]=self.width[b,a]=k;self.adj[a].append(b);self.adj[b].append(a)
        for a,b,*_ in edges:self.message(a,b);self.message(b,a)
        # Prefer a small table as root; the resulting outer-join distribution is invariant.
        self.root=min(names,key=lambda t:(-len(self.adj[t]),self.n[t],t));self.parent={self.root:None};self.order=[self.root]
        for a in self.order:
            for b in sorted(self.adj[a]):
                if b!=self.parent[a]:self.parent[b]=a;self.order.append(b)
        self.candidates=[];self.masses=[]
        for a in self.order:
            p=self.parent[a];w=self.weights(a,p)
            eligible=np.ones(self.n[a],bool)
            if p is not None:
                code=self.codes[a,p];other=self.codes[p,a];counts=np.bincount(other[other>=0],minlength=self.width[a,p]);eligible=(code<0);valid=code>=0;eligible[valid]=counts[code[valid]]==0
            rows=np.flatnonzero(eligible).astype(np.int32);weights=w[rows] if not np.isscalar(w) else np.full(len(rows),w)
            self.candidates.append((a,rows,np.cumsum(weights)));self.masses.append(float(weights.sum()))
        self.population=math.fsum(self.masses)
        if not math.isfinite(self.population):raise OverflowError('Full outer join population exceeds float64')
    def weights(self,a,exclude):
        key=(a,exclude)
        if key in self.rowweights:return self.rowweights[key]
        w=1.
        for b in self.adj[a]:
            if b==exclude:continue
            message=self.message(b,a);code=self.codes[a,b];v=np.ones(len(code));valid=code>=0;v[valid]=np.maximum(message[code[valid]],1.);w=w*v
        self.rowweights[key]=w
        return w
    def message(self,a,b):
        if (a,b) in self.messages:return self.messages[a,b]
        w=self.weights(a,b);code=self.codes[a,b];valid=code>=0
        m=np.bincount(code[valid],weights=None if np.isscalar(w) else w[valid],minlength=self.width[a,b]).astype(float)
        self.messages[a,b]=m;return m
    def sample(self,n,rng):
        ids={t:np.full(n,-1,np.int32) for t in self.names}
        starts=rng.choice(len(self.candidates),n,p=np.asarray(self.masses)/self.population)
        indices={}
        for a in self.order:
            parent=self.parent[a];select=np.flatnonzero(starts==self.order.index(a));_,rows,cdf=self.candidates[self.order.index(a)]
            if len(select):ids[a][select]=rows[np.searchsorted(cdf,rng.random(len(select))*cdf[-1],side='right')]
            if parent is not None:
                select=np.flatnonzero(ids[parent]>=0);codes=self.codes[parent,a][ids[parent][select]];valid=codes>=0;select=select[valid];codes=codes[valid]
                childcodes=self.codes[a,parent];validchild=np.flatnonzero(childcodes>=0);order=validchild[np.argsort(childcodes[validchild],kind='stable')];key=childcodes[order];k=self.width[a,parent]
                counts=np.bincount(key,minlength=k);end=np.cumsum(counts);begin=end-counts
                ok=counts[codes]>0;select=select[ok];codes=codes[ok];w=self.weights(a,parent)
                if np.isscalar(w):pos=begin[codes]+(rng.random(len(select))*counts[codes]).astype(np.int64)
                else:
                    cdf=np.cumsum(w[order]);base=np.zeros(k);nonzero=begin>0;base[nonzero]=cdf[begin[nonzero]-1];mass=np.zeros(k);nonempty=counts>0;mass[nonempty]=cdf[end[nonempty]-1]-base[nonempty];pos=np.searchsorted(cdf,base[codes]+rng.random(len(select))*mass[codes],side='right')
                ids[a][select]=order[pos]
        return ids
    def correction(self,ids,subset):
        result=np.ones(len(next(iter(ids.values()))))
        for a in subset:
            for b in self.adj[a]:
                if b in subset:continue
                row=ids[a];good=row>=0;code=np.full(len(row),-1,np.int32);code[good]=self.codes[a,b][row[good]];good=code>=0;m=self.message(b,a);result[good]/=np.maximum(m[code[good]],1.)
        return result

def rdc(data,seed=17,sample=1024):
    """RDC: empirical copula, sine random features, canonical correlations."""
    rng=np.random.default_rng(seed);x=data if len(data)<=sample else data[rng.choice(len(data),sample,replace=False)]
    qs=[]
    for j in range(x.shape[1]):
        if np.ptp(x[:,j])==0:qs.append(None);continue
        u=rankdata(x[:,j],method='max')/len(x);features=np.sin(np.column_stack([u,np.ones(len(u))])@rng.normal(size=(2,10))/6);features-=features.mean(axis=0);q,s,_=np.linalg.svd(features,full_matrices=False);qs.append(q[:,s>max(s[0]*1e-7,1e-12)])
    out=np.eye(x.shape[1])
    for i,j in itertools.combinations(range(len(qs)),2):
        if qs[i] is not None and qs[j] is not None:out[i,j]=out[j,i]=min(1.,np.linalg.svd(qs[i].T@qs[j],compute_uv=False)[0])
    return out

@dataclass
class Histogram:
    scope:tuple
    values:np.ndarray
    probabilities:np.ndarray
    def __post_init__(self):
        self.scope_array=np.asarray(self.scope,int)
        self.minima=self.values.min(axis=0);self.maxima=self.values.max(axis=0)
    def probability(self,lower,upper,cache=None):return evaluate_density(self,lower,upper,{} if cache is None else cache)

def histogram(x,scope,bins=64):
    # Sparse empirical histogram preserves discrete equality support exactly.
    z=x[:,scope]
    values,counts=np.unique(z,axis=0,return_counts=True)
    return Histogram(tuple(scope),values,counts/len(z))

@dataclass
class Density:
    kind:str
    children:list
    weights:object=None
    bounds:object=None
    def __post_init__(self):
        nodes=self.children+([leaf for _,_,leaf in self.bounds] if self.bounds else [])
        self.scope_array=np.asarray(sorted(set(int(c) for n in nodes for c in n.scope_array)),int)
        self.minima=np.array([min(n.minima[list(n.scope_array).index(c)] for n in nodes if c in n.scope_array) for c in self.scope_array])
        self.maxima=np.array([max(n.maxima[list(n.scope_array).index(c)] for n in nodes if c in n.scope_array) for c in self.scope_array])
    def probability(self,l,u,cache=None):return evaluate_density(self,l,u,{} if cache is None else cache)

def evaluate_density(node,l,u,cache):
    scope=node.scope_array;lo=l[scope];hi=u[scope]
    if np.any(lo>hi) or np.any(lo>node.maxima) or np.any(hi<node.minima):return 0.
    if np.all(lo<=node.minima) and np.all(hi>=node.maxima):return 1.
    lo=np.maximum(lo,node.minima);hi=np.minimum(hi,node.maxima);key=(id(node),lo.tobytes(),hi.tobytes())
    if key in cache:return cache[key]
    if isinstance(node,Histogram):
        good=np.ones(len(node.values),bool)
        for j in range(len(scope)):
            if lo[j]>node.minima[j]:good&=node.values[:,j]>=lo[j]
            if hi[j]<node.maxima[j]:good&=node.values[:,j]<=hi[j]
        value=float(node.probabilities[good].sum())
    elif node.kind=='product':value=math.prod(c.probability(l,u,cache) for c in node.children)
    elif node.kind=='sum':value=math.fsum(w*c.probability(l,u,cache) for w,c in zip(node.weights,node.children))
    else:
        left=node.children[0];value=math.fsum(left.probability(np.maximum(l,a),np.minimum(u,b),cache)*leaf.probability(l,u,cache) for a,b,leaf in node.bounds)
    cache[key]=value;return value

def conditional_regions(x,targets,conditions,depth=0,lower=None,upper=None,rdc_sample=1024):
    d=x.shape[1];lower=np.full(d,-np.inf) if lower is None else lower;upper=np.full(d,np.inf) if upper is None else upper
    active=[c for c in conditions if np.ptp(x[:,c])>0];vary=[c for c in targets if np.ptp(x[:,c])>0]
    if len(x)<256 or depth>=3 or not active or not vary:return [(lower,upper,np.arange(len(x)))]
    cols=active+vary;corr=rdc(x[:,cols],sample=rdc_sample)[:len(active),len(active):];j,k=np.unravel_index(np.argmax(corr),corr.shape)
    if corr[j,k]<.3:return [(lower,upper,np.arange(len(x)))]
    c=active[j];threshold=float(np.median(x[:,c]));mask=x[:,c]<=threshold
    if mask.all() or not mask.any():threshold=float(np.nextafter(x[:,c].max(),-np.inf));mask=x[:,c]<=threshold
    if mask.all() or not mask.any():return [(lower,upper,np.arange(len(x)))]
    rows=[]
    for selected,left in [(np.flatnonzero(mask),True),(np.flatnonzero(~mask),False)]:
        lo=lower.copy();hi=upper.copy()
        if left:hi[c]=threshold
        else:lo[c]=np.nextafter(threshold,np.inf)
        for a,b,indices in conditional_regions(x[selected],targets,conditions,depth+1,lo,hi,rdc_sample):rows.append((a,b,selected[indices]))
    return rows

def fit_density(x,scope=None,depth=0,rdc_sample=1024):
    scope=tuple(range(x.shape[1])) if scope is None else tuple(scope)
    if len(scope)<=1 or len(x)<128 or depth>=4:return histogram(x,scope)
    variable=[c for c in scope if np.ptp(x[:,c])>0];constant=[c for c in scope if c not in variable]
    if constant:
        children=[histogram(x,[c]) for c in constant]
        if variable:children.append(fit_density(x,variable,depth+1,rdc_sample))
        return Density('product',children)
    matrix=rdc(x[:,scope],sample=rdc_sample);groups=components(range(len(scope)),[(i,j) for i,j in itertools.combinations(range(len(scope)),2) if matrix[i,j]>=.3])
    if len(groups)>1:return Density('product',[fit_density(x,[scope[i] for i in g],depth+1,rdc_sample) for g in groups])
    strong=components(range(len(scope)),[(i,j) for i,j in itertools.combinations(range(len(scope)),2) if matrix[i,j]>=.75]);h=max(strong,key=len)
    if len(h)>1:
        if len(h)==len(scope):return histogram(x,scope)
        target=[scope[i] for i in h];condition=[c for c in scope if c not in target];left=fit_density(x,condition,depth+1,rdc_sample);regions=conditional_regions(x,target,condition,rdc_sample=rdc_sample)
        return Density('factorize',[left],bounds=[(a,b,histogram(x[ix],target)) for a,b,ix in regions])
    # Two-way row clustering for weakly dependent attributes (sum node).
    from sklearn.cluster import KMeans
    sample=x[:,scope];scale=np.maximum(sample.std(axis=0),1e-12);z=(sample-sample.mean(axis=0))/scale
    rng=np.random.default_rng(17);fit=z if len(z)<=4096 else z[rng.choice(len(z),4096,False)];km=KMeans(n_clusters=2,random_state=17,n_init=1,max_iter=30).fit(fit);labels=km.predict(z);groups=[np.flatnonzero(labels==i) for i in range(2)]
    if any(len(g)==0 for g in groups):return histogram(x,scope)
    return Density('sum',[fit_density(x[g],scope,depth+1,rdc_sample) for g in groups],weights=[len(g)/len(x) for g in groups])

@dataclass
class Model:
    names:tuple
    edges:tuple
    columns:list
    sentinels:dict
    constants:dict
    density:object
    regions:list
    masks:list
    population:float
    training_seconds:float
    sample_rows:int
    def estimate(self,atoms):
        selected=tuple(sorted(a[0] for a in atoms));mask=sum(1<<self.names.index(t) for t in selected)
        if mask not in self.masks:raise UnsupportedJoin('Subset is disconnected in the fitted join tree')
        index=self.masks.index(mask);d=len(self.columns);l=np.full(d,-np.inf);u=np.full(d,np.inf);bycol={c:i for i,c in enumerate(self.columns)}
        for t,_,_,preds in atoms:
            conditions=[('__present',np.equal,1.)]+list(preds)
            for c,op,v in conditions:
                key=(t,c);v=float(v)
                if key in self.constants:
                    if (c!='__present' and self.constants[key]==self.sentinels[key]) or not op(self.constants[key],v):return 0.
                    continue
                j=bycol[key]
                # Every SQL comparison excludes NULL, including !=.
                l[j]=max(l[j],np.nextafter(self.sentinels[key],np.inf))
                if op is np.equal:l[j]=max(l[j],v);u[j]=min(u[j],v)
                elif op is np.greater:l[j]=max(l[j],np.nextafter(v,np.inf))
                elif op is np.greater_equal:l[j]=max(l[j],v)
                elif op is np.less:u[j]=min(u[j],np.nextafter(v,-np.inf))
                elif op is np.less_equal:u[j]=min(u[j],v)
                elif op is np.not_equal:
                    # Disjunction handled by inclusion/exclusion in Estimator.
                    raise ValueError('Split != before density evaluation')
                else:raise ValueError('Unsupported predicate')
        if np.any(l>u):return 0.
        cache={}
        prob=math.fsum(self.density.probability(np.maximum(l,lo),np.minimum(u,hi),cache)*means[index] for lo,hi,means in self.regions)
        return max(0.,self.population*prob)


def build_model(tables,names,edges,seed=17,n=100000,rdc_sample=1024):
    tick=time.perf_counter();tree=JoinTree(tables,names,edges);rng=np.random.default_rng(seed);ids=tree.sample(n,rng);columns=[];arrays=[];sentinels={};constants={}
    # Join keys are modeled only when a filter can reference them: keep all loaded attributes.
    for t in names:
        source=tables[t];rows=ids[t];present=rows>=0
        for c in ['__present',*source.columns]:
            if c=='__present':v=present.astype(float);sentinel=-1.
            else:
                raw=source[c].to_numpy(dtype=float,na_value=np.nan);finite=raw[np.isfinite(raw)];minimum=float(finite.min()) if len(finite) else 0.;maximum=float(finite.max()) if len(finite) else 0.;sentinel=minimum-max(1.,maximum-minimum+1.);v=np.full(n,sentinel);v[present]=raw[rows[present]];v[~np.isfinite(v)]=sentinel
            key=(t,c);sentinels[key]=sentinel
            if np.ptp(v)==0:constants[key]=float(v[0]);continue
            columns.append(key);arrays.append(v)
    x=np.column_stack(arrays) if arrays else np.zeros((n,0));masks=[];corrections=[]
    for mask in range(1,1<<len(names)):
        subset={t for j,t in enumerate(names) if mask&(1<<j)}
        if len(components(subset,[e for e in edges if e[0] in subset and e[1] in subset]))==1:
            masks.append(mask);corrections.append(tree.correction(ids,subset))
    correction=np.column_stack(corrections)
    # Scattering targets are boundary multiplicities; log is monotone and preserves RDC copulas.
    scats=[]
    for a,b,*_ in edges:
        for v,w in [(a,b),(b,a)]:
            row=ids[v];good=row>=0;code=np.full(n,-1,np.int32);code[good]=tree.codes[v,w][row[good]];good=code>=0;z=np.ones(n);z[good]=np.maximum(tree.message(w,v)[code[good]],1.);scats.append(np.log1p(z))
    print('FITTING',names,'population',tree.population,'columns',x.shape[1],flush=True)
    density=fit_density(x,rdc_sample=rdc_sample) if x.shape[1] else Histogram((),np.empty((1,0)),np.ones(1))
    joined=np.column_stack([x,*scats]);regions=conditional_regions(joined,list(range(x.shape[1],joined.shape[1])),list(range(x.shape[1])),rdc_sample=rdc_sample)
    fitted=[(lo[:x.shape[1]],hi[:x.shape[1]],correction[ix].mean(axis=0)) for lo,hi,ix in regions]
    return Model(names,edges,columns,sentinels,constants,density,fitted,masks,tree.population,time.perf_counter()-tick,n)

class Estimator:
    def __init__(self,tables,domains,training,directory,config):
        self.models=[];self.topologies={};self.unsupported={};directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        # Structural templates only. Filters/truths are deliberately discarded.
        from common import subset
        templates={};whole=config['queries']
        # Compute PK information once, outside repeated template extraction.
        schema={t:df for t,df in tables.items()};unique_cache={}
        for q in whole:
            for mask in range(1,1<<len(q[0])):
                part=subset(q,mask);sig=signature(part)
                if sig in self.topologies or sig in self.unsupported:continue
                try:
                    ts=topology(part,schema,unique_cache);self.topologies[sig]=ts
                    for ns,es in ts:templates[(ns,es)]=None
                except UnsupportedJoin as exc:self.unsupported[sig]=str(exc)
        # A model covers connected subtrees with the same equality edges.
        candidates=sorted(templates,key=lambda x:(-len(x[0]),x));chosen=[]
        for ns,es in candidates:
            if any(covers(a,b,ns,es) for a,b in chosen):continue
            chosen.append((ns,es))
        save_json(directory/'templates.json',dict(models=[dict(tables=a,edges=b) for a,b in chosen],supported_structures=len(self.topologies),unsupported_structures=self.unsupported))
        for i,(ns,es) in enumerate(chosen):
            digest=hashlib.sha256(repr((ns,es)).encode()).hexdigest()[:16];path=directory/('model_'+digest+'.pkl')
            if path.exists():
                with path.open('rb') as f:model=pickle.load(f)
            else:
                model=build_model(tables,ns,es,config.get('seed',17),config.get('training_rows',100000),config.get('rdc_sample',1024));tmp=path.with_suffix('.tmp')
                with tmp.open('wb') as f:pickle.dump(model,f,pickle.HIGHEST_PROTOCOL)
                tmp.replace(path)
            self.models.append(model);print('MODEL',i+1,'/',len(chosen),ns,model.training_seconds,flush=True)
            save_json(directory/'model_progress.json',dict(completed=len(self.models),expected=len(chosen)))
        # Drop source data and degree messages: only fitted densities and correction expectations deploy.
        self.metrics=dict(implementation='Independent FLAT reimplementation, fully merged structural-template groups; not original author implementation',preprocessing_seconds=sum(m.training_seconds for m in self.models),serialized_state_bytes=sum(p.stat().st_size for p in directory.glob('model_*.pkl')),state_size_kind='FSPN densities and conditional scattering expectation tables',models=len(self.models),training_rows=config.get('training_rows',100000),rdc_sample=config.get('rdc_sample',1024),settings=dict(table_group_rdc_threshold=0.,density_rdc_threshold=.3,strong_rdc_threshold=.75,histogram_bins='empirical discrete support',density_max_depth=4,conditional_max_depth=3),limitations=['Fully merged template groups instead of default correlation-based schema grouping','Bounded grids and sparse empirical histograms; no original-system parity claim','Cyclic/self joins explicitly unsupported'])
        save_json(directory/'metrics.json',self.metrics)
    def estimate(self,query):
        # Exact disjoint split for !=; filter literals never affect model training.
        for i,(t,cs,axes,preds) in enumerate(query[0]):
            for j,(c,op,v) in enumerate(preds):
                if op is np.not_equal:
                    values=[]
                    for alternative in [np.less,np.greater]:
                        atoms=list(query[0]);p=list(preds);p[j]=(c,alternative,v);atoms[i]=(t,cs,axes,p);values.append(self.estimate((atoms,*query[1:])))
                    return math.fsum(values)
        sig=signature(query)
        if sig in self.unsupported:raise UnsupportedJoin(self.unsupported[sig])
        ts=self.topologies.get(sig)
        if ts is None:raise UnsupportedJoin('Unseen structural template')
        result=1.
        for ns,es in ts:
            model=next((m for m in self.models if covers(m.names,m.edges,ns,es)),None)
            if model is None:raise UnsupportedJoin('No covering model')
            result*=model.estimate([a for a in query[0] if a[0] in ns])
        return float(result)
    def close(self):pass

def signature(q):return repr(sorted((t,tuple(zip(cs,axes))) for t,cs,axes,_ in q[0]))
def covers(names,edges,subset,subedges):
    return set(subset)<=set(names) and set(e for e in edges if e[0] in subset and e[1] in subset)==set(subedges) and len(components(subset,subedges))==1

def save_json(path,value):
    path=Path(path);tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');tmp.replace(path)
