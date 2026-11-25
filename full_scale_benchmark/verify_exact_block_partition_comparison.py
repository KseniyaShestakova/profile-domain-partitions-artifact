"""Audit frozen-map, exact-count and paired estimate evidence."""
import argparse
import json
import math
from pathlib import Path
import numpy as np
from exact_block_partition_comparison import ROOT,DATASETS,QUERY_COUNTS,STRATEGIES,LIB,sha,save,metrics
from common import qerror

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);root=p.parse_args().root.resolve()
    checks=[];key_groups=0;key_rows=0;cached={};hashes=None
    def digest(path):
        path=Path(path)
        if path not in cached:cached[path]=sha(path)
        return cached[path]
    for ds in DATASETS:
        index=json.loads((root/ds/'query_factors.json').read_text());assert len(index['identities'])==QUERY_COUNTS[ds]
        for identity,sig in index['signatures'].items():
            path=root/ds/'key_factors'/(identity+'.npz');meta=json.loads(path.with_suffix('.json').read_text())
            assert meta['signature']==sig and meta['numpy_counts_verified'] and meta['factor_sha256']==digest(path)
            with np.load(path) as f:
                keys,counts=f['keys'],f['counts'];assert keys.shape==(len(counts),len(sig['columns']))
                assert int(counts.sum())==meta['filtered_rows'] and len(counts)==meta['groups']
                if sig['columns']:assert (counts>0).all()
                key_groups+=len(counts);key_rows+=int(counts.sum())
        for s in STRATEGIES:
            path=root/ds/s/'result.json';d=json.loads(path.read_text())
            assert d['status']=='complete' and d['strategy']==s and d['dataset']==ds
            assert len(d['rows'])==QUERY_COUNTS[ds]
            assert d['source_sha256']==digest(root/ds/'source.bin')
            assert d['environment']['bridge_sha256']==digest(LIB)
            assert d['environment']['base_static_library_sha256']==digest(ROOT/'cpp/build-historical/libcardest.a')
            if hashes is None:hashes=d['source_hashes']
            assert hashes==d['source_hashes']
            for filename,h in hashes.items():assert digest(ROOT/filename)==h
            assert digest(d['fixed_partition']['path'])==d['fixed_partition']['sha256']
            assert d['fixed_partition']['matches_prior_retained_maps']
            assert digest(d['prior_result']['path'])==d['prior_result']['sha256']
            previous=json.loads(Path(d['prior_result']['path']).read_text())
            assert previous['source_sha256']==d['source_sha256'] and previous['workload_sha256']==d['workload_sha256']
            assert d['configuration']['sampling'] is False and d['configuration']['exact_joint_block_scopes']
            for i,row in enumerate(d['rows']):
                old=previous['rows'][i];assert row['index']==i and row['truth']==old['truth'] and row['sql']==old['sql']
                assert row['factor_identities']==index['identities'][i] and row['exact_atoms']==len(row['factor_identities'])
                assert row['native_reference_verified'] and math.isclose(row['estimate'],row['reference_estimate'],rel_tol=1e-9,abs_tol=1e-6)
                assert row['qerror']==qerror(row['estimate'],row['truth'])
                assert row['prior_estimate']==old['estimate'] and row['prior_qerror']==old['qerror']
                assert row['local_count_distortion_q']==qerror(old['estimate'],row['estimate'])
                assert row['contraction_median_seconds']==float(np.median(row['factor_contraction_seconds']))
                assert len(row['factor_contraction_seconds'])==7 and all(t>=0 for t in row['factor_contraction_seconds'])
                assert math.isclose(row['signed_partition_error']+row['signed_local_count_change'],old['estimate']-row['truth'],rel_tol=1e-10,abs_tol=1e-5)
            summary=d['summary'];rows=d['rows']
            for field,column in [('qerror','qerror'),('prior_qerror','prior_qerror'),('local_count_distortion_q','local_count_distortion_q')]:
                assert summary[field]==metrics([r[column] for r in rows])
            assert summary['contraction_ms']==metrics([r['contraction_median_seconds']*1000 for r in rows])
            assert summary['exact_atoms']==sum(r['exact_atoms'] for r in rows)
            assert summary['false_zeros']==sum(r['truth']>0 and r['estimate']==0 for r in rows)
            assert summary['prior_false_zeros']==sum(r['truth']>0 and r['prior_estimate']==0 for r in rows)
            checks.append(dict(dataset=ds,strategy=s,queries=len(rows),result_sha256=digest(path)))
    result=dict(status='passed',datasets=7,strategies=12,runs=len(checks),estimates=sum(c['queries'] for c in checks),
        sql_and_numpy_key_counts_verified=True,sql_block_counts_verified=True,native_and_dense_estimates_verified=True,
        all_local_factors_exact=True,partitions_match_previous_comparison=True,unique_atom_queries=sum(len(json.loads((root/d/'query_factors.json').read_text())['signatures']) for d in DATASETS),
        original_key_groups=key_groups,filtered_rows_across_distinct_atoms=key_rows,checks=checks)
    save(root/'validation.json',result);print(json.dumps({k:v for k,v in result.items() if k!='checks'},indent=2))

if __name__=='__main__':main()
