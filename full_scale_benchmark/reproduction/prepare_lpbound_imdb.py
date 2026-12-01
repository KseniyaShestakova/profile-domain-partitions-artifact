"""Build the original JOB-light statistics and validate a statistics-only artifact."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT/'full_scale_benchmark/vendor/LpBound'


def canonical(sql):
    sql = re.sub(r'\bas\b', '', sql.lower()).replace('select *', 'select count(*)')
    return re.sub(r'\s+', '', sql).rstrip(';')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    pin = json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['LpBound']
    assert subprocess.check_output(['git','-C',str(SOURCE),'rev-parse','HEAD'],text=True).strip()==pin['commit']
    subprocess.run(['git','-C',str(SOURCE),'diff','--quiet','--','src/lpbound/acyclic','src/lpbound/solver'],check=True)
    sys.path[:0] = [str(SOURCE/'src'),str(SOURCE)]
    import duckdb
    from lpbound.config.paths import LpBoundPaths
    from lpbound.config.lpbound_config import LpBoundConfig
    from lpbound.acyclic.lpbound import build_lpbound_statistics, estimate
    from lpbound.duckdb_adapter.duckdb_manager import DatabaseManager
    # Resource limits only; SQL generation, statistics and LP code are unchanged.
    original_duckdb_connect = duckdb.connect
    def connect_with_limits(*args, **kwargs):
        kwargs['config'] = dict(kwargs.get('config', {}), threads=1, memory_limit='8GB')
        return original_duckdb_connect(*args, **kwargs)
    duckdb.connect = connect_with_limits
    original_connect = DatabaseManager.create_or_load_db
    def limited_connect(self, read_only=False):
        con = original_connect(self,read_only)
        con.execute("SET threads=1")
        con.execute("SET memory_limit='8GB'")
        return con
    DatabaseManager.create_or_load_db = limited_connect
    LpBoundPaths.DATA_DIR = out/'data'
    LpBoundPaths.GENERATED_SQL_DIR = out/'generated/sql'
    LpBoundPaths.GENERATED_SQL_DIR.mkdir(parents=True)
    (out/'data/datasets').mkdir(parents=True)
    from lpbound_csv_paths import stage_csv_directory
    csv_transport=stage_csv_directory(ROOT/'full_scale_benchmark/reproduction/data/imdb',out/'data/datasets/imdb')
    (out/'csv_transport.json').write_text(json.dumps(csv_transport,indent=2)+'\n')
    shutil.copytree(SOURCE/'data/sql_scripts',out/'data/sql_scripts')
    queries = (SOURCE/'benchmarks/workloads/joblight/joblightQueries.sql').read_text().splitlines()
    truths = json.loads((ROOT/'imdb_full_study/queries.json').read_text())
    assert len(queries)==len(truths)==70
    assert all(canonical(a)==canonical(b['sql']) for a,b in zip(queries,truths)), 'Workload mismatch'
    config = LpBoundConfig(benchmark_name='joblight',num_mcvs=5000,num_buckets=128,p_max=10)
    result = dict(method='LpBound',dataset='imdb_full',benchmark='joblight',status='building',
        source=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())['LpBound'],
        config=dict(num_mcvs=5000,num_buckets=128,p_max=10),duckdb=duckdb.__version__,
        adaptations=['Single-thread connections with 8GB memory limit, including initial CSV import; estimator SQL and equations unchanged.',
                     'Statistics-only deployment copy; full-query parity checked against original build database.',
                     'Stored table counts for singleton optimizer bounds; shared DuckDB optimizer is not original PostgreSQL E2E.'],rows=[])
    path=out/'result.json'
    def save():path.write_text(json.dumps(result,indent=2)+'\n')
    save()
    try:
        tick=time.perf_counter()
        result['preprocessing_stages']=build_lpbound_statistics(config)
        result['original_build_seconds']=time.perf_counter()-tick
        build_db=out/'data/duckdb/joblight_duckdb.db'
        result['build_database_bytes']=build_db.stat().st_size
        con=duckdb.connect(str(build_db),read_only=True)
        names=['cast_info','movie_info','movie_info_idx','movie_keyword','movie_companies','title']
        counts={t:con.execute('SELECT COUNT(*) FROM "'+t+'"').fetchone()[0] for t in names}
        result['base_counts']=counts
        con.close()
        result['status']='validating_original';save()
        (out/'lps').mkdir()
        for i,(q,t) in enumerate(zip(queries,truths)):
            tick=time.perf_counter()
            value=float(estimate(q,config,dump_lp_program_file=str(out/'lps'/f'joblight_full_estimations_{i+1}.lp')))
            result['rows'].append(dict(index=i,sql=q,truth=t['truth'],estimate=value,online_seconds=time.perf_counter()-tick))
            save();print('ORIGINAL',i,value,flush=True)
        tick=time.perf_counter()
        deployed=out/'deployment/duckdb';deployed.mkdir(parents=True)
        deployment_db=deployed/'joblight_duckdb.db'
        dst=duckdb.connect(str(deployment_db))
        dst.execute("ATTACH '"+str(build_db)+"' AS original (READ_ONLY)")
        tables=dst.execute("SELECT table_name, sql FROM duckdb_tables() WHERE database_name='original'").fetchall()
        kept=[]
        for table,create_sql in tables:
            if table=='norms' or table.endswith('_mcv') or table.endswith('_histogram'):
                dst.execute(create_sql)
                dst.execute('INSERT INTO "'+table+'" SELECT * FROM original."'+table+'"')
                kept.append(table)
        for table,sql in dst.execute("SELECT table_name,sql FROM duckdb_indexes() WHERE database_name='original'").fetchall():
            if table in kept:dst.execute(sql)
        dst.execute('CHECKPOINT');dst.close()
        (out/'base_counts.json').write_text(json.dumps(counts,indent=2)+'\n')
        result['deployment_export_seconds']=time.perf_counter()-tick
        result['preprocessing_seconds']=result['original_build_seconds']+result['deployment_export_seconds']
        result['retained_tables']=kept
        result['serialized_state_bytes']=deployment_db.stat().st_size+(out/'base_counts.json').stat().st_size+(SOURCE/'benchmarks/schemas/joblight_schema.json').stat().st_size
        result['status']='validating_deployment';save()
        LpBoundPaths.DATA_DIR=out/'deployment'
        for row in result['rows']:
            value=float(estimate(row['sql'],config))
            assert abs(value-row['estimate'])<=1e-8*max(1.,abs(value)),(row['index'],value,row['estimate'])
            row['deployment_estimate']=value
        result['deployment_parity']=True;result['status']='complete'
    except Exception:
        result['status']='failed';result['error']=traceback.format_exc();raise
    finally:save()


if __name__=='__main__':main()
