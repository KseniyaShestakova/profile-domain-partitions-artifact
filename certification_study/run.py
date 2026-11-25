"""Exact-statistic audit of saved partitions; source databases/maps are read-only.

Run with multidataset_study/bc-env/bin/python certification_study/run.py DATASET.
DATASET is stats, imdb, or financial. No query answers enter partition fitting.
"""
import os
for name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[name] = '1'
import sys
import select  # Prevent the historical partition_search/select.py from shadowing stdlib.
import json
import time
import hashlib
import itertools
from pathlib import Path
from dataclasses import dataclass
import numpy as np
import pandas as pd
import duckdb
import sqlglot
from sqlglot import exp

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent
sys.path.append(str(ROOT / 'real_ce_benchmark'))
import benchmark as bm

METHODS = ('frequency', 'spectral', 'degree_preserved')
CONFIGS = [(k, m) for k in (32, 64) for m in METHODS]
FIN_DOMAINS = {
    'account': [('account','account_id'),('trans','account_id'),('loan','account_id'),('orders','account_id'),('disp','account_id')],
    'client': [('client','client_id'),('disp','client_id')],
    'disposition': [('disp','disp_id'),('card','disp_id')],
    'district': [('district','A1'),('account','district_id'),('client','district_id')],
}


def qi(s):
    return '"' + s.replace('"', '""') + '"'


def no_alias(e):
    e = e.copy()
    for c in e.find_all(exp.Column):
        c.set('table', None)
    return e.sql(dialect='duckdb')


def native(obj):
    if isinstance(obj, np.generic):
        return obj.item()
    raise TypeError(type(obj).__name__)


@dataclass
class Atom:
    table: str
    cols: tuple
    domains: tuple
    conditions: tuple
    axes: tuple = ()

    @property
    def signature(self):
        return (self.table, self.cols, self.domains, self.conditions)


