"""Spectral certificate audit; exact source counts and unchanged saved maps.

Run with the study Python: spectral_refinements.py stats|imdb|financial.
All bounds are exact-arithmetic identities evaluated in float64, not validated
rounding enclosures. Random norm probes have a deterministic residual envelope.
"""
from run import *
from scipy import sparse
from scipy.linalg import svdvals

DEST=OUT/'spectral_refinements'


def norm_upper(C, left=None, right=None, seed=1907):
    """Upper bound on ||C-left right^T||op, including implicit empty rows/cols.

    C is sparse nonnegative. left/right are nonnegative. For small matrices use
    a full SVD. Otherwise combine the Frobenius and exact induced-norm bounds
    with an orthogonal projection plus its Frobenius residual. No unverified
    Ritz value is returned as an upper bound.
    """
    C=sparse.csr_matrix(C,dtype=float)
    a,b=C.shape
    if left is None:left=np.zeros(a)
    if right is None:right=np.zeros(b)
    if min(a,b)==0:return 0.,dict(mode='empty',relative_gap=0.)
    if a<b:
        C=C.T.tocsr();left,right=right,left;a,b=b,a
    coo=C.tocoo()
    center=left[coo.row]*right[coo.col]
    frob2=max(0.,float(C.multiply(C).sum()-2*np.dot(coo.data,center)
                       +np.dot(left,left)*np.dot(right,right)))
    correction=np.abs(coo.data-center)-center
    rows=left*right.sum()+np.bincount(coo.row,weights=correction,minlength=a)
    cols=right*left.sum()+np.bincount(coo.col,weights=correction,minlength=b)
    induced=np.sqrt(max(0.,float(rows.max()))*max(0.,float(cols.max())))
    base=min(np.sqrt(frob2),induced)
    if frob2==0:return 0.,dict(mode='zero',relative_gap=0.)
    if a*b<=300_000 and b<=96:
        value=float(svdvals(C.toarray()-np.outer(left,right))[0])
        return min(base,value),dict(mode='full_svd',relative_gap=0.)
    rank=min(12,b)
    rng=np.random.default_rng(seed)
    def mv(X):return C@X-left[:,None]*(right@X)[None,:]
    def tmv(X):return C.T@X-right[:,None]*(left@X)[None,:]
    Q=np.linalg.qr(mv(rng.standard_normal((b,rank))),mode='reduced')[0]
    Q=np.linalg.qr(mv(tmv(Q)),mode='reduced')[0]
    Z=tmv(Q).T
    s0=float(svdvals(Z)[0])
    tail=max(0.,frob2-float(np.sum(Z*Z)))
    upper=min(base,np.sqrt(s0*s0+tail))
    return float(upper),dict(mode='projection_envelope',relative_gap=float(max(0,upper-s0)/upper) if upper else 0.)


