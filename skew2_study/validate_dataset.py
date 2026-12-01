"""Validate saved SKEW-2 treatment invariants and checksums; no estimators."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

import data


def validate(root):
    root=Path(root).resolve()
    manifest=json.loads((root/'manifest.json').read_text())
    checksums=0
    for line in (root/'SHA256SUMS').read_text().splitlines():
        expected,name=line.split('  ',1)
        assert data.sha(root/name)==expected,name
        checksums+=1
    qs=json.loads((root/'workload.json').read_text())['queries']
    assert qs==data.queries()
    assert len(qs)==64
    for family in data.FAMILIES:
        for arity in (2,3):
            assert sum(q['family']==family and q['join_tables']==arity for q in qs)==8
    for q in qs:
        assert all(dict(column='active',operator='=',value=1) in a['predicates'] for a in q['atoms'])
        if q['family']=='different_range':
            starts=[a['predicates'][0]['value'] for a in q['atoms']]
            assert len(set(starts))==len(starts)
            assert all(a['predicates'][1]['value']-a['predicates'][0]['value']==3 for a in q['atoms'])
    all_tables={};truths=0;row_counts=0
    base=24+np.floor(256/np.arange(1,2049)**.6).astype(np.int64)
    for c in manifest['cases']:
        regenerated,degrees=data.arrays(c['seed'],c['rho'],c['beta'])
        tables={}
        for t,meta in c['tables'].items():
            a=np.loadtxt(root/meta['path'],delimiter=',',skiprows=1,dtype=np.int64)
            np.testing.assert_array_equal(a,regenerated[t])
            assert a.shape==(61095,3)
            assert hashlib.sha256(a.astype('<i8').tobytes()).hexdigest()==meta['array_sha256']
            degree=np.bincount(a[:,0],minlength=2048)
            np.testing.assert_array_equal(np.sort(degree),np.sort(base))
            np.testing.assert_array_equal(degree,degrees[t])
            assert set(np.unique(a[:,2]))=={0,1}
            # Realized treatment is close to its requested Bernoulli probability.
            assert abs(a[:,2].mean()-c['beta'])<.015
            tables[t]=a;row_counts+=len(a)
        assert all(not np.array_equal(degrees[x],degrees[y]) for x,y in [('r','s'),('r','t'),('s','t')])
        for q,old in zip(qs,c['rows']):
            factors=[data.factor(tables[a['table']],a['predicates']) for a in q['atoms']]
            assert int(np.prod(np.stack(factors),axis=0).sum())==old['truth']
            truths+=1
        all_tables[c['seed'],c['rho'],c['beta']]=tables
    for seed in data.SEEDS:
        for rho in data.RHOS:
            half=all_tables[seed,rho,.5];quarter=all_tables[seed,rho,.25]
            for t in half:
                np.testing.assert_array_equal(half[t][:,:2],quarter[t][:,:2])
                assert (quarter[t][:,2]<=half[t][:,2]).all()
        for beta in data.BETAS:
            reference=all_tables[seed,0,beta]
            for rho in data.RHOS:
                tables=all_tables[seed,rho,beta]
                for t in tables:
                    np.testing.assert_array_equal(tables[t][:,0],reference[t][:,0])
                    np.testing.assert_array_equal(tables[t][:,2],reference[t][:,2])
    result=dict(status='passed',dataset='SKEW-2',manifest_sha256=data.sha(root/'manifest.json'),
                checksum_files=checksums,table_files=72,rows=row_counts,regenerated_query_truths=truths,
                independently_sql_checked_truths=manifest['validation']['independent_grouped_sql_truth_checks'],
                configurations=len(all_tables),zero_truth_queries=manifest['zero_truth_queries'],
                invariants=['independent per-table rank assignments with identical degree multiset',
                            'canonical arrays match deterministic regeneration',
                            'all four families balanced by join arity',
                            'different ranges have distinct starts and width three',
                            'all query atoms include active=1',
                            'beta nesting and cohort/rank treatment stability',
                            'active values and key IDs stable across rho'])
    destination=root.parent/'SKEW-2.validation.json';data.save(destination,result)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    validate(sys.argv[1] if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/'datasets/SKEW-2')
