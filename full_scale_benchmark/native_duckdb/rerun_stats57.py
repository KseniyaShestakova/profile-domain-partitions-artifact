"""Predeclared query-57 retry and extended-budget sensitivity run; keep primary evidence."""
import copy
import json
import os
from pathlib import Path
import statistics
import sys
import time
import traceback
import subprocess
import argparse

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'full_scale_benchmark'),str(ROOT/'full_scale_benchmark/reproduction')]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign',type=Path,default=ROOT/'full_scale_benchmark/results/native_duckdb_resumed_20261126')
    parser.add_argument('--output',type=Path,default=ROOT/'full_scale_benchmark/results/native_duckdb_stats57_retry_20261126')
    args=parser.parse_args();campaign=args.campaign.resolve();output=args.output.resolve()
    output.mkdir(exist_ok=False)
    path=output/'result.json'
    record=dict(status='queued',query_index=57,budgets_seconds=[60,300],repetitions_per_budget=3,
        policy='Fixed three attempts at each budget, no success-based retries. Preserve original 60-second timeout and headline cohort. Extended-budget results are supplementary.',attempts=[])
    def save():
        temp=path.with_suffix('.tmp');temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(path)
    save()
    subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
    while not (campaign/'finalization.json').exists():time.sleep(5)
    os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']=str(ROOT/'full_scale_benchmark/native_duckdb/build/libduckdb.dylib')
    from common import full,sql
    from adapters.local import DuckDB
    import duckdb
    import native_optimizer
    tables,domains,queries,compiled,*_=full.bench.study.load('stats')
    prior_job=next(j for j in json.loads((campaign/'campaign.json').read_text())['jobs'] if j['dataset']=='stats' and j['method']=='duckdb')
    prior_path=Path(prior_job['result']);prior=json.loads(prior_path.read_text())
    old=next(r for r in prior['rows'] if r['index']==57)
    assert (old['sql'],old['truth'])==(sql(compiled[57]),queries[57]['truth'])
    db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
    for table,frame in tables.items():
        db.register('frame',frame);db.execute('CREATE TABLE "'+table+'" AS SELECT * FROM frame');db.unregister('frame')
    estimator=DuckDB(tables,domains,[],output,dict(db=db))
    estimator.estimate(compiled[57])
    record.update(status='running',sql=old['sql'],truth=old['truth'],original_result=str(prior_path),original_attempts=old['end_to_end']);save()
    for repeat in range(3):
        for budget in (60,300):
            tick=time.perf_counter()
            try:run=native_optimizer.execute(db,compiled[57],estimator,old['truth'],budget)
            except Exception:run=dict(status='failed_or_timeout',error=traceback.format_exc())
            record['attempts'].append(dict(repeat=repeat,budget_seconds=budget,wall_seconds=time.perf_counter()-tick,result=run));save()
    record['status']='finished'
    record['summaries']={}
    for budget in (60,300):
        runs=[a['result'] for a in record['attempts'] if a['budget_seconds']==budget]
        ok=all(r['status']=='ok' for r in runs)
        record['summaries'][str(budget)]=dict(successful=sum(r['status']=='ok' for r in runs),median_e2e_seconds=statistics.median(r['total_seconds'] for r in runs) if ok else None)
        if ok:
            alternate=copy.deepcopy(prior)
            next(r for r in alternate['rows'] if r['index']==57)['end_to_end']=runs
            alternate.update(status='posthoc_supplementary',retry_provenance=dict(source=str(prior_path),retry_result=str(path),query_index=57,budget_seconds=budget,original_timeout_retained=True))
            alternate['configuration']['query_timeout_by_query']={'57':budget}
            (output/f'alternate_full_workload_{budget}s.json').write_text(json.dumps(alternate,indent=2)+'\n')
    save()


if __name__=='__main__':main()
