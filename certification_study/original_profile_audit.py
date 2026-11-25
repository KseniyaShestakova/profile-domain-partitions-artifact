"""Affine profile fit for original atom scopes and original-query summaries.

Joint-scope designs concatenate the already fitted single-domain designs.
Uniform Cartesian-domain averaging makes their centered feature spaces
orthogonal, so explained energies are computed without enumerating zero tuples.
"""
from run import *
import ast
import math

DEST=OUT/'original_profiles'


def audit(name):
    ds=Dataset(name)
    previous=json.loads((OUT/f'{name}_assumptions.json').read_text())
    lookup={ast.literal_eval(r['atom']):r for r in previous['frequency_sufficiency']}
    prepared={};results={};occurrences=[]

    def fit_marginal(atom,pos,idx,counts,total):
        role=Atom(atom.table,(atom.cols[pos],),(atom.domains[pos],),atom.conditions,(0,))
        n=len(ds.keys[role.domains[0]])
        # Original multikey atoms exclude NULLs on ALL their join columns.
        # A projected pair may exclude fewer rows: reuse it only after checking
        # equal population counts, which proves equality for this subset.
        pidx,pc=ds.grouped(role)
        old=lookup.get(role.signature)
        marginal=np.bincount(idx[pos],weights=counts,minlength=n)
        variation=max(0.,float(marginal@marginal-total*total/n))
        if old is not None and float(pc.sum())==total:
            assert np.isclose(variation,old['variance'],rtol=1e-9,atol=1e-5)
            return variation*old['frequency_R2'],variation*old['profile_R2'],variation,'reused'
        domain=role.domains[0]
        if domain not in prepared:
            X,g=build_features(ds,domain)
            Xc=X-X.mean(0);gc=g-g.mean()
            prepared[domain]=(Xc,np.linalg.pinv(Xc.T@Xc,rcond=1e-10),gc,float(gc@gc))
        Xc,inv,gc,gvar=prepared[domain]
        cov=Xc.T@marginal;signal=float(cov@inv@cov)
        gsignal=float(gc@marginal)**2/gvar if gvar>0 else 0.
        return gsignal,signal,variation,'refitted'

    for q,atoms in enumerate(ds.atoms):
        for position,atom in enumerate(atoms):
            if atom.signature not in results:
                idx,counts=ds.grouped(atom);total=float(counts.sum())
                sizes=[len(ds.keys[d]) for d in atom.domains]
                N=math.prod(sizes)
                variation=max(0.,float(counts@counts-total*total/N))
                freq=prof=ceiling=0.;sources=[]
                for pos,n in enumerate(sizes):
                    ef,ep,em,source=fit_marginal(atom,pos,idx,counts,total)
                    multiplier=n/N
                    freq+=ef*multiplier;prof+=ep*multiplier;ceiling+=em*multiplier
                    sources.append(source)
                tol=1e-8*max(1,variation)
                assert freq<=prof+tol and prof<=ceiling+tol and ceiling<=variation+tol
                results[atom.signature]=dict(dataset=name,atom_id=len(results),table=atom.table,columns=' | '.join(atom.cols),
                    conditions=repr(atom.conditions),filtered=bool(atom.conditions),arity=len(atom.cols),
                    domain_tuples=N,occupied_tuples=len(counts),total=total,variation=variation,
                    frequency_explained=freq,profile_explained=prof,additive_ceiling_explained=ceiling,
                    frequency_R2=freq/variation if variation>0 else None,
                    profile_R2=prof/variation if variation>0 else None,
                    additive_ceiling_R2=ceiling/variation if variation>0 else None,
                    fit_sources=' | '.join(sources))
            occurrences.append(dict(query=q,position=position,**results[atom.signature]))
    query_rows=[]
    for q in range(len(ds.queries)):
        rows=[r for r in occurrences if r['query']==q];active=[r for r in rows if r['variation']>0]
        energy=sum(r['variation'] for r in active)
        query_rows.append(dict(dataset=name,query=q,atoms=len(rows),nonconstant_atoms=len(active),
            joint_scope=any(r['arity']>1 for r in rows),
            frequency_pooled_R2=sum(r['frequency_explained'] for r in active)/energy if energy else None,
            profile_pooled_R2=sum(r['profile_explained'] for r in active)/energy if energy else None,
            frequency_min_R2=min((r['frequency_R2'] for r in active),default=None),
            profile_min_R2=min((r['profile_R2'] for r in active),default=None)))
    DEST.mkdir(exist_ok=True)
    pd.DataFrame(results.values()).to_csv(DEST/f'{name}_atoms.csv',index=False)
    pd.DataFrame(occurrences).to_csv(DEST/f'{name}_occurrences.csv',index=False)
    pd.DataFrame(query_rows).to_csv(DEST/f'{name}_queries.csv',index=False)
    print(name,'done',len(results),'distinct original atoms',len(query_rows),'queries',flush=True)


def verify():
    # Compare implicit Cartesian fit with explicit dense least squares.
    rng=np.random.default_rng(11)
    for _ in range(30):
        nx,ny=7,5;X=rng.normal(size=(nx,3));Y=rng.normal(size=(ny,2));f=rng.integers(0,6,(nx,ny)).astype(float)
        X-=X.mean(0);Y-=Y.mean(0)
        covx=X.T@f.sum(1);covy=Y.T@f.sum(0)
        explained=float(covx@np.linalg.pinv(X.T@X)@covx/ny+covy@np.linalg.pinv(Y.T@Y)@covy/nx)
        W=np.c_[np.ones(nx*ny),np.repeat(X,ny,axis=0),np.tile(Y,(nx,1))]
        fit=W@np.linalg.lstsq(W,f.ravel(),rcond=None)[0]
        direct=float(np.sum((fit-f.mean())**2))
        assert np.isclose(explained,direct,rtol=1e-10,atol=1e-9)
    print('30 implicit-versus-dense regression checks passed')


if __name__=='__main__':
    verify()
    audit(sys.argv[1])