class Dataset:
    def __init__(self, name):
        self.name = name
        self.start = time.perf_counter()
        self.frames = {}
        if name == 'stats':
            self.db, _ = bm.load()
            self.domains = {d: [(t,c) for t,cs in roles.items() for c in cs]
                            for d,roles in [('u',bm.USER),('p',bm.POST)]}
            self.queries = json.loads((ROOT/'real_ce_benchmark/results.json').read_text())['rows']
            self.saved_path = ROOT/'partition_search/spectral_adjustments/stats.json'
            self.map_paths = [ROOT/'partition_search/spectral_adjustments/stats_maps.npz']
        elif name == 'financial':
            self.db = duckdb.connect(':memory:')
            self.domains = FIN_DOMAINS
            enc = json.loads((ROOT/'financial_study/data_manifest.json').read_text())['encodings']
            for path in sorted((ROOT/'financial_study/data').glob('*.asc')):
                t = 'orders' if path.stem == 'order' else path.stem
                df = pd.read_csv(path, sep=';', encoding='cp1250', na_values=['?'], low_memory=False)
                for c in df:
                    if pd.api.types.is_numeric_dtype(df[c]):
                        df[c] = df[c].astype(float)
                    elif t == 'card' and c == 'issued':
                        df[c] = pd.to_numeric(df[c].str.slice(0,6)).astype(float)
                    else:
                        df[c] = df[c].map(enc[t+'.'+c]).astype(float)
                self.frames[t] = df
                self.db.register(t, df)
            self.queries = json.loads((ROOT/'financial_study/queries.json').read_text())
            self.saved_path = ROOT/'financial_study/results.json'
            self.map_paths = [ROOT/'financial_study/partitions.npz']
        elif name == 'imdb':
            self.db = duckdb.connect(str(ROOT/'imdb_full_study/data/imdb_full.duckdb'), read_only=True)
            tables = [t for t, in self.db.execute('SHOW TABLES').fetchall()]
            self.domains = {'movie': [(t,'id' if t=='title' else 'movie_id') for t in sorted(tables)]}
            self.queries = json.loads((ROOT/'imdb_full_study/queries.json').read_text())
            self.saved_path = ROOT/'imdb_full_study/results.json'
            self.map_paths = [ROOT/'imdb_full_study/keys.npy'] + [ROOT/f'imdb_full_study/{m}_{k}_labels.npy' for k,m in CONFIGS]
        else:
            raise ValueError(name)
        self.db.execute('SET threads=1')
        self.db.execute("SET memory_limit='3GB'")
        self.keys = {}
        self.maps = {}
        if name == 'imdb':
            self.keys['movie'] = np.load(self.map_paths[0])
            for k,m in CONFIGS:
                self.maps[k,m] = {'movie': np.load(ROOT/f'imdb_full_study/{m}_{k}_labels.npy')}
        else:
            archive = np.load(self.map_paths[0])
            self.keys = {d: archive[d+'_keys'] for d in self.domains}
            self.maps = {(k,m): {d: archive[f'{k}_{m}_{d}'] for d in self.domains} for k,m in CONFIGS}
        self.sizes = {cfg: {d: np.bincount(labels).astype(float) for d,labels in maps.items()}
                      for cfg,maps in self.maps.items()}
        self.lookup = {(t.lower(),c.lower()): d for d,roles in self.domains.items() for t,c in roles}
        self.tables = sorted({t for roles in self.domains.values() for t,c in roles})
        self.populations = {t: int(self.db.execute(f'SELECT COUNT(*) FROM {qi(t)}').fetchone()[0]) for t in self.tables}
        self.saved = json.loads(self.saved_path.read_text())
        self.saved_full = {(c['K'],c['method']): c['rows'] for c in self.saved['configs']
                           if c['budget'] is None and c['method'] in METHODS}
        self.saved_sample = {(c['K'],c['method']): c['rows'] for c in self.saved['configs']
                             if c['budget']==8192 and c['seed']==17 and c['method'] in METHODS}
        self.atoms = []
        self.query_domains = []
        for q in self.queries:
            _, tabs, keys, local, _, groups = bm.parse(q.get('encoded_sql', q['sql']))
            domains = [self.lookup[(tabs[g[0][0]].lower(),g[0][1].lower())] for g in groups]
            atoms = []
            for alias,t in tabs.items():
                cols = tuple(sorted(keys[alias]))
                axes = tuple(next(i for i,g in enumerate(groups) if (alias,c) in g) for c in cols)
                assert len(set(axes)) == len(axes)
                atoms.append(Atom(t,cols,tuple(domains[a] for a in axes),tuple(no_alias(e) for e in local[alias]),axes))
            self.atoms.append(atoms)
            self.query_domains.append(domains)
        self.factor_cache = {}
        self.stat_cache = {}
        self.sample_cache = {}
        self.feature_cache = {}
        print(name, 'loaded', self.populations, 'queries',len(self.queries),flush=True)

    def grouped(self, atom):
        key = atom.signature
        if key in self.factor_cache:
            return self.factor_cache[key]
        where = ' AND '.join(list(atom.conditions)+[qi(c)+' IS NOT NULL' for c in atom.cols]) or 'TRUE'
        select_cols = ','.join(qi(c) for c in atom.cols)
        sql = f'SELECT {select_cols},COUNT(*) AS __cnt FROM {qi(atom.table)} WHERE {where} GROUP BY {select_cols}'
        data = self.db.execute(sql).fetchnumpy()
        indices = []
        for c,d in zip(atom.cols,atom.domains):
            x = data[c]; ix = np.searchsorted(self.keys[d],x)
            assert np.array_equal(self.keys[d][ix],x)
            indices.append(ix)
        result = (indices,data['__cnt'].astype(float))
        self.factor_cache[key] = result
        return result

    def stats(self, atom, cfg):
        key = (atom.signature,cfg)
        if key in self.stat_cache:
            return self.stat_cache[key]
        idx,counts = self.grouped(atom)
        sizes = [self.sizes[cfg][d] for d in atom.domains]
        shape = tuple(len(s) for s in sizes)
        codes = np.zeros(len(counts),np.int64)
        volume = np.ones(shape)
        for a,(ix,d,s) in enumerate(zip(idx,atom.domains,sizes)):
            codes = codes*len(s)+self.maps[cfg][d][ix]
            sh = [1]*len(shape);sh[a]=len(s);volume*=s.reshape(sh)
        cells = int(np.prod(shape))
        total = np.bincount(codes,weights=counts,minlength=cells).reshape(shape)
        squares = np.bincount(codes,weights=counts*counts,minlength=cells).reshape(shape)
        occupied = np.bincount(codes,minlength=cells).reshape(shape)
        mean = total/volume
        variance = np.maximum(0,squares/volume-mean*mean)
        hi = np.zeros(cells);np.maximum.at(hi,codes,counts);hi=hi.reshape(shape)
        lo = np.full(cells,np.inf);np.minimum.at(lo,codes,counts);lo=lo.reshape(shape)
        lo[occupied<volume]=0;lo[~np.isfinite(lo)]=0
        discrepancy = {0: np.zeros(shape)}
        for subset in range(1,1<<len(shape)):
            if subset == (1<<len(shape))-1:
                q = counts
                private = np.ones(shape)
                boundary_volume = volume
                groups = codes
            else:
                # Group by cell and exact boundary keys; private values are averaged out.
                arrays=[codes]+[idx[a] for a in range(len(shape)) if subset>>a&1]
                _,inverse=np.unique(np.stack(arrays,axis=1),axis=0,return_inverse=True)
                grouped_counts=np.bincount(inverse,weights=counts)
                grouped_cells=np.zeros(len(grouped_counts),np.int64)
                grouped_cells[inverse]=codes
                groups=grouped_cells
                private=np.ones(shape)
                for a,s in enumerate(sizes):
                    if not subset>>a&1:
                        sh=[1]*len(shape);sh[a]=len(s);private*=s.reshape(sh)
                boundary_volume=volume/private
                q=grouped_counts/private.ravel()[groups]
            observed=np.bincount(groups,minlength=cells).reshape(shape)
            absolute=np.bincount(groups,weights=np.abs(q-mean.ravel()[groups]),minlength=cells).reshape(shape)
            discrepancy[subset]=(absolute+(boundary_volume-observed)*mean)/(2*boundary_volume)
        result=dict(F=total,mu=mean,sigma=np.sqrt(variance),M=hi,lo=lo,d=discrepancy,
                    volume=volume,occupied=occupied)
        self.stat_cache[key]=result
        return result

    def broadcast(self, arr, axes, dims):
        order=np.argsort(axes)
        if len(axes)>1:arr=arr.transpose(order)
        shape=[1]*dims
        for pos in order:shape[axes[pos]]=arr.shape[list(order).index(pos)]
        return arr.reshape(shape)

    def evaluate(self, atoms, domains, cfg, factors):
        shape=tuple(len(self.sizes[cfg][d]) for d in domains)
        value=np.ones(shape)
        for atom,factor in zip(atoms,factors):
            value*=self.broadcast(factor,atom.axes,len(domains))
        for axis,d in enumerate(domains):
            degree=sum(axis in a.axes for a in atoms)
            sh=[1]*len(domains);sh[axis]=shape[axis]
            value*=self.sizes[cfg][d].reshape(sh)**(1-degree)
        return float(value.sum())

    def truth(self, atoms):
        registered=[]
        for i,a in enumerate(atoms):
            idx,counts=self.grouped(a)
            frame={f'x{axis}':ix for axis,ix in zip(a.axes,idx)}
            frame['cnt']=counts.astype(np.int64)
            name=f'__cert_factor_{i}'
            self.db.register(name,pd.DataFrame(frame));registered.append(name)
        where=[]
        for axis in sorted({x for a in atoms for x in a.axes}):
            ids=[i for i,a in enumerate(atoms) if axis in a.axes]
            where.extend(f'f{ids[0]}.x{axis}=f{j}.x{axis}' for j in ids[1:])
        product='*'.join(f'CAST(f{i}.cnt AS HUGEINT)' for i in range(len(atoms)))
        sql='SELECT COALESCE(SUM('+product+'),0) FROM '+','.join(f'{name} f{i}' for i,name in enumerate(registered))
        if where:sql+=' WHERE '+' AND '.join(where)
        result=int(self.db.execute(sql).fetchone()[0])
        for name in registered:self.db.unregister(name)
        return result

    def prepare_samples(self):
        rng=np.random.default_rng(17)
        self.sample_frames={}
        for t in self.tables:
            df=self.frames.get(t)
            if df is None:df=self.db.execute(f'SELECT * FROM {qi(t)}').df()
            n=len(df);m=min(n,8192)
            ix=np.arange(n) if n==m else rng.choice(n,m,replace=False)
            sample=df.iloc[ix].copy();sample['__weight']=n/m
            self.sample_frames[t]=sample
            self.db.register('__cert_sample_'+t,sample)

    def sampled_factor(self, atom, cfg):
        key=(atom.signature,cfg)
        if key in self.sample_cache:return self.sample_cache[key]
        where=' AND '.join(list(atom.conditions)+[qi(c)+' IS NOT NULL' for c in atom.cols]) or 'TRUE'
        data=self.db.execute('SELECT '+','.join(qi(c) for c in atom.cols)+',SUM(__weight) AS __cnt FROM '+
                             qi('__cert_sample_'+atom.table)+' WHERE '+where+' GROUP BY '+','.join(qi(c) for c in atom.cols)).fetchnumpy()
        codes=np.zeros(len(data['__cnt']),np.int64);shape=[]
        for c,d in zip(atom.cols,atom.domains):
            ix=np.searchsorted(self.keys[d],data[c]);size=len(self.sizes[cfg][d]);shape.append(size)
            codes=codes*size+self.maps[cfg][d][ix]
        value=np.bincount(codes,weights=data['__cnt'],minlength=int(np.prod(shape))).reshape(shape)
        self.sample_cache[key]=value
        return value


