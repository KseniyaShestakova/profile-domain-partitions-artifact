"""Check the artifact and recompute the paper's Table 6 statistics."""
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics as s

ROOT = Path(__file__).resolve().parents[1]

def local(path):
    value = str(path)
    original = '/Users/kseniya/projects/cardinality_experiments_preview/'
    if value.startswith(original): value = value[len(original):]
    if value.startswith('/artifact/'): value = value[len('/artifact/'):]
    p = ROOT/value
    assert p.resolve().is_relative_to(ROOT), path
    return p

def load(path): return json.loads(local(path).read_text())
def close(a,b): assert math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7), (a,b)
def quantile(a,p):
    a=sorted(a);x=(len(a)-1)*p;i=int(x)
    return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(x-i)

def main():
    for record in load('review/export_provenance.json'):
        assert hashlib.sha256(local(record['path']).read_bytes()).hexdigest()==record['exported_sha256'],record['path']
    audit=load('output/pdf/profile_partitions_clean_source/filtered_frequency_audit.json')
    campaign=load(audit['comparison'])
    runs={};checked=0
    for entry in campaign['runs']:
        run=load(entry['path']);ds,seed=run['dataset'],run['seed']
        assert seed in campaign['protocol']['seeds']
        assert .999<=run['allocation']['fill']<=1
        for method, rows in run['rows'].items():
            errors=[];times=[]
            for row in rows:
                a,b=max(row['estimate'],1),max(row['truth'],1)
                error=max(a/b,b/a);close(error,row['qerror'])
                assert row['reference_verified']
                close(row['estimate'],row['reference_estimate'])
                close(s.median(row['estimation_timings']),row['estimation_seconds'])
                errors.append(error);times.append(row['estimation_seconds']*1000);checked+=1
            values=run['metrics'][method]
            for key,value in [('q_mean',s.mean(errors)),('q_median',s.median(errors)),
                ('q_p95',quantile(errors,.95)),('q_p99',quantile(errors,.99)),('mean_ce_ms',s.mean(times))]:
                close(value,values[key])
            build=run['final_builds'][method]
            close(build['state_bytes']/2**20,values['state_mib'])
            close(build['native_stages']['total']+build['compaction']['compaction_seconds'],values['build_seconds'])
            runs[ds,seed,method]=dict(values)
    for override in campaign.get('build_time_overrides',[]):
        old=load(override['original_build']);new=load(override['replacement_build'])
        assert old['state_sha256']==new['state_sha256'] and old['counts_sha256']==new['counts_sha256']
        assert old['command'][:2]==new['command'][:2] and old['command'][3:]==new['command'][3:]
        runs[override['dataset'],override['seed'],override['method']]['build_seconds']=new['build_seconds']
    for row in audit['rows']:
        for key in ('build_seconds','state_mib','mean_ce_ms','q_mean','q_median','q_p95','q_p99'):
            close(row[key],s.mean(runs[row['dataset'],seed,row['method']][key] for seed in campaign['protocol']['seeds']))
    assert checked==11760
    partitions=load('output/pdf/profile_partitions_clean_source/cc_partition_tables_audit.json')
    recomputed={};partition_queries=0
    for source in partitions['sources']:
        record=load(source)
        ds,strategy=record['dataset'],record['strategy']
        errors=[];times=[]
        for row in record['rows']:
            a,b=max(row['estimate'],1),max(row['truth'],1)
            error=max(a/b,b/a);close(error,row['qerror'])
            errors.append(error);times.append(1000*s.median(row['ce_seconds']))
        builds=record['native_builds']
        recomputed[ds,strategy]=dict(mean_ce_ms=s.mean(times),mean_qerror=s.mean(errors),
            median_qerror=s.median(errors),p95_qerror=quantile(errors,.95),p99_qerror=quantile(errors,.99),
            partition_build_s=s.median(sum(b.get(k,0) for k in ('domain_statistics','profiles','partition_fit')) for b in builds),
            conditional_build_s=s.median(b['conditional_counts'] for b in builds),
            synopsis_build_s=s.median(b['total'] for b in builds),synopsis_mib=record['synopsis_bytes']/2**20)
        partition_queries+=len(errors)
    for cell in partitions['cells']:
        close(cell['value'],recomputed[cell['dataset'],cell['strategy']][cell['metric']])
    assert partition_queries==7416
    print(json.dumps(dict(status='passed',table6_numeric_cells=84,query_estimates_checked=checked,
        partition_numeric_cells=len(partitions['cells']),partition_query_estimates=partition_queries,
        note='Saved numeric evidence verified; no fresh performance measurements made.'),indent=2))

if __name__=='__main__':main()