class SpectralAudit:
    def __init__(self,ds):
        self.ds=ds;self.cache={};self.norm_records=[];self.moment_cache={}

    def binary(self,atom,cfg):
        key=(atom.signature,cfg)
        if key in self.cache:return self.cache[key]
        assert len(atom.axes)==2
        ds=self.ds;ix,c=ds.grouped(atom);st=ds.stats(atom,cfg)
        sizes=[ds.sizes[cfg][d] for d in atom.domains]
        shape=tuple(map(len,sizes));labels=[ds.maps[cfg][d][x] for d,x in zip(atom.domains,ix)]
        code=np.ravel_multi_index(tuple(labels),shape)
        order=np.argsort(code,kind='stable');sortedcode=code[order]
        borders=np.r_[0,np.flatnonzero(np.diff(sortedcode))+1,len(order)]
        tau=np.zeros(shape);rank=np.zeros(shape)
        for start,end in zip(borders[:-1],borders[1:]):
            if start==end:continue
            ii=order[start:end];cell=np.unravel_index(code[ii[0]],shape)
            n1,n2=int(sizes[0][cell[0]]),int(sizes[1][cell[1]])
            u,ri=np.unique(ix[0][ii],return_inverse=True);v,ci=np.unique(ix[1][ii],return_inverse=True)
            # Orthogonal compression: each unseen row/column class contributes
            # one normalized all-ones vector, preserving all nonzero singular values.
            rweights=np.r_[np.ones(len(u)),np.sqrt(n1-len(u))] if n1>len(u) else np.ones(len(u))
            cweights=np.r_[np.ones(len(v)),np.sqrt(n2-len(v))] if n2>len(v) else np.ones(len(v))
            mat=sparse.coo_matrix((c[ii],(ri,ci)),shape=(len(rweights),len(cweights))).tocsr()
            norm_start=time.perf_counter()
            value,meta=norm_upper(mat,st['mu'][cell]*rweights,cweights)
            meta['seconds']=time.perf_counter()-norm_start
            tau[cell]=value/np.sqrt(n1*n2)
            rank[cell]=min(len(u),len(v))
            self.norm_records.append(dict(K=cfg[0],method=cfg[1],table=atom.table,
                atom=repr(atom.signature),cell=list(map(int,cell)),rows=n1,cols=n2,
                compressed_rows=len(rweights),compressed_cols=len(cweights),nnz=len(ii),
                tau=float(tau[cell]),**meta))
        self.cache[key]=(tau,rank)
        return tau,rank

    def unary_suffix_moment(self,atoms,ids,domains,cfg):
        """Exact E G^2 for a suffix of unary factors, using per-key products."""
        ds=self.ds;dims=len(domains);result=1.
        for axis,domain in enumerate(domains):
            selected=[atoms[j] for j in ids if atoms[j].axes==(axis,)]
            if not selected:continue
            key=(cfg,domain,tuple(sorted((a.signature for a in selected),key=repr)))
            if key not in self.moment_cache:
                labels=ds.maps[cfg][domain];sizes=ds.sizes[cfg][domain]
                value=np.ones(len(labels))
                for a in selected:
                    ix,c=ds.grouped(a);v=np.zeros(len(labels));v[ix[0]]=c
                    maximum=ds.stats(a,cfg)['M'][labels]
                    value*=np.divide(v,maximum,out=np.zeros_like(v),where=maximum>0)
                self.moment_cache[key]=np.bincount(labels,weights=value*value,minlength=len(sizes))/sizes
            shape=[1]*dims;shape[axis]=len(ds.sizes[cfg][domain])
            result=result*self.moment_cache[key].reshape(shape)
        return result

    def certificate(self,atoms,domains,cfg):
        ds=self.ds;stats=[ds.stats(a,cfg) for a in atoms]
        dims=len(domains);shape=tuple(len(ds.sizes[cfg][d]) for d in domains)
        def bcast(arr,i):return ds.broadcast(arr,atoms[i].axes,dims)
        mu=[bcast(s['mu'],i) for i,s in enumerate(stats)]
        sig=[bcast(s['sigma'],i) for i,s in enumerate(stats)]
        hi=[bcast(s['M'],i) for i,s in enumerate(stats)]
        lo=[bcast(s['lo'],i) for i,s in enumerate(stats)]
        seconds=[np.divide(v*v+sd*sd,h*h,out=np.zeros_like(v),where=h>0) for v,sd,h in zip(mu,sig,hi)]
        volume=np.ones(shape)
        for axis,d in enumerate(domains):
            sh=[1]*dims;sh[axis]=shape[axis];volume*=ds.sizes[cfg][d].reshape(sh)
        m=len(atoms);full=(1<<m)-1
        maxprod={0:np.ones(shape)};minprod={0:np.ones(shape)};dyn={0:np.zeros(shape)};old={0:np.zeros(shape)}
        tau={};rank={}
        for i,a in enumerate(atoms):
            if len(a.axes)==2:
                t,r=self.binary(a,cfg);tau[i]=bcast(t,i);rank[i]=bcast(r,i)
        eligible=0;crossing_terms=0;local_improved=0
        for subset in range(1,full+1):
            first=(subset&-subset).bit_length()-1;rest=subset^(1<<first)
            maxprod[subset]=maxprod[rest]*hi[first];minprod[subset]=minprod[rest]*lo[first]
            best=np.full(shape,np.inf);oldbest=np.full(shape,np.inf)
            for i in range(m):
                if not subset>>i&1:continue
                suffix=subset^(1<<i)
                ids=[j for j in range(m) if suffix>>j&1]
                future={axis for j in ids for axis in atoms[j].axes}
                boundary=sum(1<<p for p,axis in enumerate(atoms[i].axes) if axis in future)
                d=bcast(stats[i]['d'][boundary],i)
                local=d*(maxprod[suffix]-minprod[suffix])
                oldbest=np.minimum(oldbest,local+mu[i]*old[suffix])
                if len(atoms[i].axes)==2 and boundary==3:
                    eligible+=1
                    crossing=[j for j in ids if set(atoms[i].axes)<=set(atoms[j].axes)]
                    crossing_terms+=bool(crossing)
                    r=np.ones(shape)
                    for j in crossing:r=r*rank[j]
                    # Hadamard rank bound capped by ambient dimensions.
                    ambient=np.minimum(*[ds.sizes[cfg][domains[a]].reshape(
                        [len(ds.sizes[cfg][domains[a]]) if p==a else 1 for p in range(dims)]) for a in atoms[i].axes])
                    r=np.minimum(r,ambient)
                    U=np.ones(shape)
                    for j in ids:U=np.minimum(U,seconds[j])
                    if not crossing and all(len(atoms[j].axes)==1 for j in ids):
                        U=np.minimum(U,self.unary_suffix_moment(atoms,ids,domains,cfg))
                    spectral=maxprod[suffix]*tau[i]*np.sqrt(r*U)
                    local_improved+=int(np.count_nonzero((spectral<local-1e-10*np.maximum(1,local))&(maxprod[full] > 0))) if full in maxprod else 0
                    local=np.minimum(local,spectral)
                best=np.minimum(best,local+mu[i]*dyn[suffix])
            dyn[subset]=best;old[subset]=oldbest
        variance=np.full(shape,np.inf)
        for order in [list(range(m)),list(reversed(range(m)))]:
            total=np.zeros(shape)
            for ii,i in enumerate(order[:-1]):
                for jj in range(ii+1,m):
                    j=order[jj];term=sig[i]*sig[j]
                    for k in order[:jj]:
                        if k!=i:term=term*mu[k]
                    for k in order[jj+1:]:term=term*hi[k]
                    total+=term
            variance=np.minimum(variance,total)
        return dict(bound_boundary_recomputed=float(np.sum(volume*old[full])),
                    bound_structural_recomputed=float(np.sum(volume*np.minimum(old[full],variance))),
                    bound_spectral_boundary=float(np.sum(volume*dyn[full])),
                    bound_spectral_structural=float(np.sum(volume*np.minimum(dyn[full],variance))),
                    eligible_cut_terms=eligible,crossing_cut_terms=crossing_terms,
                    improved_first_term_cells=local_improved)