def certificate(ds, atoms, domains, cfg):
    stats=[ds.stats(a,cfg) for a in atoms]
    dims=len(domains);shape=tuple(len(ds.sizes[cfg][d]) for d in domains)
    mu=[ds.broadcast(s['mu'],a.axes,dims) for s,a in zip(stats,atoms)]
    sigma=[ds.broadcast(s['sigma'],a.axes,dims) for s,a in zip(stats,atoms)]
    hi=[ds.broadcast(s['M'],a.axes,dims) for s,a in zip(stats,atoms)]
    lo=[ds.broadcast(s['lo'],a.axes,dims) for s,a in zip(stats,atoms)]
    volume=np.ones(shape)
    for axis,d in enumerate(domains):
        sh=[1]*dims;sh[axis]=shape[axis];volume*=ds.sizes[cfg][d].reshape(sh)
    m=len(atoms);full=(1<<m)-1
    # Optimal boundary certificate over all atom orders, independently per cell.
    maxprod={0:np.ones(shape)};minprod={0:np.ones(shape)};dynamic={0:np.zeros(shape)}
    for subset in range(1,full+1):
        first=(subset&-subset).bit_length()-1;rest=subset^(1<<first)
        maxprod[subset]=maxprod[rest]*hi[first]
        minprod[subset]=minprod[rest]*lo[first]
        best=np.full(shape,np.inf)
        for i in range(m):
            if not subset>>i&1:continue
            suffix=subset^(1<<i)
            future={axis for j,a in enumerate(atoms) if suffix>>j&1 for axis in a.axes}
            boundary=sum(1<<p for p,axis in enumerate(atoms[i].axes) if axis in future)
            d=ds.broadcast(stats[i]['d'][boundary],atoms[i].axes,dims)
            term=d*(maxprod[suffix]-minprod[suffix])+mu[i]*dynamic[suffix]
            best=np.minimum(best,term)
        dynamic[subset]=best
    variance=np.full(shape,np.inf)
    for order in [list(range(m)),list(reversed(range(m)))]:
        bound=np.zeros(shape)
        for ii,i in enumerate(order[:-1]):
            for jj in range(ii+1,m):
                j=order[jj];term=sigma[i]*sigma[j]
                for k in order[:jj]:
                    if k!=i:term=term*mu[k]
                for k in order[jj+1:]:term=term*hi[k]
                bound+=term
        variance=np.minimum(variance,bound)
    Bvar=float((volume*variance).sum());Bbd=float((volume*dynamic[full]).sum())
    B=float((volume*np.minimum(variance,dynamic[full])).sum())
    estimate=ds.evaluate(atoms,domains,cfg,[s['F'] for s in stats])
    active=np.ones(shape,dtype=bool)
    model=volume.copy()
    for v in mu:active &= v>0;model*=v
    low_cv=np.ones(shape,dtype=bool);low_range=np.ones(shape,dtype=bool)
    for v,sd,h in zip(mu,sigma,hi):
        low_cv &= sd <= .1*v+1e-12
        low_range &= h <= 2*v+1e-12
    cv_mass=float(model[active&low_cv].sum()/estimate) if estimate else 1.
    range_mass=float(model[active&low_range].sum()/estimate) if estimate else 1.
    return dict(estimate=estimate,bound_variance=Bvar,bound_boundary=Bbd,bound_structural=B,
                model_mass_all_cv_le_01=cv_mass,model_mass_all_max_over_mean_le_2=range_mass)


