"""Audit conditional-count partition comparison, budgets, SQL evidence and estimates."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from profile_voptimal_conditional import (DATASETS, QUERY_COUNTS, STRATEGIES,
    ROOT, full, sha, sample_hash, percentiles, save)
from build_paths import native_library
from conditional_reference import read_packed
from validate_conditional_counts import read_counts


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    args=parser.parse_args()
    root=Path(args.root).resolve()
    source_hashes=None
    expected={(d,s) for d in DATASETS for s in STRATEGIES}
    records={}
    hash_cache={}
    def digest(path):
        path=Path(path).resolve()
        if path not in hash_cache: hash_cache[path]=sha(path)
        return hash_cache[path]
    checks=[]
    for path in sorted(root.glob('*/*/result.json')):
        d=json.loads(path.read_text());key=(d['dataset'],d['strategy'])
        assert key not in records,('duplicate',key)
        records[key]=d
        assert d['status']=='complete',(key,d['status'])
        assert len(d['rows'])==QUERY_COUNTS[d['dataset']]
        assert d['summary']['succeeded']==len(d['rows'])
        if source_hashes is None: source_hashes=d['source_hashes']
        assert d['source_hashes']==source_hashes,('mixed implementation',key)
        for filename,value in source_hashes.items(): assert digest(ROOT/filename)==value,filename
        assert digest(root/d['dataset']/'source.bin')==d['source_sha256']
        packed=path.parent/'synopsis.bin'
        counts=Path(str(packed)+'.counts')
        assert packed.stat().st_size+counts.stat().st_size==d['synopsis_bytes']
        assert digest(packed)==d['synopsis_sha256']
        assert digest(counts)==d['synopsis_counts_sha256']
        assert digest(native_library())==d['environment']['native_library_sha256']
        assert digest(d['build_command'][0])==d['environment']['preprocess_binary_sha256']
        assert digest(path.parent/'synopsis.bin.audit.tsv')==d['sample_audit_sha256']
        maps,sample=read_packed(packed)
        assert sample_hash(sample)==d['sample_sha256']
        for domain,(keys,labels,sizes) in maps.items():
            metadata=d['partitions'][domain]
            assert np.all(keys[1:]>keys[:-1])
            assert len(keys)==metadata['retained_keys'] and len(sizes)==metadata['blocks']
            assert int(sizes.sum())==metadata['keys']
            assert (np.bincount(labels,minlength=len(sizes))<=sizes).all()
            assert sizes.tolist()==metadata['block_sizes'] and (sizes>0).all() and len(sizes)<=64
            assert hashlib.sha256(keys.tobytes()+labels.tobytes()).hexdigest()==metadata['assignment_sha256']
        assert len(d['native_builds'])==d['configuration']['build_repeats']+1
        for field,values in (
            ('build_seconds',[r['total'] for r in d['native_builds']]),
            ('partition_fit_seconds',[r.get('partition_fit',0.) for r in d['native_builds']]),
            ('conditional_build_seconds',[r.get('conditional_counts',0.) for r in d['native_builds']]),
            ('partition_build_seconds',[sum(r.get(s,0.) for s in ('domain_statistics','profiles','partition_fit')) for r in d['native_builds']])):
            assert percentiles(values)==d[field],(key,field)
        assert d['configuration']['sampling']=='conditional_budget'
        assert d['synopsis_bytes']<=d['configuration']['synopsis_budget_bytes']
        assert digest(d['budget_source'])==d['budget_source_sha256']
        assert json.loads(Path(d['budget_source']).read_text())['metrics']['serialized_state_bytes']==d['configuration']['synopsis_budget_bytes']
        assert digest(d['partition_reference']['path'])==d['partition_reference']['sha256']
        assert d['partition_reference']['same_fitted_partition']
        full_maps, full_samples=full.read_synopsis(Path(d['partition_reference']['path']))
        assert sample_hash(full_samples)==d['sample_sha256']
        for domain,(keys,labels,sizes) in maps.items():
            fk,fl,fs=full_maps[domain];positions=np.searchsorted(fk,keys)
            np.testing.assert_array_equal(keys,fk[positions])
            np.testing.assert_array_equal(labels,fl[positions])
            np.testing.assert_array_equal(sizes,fs)
            np.testing.assert_array_equal(np.bincount(fl,minlength=len(fs)),fs)
        for build in d['native_builds']:
            assert build['partition_audit_io_seconds_excluded']>=0
            assert math.isclose(build['total'],sum(value for name,value in build.items() if name not in ('total','repeat','base_synopsis_logical_bytes','partition_audit_io_seconds_excluded')),rel_tol=1e-8,abs_tol=1e-6)

        summaries=read_counts(counts)
        assert set(summaries)==set(d['independent_summary_validation'])
        for table,summary in summaries.items():
            evidence=d['independent_summary_validation'][table]
            assert evidence['sql_parity']
            assert evidence['population']==d['source_rows'][table]==int(summary['totals'].sum())
        for table,columns in sample.items():
            assert len(columns['__w'])==min(d['source_rows'][table],d['configuration']['rows_per_table'])
            assert math.isclose(float(columns['__w'].sum()),d['source_rows'][table],rel_tol=1e-12)
        for i,row in enumerate(d['rows']):
            assert row['index']==i and row['error'] is None and row['reference_verified']
            assert 0<=row['conditional_coverage']['summary_atoms']<=row['conditional_coverage']['total_atoms']
            assert math.isclose(row['estimate'],row['reference_estimate'],rel_tol=1e-8,abs_tol=1e-6)
            assert len(row['ce_seconds'])==d['configuration']['ce_repeats']
            assert row['ce_median_seconds']==float(np.median(row['ce_seconds']))
            assert all(v==row['estimate'] for v in row['repeated_values'])
            a,b=max(float(row['estimate']),1.),max(float(row['truth']),1.)
            assert row['qerror']==max(a/b,b/a)
        assert percentiles([r['qerror'] for r in d['rows']])==d['summary']['qerror']
        assert percentiles([1000*r['ce_median_seconds'] for r in d['rows']])==d['summary']['ce_ms']
        checks.append(dict(dataset=key[0],strategy=key[1],queries=len(d['rows']),result_sha256=sha(path)))
    assert set(records)==expected,('missing',sorted(expected-set(records)))
    for dataset in DATASETS:
        group=[records[dataset,s] for s in STRATEGIES]
        assert len({d['configuration']['synopsis_budget_bytes'] for d in group})==1
        for field in ('source_sha256','workload_sha256'):
            assert len({d[field] for d in group})==1,(dataset,field)
    result=dict(status='passed',datasets=len(DATASETS),strategies=len(STRATEGIES),runs=len(records),
                query_estimates=sum(c['queries'] for c in checks),same_sampling_policy=True,same_per_dataset_byte_cap=True,same_implementation=True,sql_summaries_verified=True,
                all_references_verified=True,checks=checks)
    save(root/'validation.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='checks'},indent=2))


if __name__=='__main__': main()
