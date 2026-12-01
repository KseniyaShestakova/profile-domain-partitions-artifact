"""Freeze an additive oracle package; never rewrite the completed campaign."""
import csv
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tarfile

from contracts import ROOT,HERE,digest,save,sha,sql_identity


def freeze(output):
    base_path=ROOT/'full_scale_benchmark/server_native_duckdb/manifest.json';base=json.loads(base_path.read_text())
    candidates={};rejected=[];provenance=[]
    def add(statement,value,path,line,query_id):
        if value<0:rejected.append(dict(path=str(path.relative_to(ROOT)),line=line,reason='negative_sentinel',value=value));return
        try:key=digest(sql_identity(statement))
        except Exception as e:rejected.append(dict(path=str(path.relative_to(ROOT)),line=line,reason='unsupported_sql',error=repr(e)));return
        candidates.setdefault(key,[]).append(dict(value=value,path=str(path.relative_to(ROOT)),line=line,query_id=query_id))
    stats=ROOT/'full_scale_benchmark/vendor/TKHist/workloads/stats_CEB'
    sp=stats/'sub_plan_queries/stats_CEB_sub_queries.sql';vp=stats/'estimates/stats_CEB_sub_queries_truth (Copy).csv'
    sqls=sp.read_text().splitlines();values=list(csv.DictReader(vp.open()));assert len(sqls)==len(values)==2603
    for i,(line,row) in enumerate(zip(sqls,values)):
        statement,index=line.split('||')[:2];add(statement,int(row['truth']),vp,i+2,int(index))
    lp=ROOT/'full_scale_benchmark/vendor/LpBound'
    qp=lp/'benchmarks/approaches/deepdb/benchmarks/job-light/sql/job_light_queries.sql'
    ip=lp/'results/evaluation_time/subquery_estimations/joblight/truecardinality_subquery_estimations.csv'
    queries=[s.strip() for s in qp.read_text().split(';') if s.strip()];assert len(queries)==70
    aliases=dict(T='title',CI='cast_info',MC='movie_companies',MI='movie_info',MI_IDX='movie_info_idx',MK='movie_keyword')
    imdb_count=0
    for line,row in enumerate(csv.DictReader(ip.open()),2):
        value=int(row['truecardinality_Estimate']);i=int(row['QueryID'])-1;selected=[aliases[t] for t in row['Tables'].split()]
        try:key=digest(sql_identity(queries[i],selected))
        except Exception as e:rejected.append(dict(path=str(ip.relative_to(ROOT)),line=line,reason='unsupported_sql',error=repr(e)));continue
        if value<0:rejected.append(dict(path=str(ip.relative_to(ROOT)),line=line,reason='negative_sentinel'));continue
        candidates.setdefault(key,[]).append(dict(value=value,path=str(ip.relative_to(ROOT)),line=line,query_id=i+1));imdb_count+=1
    for p in (sp,vp,qp,ip):provenance.append(dict(path=str(p.relative_to(ROOT)),sha256=sha(p)))
    for name,folder in [('LpBound',lp),('TKHist',stats.parents[1])]:
        commit=subprocess.check_output(['git','-C',str(folder),'rev-parse','HEAD'],text=True).strip()
        provenance.append(dict(repository=name,commit=commit))
    with gzip.open(HERE/'published_counts.json.gz','wt') as stream:json.dump(candidates,stream)
    save(HERE/'published_counts_provenance.json',dict(source_files=provenance,candidate_sql_keys=len(candidates),imdb_multi_table_labels=imdb_count,
        rejected=rejected,policy='Every candidate is independently checked by exact integer grouped-key counting on the frozen data. Matching public values are reused; disagreements and missing keys are recomputed. Root-only agreement is insufficient.'))
    registry=dict(base_manifest_sha256=sha(base_path),base_manifest_path=str(base_path.relative_to(ROOT)),datasets=base['datasets'],
        conditional_jobs={d:next(j for j in base['jobs'] if j['dataset']==d and j['method']=='conditional') for d in base['datasets']},
        integration_sources=base['integration_sources'],protocol=dict(threads=1,exclusive_machine=True,index_mode='pk_fk',memory_limit='8GB',untimed_warmups=1,timing_repetitions=3,
        query_timeout_seconds=120,exact_count_timeout_seconds=900,profiles='all',method_order='Per-query cyclic Latin square: each method occupies each timed position once',
        oracle_accounting='Offline exact counting/validation and cached lookup costs reported separately. Oracle planning/execution is a counterfactual, not a deployable estimator E2E result.'))
    files={p for p in HERE.iterdir() if p.suffix in ('.py','.sh','.gz','.json') and p.name!='manifest.json'}
    # Registry is written before its hash enters the additive package inventory.
    save(HERE/'registry.json',registry);files.add(HERE/'registry.json')
    save(HERE/'manifest.json',dict(schema_version=1,files=[dict(path=str(p.relative_to(ROOT)),sha256=sha(p)) for p in sorted(files)],base_manifest_sha256=sha(base_path)))
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('xb') as destination:
        with tarfile.open(fileobj=destination,mode='w:gz') as archive:
            for p in sorted(files|{HERE/'manifest.json'}):archive.add(p,arcname=str(p.relative_to(ROOT)),recursive=False)
    output.with_suffix(output.suffix+'.sha256').write_text(sha(output)+'  '+output.name+'\n')
    print(json.dumps(dict(package=str(output),sha256=sha(output),candidate_sql_keys=len(candidates),rejected=len(rejected))))


if __name__=='__main__':freeze(sys.argv[1])