def build_pairs(ds):
    pairs={};query_pairs=[]
    for qindex,atoms in enumerate(ds.atoms):
        ids=[]
        for i,j in itertools.combinations(range(len(atoms)),2):
            common=set(atoms[i].axes)&set(atoms[j].axes)
            if not common:continue
            assert len(common)==1
            axis=next(iter(common));pair=[]
            for atom in [atoms[i],atoms[j]]:
                pos=atom.axes.index(axis)
                pair.append(Atom(atom.table,(atom.cols[pos],),(atom.domains[pos],),atom.conditions,(0,)))
            # Canonical, fixed orientation independent of observed accuracy.
            pair.sort(key=lambda a:repr(a.signature))
            key=tuple(a.signature for a in pair)
            if key not in pairs:pairs[key]=dict(id=len(pairs),atoms=pair,queries=[])
            item=pairs[key];item['queries'].append(qindex);ids.append(item['id'])
        query_pairs.append(ids)
    return list(pairs.values()),query_pairs


def unary_vector(ds,atom):
    idx,counts=ds.grouped(atom);v=np.zeros(len(ds.keys[atom.domains[0]]));v[idx[0]]=counts
    return v


def calibration(ds, first, second, cfg, f):
    # Vary the first declared predicate of second, keeping all others fixed.
    if not second.conditions:return None
    expression=sqlglot.parse_one(second.conditions[0],read='duckdb')
    assert isinstance(expression,(exp.EQ,exp.GT,exp.GTE,exp.LT,exp.LTE))
    attr=expression.this.name
    key=(second.table,second.cols[0],attr,second.conditions[1:])
    if getattr(ds,'calibration_key',None)!=key:
        conditions=list(second.conditions[1:])+[qi(second.cols[0])+' IS NOT NULL',qi(attr)+' IS NOT NULL']
        data=ds.db.execute(f'SELECT {qi(second.cols[0])} AS k, {qi(attr)} AS a, COUNT(*) AS cnt FROM {qi(second.table)} WHERE '+
                           ' AND '.join(conditions)+f' GROUP BY {qi(second.cols[0])},{qi(attr)}').fetchnumpy()
        ix=np.searchsorted(ds.keys[second.domains[0]],data['k'])
        _,codes=np.unique(data['a'],return_inverse=True)
        ds.calibration_data=(ix,codes,data['cnt'].astype(float));ds.calibration_key=key
    ix,codes,counts=ds.calibration_data
    labels=ds.maps[cfg][first.domains[0]];sizes=ds.sizes[cfg][first.domains[0]]
    means=np.bincount(labels,weights=f,minlength=len(sizes))/sizes
    G=np.bincount(codes,weights=(f[ix]-means[labels[ix]])*counts)
    if len(G)==0:return dict(bound=0.,kind=type(expression).__name__,attribute=attr)
    if isinstance(expression,exp.EQ):B=float(np.max(np.abs(G)))
    elif isinstance(expression,(exp.GT,exp.GTE)):B=float(np.max(np.abs(np.cumsum(G[::-1]))))
    else:B=float(np.max(np.abs(np.cumsum(G))))
    return dict(bound=B,kind=type(expression).__name__,attribute=attr)


