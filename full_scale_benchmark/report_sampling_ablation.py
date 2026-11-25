"""Audit sampling runs and compare q-errors without combining timing cohorts."""
import argparse
import hashlib
import json
import math
import statistics
import struct
from pathlib import Path
import numpy as np
from partition_ablation import STRATEGIES
from write_paper_results import DATASETS

ROOT = Path(__file__).resolve().parents[1]
NAMES = dict(workload_block='Workload + block',block='Block only',uniform='Uniform')


def partition_hash(path):
    with path.open('rb') as f:
        def integer():return struct.unpack('=Q',f.read(8))[0]
        for _ in range(integer()):
            f.seek(integer(),1)
            keys,blocks=integer(),integer()
            f.seek(keys*12+blocks*8,1)
        end=f.tell()
        f.seek(0)
        return hashlib.sha256(f.read(end)).hexdigest()


def distribution(rows):
    q=[r['qerror'] for r in rows]
    return dict(p50=float(np.median(q)),p95=float(np.quantile(q,.95)),mean=statistics.mean(q),
                geometric_mean=math.exp(statistics.mean(map(math.log,q))),maximum=max(q),
                false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in rows))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True)
    args=parser.parse_args();root=Path(args.input).resolve()
    old=ROOT/'full_scale_benchmark/results/partition_ablation_20261106'
    records={};sources=[]
    def load(dataset,strategy,seed,sampling):
        path=root/strategy/str(seed)/sampling/dataset/'ours/result.json'
        archived=False
        if not path.exists() and seed==17 and sampling=='workload_block':
            path=old/strategy/dataset/'ours/result.json';archived=True
        d=json.loads(path.read_text())
        assert d['status']=='complete',path
        assert d['summary']['succeeded']==d['total_query_count'],path
        d['_partition_hash']=partition_hash(path.parent/'synopsis.bin')
        sources.append(dict(dataset=dataset,strategy=strategy,seed=seed,sampling=sampling,
                            source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                            partition_sha256=d['_partition_hash'],archived=archived))
        records[dataset,strategy,seed,sampling]=d
        return d
    lines=['# Sampling ablation','',
           'C++ only; fixed partitions, K64, 8192 rows/table, same inference and smoothing. Block-only and uniform receive no training predicates. Serialized synopsis bytes are identical within each dataset.',
           'Default strategy: degree-preserving spectral. Three seeds (17, 23, 41); pooled errors give equal weight to each query/seed. Odd-index queries were not used to define workload sampling contexts, but may share templates. These are descriptive comparisons, not an independent-workload significance test. No E2E rerun.', '']
    summaries=[]
    for ds,title,total in DATASETS:
        lines+=['## '+title.replace('\\%','%'),'','### Default partition: three-seed comparison','',
                '| Sampling | p50 | p95 | Mean | G-mean | Held-out p95 | Held-out G-mean | False zeros |',
                '|---|---:|---:|---:|---:|---:|---:|---:|']
        for sampling in NAMES:
            runs=[load(ds,'degree_preserved',seed,sampling) for seed in (17,23,41)]
            rows=[r for d in runs for r in d['rows']];a=distribution(rows);h=distribution([r for r in rows if r['index']%2])
            per_seed=[distribution(d['rows']) for d in runs]
            summaries.append(dict(dataset=ds,strategy='degree_preserved',sampling=sampling,seeds=[17,23,41],all_queries=a,heldout=h,per_seed=per_seed))
            vals=[a['p50'],a['p95'],a['mean'],a['geometric_mean'],h['p95'],h['geometric_mean']]
            lines+=['| '+NAMES[sampling]+' | '+' | '.join(f'{x:.3f}' for x in vals)+' | '+str(a['false_zeros'])+' |']
        lines+=['','### All partitions: seed 17','',
                '| Partition | Sampling | p50 | p95 | Mean | G-mean |', '|---|---|---:|---:|---:|---:|']
        for strategy in STRATEGIES:
            for sampling in NAMES:
                key=ds,strategy,17,sampling
                d=records.get(key) or load(*key)
                a=distribution(d['rows'])
                summaries.append(dict(dataset=ds,strategy=strategy,sampling=sampling,seeds=[17],all_queries=a,heldout=distribution([r for r in d['rows'] if r['index']%2])))
                lines+=['| '+strategy+' | '+NAMES[sampling]+' | '+' | '.join(f"{a[k]:.3f}" for k in ('p50','p95','mean','geometric_mean'))+' |']
        subset=[d for key,d in records.items() if key[0]==ds]
        assert len({d['metrics']['serialized_state_bytes'] for d in subset})==1,(ds,'state budget')
        assert len({d['workload_sha256'] for d in subset})==1,(ds,'workload')
        for strategy in STRATEGIES:
            assert len({d['_partition_hash'] for key,d in records.items() if key[:2]==(ds,strategy)})==1,(ds,strategy,'partitions changed')
        prior=json.loads((old/'degree_preserved'/ds/'ours/result.json').read_text())
        current=records[ds,'degree_preserved',17,'workload_block']
        assert all(math.isclose(a['estimate'],b['estimate'],rel_tol=1e-12,abs_tol=1e-9) for a,b in zip(prior['rows'],current['rows'])),(ds,'default regression')
        lines+=['']
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    (root/'summary.json').write_text(json.dumps(summaries,indent=2)+'\n')
    (root/'sources.json').write_text(json.dumps(sources,indent=2)+'\n')
    print('Validated',len(sources),'source records, identical partitions across sampling policies/seeds, equal serialized sizes, and default estimate parity.')


if __name__=='__main__':main()
