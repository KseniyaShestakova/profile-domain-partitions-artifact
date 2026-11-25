"""Query-aware pair-interaction diagnostics; never execute a >=3 atom join.

Metrics are fixed before evaluation: signed second-order correction, absolute
second-order terms, and previously computed certificates. Two-atom cases are
excluded from predictive evaluation because the correction is exact there.
"""
from run import *
DEST=OUT/'partition_metrics'


class Moments:
    def __init__(self,ds):self.ds=ds;self.cache={}

    def raw(self,a,b,cfg):
        ds=self.ds;common=set(a.axes)&set(b.axes)
        assert len(common)==1
        axis=next(iter(common))
        if len(a.axes)>len(b.axes):a,b=b,a
        assert len(a.axes)==1
        key=(a.signature,b.signature,b.axes.index(axis),cfg)
        if key in self.cache:return self.cache[key]
        ia,fa=ds.grouped(a);ib,fb=ds.grouped(b)
        va=np.zeros(len(ds.keys[a.domains[0]]));va[ia[0]]=fa
        weights=fb*va[ib[b.axes.index(axis)]]
        shape=tuple(len(ds.sizes[cfg][d]) for d in b.domains)
        code=np.zeros(len(fb),np.int64)
        for ix,d,n in zip(ib,b.domains,shape):code=code*n+ds.maps[cfg][d][ix]
        sums=np.bincount(code,weights=weights,minlength=int(np.prod(shape))).reshape(shape)
        volume=ds.stats(b,cfg)['volume']
        result=sums/volume
        self.cache[key]=result
        return result

    def compute(self,atoms,domains,cfg):
        ds=self.ds;dims=len(domains);shape=tuple(len(ds.sizes[cfg][d]) for d in domains)
        stats=[ds.stats(a,cfg) for a in atoms]
        mu=[ds.broadcast(s['mu'],a.axes,dims) for a,s in zip(atoms,stats)]
        volume=np.ones(shape)
        for v,d in enumerate(domains):
            sh=[1]*dims;sh[v]=shape[v];volume*=ds.sizes[cfg][d].reshape(sh)
        total=np.zeros(shape);absolute=np.zeros(shape);m=len(atoms)
        for i,j in itertools.combinations(range(m),2):
            a,b=atoms[i],atoms[j]
            common=set(a.axes)&set(b.axes)
            if not common:continue
            owner=b if len(b.axes)>=len(a.axes) else a
            joint=ds.broadcast(self.raw(a,b,cfg),owner.axes,dims)
            covariance=joint-mu[i]*mu[j]
            term=covariance
            for z in range(m):
                if z not in (i,j):term=term*mu[z]
            total+=term;absolute+=np.abs(term)
        signed=float(np.sum(volume*total))
        return dict(second_order_signed=signed,second_order_score=abs(signed),
                    second_order_absolute=float(np.sum(volume*absolute)))


def main():
    name=sys.argv[1];ds=Dataset(name);mom=Moments(ds)
    old=json.loads((OUT/'spectral_refinements'/f'{name}_queries.json').read_text())
    result=[]
    for r in old:
        q=r['query'];cfg=r['K'],r['method']
        value=mom.compute(ds.atoms[q],ds.query_domains[q],cfg)
        if r['atoms']==2:
            assert np.isclose(value['second_order_signed'],r['truth']-r['estimate'],rtol=1e-8,atol=1e-7*max(1,r['truth']))
        result.append(dict(dataset=name,query=q,K=r['K'],method=r['method'],atoms=r['atoms'],variables=r['variables'],**value))
        if r['K']==64 and r['method']=='degree_preserved' and q%20==0:print(name,q,flush=True)
    pd.DataFrame(result).to_csv(DEST/f'{name}_metrics.csv',index=False)
    print(name,'DONE',flush=True)


if __name__=='__main__':main()