def audit_pairs(ds,pairs):
    rows=[];by_pair={}
    for item in pairs:
        i=item['id'];a,b=item['atoms'];d=a.domains[0]
        f=unary_vector(ds,a);s=unary_vector(ds,b)
        fa=unary_vector(ds,Atom(a.table,a.cols,a.domains,(),(0,)))
        sb=unary_vector(ds,Atom(b.table,b.cols,b.domains,(),(0,)))
        m2m=bool(np.any((fa>1)&(sb>1)));filtered_m2m=bool(np.any((f>1)&(s>1)))
        truth=float(f@s)
        assert truth < 2**53
        for cfg in CONFIGS:
            record=certificate(ds,[a,b],[d],cfg)
            cal=calibration(ds,a,b,cfg,f)
            bound=record['bound_structural']
            if cal is not None:bound=min(bound,cal['bound'])
            err=abs(truth-record['estimate'])
            assert err<=bound+1e-6*max(1,truth,record['estimate'])
            record.update(dataset=ds.name,pair=i,K=cfg[0],method=cfg[1],truth=truth,
                          absolute_error=err,bound_best=bound,calibration=cal,
                          many_to_many=m2m,filtered_many_to_many=filtered_m2m,
                          source_queries=sorted(set(item['queries'])),tables=[a.table,b.table],domain=d)
            rows.append(record);by_pair[i,cfg]=record
        if i%25==0:print(ds.name,'pairs',i,'/',len(pairs),flush=True)
    return rows,by_pair


def audit_queries(ds,query_pairs,pair_results):
    ds.prepare_samples()
    # Union covers all original-query factor cells, all six partition configurations.
    L=sum(sum(int(np.prod([len(ds.sizes[cfg][d]) for d in a.domains])) for a in atoms)
          for cfg in CONFIGS for atoms in ds.atoms)
    delta=.05
    rows=[]
    for qindex,(q,atoms,domains) in enumerate(zip(ds.queries,ds.atoms,ds.query_domains)):
        truth=ds.truth(atoms)
        assert truth==q['truth'],(ds.name,qindex,truth,q['truth'])
        m2m=any(pair_results[p,CONFIGS[0]]['many_to_many'] for p in query_pairs[qindex])
        filtered_m2m=any(pair_results[p,CONFIGS[0]]['filtered_many_to_many'] for p in query_pairs[qindex])
        for cfg in CONFIGS:
            record=certificate(ds,atoms,domains,cfg)
            expected=ds.saved_full[cfg][qindex]['estimate']
            assert np.isclose(record['estimate'],expected,rtol=1e-9,atol=1e-6),(ds.name,qindex,cfg,record['estimate'],expected)
            B=record['bound_structural']
            calibration_bound=None
            if len(atoms)==2:
                pair=pair_results[query_pairs[qindex][0],cfg]
                if pair['calibration'] is not None:
                    calibration_bound=pair['calibration']['bound'];B=min(B,calibration_bound)
            fhat=[ds.sampled_factor(a,cfg) for a in atoms]
            estimate_sample=ds.evaluate(atoms,domains,cfg,fhat)
            expected_sample=ds.saved_sample[cfg][qindex]['estimate']
            assert np.isclose(estimate_sample,expected_sample,rtol=1e-8,atol=1e-5),(ds.name,qindex,cfg,'sample',estimate_sample,expected_sample)
            lowers=[];uppers=[]
            for atom,fh in zip(atoms,fhat):
                N=ds.populations[atom.table];m=min(N,8192)
                t=0 if m==N else np.sqrt(N*N/(2*m)*np.log(2*L/delta))
                lowers.append(np.maximum(0,fh-t));uppers.append(np.minimum(N,fh+t))
            low=ds.evaluate(atoms,domains,cfg,lowers);high=ds.evaluate(atoms,domains,cfg,uppers)
            S=max(estimate_sample-low,high-estimate_sample)
            err=abs(record['estimate']-truth)
            assert err<=B+1e-6*max(1,truth,record['estimate'])
            record.update(dataset=ds.name,query=qindex,K=cfg[0],method=cfg[1],template=q.get('template'),atoms=len(atoms),variables=len(domains),
                          many_to_many=m2m,filtered_many_to_many=filtered_m2m,truth=truth,absolute_error=err,
                          bound_best=B,bound_calibration=calibration_bound,lower=max(0,record['estimate']-B),upper=record['estimate']+B,
                          sample_estimate=estimate_sample,sampling_radius=S,sample_total_radius=B+S,
                          sample_lower=max(0,low-B),sample_upper=high+B,
                          sample_interval_covers=bool(max(0,low-B)<=truth<=high+B))
            rows.append(record)
        if qindex%10==0:print(ds.name,'queries',qindex,'/',len(ds.queries),flush=True)
    return rows,dict(delta=delta,union_cell_count=L,sample_seed=17,budget_per_table=8192)