def role_key(atom):return (atom.table,atom.cols,atom.domains)


def predicate_categories(ds,atoms):
    """Joint truth signatures of all distinct local predicates for this role.

    These are disjoint derived attribute categories, not overlapping predicate
    counts. Every workload predicate is exactly a Boolean vector on categories.
    SQL UNKNOWN is encoded as false. Categories matching no workload predicate
    are omitted: every evaluated p is zero on them.
    """
    atoms=sorted({a.signature:a for a in atoms}.values(),key=lambda a:repr(a.signature))
    first=atoms[0];col=qi(first.cols[0]);clauses=[]
    for start in range(0,len(atoms),60):
        expressions=[]
        for pos,a in enumerate(atoms[start:start+60]):
            cond=' AND '.join(a.conditions) or 'TRUE'
            expressions.append(f'(CASE WHEN {cond} THEN {1<<pos}::UBIGINT ELSE 0::UBIGINT END)')
        clauses.append('('+ '+'.join(expressions)+')')
    names=[f'c{i}' for i in range(len(clauses))]
    sql=f'SELECT {col} AS k,'+','.join(c+' AS '+n for c,n in zip(clauses,names))+f',COUNT(*) AS cnt FROM {qi(first.table)} WHERE {col} IS NOT NULL GROUP BY k,'+','.join(names)
    data=ds.db.execute(sql).fetchnumpy()
    patterns=np.stack([data[n] for n in names],axis=1)
    selected=np.any(patterns!=0,axis=1)
    unique,codes=np.unique(patterns[selected],axis=0,return_inverse=True)
    idx=np.searchsorted(ds.keys[first.domains[0]],data['k'][selected])
    mat=sparse.coo_matrix((data['cnt'][selected].astype(float),(idx,codes)),shape=(len(ds.keys[first.domains[0]]),len(unique))).tocsr()
    selectors={}
    for j,a in enumerate(atoms):selectors[a.signature]=((unique[:,j//60]>>np.uint64(j%60))&np.uint64(1)).astype(float)
    return dict(matrix=mat,selectors=selectors,atoms=atoms,patterns=unique)


def cross_audit(ds,pairs):
    roles={}
    for item in pairs:
        for a in item['atoms']:roles.setdefault(role_key(a),[]).append(a)
    families={};family_rows=[]
    for role,atoms in sorted(roles.items()):
        start=time.perf_counter();f=predicate_categories(ds,atoms);families[role]=f
        family_rows.append(dict(role=repr(role),predicates=len(f['atoms']),categories=f['matrix'].shape[1],nnz=f['matrix'].nnz,seconds=time.perf_counter()-start))
        print(ds.name,'category family',role,'predicates',len(f['atoms']),'categories',f['matrix'].shape[1],flush=True)
    groups={}
    for item in pairs:
        a,b=item['atoms'];groups.setdefault((role_key(a),role_key(b)),[]).append(item)
    records=[];norms=[]
    for group,items in groups.items():
        fa,fb=[families[r] for r in group];A=fa['matrix'];H=fb['matrix'];domain=group[0][2][0]
        start=time.perf_counter()
        AH=(A.T@H).toarray()
        for cfg in CONFIGS:
            labels=ds.maps[cfg][domain];sizes=ds.sizes[cfg][domain]
            L=sparse.coo_matrix((np.ones(len(labels)),(labels,np.arange(len(labels)))),shape=(len(sizes),len(labels))).tocsr()
            sumsA=(L@A).toarray();sumsH=(L@H).toarray()
            K=AH-(sumsA.T/sizes)@sumsH
            svals=svdvals(K);norm=float(svals[0]) if len(svals) else 0.
            norms.append(dict(role=repr(group),K=cfg[0],method=cfg[1],left_categories=A.shape[1],right_categories=H.shape[1],operator_norm=norm,seconds_cumulative=time.perf_counter()-start))
            for item in items:
                a,b=item['atoms'];p=fa['selectors'][a.signature];q=fb['selectors'][b.signature]
                bound=norm*np.linalg.norm(p)*np.linalg.norm(q)
                records.append(dict(pair=item['id'],K=cfg[0],method=cfg[1],cross_family_bound=float(bound),
                    cross_family_identity=float(p@K@q),left_selected=int(p.sum()),right_selected=int(q.sum()),
                    left_categories=A.shape[1],right_categories=H.shape[1]))
        print(ds.name,'cross role',repr(group),'matrix',AH.shape,flush=True)
    return records,family_rows,norms


def main():
    name=sys.argv[1];start=time.perf_counter();ds=Dataset(name)
    pairs,query_pairs=build_pairs(ds)
    basepairs=json.loads((OUT/f'{name}_pairs.json').read_text())
    basequeries=json.loads((OUT/f'{name}_queries.json').read_text())
    before=time.perf_counter();cross,families,norms=cross_audit(ds,pairs)
    cross_seconds=time.perf_counter()-before
    bycross={(r['pair'],r['K'],r['method']):r for r in cross}
    pairrows=[]
    for old in basepairs:
        new=bycross[old['pair'],old['K'],old['method']]
        tol=1e-8*max(1,old['truth'],old['estimate'])
        assert abs(new['cross_family_identity']-(old['truth']-old['estimate']))<=tol
        bound=min(old['bound_best'],new['cross_family_bound'])
        assert old['absolute_error']<=bound+tol
        pairrows.append(dict(**{k:v for k,v in old.items() if k not in ('calibration','source_queries','tables')},
                             **{k:v for k,v in new.items() if k not in ('pair','K','method')},bound_refined=bound))
    audit=SpectralAudit(ds);queryrows=[];before=time.perf_counter()
    for old in basequeries:
        q=old['query'];cfg=(old['K'],old['method']);atoms=ds.atoms[q];domains=ds.query_domains[q]
        new=audit.certificate(atoms,domains,cfg)
        assert np.isclose(new['bound_boundary_recomputed'],old['bound_boundary'],rtol=1e-9,atol=1e-5)
        assert np.isclose(new['bound_structural_recomputed'],old['bound_structural'],rtol=1e-9,atol=1e-5)
        B=min(old['bound_best'],new['bound_spectral_structural'])
        crossbound=None
        if len(atoms)==2:
            crossbound=bycross[(query_pairs[q][0],)+cfg]['cross_family_bound'];B=min(B,crossbound)
        assert old['absolute_error']<=B+1e-8*max(1,old['truth'],old['estimate'])
        new.update(cross_family_bound=crossbound,bound_refined=B,
            refined_lower=max(0,old['estimate']-B),refined_upper=old['estimate']+B,
            refined_sample_radius=B+old['sampling_radius'],
            refined_sample_lower=max(0,old['sample_lower']+old['bound_best']-B) if old['sample_lower']>0 else 0.,
            refined_sample_upper=old['sample_upper']-old['bound_best']+B)
        queryrows.append(dict(**old,**new))
        if old['K']==64 and old['method']=='degree_preserved' and q%10==0:print(name,'boundary query',q,flush=True)
    boundary_seconds=time.perf_counter()-before
    meta=dict(dataset=name,total_seconds=time.perf_counter()-start,cross_seconds=cross_seconds,boundary_seconds=boundary_seconds,
              maps_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in ds.map_paths},
              arithmetic='float64; exact-arithmetic certificates, no directed-rounding enclosure',families=families,
              max_arity=max(len(a.axes) for atoms in ds.atoms for a in atoms))
    previous=json.loads((OUT/f'{name}_summary.json').read_text())['maps_sha256']
    assert meta['maps_sha256']==previous,'Saved partition maps changed since baseline audit'
    for kind,value in [('pairs',pairrows),('queries',queryrows),('norms',audit.norm_records),('cross_norms',norms),('meta',meta)]:
        (DEST/f'{name}_{kind}.json').write_text(json.dumps(value,default=native,indent=2))
    print(name,'DONE',meta['total_seconds'],flush=True)


if __name__=='__main__':main()
