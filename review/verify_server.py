"""Recompute saved EC2 measurements and verify the paper's selected plot inputs."""
import hashlib
import json
import math
from pathlib import Path
import statistics as stats
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'full_scale_benchmark/server_native_duckdb'))
from protocol import audit, validate_result
from reporting import phase_median

def load(p): return json.loads((ROOT/p).read_text())
def close(a,b): assert math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-8),(a,b)
def gm(v): return math.exp(stats.mean(map(math.log,v)))
def quantile(v,p):
    v=sorted(v);x=(len(v)-1)*p;i=int(x)
    return v[i]+(v[min(i+1,len(v)-1)]-v[i])*(x-i)
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(8<<20),b''):h.update(block)
    return h.hexdigest()

def main():
    manifest=load('full_scale_benchmark/server_native_duckdb/manifest.json');audit(manifest)
    folder=ROOT/'output/server/wanderjoin-final'
    receipt=json.loads((folder/'wanderjoin_budgets-receipt.json').read_text())
    archive=folder/'wanderjoin_budgets-results.tar.gz';assert sha(archive)==receipt['sha256']
    selected={};checked=0;timeout_samples=0
    with tarfile.open(archive) as tar:
        summary=json.load(tar.extractfile('wanderjoin_budgets/summary.json'))
        for name,digest in receipt['results'].items():
            state=json.load(tar.extractfile('wanderjoin_budgets/'+name))
            raw=tar.extractfile('wanderjoin_budgets/'+state['result']).read()
            assert hashlib.sha256(raw).hexdigest()==digest==state['result_sha256']
            d=json.loads(raw);ds=d['dataset'];budget=d['configuration']['wanderjoin_budget_ms']
            assert d['metrics']['budget_ms']==budget and d['metrics']['initial_samples']==100
            issues=validate_result(d,manifest['datasets'][ds]['queries'])
            assert len(issues)==(1 if ds=='stats' and budget==1 else 0)
            row=next(r for r in summary['rows'] if (r['dataset'],r['budget_ms'])==(ds,budget))
            errors=[];latencies=[]
            for q in d['rows']:
                assert not q.get('ce_error') and len(q['estimation_values'])==len(q['estimation_timings'])==3
                close(q['estimate'],stats.median(q['estimation_values']))
                close(q['estimation_seconds'],stats.median(q['estimation_timings']))
                a,b=max(q['estimate'],1),max(q['truth'],1);errors.append(max(a/b,b/a));latencies.append(1000*q['estimation_seconds'])
                timeout_samples+=sum(bool(s.get('timed_out')) for s in q['end_to_end']);checked+=1
            close(row['ce_ms']['mean'],stats.mean(latencies));close(row['qerror']['geomean'],gm(errors))
            for field,label in [('total_seconds','e2e'),('execution_seconds','execution')]:
                values=[1000*phase_median(q,field) for q in d['rows']]
                close(row[label+'_ms']['mean'],stats.mean(values));close(row[label+'_ms']['median'],stats.median(values))
            selected[ds,budget]=(row,digest)
    assert len(selected)==8 and checked==772 and timeout_samples==1
    ce=load('full_scale_benchmark/figures/ce_tradeoff/server_results.json')
    assert all(r['method'] not in ('postgres','serial_voptimal') for r in ce['rows'])
    for r in ce['rows']:
        if r['method']=='wanderjoin':
            a,digest=selected[r['dataset'],10]
            assert r['source_sha256']==digest and r['budget_ms']==10
            close(r['mean_ce_ms'],a['ce_ms']['mean']);close(r['geomean_qerror'],a['qerror']['geomean'])
    e2e=load('full_scale_benchmark/figures/e2e_heatmaps/server_results.json')
    for r in e2e['all_query_rows']:
        if r['method']=='wanderjoin':
            a,_=selected[r['dataset'],10]
            for field in ('e2e','execution'):
                close(r[field+'_ms']['mean'],a[field+'_ms']['mean'])
                for stat in ('geomean','median','p95','workload'):
                    close(r[field+'_speedup'][stat],a[field+'_cc_speedup'][stat])
    partition=load('full_scale_benchmark/figures/e2e_heatmaps/partition_server_results.json')
    for r in partition['rows']:
        path=ROOT/'output/server/ec2-validation/partition-records'/f"{r['dataset']}__{r['strategy']}.json"
        assert sha(path)==r['source_sha256'];d=json.loads(path.read_text());errors=[]
        for q in d['rows']:
            a,b=max(q['estimate'],1),max(q['truth'],1);errors.append(max(a/b,b/a))
        for name,value in [('q_gmean',gm(errors)),('q_median',stats.median(errors)),('q_p95',quantile(errors,.95)),('q_p99',quantile(errors,.99))]:close(r[name],value)
    assert len(partition['rows'])==44
    print(json.dumps(dict(status='passed',wanderjoin_jobs=8,query_configurations=checked,
        timeout_samples=timeout_samples,partition_configurations=44,
        paper_wanderjoin_budget_ms=10,ce_and_e2e_plot_points_verified=True),indent=2))

if __name__=='__main__':main()