def numeric_column(series):
    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        v=series.to_numpy(dtype='datetime64[us]')
        return np.where(np.isnat(v),np.nan,v.astype(np.int64).astype(float))
    return series.to_numpy(dtype=float,na_value=np.nan)


def build_features(ds,domain):
    """Full, untruncated H/log-degree/raw-degree diagnostic matrix, in float64.

    Histogram construction matches the scripts' marginal quantile design.
    Uses sequential role scans; does not retain all full IMDb tables in memory.
    """
    roles=ds.domains[domain];n=len(ds.keys[domain]);degrees=np.zeros((n,len(roles)))
    descriptor=[]
    # Discover widths using one attribute column at a time (bounded working memory).
    for t,key in roles:
        for c,typ,*_ in ds.db.execute(f'DESCRIBE {qi(t)}').fetchall():
            if c==key:continue
            series=ds.db.execute(f'SELECT {qi(c)} FROM {qi(t)} WHERE {qi(key)} IS NOT NULL').df()[c]
            values=numeric_column(series);finite=np.isfinite(values)
            edges=np.unique(np.quantile(values[finite],np.linspace(0,1,9)[1:-1])) if finite.any() else np.array([])
            descriptor.append((t,key,c,edges,len(edges)+2))
    p=sum(x[4] for x in descriptor)
    profile=np.zeros((n,p))
    offset=0
    for j,(t,key) in enumerate(roles):
        keys=ds.db.execute(f'SELECT {qi(key)} FROM {qi(t)} WHERE {qi(key)} IS NOT NULL').fetchnumpy()[key]
        ix=np.searchsorted(ds.keys[domain],keys)
        assert np.array_equal(ds.keys[domain][ix],keys)
        degrees[:,j]=np.bincount(ix,minlength=n)
        for tt,kk,c,edges,width in descriptor:
            if (tt,kk)!=(t,key):continue
            series=ds.db.execute(f'SELECT {qi(c)} FROM {qi(t)} WHERE {qi(key)} IS NOT NULL').df()[c]
            v=numeric_column(series);code=np.searchsorted(edges,v);code[~np.isfinite(v)]=width-1
            histogram=np.bincount(ix*width+code,minlength=n*width).reshape(n,width)
            profile[:,offset:offset+width]=histogram;offset+=width
        print(ds.name,'profile',domain,t,key,flush=True)
    if p==0:profile=degrees.copy()
    mass=np.maximum(profile.sum(axis=1,keepdims=True),1)
    profile/=mass;np.sqrt(profile,out=profile)
    logd=np.log1p(degrees);logd/=np.maximum(np.sqrt(np.mean(logd*logd,axis=0)),1)
    raw=degrees/np.maximum(np.sqrt(np.mean(degrees*degrees,axis=0)),1)
    X=np.concatenate([profile,logd,raw],axis=1)
    return X,degrees.sum(axis=1)


