"""Isolate partition error using full-source local counts for Financial outliers.

This counterfactual changes the local-count backend, not the recorded benchmark.
"""
import json
from pathlib import Path
import numpy as np
from common import ROOT, full

root=ROOT/'full_scale_benchmark/results/profile_voptimal_cc_20261124'
tables,domains,queries,compiled,*_=full.bench.study.load('financial')
records=[]
for strategy in ('degree_preserved','serial_voptimal','voptimal_profiles','voptimal_profiles_pc1'):
    saved=json.loads((root/'financial'/strategy/'result.json').read_text())
    maps,_=full.read_synopsis(root/'financial'/strategy/'synopsis.bin.full.bin')
    for index in (8,65):
        atoms,domain_names,degrees=compiled[index]
        assert len(domain_names)==1 and degrees==[3]
        keys,labels,sizes=maps[domain_names[0]]
        factors=[];key_factors=[]
        for table,columns,axes,predicates in atoms:
            assert len(columns)==1 and list(axes)==[0]
            frame=tables[table];key=frame[columns[0]].to_numpy()
            keep=np.isfinite(key)
            for column,op,value in predicates:
                a=frame[column].to_numpy();keep &= np.isfinite(a)&op(a,value)
            positions=np.searchsorted(keys,key[keep])
            np.testing.assert_array_equal(keys[positions],key[keep])
            key_counts=np.bincount(positions,minlength=len(keys)).astype(float)
            block_counts=np.bincount(labels,weights=key_counts,minlength=len(sizes))
            factors.append(block_counts);key_factors.append(key_counts)
        true_join=float(np.prod(key_factors,axis=0).sum())
        assert true_join==saved['rows'][index]['truth']==0
        contributions=np.prod(factors,axis=0)/sizes.astype(float)**2
        estimate=float(contributions.sum())
        records.append(dict(strategy=strategy,query_index=index,truth=true_join,
            deployed_estimate=saved['rows'][index]['estimate'],
            all_local_counts_exact_estimate=estimate,
            nonzero_contribution_blocks=int(np.count_nonzero(contributions)),
            contributing_blocks=[dict(block=int(b),size=int(sizes[b]),
                filtered_table_counts=[float(f[b]) for f in factors],
                approximate_join_contribution=float(contributions[b]))
                for b in np.flatnonzero(contributions)]))
out=dict(purpose='Counterfactual full-source counts, retaining fitted partitions; no sampling error',
    query_indices_are_zero_based=True,records=records)
(root/'financial_exact_local_counts_diagnostic.json').write_text(json.dumps(out,indent=2)+'\n')
for r in records:
    print(r['strategy'],r['query_index'],'deployed',r['deployed_estimate'],
          'exact local counts',r['all_local_counts_exact_estimate'],
          'mixed blocks',r['nonzero_contribution_blocks'])