def assumption_audit(ds,pairs,pair_rows):
    results=[];features_summary=[];frequency_rows=[]
    for domain in ds.domains:
        local=[p for p in pairs if p['atoms'][0].domains[0]==domain]
        if not local:continue
        X,g=build_features(ds,domain);n,p=X.shape
        sx=X.sum(axis=0);gram=X.T@X;centered=gram-np.outer(sx,sx)/n
        inverse=np.linalg.pinv(centered,rcond=1e-10)
        block_sums={};residual_grams={}
        for cfg in CONFIGS:
            labels=ds.maps[cfg][domain];sizes=ds.sizes[cfg][domain]
            sums=np.stack([np.bincount(labels,weights=X[:,j],minlength=len(sizes)) for j in range(p)],axis=1)
            block_sums[cfg]=sums
            residual_grams[cfg]=gram-(sums.T/sizes)@sums
            residual_grams[cfg]=(residual_grams[cfg]+residual_grams[cfg].T)/2
        features_summary.append(dict(domain=domain,keys=n,dimensions=p,
            normalized_scatter=[dict(K=cfg[0],method=cfg[1],scatter=float(np.trace(residual_grams[cfg])),
                                    fraction_of_centered_energy=float(np.trace(residual_grams[cfg])/np.trace(centered))) for cfg in CONFIGS]))
        projected={}
        for item in local:
            for atom in item['atoms']:
                if atom.signature in projected:continue
                idx,counts=ds.grouped(atom);ix=idx[0];total=counts.sum();sq=counts@counts
                xtf=X[ix].T@counts
                covariance=xtf-sx*(total/n)
                coef=inverse@covariance
                fvar=max(0,sq-total*total/n)
                explained=float(coef@centered@coef)
                fg=float(g[ix]@counts-g.sum()*total/n)
                vg=float(g@g-g.sum()**2/n)
                beta=fg/vg if vg>0 else 0.
                frequency_rows.append(dict(domain=domain,atom=repr(atom.signature),
                    variance=fvar,frequency_R2=fg*fg/(vg*fvar) if vg>0 and fvar>0 else (1. if fvar==0 else 0.),
                    profile_R2=explained/fvar if fvar>0 else 1.))
                cell={}
                for cfg in CONFIGS:
                    labels=ds.maps[cfg][domain];sizes=ds.sizes[cfg][domain]
                    sums=np.bincount(labels[ix],weights=counts,minlength=len(sizes))
                    energy=max(0,sq-np.sum(sums*sums/sizes))
                    cross=xtf-block_sums[cfg].T@(sums/sizes)
                    cell[cfg]=(energy,cross)
                projected[atom.signature]=dict(coef=coef,cell=cell,total=total,covariance=covariance,variance=fvar)
        for item in local:
            a,b=item['atoms'];pa=projected[a.signature];pb=projected[b.signature]
            coef=pa['coef'];signal_energy=float(coef@centered@coef)
            lam=float(coef@pb['covariance']/signal_energy) if signal_energy>1e-12 else 0.
            for cfg in CONFIGS:
                signal=max(0,float(coef@residual_grams[cfg]@coef))
                ef,xf=pa['cell'][cfg];es,xs=pb['cell'][cfg]
                u=max(0,ef-2*float(coef@xf)+signal)
                v=max(0,es-2*lam*float(coef@xs)+lam*lam*signal)
                J=abs(lam)*signal
                D=np.sqrt(signal*v)+abs(lam)*np.sqrt(u*signal)+np.sqrt(u*v)
                actual=pair_rows[item['id'],cfg]['absolute_error']
                assert abs(actual-J)<=D+1e-5*max(1,actual,J,D),(ds.name,item['id'],cfg,actual,J,D)
                results.append(dict(pair=item['id'],domain=domain,K=cfg[0],method=cfg[1],J=J,D=D,
                                    actual_absolute_error=actual,lambda_=lam,
                                    many_to_many=pair_rows[item['id'],cfg]['many_to_many']))
        del X
    return dict(profile_definition='X=[sqrt(P/max(row_sum(P),1)), scaled log(1+D), scaled raw D]; full untruncated float64 diagnostic features; no partition refit',
                fitting='OLS of first canonical atom on centered X (pseudoinverse rcond 1e-10); second signal coefficient is its least-squares projection onto the first fitted signal; full-data diagnostic, not held out',
                feature_scatter=features_summary,frequency_sufficiency=frequency_rows,comparison_rows=results)


def summarize(rows, id_name):
    summary=[]
    for cfg in CONFIGS:
        for group in ['all','many_to_many','filtered_many_to_many']:
            selected=[r for r in rows if (r['K'],r['method'])==cfg and (group=='all' or r[group])]
            positive=[r for r in selected if r['truth']>0]
            ratios=[r['bound_best']/r['estimate'] for r in positive if r['estimate']>0]
            nonzero=[r for r in selected if r['absolute_error']>1e-8*max(1,r['truth'])]
            tightness=[r['bound_best']/r['absolute_error'] for r in nonzero]
            item=dict(K=cfg[0],method=cfg[1],group=group,count=len(selected),positive=len(positive),
                zero_truths=len(selected)-len(positive),
                median_bound_over_estimate=float(np.median(ratios)) if ratios else None,
                p95_bound_over_estimate=float(np.quantile(ratios,.95)) if ratios else None,
                median_bound_over_error=float(np.median(tightness)) if tightness else None,
                exact_error_cases=len(selected)-len(nonzero),
                certified_10pct=sum(r['estimate']>0 and r['bound_best']<=r['estimate']*.1/1.1 for r in positive),
                certified_25pct=sum(r['estimate']>0 and r['bound_best']<=r['estimate']*.25/1.25 for r in positive),
                certified_50pct=sum(r['estimate']>0 and r['bound_best']<=r['estimate']*.5/1.5 for r in positive),
                median_variance_over_estimate=float(np.median([r['bound_variance']/r['estimate'] for r in positive if r['estimate']>0])) if ratios else None,
                median_boundary_over_estimate=float(np.median([r['bound_boundary']/r['estimate'] for r in positive if r['estimate']>0])) if ratios else None)
            if id_name=='query':
                item.update(sample_certified_25pct=sum(r['sample_estimate']>0 and r['sample_total_radius']<=r['sample_estimate']*.25/1.25 for r in positive),
                            sample_coverage=sum(r['sample_interval_covers'] for r in selected),
                            median_sample_radius_over_estimate=float(np.median([r['sample_total_radius']/r['sample_estimate'] for r in positive if r['sample_estimate']>0])) if any(r['sample_estimate']>0 for r in positive) else None,
                            median_low_cv_mass=float(np.median([r['model_mass_all_cv_le_01'] for r in selected])) if selected else None)
            summary.append(item)
    return summary


def rms_audit(ds,pairs):
    """Independent uniform predicate choices on one prespecified many-to-many role pair.

    Select the role pair with most distinct co-occurring predicate pairs; break
    ties lexicographically. This selection does not consult counts or errors.
    Eligibility uses unfiltered duplicate-key overlap, a schema/data property.
    """
    from scipy import sparse
    groups={}
    for item in pairs:
        a,b=item['atoms']
        role=(a.table,a.cols,a.domains,b.table,b.cols,b.domains)
        groups.setdefault(role,[]).append(item)
    selected=None
    for role,items in sorted(groups.items(),key=lambda kv:(-len(kv[1]),repr(kv[0]))):
        a,b=items[0]['atoms']
        fa=unary_vector(ds,Atom(a.table,a.cols,a.domains,(),(0,)))
        sb=unary_vector(ds,Atom(b.table,b.cols,b.domains,(),(0,)))
        if np.any((fa>1)&(sb>1)):
            selected=(role,items);break
    if selected is None:return dict(eligible=False)
    role,items=selected;domain=items[0]['atoms'][0].domains[0];n=len(ds.keys[domain])
    sides=[];matrices=[]
    for side in [0,1]:
        unique={item['atoms'][side].signature:item['atoms'][side] for item in items}
        atoms=[unique[key] for key in sorted(unique,key=repr)];sides.append(atoms)
        cols=[]
        for atom in atoms:
            ix,counts=ds.grouped(atom)
            cols.append(sparse.csc_matrix((counts,(ix[0],np.zeros(len(counts),dtype=int))),shape=(n,1)))
        matrices.append(sparse.hstack(cols,format='csc'))
    F,S=matrices;p=F.shape[1];q=S.shape[1]
    counts=(F.T@S).toarray();results=[]
    work={}
    for cfg in CONFIGS:
        labels=ds.maps[cfg][domain];sizes=ds.sizes[cfg][domain]
        sums=[];energy=[]
        for mat in matrices:
            cell=np.zeros((len(sizes),mat.shape[1]))
            for col in range(mat.shape[1]):
                start,end=mat.indptr[col:col+2]
                cell[:,col]=np.bincount(labels[mat.indices[start:end]],weights=mat.data[start:end],minlength=len(sizes))
            sums.append(cell)
            energy.append(max(0,float(np.sum(mat.data**2)-np.sum(cell**2/sizes[:,None])))/mat.shape[1])
        estimate=(sums[0].T/sizes)@sums[1]
        residual=counts-estimate
        actual=float(np.linalg.norm(residual)/np.sqrt(p*q))
        upper=float(np.sqrt(energy[0]*energy[1]))
        assert actual<=upper+1e-7*max(1,upper)
        work[cfg]=(energy,actual,upper)
    for cfg in CONFIGS:
        (vf,vs),actual,upper=work[cfg]
        (vff,vsf),actualf,upperf=work[cfg[0],'frequency']
        t=np.sqrt(vsf/vff) if vff>0 and vsf>0 else 1.
        balanced=(t*vf+vs/t)/2
        results.append(dict(K=cfg[0],method=cfg[1],actual_RMSE=actual,rms_certificate=upper,
                            certificate_over_actual=upper/actual if actual else None,
                            balanced_certificate=balanced,
                            balanced_over_frequency_certificate=balanced/upperf if upperf else None,
                            actual_over_frequency=actual/actualf if actualf else None))
    return dict(eligible=True,selection='most co-occurring distinct predicate pairs among observed unfiltered many-to-many role pairs; lexical tie break',
                role=repr(role),source_pair_count=len(items),left_predicates=p,right_predicates=q,
                cross_product_queries=p*q,results=results)


def main():
    name=sys.argv[1];ds=Dataset(name)
    pairs,query_pairs=build_pairs(ds)
    if '--rms-only' in sys.argv:
        rms=rms_audit(ds,pairs)
        (OUT/f'{name}_rms.json').write_text(json.dumps(rms,default=native,indent=2))
        print(name,'RMS DONE',flush=True)
        return
    pair_results,by_pair=audit_pairs(ds,pairs)
    (OUT/f'{name}_pairs.json').write_text(json.dumps(pair_results,default=native,indent=2))
    query_results,confidence=audit_queries(ds,query_pairs,by_pair)
    (OUT/f'{name}_queries.json').write_text(json.dumps(query_results,default=native,indent=2))
    summary=dict(dataset=name,query_summary=summarize(query_results,'query'),pair_summary=summarize(pair_results,'pair'),
                 confidence=confidence,populations=ds.populations,seconds_before_profiles=time.perf_counter()-ds.start,
                 maps_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in ds.map_paths})
    (OUT/f'{name}_summary.json').write_text(json.dumps(summary,default=native,indent=2))
    assumptions=assumption_audit(ds,pairs,by_pair)
    (OUT/f'{name}_assumptions.json').write_text(json.dumps(assumptions,default=native,indent=2))
    rms=rms_audit(ds,pairs)
    (OUT/f'{name}_rms.json').write_text(json.dumps(rms,default=native,indent=2))
    summary['total_seconds']=time.perf_counter()-ds.start
    (OUT/f'{name}_summary.json').write_text(json.dumps(summary,default=native,indent=2))
    print(name,'DONE',summary['total_seconds'],'seconds',flush=True)


if __name__=='__main__':
    main()
